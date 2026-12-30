"""Documents API — upload, scan, list, download, soft-delete, meeting notes, File Room."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, func, select, update as sa_update

from app.core.audit import record_audit
from app.core.config import settings
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import AppError, Forbidden, NotFound, ValidationFailed
from app.models.documents import (
    Document, DocumentFolder, DocumentFolderShare, DocumentVersion, MeetingNote,
)
from app.models.identity import Membership, User
from app.services import folder_access as fa
from app.services import sheets as sheets_engine

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_MB = 25
MAX_FOLDER_DEPTH = 5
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
        "folder_id": d.folder_id,
        "has_sheet": bool(d.sheet_data),
        "version_no": d.version_no or 1,
        "uploaded_by": d.uploaded_by,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


@router.get("")
async def list_documents(
    ctx: ViewDep, db: DbSession,
    category: str | None = None,
    q: str | None = None,
    folder_id: str | None = None,
) -> list[dict]:
    """folder_id: omit = every folder; 'root' = unfiled only; else that folder."""
    query = select(Document).where(
        Document.organization_id == ctx.org_id, Document.deleted_at.is_(None)
    )
    # folder sharing: hide files that live in restricted folders this user
    # has no share on (None = unrestricted: admin/owner or nothing shared).
    visible = await fa.visible_folder_ids(
        db, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role,
    )
    if visible is not None:
        query = query.where(
            (Document.folder_id.is_(None))
            | (Document.folder_id.in_(visible))
        )
    if category:
        query = query.where(Document.category == category)
    if q:
        like = f"%{q}%"
        # content search: name OR extracted text OR sheet preview cells
        query = query.where(
            (Document.name.ilike(like))
            | (Document.extracted_text.ilike(like))
            | (Document.sheet_data.ilike(like))
        )
    if folder_id == "root":
        query = query.where(Document.folder_id.is_(None))
    elif folder_id:
        if visible is not None and folder_id not in visible:
            raise Forbidden("This folder is not shared with you.")
        query = query.where(Document.folder_id == folder_id)
    rows = (await db.scalars(query.order_by(Document.created_at.desc()).limit(200))).all()
    return [_doc_dict(d) for d in rows]


@router.post("", status_code=201)
async def upload_document(
    ctx: ManageDep,
    db: DbSession,
    file: UploadFile = File(...),
    category: str = Form(default="general"),
    folder_id: str | None = Form(default=None),
) -> dict:
    name = file.filename or "unnamed"
    # gate BEFORE reading the body (blocked types never touch memory)
    if Path(name).suffix.lower() not in ALLOWED_EXT:
        raise AppError(
            415,
            f"File type '{Path(name).suffix.lower() or 'unknown'}' is not "
            f"allowed. Allowed: {', '.join(sorted(ALLOWED_EXT))}",
            type_="file-blocked", title="File Blocked",
        )
    data = await file.read()
    return await _ingest_bytes(
        ctx, db, name=name, data=data, mime_type=file.content_type,
        category=category, folder_id=folder_id,
    )


async def _ingest_bytes(
    ctx: CurrentUser,
    db,
    *,
    name: str,
    data: bytes,
    mime_type: str | None,
    category: str,
    folder_id: str | None,
    audit_action: str = "doc.upload",
    extra_detail: dict | None = None,
) -> dict:
    """Shared ingest pipeline: ext gate → size gate → folder check →
    security scan → store → extract/sheet/auto-category → audit.
    Used by both the browser upload and the host-file-browser ingest."""
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise AppError(
            415,
            f"File type '{ext or 'unknown'}' is not allowed. "
            f"Allowed: {', '.join(sorted(ALLOWED_EXT))}",
            type_="file-blocked", title="File Blocked",
        )

    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(413, f"File exceeds {MAX_UPLOAD_MB} MB limit.")

    if folder_id:
        folder = await db.scalar(
            select(DocumentFolder).where(
                DocumentFolder.id == folder_id,
                DocumentFolder.organization_id == ctx.org_id,
            )
        )
        if folder is None:
            raise NotFound("Folder not found.")
        if not await fa.can_manage_folder(
            db, folder, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role,
        ):
            raise Forbidden(
                "This folder is restricted — a 'manage' share is required "
                "to put files into it."
            )

    scan_status, reason = _scan_file(name, data)
    if scan_status == "blocked":
        await record_audit(
            db, organization_id=ctx.org_id, action=f"{audit_action}.blocked",
            actor_user_id=ctx.user_id, entity="document",
            detail={"name": name, "reason": reason},
        )
        await db.commit()
        raise AppError(415, f"Upload blocked by security scan: {reason}",
                       type_="file-blocked", title="File Blocked")

    digest = hashlib.sha256(data).hexdigest()

    # ---- file versioning: same filename already live in this org? ----
    # Same bytes → honest duplicate (no second row). Different bytes →
    # snapshot the current content first, then replace (append-only
    # history: nothing is ever lost by an overwrite).
    existing = await db.scalar(
        select(Document).where(
            Document.organization_id == ctx.org_id,
            Document.name == name,
            Document.deleted_at.is_(None),
        ).order_by(Document.created_at.desc()).limit(1)
    )
    if existing is not None:
        if existing.checksum_sha256 == digest:
            await record_audit(
                db, organization_id=ctx.org_id, action="doc.upload.duplicate",
                actor_user_id=ctx.user_id, entity="document",
                entity_id=existing.id,
                detail={"name": name, "size": len(data)},
            )
            await db.commit()
            out = _doc_dict(existing)
            out["scan_reason"] = reason
            out["auto_categorized"] = False
            out["duplicate"] = True
            return out
        return await _replace_document_content(
            ctx, db, existing, data=data, mime_type=mime_type, digest=digest,
            ext=ext, scan_status=scan_status, reason=reason,
            audit_action=audit_action, extra_detail=extra_detail,
        )

    doc_id = str(uuid.uuid4())
    org_dir = _storage_root() / ctx.org_id
    org_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{doc_id}{ext}"
    (org_dir / stored_name).write_bytes(data)

    extracted = await run_in_threadpool(_extract_text, name, data)

    # Auto-categorize: only when the user left the default "general".
    auto_used = False
    if category == "general":
        guessed = _auto_category(name, extracted)
        if guessed:
            category = guessed
            auto_used = True

    # Excel/CSV → bounded in-DB preview (File Room sheet viewer).
    sheet_json: str | None = None
    if ext in (".xlsx", ".xls", ".csv"):
        parsed = sheets_engine.parse_workbook(data, ext)
        if parsed:
            sheet_json = json.dumps(parsed, ensure_ascii=False)

    doc = Document(
        id=doc_id, organization_id=ctx.org_id, name=name,
        storage_path=str(org_dir / stored_name), mime_type=mime_type,
        size_bytes=len(data), category=category, checksum_sha256=digest,
        scan_status=scan_status, extracted_text=extracted,
        folder_id=folder_id, sheet_data=sheet_json,
        tags="[]", uploaded_by=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(doc)
    detail = {"name": name, "size": len(data), "scan": scan_status}
    if extra_detail:
        detail.update(extra_detail)
    await record_audit(
        db, organization_id=ctx.org_id, action=audit_action,
        actor_user_id=ctx.user_id, entity="document", entity_id=doc_id,
        detail=detail,
    )
    await db.commit()
    out = _doc_dict(doc)
    out["scan_reason"] = reason
    out["auto_categorized"] = auto_used
    return out


# ---------------------------------------------------------- file versioning
async def _snapshot_version(
    db, *, doc: Document, actor: str | None, note: str,
) -> None:
    """Copy the document's CURRENT bytes into version history (append-only)."""
    ver_no = doc.version_no or 1
    src = Path(doc.storage_path)
    ver_dir = _storage_root() / doc.organization_id / "versions" / doc.id
    ver_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(doc.name).suffix.lower()
    dst = ver_dir / f"v{ver_no}{ext}"
    try:
        if src.is_file():
            dst.write_bytes(src.read_bytes())
    except OSError as exc:  # history row still records the attempt honestly
        logger.warning("version snapshot failed for %s: %s", doc.id, exc)
    db.add(DocumentVersion(
        id=str(uuid.uuid4()), document_id=doc.id,
        organization_id=doc.organization_id, version_no=ver_no,
        storage_path=str(dst), size_bytes=doc.size_bytes,
        checksum_sha256=doc.checksum_sha256, scan_status=doc.scan_status,
        note=note, created_by=actor, created_at=datetime.now(timezone.utc),
    ))


async def _replace_document_content(
    ctx: CurrentUser, db, doc: Document, *, data: bytes,
    mime_type: str | None, digest: str, ext: str, scan_status: str,
    reason: str, audit_action: str, extra_detail: dict | None,
) -> dict:
    """Same filename, new content → version bump (old bytes snapshotted)."""
    await _snapshot_version(
        db, doc=doc, actor=ctx.user_id, note="replaced by re-upload",
    )
    org_dir = _storage_root() / ctx.org_id
    org_dir.mkdir(parents=True, exist_ok=True)
    stored = org_dir / f"{doc.id}{ext}"
    stored.write_bytes(data)

    doc.storage_path = str(stored)
    doc.mime_type = mime_type or doc.mime_type
    doc.size_bytes = len(data)
    doc.checksum_sha256 = digest
    doc.scan_status = scan_status
    doc.extracted_text = await run_in_threadpool(
        _extract_text, doc.name, data)
    doc.version_no = (doc.version_no or 1) + 1
    # folder stays where it was — moving is an explicit PATCH, never a
    # side effect of re-uploading the same filename.

    if ext in (".xlsx", ".xls", ".csv"):
        parsed = sheets_engine.parse_workbook(data, ext)
        doc.sheet_data = (
            json.dumps(parsed, ensure_ascii=False) if parsed else None
        )

    detail = {"name": doc.name, "size": len(data), "scan": scan_status,
              "version_no": doc.version_no}
    if extra_detail:
        detail.update(extra_detail)
    await record_audit(
        db, organization_id=ctx.org_id, action=audit_action,
        actor_user_id=ctx.user_id, entity="document", entity_id=doc.id,
        detail=detail,
    )
    await db.commit()
    out = _doc_dict(doc)
    out["scan_reason"] = reason
    out["auto_categorized"] = False
    out["versioned"] = True
    return out


async def _get_owned_doc(db, ctx, doc_id: str) -> Document:
    doc = await db.scalar(
        select(Document).where(
            Document.id == doc_id,
            Document.organization_id == ctx.org_id,
            Document.deleted_at.is_(None),
        )
    )
    if doc is None:
        raise NotFound("Document not found.")
    return doc


@router.get("/{doc_id}/versions")
async def list_document_versions(
    doc_id: str, ctx: ViewDep, db: DbSession,
) -> dict:
    """Version history: past snapshots + the current content."""
    doc = await _get_owned_doc(db, ctx, doc_id)
    await _require_view(db, ctx, doc.folder_id)
    rows = (await db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == doc.id,
               DocumentVersion.organization_id == ctx.org_id)
        .order_by(DocumentVersion.version_no.desc())
    )).all()
    items = [
        {
            "id": v.id, "version_no": v.version_no,
            "size_bytes": v.size_bytes, "scan_status": v.scan_status,
            "note": v.note,
            "created_at": v.created_at.isoformat() if v.created_at else None,
            "is_current": False,
        }
        for v in rows
    ]
    items.append({
        "id": None, "version_no": doc.version_no or 1,
        "size_bytes": doc.size_bytes, "scan_status": doc.scan_status,
        "note": "current content",
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "is_current": True,
    })
    return {"name": doc.name, "current_version": doc.version_no or 1,
            "items": items}


@router.get("/{doc_id}/versions/{version_id}/download")
async def download_document_version(
    doc_id: str, version_id: str, ctx: ViewDep, db: DbSession,
) -> FileResponse:
    doc = await _get_owned_doc(db, ctx, doc_id)
    await _require_view(db, ctx, doc.folder_id)
    v = await db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.organization_id == ctx.org_id,
        )
    )
    if v is None:
        raise NotFound("Version not found.")
    p = Path(v.storage_path)
    if not p.is_file():
        raise NotFound("Version snapshot bytes are missing on disk.")
    return FileResponse(
        p,
        filename=f"v{v.version_no}_{doc.name}",
        media_type=doc.mime_type or "application/octet-stream",
    )


@router.post("/{doc_id}/versions/{version_id}/restore")
async def restore_document_version(
    doc_id: str, version_id: str, ctx: ManageDep, db: DbSession,
) -> dict:
    """Make an old version the current content — current is snapshotted
    first, so restore is itself reversible (append-only, nothing lost)."""
    doc = await _get_owned_doc(db, ctx, doc_id)
    await _require_manage(db, ctx, doc.folder_id)
    v = await db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == doc.id,
            DocumentVersion.organization_id == ctx.org_id,
        )
    )
    if v is None:
        raise NotFound("Version not found.")
    src = Path(v.storage_path)
    if not src.is_file():
        raise NotFound("Version snapshot bytes are missing on disk.")
    data = src.read_bytes()
    if hashlib.sha256(data).hexdigest() == doc.checksum_sha256:
        out = _doc_dict(doc)  # already the current content — honest no-op
        out["restored"] = False
        return out

    scan_status, reason = _scan_file(doc.name, data)
    if scan_status == "blocked":
        raise AppError(415, f"Restore blocked by security scan: {reason}",
                       type_="file-blocked", title="File Blocked")

    await _snapshot_version(
        db, doc=doc, actor=ctx.user_id,
        note=f"before restore of v{v.version_no}",
    )
    org_dir = _storage_root() / ctx.org_id
    ext = Path(doc.name).suffix.lower()
    stored = org_dir / f"{doc.id}{ext}"
    stored.write_bytes(data)

    doc.storage_path = str(stored)
    doc.size_bytes = len(data)
    doc.checksum_sha256 = hashlib.sha256(data).hexdigest()
    doc.scan_status = scan_status
    doc.extracted_text = await run_in_threadpool(
        _extract_text, doc.name, data)
    doc.version_no = (doc.version_no or 1) + 1
    if ext in (".xlsx", ".xls", ".csv"):
        parsed = sheets_engine.parse_workbook(data, ext)
        doc.sheet_data = (
            json.dumps(parsed, ensure_ascii=False) if parsed else None
        )

    await record_audit(
        db, organization_id=ctx.org_id, action="doc.version.restore",
        actor_user_id=ctx.user_id, entity="document", entity_id=doc.id,
        detail={"name": doc.name, "restored_from": v.version_no,
                "version_no": doc.version_no},
    )
    await db.commit()
    out = _doc_dict(doc)
    out["restored"] = True
    out["restored_from"] = v.version_no
    out["scan_reason"] = reason
    return out


# ---------------------------------------------------- host file browser
# The embedded webview blocks the native file dialog ("Choose File" does
# nothing there), so Jarvis browses THIS machine's disk server-side and
# ingests the picked file through the exact same scan/store pipeline.
class FsIngest(BaseModel):
    path: str
    category: str = "general"
    folder_id: str | None = None


FS_LIST_LIMIT = 500


@router.get("/fs/list")
async def fs_list(
    ctx: ManageDep, db: DbSession, path: str | None = None,
) -> dict:
    """Browse the host machine's folders (doc.manage + audited)."""
    quick: list[dict] = []

    def entry(p: Path, label: str | None = None) -> dict:
        return {
            "name": label or p.name or str(p),
            "path": str(p),
            "is_dir": p.is_dir(),
            "size": None,
            "mtime": None,
        }

    if not path:
        # Drives + quick-access shortcuts (no path = picker home screen).
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = Path(f"{letter}:\\")
            try:
                if drive.exists():
                    quick.append(entry(drive, f"{letter}:\\"))
            except OSError:
                continue
        home = Path.home()
        for label, p in (
            ("🏠 Home", home),
            ("🖥 Desktop", home / "Desktop"),
            ("📄 Documents", home / "Documents"),
            ("⬇ Downloads", home / "Downloads"),
        ):
            try:
                if p.is_dir() and not any(q["path"] == str(p) for q in quick):
                    quick.append(entry(p, label))
            except OSError:
                continue
        await record_audit(
            db, organization_id=ctx.org_id, action="doc.fs.list",
            actor_user_id=ctx.user_id, entity="filesystem",
            detail={"scope": "home"},
        )
        await db.commit()
        return {"path": None, "parent": None, "entries": quick,
                "truncated": False}

    target = Path(path).expanduser()
    try:
        if not target.exists():
            raise NotFound("Folder not found on this machine.")
        if not target.is_dir():
            raise ValidationFailed("Not a folder.")
        children = sorted(
            target.iterdir(),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
    except PermissionError:
        raise AppError(403, "Folder not readable (permission denied).")
    except OSError as exc:
        raise AppError(403, f"Cannot read folder: {exc}")

    entries: list[dict] = []
    truncated = False
    for child in children:
        if len(entries) >= FS_LIST_LIMIT:
            truncated = True
            break
        try:
            st = child.stat()
            entries.append({
                "name": child.name,
                "path": str(child),
                "is_dir": child.is_dir(),
                "size": None if child.is_dir() else st.st_size,
                "mtime": datetime.fromtimestamp(
                    st.st_mtime, tz=timezone.utc).isoformat(),
            })
        except OSError:
            continue  # vanished/locked entry — skip, never fail the listing

    parent = str(target.parent) if target.parent != target else None
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.fs.list",
        actor_user_id=ctx.user_id, entity="filesystem",
        detail={"path": str(target), "entries": len(entries)},
    )
    await db.commit()
    return {"path": str(target), "parent": parent, "entries": entries,
            "truncated": truncated}


@router.post("/fs/ingest", status_code=201)
async def fs_ingest(ctx: ManageDep, db: DbSession, body: FsIngest) -> dict:
    """Copy a file from this machine into the File Room (same scan rules)."""
    import mimetypes

    p = Path(body.path).expanduser()
    try:
        if not p.is_file():
            raise NotFound("File not found on this machine.")
        size = p.stat().st_size
    except OSError:
        raise NotFound("File not found on this machine.")
    if size > MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(413, f"File exceeds {MAX_UPLOAD_MB} MB limit.")
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise AppError(403, f"Cannot read file: {exc}")

    return await _ingest_bytes(
        ctx, db, name=p.name, data=data,
        mime_type=mimetypes.guess_type(p.name)[0],
        category=body.category, folder_id=body.folder_id,
        audit_action="doc.fs.ingest",
        extra_detail={"source_path": str(p)},
    )


# Honest keyword heuristic — filename + first bit of extracted text.
# No LLM call: upload must stay instant and offline. "general" stays
# "general" when nothing matches (never invent a category).
_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("invoice", ("invoice", "bill", "receipt", "invoice no", "invoiceno")),
    ("contract", ("contract", "agreement", "terms of service", "sla",
                  "memorandum", "moU")),
    ("resume", ("resume", "cv", "curriculum vitae", "experience", "career")),
    ("policy", ("policy", "handbook", "guidelines", "privacy policy")),
    ("report", ("report", "quarterly", "annual report", "analysis",
                "summary report")),
)


def _auto_category(name: str, text: str | None) -> str | None:
    """Return a category only when keywords clearly match; else None."""
    haystack = (name + " " + (text or "")[:4000]).lower()
    for category, keys in _CATEGORY_RULES:
        if any(k in haystack for k in keys):
            return category
    return None


# ------------------------------------------------------- text extraction + OCR

# OCR engine for images and scanned PDFs — pure-pip rapidocr (no admin
# install, models ship inside the wheel). Optional at runtime: if the
# engine cannot load, extraction degrades honestly to None and the
# upload still succeeds (same contract as every other extractor here).
_OCR_LOCK: "threading.Lock" = threading.Lock()
_OCR_ENGINE = None


def _get_ocr_engine():
    """Lazy, thread-safe OCR singleton (model load ~1s, once per process)."""
    global _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is None:
            from rapidocr_onnxruntime import RapidOCR
            _OCR_ENGINE = RapidOCR()
        return _OCR_ENGINE


def _ocr_pil(img) -> str | None:
    """OCR a PIL image (huge images downscaled, inference locked). Never raises."""
    try:
        import numpy as np

        if img.mode != "RGB":
            img = img.convert("RGB")
        max_px = 2_500_000  # ~2.5 MP — plenty for text, keeps OCR bounded
        if img.width * img.height > max_px:
            scale = (max_px / (img.width * img.height)) ** 0.5
            img = img.resize((max(1, int(img.width * scale)),
                              max(1, int(img.height * scale))))
        engine = _get_ocr_engine()
        with _OCR_LOCK:
            result, _ = engine(np.asarray(img))
        if not result:
            return None
        texts = [str(r[1]) for r in result if r and len(r) > 1 and r[1]]
        out = " ".join(texts).strip()
        return out[:20_000] or None
    except Exception as exc:  # OCR must never break an upload
        logger.info("OCR failed: %s", exc)
        return None


def _ocr_image_bytes(data: bytes) -> str | None:
    """OCR one image from raw bytes (png/jpg/webp — PIL handles all)."""
    try:
        from PIL import Image

        return _ocr_pil(Image.open(io.BytesIO(data)))
    except Exception as exc:
        logger.info("OCR failed: %s", exc)
        return None


def _extract_text(name: str, data: bytes) -> str | None:
    """Best-effort text extraction for supported types (no external services).

    Callers run this in a worker thread (OCR costs seconds) — see
    run_in_threadpool call sites.
    """
    ext = Path(name).suffix.lower()
    try:
        if ext in (".txt", ".md", ".csv"):
            return data.decode("utf-8", errors="replace")[:200_000]
        if ext == ".pdf":
            return _extract_pdf_text(data)
        if ext in (".docx", ".xlsx", ".pptx"):
            return _extract_office_text(data, ext)
        if ext in (".png", ".jpg", ".jpeg", ".webp"):
            return _ocr_image_bytes(data)
        if ext == ".xls":
            return _extract_xls_text(data)
        if ext == ".doc":
            return _extract_legacy_doc_text(data)
    except Exception as exc:  # extraction must never break upload
        logger.info("text extraction failed for %s: %s", name, exc)
    return None


def _extract_pdf_text(data: bytes) -> str | None:
    """pypdf text first; scanned (image-only) PDFs go through OCR."""
    text = None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        parts = [page.extract_text() or "" for page in reader.pages[:20]]
        text = " ".join(parts).strip()
    except Exception as exc:
        logger.info("pypdf extraction failed: %s", exc)
    if text and len(text) >= 20:
        return text[:200_000]
    # Scanned PDF (or pypdf found almost nothing): OCR embedded images.
    ocr = _ocr_pdf_images(data)
    if ocr:
        return ocr
    if text:
        return text[:200_000]
    return _extract_pdf_text_naive(data)  # legacy regex as last resort


def _ocr_pdf_images(data: bytes) -> str | None:
    """OCR a scanned PDF's embedded images.

    Bounded on purpose: first 4 pages, 3 images each, 6 OCR calls max —
    a hostile 500-page scan cannot pin a worker for minutes.
    """
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        texts: list[str] = []
        used = 0
        for page in reader.pages[:4]:
            try:
                images = page.images
            except Exception:  # noqa: BLE001 — odd pages are skipped
                continue
            for img in images[:3]:
                if used >= 6:
                    break
                used += 1
                t = None
                try:
                    t = _ocr_pil(img.image)  # pypdf decodes to PIL
                except Exception:  # noqa: BLE001
                    t = None
                if not t:
                    try:
                        raw = img.data
                    except Exception:  # noqa: BLE001
                        raw = None
                    if raw:
                        t = _ocr_image_bytes(raw)
                if t:
                    texts.append(t)
            if used >= 6:
                break
        out = " ".join(texts).strip()
        return out[:200_000] or None
    except Exception as exc:
        logger.info("scanned-PDF OCR failed: %s", exc)
        return None


def _extract_pdf_text_naive(data: bytes) -> str | None:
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


def _extract_xls_text(data: bytes) -> str | None:
    """Legacy binary Excel — flatten the sheet preview into searchable text."""
    parsed = sheets_engine.parse_workbook(data, ".xls")
    if not parsed:
        return None
    cells: list[str] = []
    for sheet in parsed.get("sheets", []):
        for row in sheet.get("rows", []):
            for cell in row:
                if cell is not None and cell != "":
                    cells.append(str(cell))
    out = " ".join(cells).strip()
    return out[:200_000] or None


def _extract_legacy_doc_text(data: bytes) -> str | None:
    """Legacy binary Word (.doc) — best-effort string recovery.

    Word97 stores text as CP1252/UTF-16 runs inside the OLE container.
    We pull printable runs (>=5 chars) — honest heuristic: some field
    noise is acceptable, empty is not (the file would be unsearchable).
    """
    runs: list[str] = []
    # ASCII/CP1252 printable runs
    for m in re.finditer(rb"[\x20-\x7e\xe0-\xff]{5,}", data):
        runs.append(m.group(0).decode("latin-1", errors="replace"))
    # UTF-16LE runs (Word often stores text this way)
    for m in re.finditer(
            rb"(?:[\x20-\x7e]\x00){5,}", data):
        runs.append(m.group(0).decode("utf-16-le", errors="replace"))
    out = " ".join(runs).strip()
    return out[:200_000] or None


# ------------------------------------------------------------------ File Room (folders)

class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: str | None = None


class FolderUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    parent_id: str | None = None


def _folder_dict(f: DocumentFolder) -> dict:
    return {
        "id": f.id, "name": f.name, "parent_id": f.parent_id,
        "created_at": f.created_at.isoformat() if f.created_at else None,
    }


def _clean_folder_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValidationFailed("Folder name cannot be empty.")
    if any(ch in name for ch in ("/", "\\", "..")):
        raise ValidationFailed("Folder name cannot contain / \\ or ..")
    return name[:200]


async def _get_folder(db: DbSession, org_id: str, folder_id: str) -> DocumentFolder:
    folder = await db.scalar(
        select(DocumentFolder).where(
            DocumentFolder.id == folder_id,
            DocumentFolder.organization_id == org_id,
        )
    )
    if folder is None:
        raise NotFound("Folder")
    return folder


# ---------------------------------------------------------- folder ACL guards
async def _require_view(db, ctx, folder_id: str | None) -> None:
    """403 when a restricted folder hides its content from this user."""
    if not folder_id:
        return
    folder = await _get_folder(db, ctx.org_id, folder_id)
    if not await fa.can_view_folder(
        db, folder, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role,
    ):
        raise Forbidden("This folder is not shared with you.")


async def _require_manage(db, ctx, folder_id: str | None) -> None:
    """403 when the user lacks a 'manage' share on a restricted folder."""
    if not folder_id:
        return
    folder = await _get_folder(db, ctx.org_id, folder_id)
    if not await fa.can_manage_folder(
        db, folder, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role,
    ):
        raise Forbidden(
            "This folder is restricted — a 'manage' share is required."
        )


async def _folder_depth(db: DbSession, folder: DocumentFolder) -> int:
    depth, current = 1, folder
    while current.parent_id:
        depth += 1
        if depth > MAX_FOLDER_DEPTH + 1:
            break
        parent = await db.get(DocumentFolder, current.parent_id)
        if parent is None:
            break
        current = parent
    return depth


async def _inside(db: DbSession, ancestor_id: str, node: DocumentFolder) -> bool:
    """True when node is ancestor_id itself or lives under it (cycle guard)."""
    current: DocumentFolder | None = node
    seen: set[str] = set()
    while current is not None and current.id not in seen:
        if current.id == ancestor_id:
            return True
        seen.add(current.id)
        current = (
            await db.get(DocumentFolder, current.parent_id)
            if current.parent_id else None
        )
    return False


async def _sibling_named(
    db: DbSession, org_id: str, parent_id: str | None, name: str,
    exclude_id: str | None = None,
) -> DocumentFolder | None:
    query = select(DocumentFolder).where(
        DocumentFolder.organization_id == org_id,
        DocumentFolder.parent_id == (parent_id or None),
        func.lower(DocumentFolder.name) == name.lower(),
    )
    if exclude_id:
        query = query.where(DocumentFolder.id != exclude_id)
    return await db.scalar(query)


@router.get("/folders")
async def list_folders(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (
        await db.scalars(
            select(DocumentFolder)
            .where(DocumentFolder.organization_id == ctx.org_id)
            .order_by(func.lower(DocumentFolder.name))
        )
    ).all()
    # folder sharing: folders the user has no view access to are hidden
    # (including whole subtrees of a restricted ancestor).
    visible = await fa.visible_folder_ids(
        db, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role,
    )
    if visible is not None:
        rows = [f for f in rows if f.id in visible]
    shared = await fa.shared_folder_ids(db, ctx.org_id)
    out = []
    for f in rows:
        item = _folder_dict(f)
        item["restricted"] = f.id in shared
        out.append(item)
    return out


@router.post("/folders", status_code=201)
async def create_folder(ctx: ManageDep, db: DbSession, body: FolderIn) -> dict:
    name = _clean_folder_name(body.name)
    if body.parent_id:
        parent = await _get_folder(db, ctx.org_id, body.parent_id)
        if await _folder_depth(db, parent) >= MAX_FOLDER_DEPTH:
            raise ValidationFailed(
                f"Maximum folder depth ({MAX_FOLDER_DEPTH}) reached."
            )
    if await _sibling_named(db, ctx.org_id, body.parent_id, name):
        raise ValidationFailed(f"A folder named '{name}' already exists here.")
    folder = DocumentFolder(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, name=name,
        parent_id=body.parent_id, created_by=ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(folder)
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.folder.create",
        actor_user_id=ctx.user_id, entity="document_folder",
        entity_id=folder.id, detail={"name": name},
    )
    await db.commit()
    return _folder_dict(folder)


@router.patch("/folders/{folder_id}")
async def update_folder(
    ctx: ManageDep, db: DbSession, folder_id: str, body: FolderUpdateIn,
) -> dict:
    folder = await _get_folder(db, ctx.org_id, folder_id)
    await _require_manage(db, ctx, folder.id)

    if "name" in body.model_fields_set and body.name is not None:
        name = _clean_folder_name(body.name)
        if await _sibling_named(db, ctx.org_id, folder.parent_id, name,
                                exclude_id=folder.id):
            raise ValidationFailed(f"A folder named '{name}' already exists here.")
        folder.name = name

    if "parent_id" in body.model_fields_set:
        if body.parent_id:
            if body.parent_id == folder.id:
                raise ValidationFailed("A folder cannot live inside itself.")
            new_parent = await _get_folder(db, ctx.org_id, body.parent_id)
            await _require_manage(db, ctx, new_parent.id)
            if await _inside(db, folder.id, new_parent):
                raise ValidationFailed(
                    "Cannot move a folder into its own subfolder."
                )
            if await _folder_depth(db, new_parent) >= MAX_FOLDER_DEPTH:
                raise ValidationFailed(
                    f"Maximum folder depth ({MAX_FOLDER_DEPTH}) reached."
                )
            folder.parent_id = new_parent.id
        else:
            folder.parent_id = None  # explicit move-to-root

    await record_audit(
        db, organization_id=ctx.org_id, action="doc.folder.update",
        actor_user_id=ctx.user_id, entity="document_folder",
        entity_id=folder.id,
        detail={"name": folder.name, "parent_id": folder.parent_id},
    )
    await db.commit()
    return _folder_dict(folder)


@router.delete("/folders/{folder_id}")
async def delete_folder(
    ctx: ManageDep, db: DbSession, folder_id: str, force: int = 0,
) -> dict:
    """Non-empty folders need force=1: everything then falls back to root.

    Files are NEVER destroyed by a folder delete — subfolders are removed
    and their files are promoted to the root.
    """
    folder = await _get_folder(db, ctx.org_id, folder_id)
    await _require_manage(db, ctx, folder.id)

    all_ids = [folder.id]
    i = 0
    while i < len(all_ids):
        children = (
            await db.scalars(
                select(DocumentFolder).where(
                    DocumentFolder.organization_id == ctx.org_id,
                    DocumentFolder.parent_id == all_ids[i],
                )
            )
        ).all()
        for child in children:
            if child.id not in all_ids:
                all_ids.append(child.id)
        i += 1

    file_count = (
        await db.scalar(
            select(func.count()).select_from(Document).where(
                Document.organization_id == ctx.org_id,
                Document.deleted_at.is_(None),
                Document.folder_id.in_(all_ids),
            )
        )
    ) or 0
    subfolder_count = len(all_ids) - 1
    if (file_count or subfolder_count) and not force:
        from app.core.errors import Conflict

        raise Conflict(
            f"Folder is not empty ({file_count} file(s), "
            f"{subfolder_count} subfolder(s)). Repeat with force=1 to move "
            f"everything to the root — no file is ever deleted by this."
        )

    await db.execute(
        sa_update(Document)
        .where(
            Document.organization_id == ctx.org_id,
            Document.folder_id.in_(all_ids),
        )
        .values(folder_id=None)
    )
    await db.execute(
        sa_delete(DocumentFolderShare).where(
            DocumentFolderShare.organization_id == ctx.org_id,
            DocumentFolderShare.folder_id.in_(all_ids),
        )
    )
    await db.execute(
        sa_delete(DocumentFolder).where(
            DocumentFolder.organization_id == ctx.org_id,
            DocumentFolder.id.in_(all_ids),
        )
    )
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.folder.delete",
        actor_user_id=ctx.user_id, entity="document_folder",
        entity_id=folder.id,
        detail={
            "name": folder.name, "folders_removed": len(all_ids),
            "files_moved_to_root": file_count,
        },
    )
    await db.commit()
    return {
        "deleted": True, "folders_removed": len(all_ids),
        "files_moved_to_root": file_count,
    }


# ------------------------------------------------------ folder sharing (ACL)
class ShareIn(BaseModel):
    user_email: str = Field(min_length=3, max_length=320)
    permission: str = "view"  # view | manage


def _share_dict(s: DocumentFolderShare, email: str | None) -> dict:
    return {
        "id": s.id, "folder_id": s.folder_id, "user_id": s.user_id,
        "user_email": email, "permission": s.permission,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


async def _share_member(db, org_id: str, email: str) -> User:
    """Resolve an email to a member of this org (honest 422 otherwise)."""
    user = await db.scalar(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(
            User.email == email.strip().lower(),
            Membership.organization_id == org_id,
        )
    )
    if user is None:
        raise ValidationFailed(
            "That person is not a member of this organization."
        )
    return user


@router.get("/folders/{folder_id}/shares")
async def list_folder_shares(
    folder_id: str, ctx: ManageDep, db: DbSession,
) -> dict:
    folder = await _get_folder(db, ctx.org_id, folder_id)
    await _require_manage(db, ctx, folder.id)
    rows = (
        await db.scalars(
            select(DocumentFolderShare).where(
                DocumentFolderShare.folder_id == folder.id,
                DocumentFolderShare.organization_id == ctx.org_id,
            ).order_by(DocumentFolderShare.created_at)
        )
    ).all()
    shares = []
    for s in rows:
        user = await db.get(User, s.user_id)
        shares.append(_share_dict(s, user.email if user else None))
    return {
        "folder": {**_folder_dict(folder), "restricted": True},
        "shares": shares,
    }


@router.post("/folders/{folder_id}/shares", status_code=201)
async def add_folder_share(
    folder_id: str, ctx: ManageDep, db: DbSession, body: ShareIn,
) -> dict:
    """Share a folder with an org member (first share RESTRICTS the folder)."""
    folder = await _get_folder(db, ctx.org_id, folder_id)
    await _require_manage(db, ctx, folder.id)
    if body.permission not in fa.SHARE_PERMISSIONS:
        raise ValidationFailed(
            "permission must be 'view' or 'manage'."
        )
    user = await _share_member(db, ctx.org_id, body.user_email)

    existing = await db.scalar(
        select(DocumentFolderShare).where(
            DocumentFolderShare.folder_id == folder.id,
            DocumentFolderShare.user_id == user.id,
        )
    )
    if existing is not None:
        existing.permission = body.permission  # re-share → update the level
        await record_audit(
            db, organization_id=ctx.org_id, action="doc.folder.share.update",
            actor_user_id=ctx.user_id, entity="document_folder",
            entity_id=folder.id,
            detail={"user_id": user.id, "permission": body.permission},
        )
        await db.commit()
        return _share_dict(existing, user.email)

    share = DocumentFolderShare(
        id=str(uuid.uuid4()), folder_id=folder.id,
        organization_id=ctx.org_id, user_id=user.id,
        permission=body.permission, created_by=ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(share)
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.folder.share",
        actor_user_id=ctx.user_id, entity="document_folder",
        entity_id=folder.id,
        detail={"user_id": user.id, "permission": body.permission},
    )
    await db.commit()
    return _share_dict(share, user.email)


@router.delete("/folders/{folder_id}/shares/{share_id}")
async def remove_folder_share(
    folder_id: str, share_id: str, ctx: ManageDep, db: DbSession,
) -> dict:
    """Revoke one share. Removing the LAST share re-opens the folder."""
    folder = await _get_folder(db, ctx.org_id, folder_id)
    await _require_manage(db, ctx, folder.id)
    share = await db.scalar(
        select(DocumentFolderShare).where(
            DocumentFolderShare.id == share_id,
            DocumentFolderShare.folder_id == folder.id,
            DocumentFolderShare.organization_id == ctx.org_id,
        )
    )
    if share is None:
        raise NotFound("Share")
    await db.delete(share)
    await record_audit(
        db, organization_id=ctx.org_id, action="doc.folder.unshare",
        actor_user_id=ctx.user_id, entity="document_folder",
        entity_id=folder.id,
        detail={"share_id": share_id, "user_id": share.user_id},
    )
    await db.commit()
    return {"deleted": True}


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
    await _require_view(db, ctx, d.folder_id)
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
    await _require_view(db, ctx, d.folder_id)
    out = _doc_dict(d)
    out["extracted_text"] = (d.extracted_text or "")[:20_000]
    out["checksum_sha256"] = d.checksum_sha256
    return out


class DocUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=500)
    folder_id: str | None = None  # null/"root" = move to root (fields_set)


@router.patch("/{doc_id}")
async def update_document(
    doc_id: str, ctx: ManageDep, db: DbSession, body: DocUpdateIn,
) -> dict:
    """Rename a file and/or move it between File Room folders."""
    d = await db.scalar(
        select(Document).where(
            Document.id == doc_id,
            Document.organization_id == ctx.org_id,
            Document.deleted_at.is_(None),
        )
    )
    if not d:
        raise NotFound("Document")
    await _require_manage(db, ctx, d.folder_id)  # write to a file inside a folder

    if "name" in body.model_fields_set and body.name is not None:
        clean = body.name.strip()
        if not clean or any(ch in clean for ch in ("/", "\\")):
            raise ValidationFailed(
                "Name cannot be empty or contain / or \\."
            )
        d.name = clean[:500]

    if "folder_id" in body.model_fields_set:
        if body.folder_id:
            await _get_folder(db, ctx.org_id, body.folder_id)
            await _require_manage(db, ctx, body.folder_id)  # target folder
            d.folder_id = body.folder_id
        else:
            d.folder_id = None

    await record_audit(
        db, organization_id=ctx.org_id, action="doc.update",
        actor_user_id=ctx.user_id, entity="document", entity_id=doc_id,
        detail={"name": d.name, "folder_id": d.folder_id},
    )
    await db.commit()
    return _doc_dict(d)


@router.get("/{doc_id}/preview")
async def preview_document(doc_id: str, ctx: ViewDep, db: DbSession) -> dict:
    """Parsed sheet rows for .xlsx/.xls/.csv uploads (bounded, in-DB)."""
    d = await db.scalar(
        select(Document).where(
            Document.id == doc_id,
            Document.organization_id == ctx.org_id,
            Document.deleted_at.is_(None),
        )
    )
    if not d:
        raise NotFound("Document")
    await _require_view(db, ctx, d.folder_id)
    if not d.sheet_data:
        raise AppError(
            409, "No sheet preview for this file "
            "(only .xlsx / .xls / .csv uploads get one).",
            type_="no-preview", title="No Preview",
        )
    try:
        return json.loads(d.sheet_data)
    except json.JSONDecodeError as exc:
        raise AppError(500, "Stored preview is unreadable.",
                       type_="preview-corrupt", title="Server Error") from exc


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
    await _require_manage(db, ctx, d.folder_id)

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
