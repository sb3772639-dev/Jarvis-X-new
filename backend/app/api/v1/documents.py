"""Documents API — upload, scan, list, download, soft-delete, meeting notes."""
from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.config import settings
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import AppError, NotFound, ValidationFailed
from app.models.documents import Document, MeetingNote

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_MB = 25
ALLOWED_EXT = {
    ".pdf", ".docx", ".doc", ".txt", ".md", ".csv", ".xlsx", ".xls",
    ".pptx", ".png", ".jpg", ".jpeg", ".webp",
}
BLOCKED_EXT = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr",
    ".com", ".pif", ".jar", ".lnk", ".hta", ".cpl", ".sys", ".dll",
}

ViewDep = Annotated[CurrentUser, Depends(require_permission("doc.view"))]
ManageDep = Annotated[CurrentUser, Depends(require_permission("doc.manage"))]


def _storage_root() -> Path:
    root = Path(settings.database_url).parent if settings.is_sqlite else Path("data")
    # store uploads under <backend>/data/uploads/<org_id>/
    base = Path(__file__).resolve().parents[3]  # backend/
    root = base / "data" / "uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _scan_file(name: str, data: bytes) -> tuple[str, str]:
    """Return (scan_status, reason). Signature-based extension gate + magic bytes."""
    ext = Path(name).suffix.lower()
    if ext in BLOCKED_EXT:
        return "blocked", f"Executable extension '{ext}' is not allowed."
    if ext and ext not in ALLOWED_EXT:
        return "blocked", f"File type '{ext}' is not in the allow-list."

    # Magic-byte checks for common risky formats
    if data[:2] == b"MZ":
        return "blocked", "Windows executable content detected."
    if data[:4] == b"\x7fELF":
        return "blocked", "ELF executable content detected."
    if data[:4] == b"%PDF":
        # crude PDF JS/launch action check
        lowered = data[:200000].lower()
        if b"/javascript" in lowered or b"/launch" in lowered or b"/embeddedfile" in lowered:
            return "suspicious", "PDF contains active content (JS/launch)."
    if data[:4] == b"PK\x03\x04" and ext in (".docx", ".xlsx", ".pptx"):
        lowered = data[:4096].lower()
        if b"vbaProject".lower() in lowered:
            return "suspicious", "Office file contains macros."
    # script content in text files
    if ext in (".txt", ".md", ".csv"):
        head = data[:4096].lower()
        for sig in (b"powershell", b"cmd.exe", b"wscript", b"invoke-expression"):
            if sig in head:
                return "suspicious", f"Text content references '{sig.decode()}'."

    return "clean", "ok"


def _doc_dict(d: Document) -> dict:
    return {
        "id": d.id, "name": d.name, "category": d.category,
        "mime_type": d.mime_type, "size_bytes": d.size_bytes,
        "scan_status": d.scan_status, "tags": d.tags,
        "summary": (d.summary or "")[:500] or None,
        "has_text": bool(d.extracted_text),
        "uploaded_by": d.uploaded_by,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


@router.get("")
async def list_documents(
    ctx: ViewDep, db: DbSession,
    category: str | None = None,
    q: str | None = None,
) -> list[dict]:
    query = select(Document).where(
        Document.organization_id == ctx.org_id, Document.deleted_at.is_(None)
    )
    if category:
        query = query.where(Document.category == category)
    if q:
        query = query.where(Document.name.ilike(f"%{q}%"))
    rows = (await db.scalars(query.order_by(Document.created_at.desc()).limit(200))).all()
    return [_doc_dict(d) for d in rows]


@router.post("", status_code=201)
async def upload_document(
    ctx: ManageDep,
    db: DbSession,
    file: UploadFile = File(...),
    category: str = Form(default="general"),
) -> dict:
    name = file.filename or "unnamed"
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        from app.core.errors import AppError as _AppError

        raise _AppError(
            415,
            f"File type '{ext or 'unknown'}' is not allowed. "
            f"Allowed: {', '.join(sorted(ALLOWED_EXT))}",
            type_="file-blocked", title="File Blocked",
        )

    data = await file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(413, f"File exceeds {MAX_UPLOAD_MB} MB limit.")

    scan_status, reason = _scan_file(name, data)
    if scan_status == "blocked":
        await record_audit(
            db, organization_id=ctx.org_id, action="doc.upload.blocked",
            actor_user_id=ctx.user_id, entity="document",
            detail={"name": name, "reason": reason},
        )
        await db.commit()
        raise AppError(415, f"Upload blocked by security scan: {reason}",
                       type_="file-blocked", title="File Blocked")

    digest = hashlib.sha256(data).hexdigest()
    doc_id = str(uuid.uuid4())
    org_dir = _storage_root() / ctx.org_id
    org_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{doc_id}{ext}"
    (org_dir / stored_name).write_bytes(data)

    extracted = _extract_text(name, data)

    doc = Document(
        id=doc_id, organization_id=ctx.org_id, name=name,
        storage_path=str(org_dir / stored_name), mime_type=file.content_type,
        size_bytes=len(data), category=category, checksum_sha256=digest,
        scan_status=scan_status, extracted_text=extracted,
        tags="[]", uploaded_by=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(doc)
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.upload",
        actor_user_id=ctx.user_id, entity="document", entity_id=doc_id,
        detail={"name": name, "size": len(data), "scan": scan_status},
    )
    await db.commit()
    out = _doc_dict(doc)
    out["scan_reason"] = reason
    return out


def _extract_text(name: str, data: bytes) -> str | None:
    """Best-effort text extraction for supported types (no external services)."""
    ext = Path(name).suffix.lower()
    try:
        if ext in (".txt", ".md", ".csv"):
            return data.decode("utf-8", errors="replace")[:200_000]
        if ext == ".pdf":
            return _extract_pdf_text(data)
        if ext in (".docx", ".xlsx", ".pptx"):
            return _extract_office_text(data, ext)
    except Exception as exc:  # extraction must never break upload
        logger.info("text extraction failed for %s: %s", name, exc)
    return None


def _extract_pdf_text(data: bytes) -> str | None:
    """Minimal PDF text extraction (Tj/TJ operators) — no external deps."""
    import re

    texts: list[str] = []
    # naive decompress attempt for FlateDecode streams
    import zlib

    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        chunk = m.group(1)
        try:
            chunk = zlib.decompress(chunk)
        except Exception:
            pass
        for tm in re.finditer(rb"\((?:[^()\\]|\\.)*\)", chunk):
            s = tm.group(0)[1:-1]
            try:
                texts.append(s.decode("latin-1", errors="replace"))
            except Exception:
                pass
        if sum(len(t) for t in texts) > 100_000:
            break
    out = " ".join(texts).strip()
    return out[:200_000] if out else None


def _extract_office_text(data: bytes, ext: str) -> str | None:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        parts: list[str] = []
        targets = [n for n in zf.namelist()
                   if n.endswith(".xml") and (
                       "document" in n or "sharedStrings" in n or "slide" in n
                       or "sheet" in n)]
        for n in targets[:20]:
            raw = zf.read(n).decode("utf-8", errors="replace")
            import re

            txt = " ".join(re.findall(r"<(?:w:t|a:t|t|v)[^>]*>([^<]+)<", raw))
            if txt:
                parts.append(txt)
        out = " ".join(parts).strip()
        return out[:200_000] or None


@router.get("/{doc_id}/download")
async def download_document(doc_id: str, ctx: ViewDep, db: DbSession) -> FileResponse:
    d = await db.scalar(
        select(Document).where(
            Document.id == doc_id,
            Document.organization_id == ctx.org_id,
            Document.deleted_at.is_(None),
        )
    )
    if not d:
        raise NotFound("Document")
    path = Path(d.storage_path)
    if not path.exists():
        raise NotFound("File content")
    if d.scan_status == "blocked":
        raise AppError(451, "File quarantined by security scan.",
                       type_="file-quarantined", title="Unavailable")
    return FileResponse(path, filename=d.name, media_type=d.mime_type)


@router.get("/{doc_id}")
async def get_document(doc_id: str, ctx: ViewDep, db: DbSession) -> dict:
    d = await db.scalar(
        select(Document).where(
            Document.id == doc_id,
            Document.organization_id == ctx.org_id,
            Document.deleted_at.is_(None),
        )
    )
    if not d:
        raise NotFound("Document")
    out = _doc_dict(d)
    out["extracted_text"] = (d.extracted_text or "")[:20_000]
    out["checksum_sha256"] = d.checksum_sha256
    return out


@router.delete("/{doc_id}")
async def delete_document(doc_id: str, ctx: ManageDep, db: DbSession) -> dict:
    from app.core.permissions import has_permission

    d = await db.scalar(
        select(Document).where(
            Document.id == doc_id, Document.organization_id == ctx.org_id
        )
    )
    if not d or d.deleted_at:
        raise NotFound("Document")

    # Deletion of stored files is approval-gated unless an admin/owner does it
    if not has_permission(ctx.role, "doc.delete"):
        from app.modules.agents.orchestrator import request_approval, ToolContext

        tctx = ToolContext(db=db, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role)
        approval = await request_approval(
            tctx, action="delete_document", target=d.name,
            payload={"document_id": doc_id, "name": d.name},
        )
        await db.commit()
        return {"status": "approval_required", "approval_id": approval.id}

    d.deleted_at = datetime.now(timezone.utc)
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.delete",
        actor_user_id=ctx.user_id, entity="document", entity_id=doc_id,
        detail={"name": d.name},
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ meeting notes
class MeetingIn(BaseModel):
    title: str = Field(min_length=2, max_length=500)
    meeting_date: datetime | None = None
    participants: list[str] = Field(default_factory=list)
    transcript: str | None = None
    summary: str | None = None


@router.get("/meetings/list")
async def list_meetings(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (
        await db.scalars(
            select(MeetingNote)
            .where(MeetingNote.organization_id == ctx.org_id)
            .order_by(MeetingNote.created_at.desc()).limit(100)
        )
    ).all()
    return [
        {"id": m.id, "title": m.title,
         "meeting_date": m.meeting_date.isoformat() if m.meeting_date else None,
         "participants": m.participants, "summary": m.summary,
         "action_items": m.action_items,
         "created_at": m.created_at.isoformat() if m.created_at else None}
        for m in rows
    ]


@router.post("/meetings", status_code=201)
async def create_meeting(body: MeetingIn, ctx: ManageDep, db: DbSession) -> dict:
    summary = body.summary
    action_items: list = []
    if body.transcript and not summary:
        # Local extractive summary (no model required): top sentences by word freq
        summary, action_items = _summarize_locally(body.transcript)
    m = MeetingNote(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, title=body.title,
        meeting_date=body.meeting_date, participants=body.participants,
        transcript=body.transcript, summary=summary, action_items=action_items,
        created_by=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(m)
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.meeting.create",
        actor_user_id=ctx.user_id, entity="meeting", entity_id=m.id,
        detail={"title": m.title},
    )
    await db.commit()
    return {"id": m.id, "summary": summary, "action_items": action_items}


def _summarize_locally(text: str) -> tuple[str, list]:
    import re
    from collections import Counter

    sentences = re.split(r"(?<=[.!?۔])\s+", text.strip())
    sentences = [s for s in sentences if len(s) > 20]
    if not sentences:
        return (text[:500], [])

    words = re.findall(r"[A-Za-z\u0600-\u06FF']+", text.lower())
    stop = {"the", "and", "was", "were", "that", "this", "with", "for", "have",
            "will", "you", "your", "are", "but", "not", "can", "all", "ka",
            "ki", "ke", "se", "me", "hai", "the", "a", "an", "of", "to", "in"}
    freq = Counter(w for w in words if w not in stop and len(w) > 2)
    if not freq:
        return (" ".join(sentences[:3])[:1000], [])

    scored = sorted(
        enumerate(sentences),
        key=lambda pair: sum(freq.get(w, 0) for w in re.findall(r"[A-Za-z\u0600-\u06FF']+", pair[1].lower())),
        reverse=True,
    )
    top_idx = sorted(i for i, _ in scored[:3])
    summary = " ".join(sentences[i] for i in top_idx)[:1200]

    action_items = [
        s.strip() for s in sentences
        if re.search(r"\b(will|should|must|need to|action|follow up|todo|karna)\b", s, re.I)
    ][:8]
    return summary, action_items
