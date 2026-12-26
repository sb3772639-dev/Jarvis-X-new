"""Documents API — upload, scan, list, download, soft-delete, meeting notes, File Room."""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete, func, select, update as sa_update

from app.core.audit import record_audit
from app.core.config import settings
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import AppError, NotFound, ValidationFailed
from app.models.documents import Document, DocumentFolder, MeetingNote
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
    doc_id = str(uuid.uuid4())
    org_dir = _storage_root() / ctx.org_id
    org_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{doc_id}{ext}"
    (org_dir / stored_name).write_bytes(data)

    extracted = _extract_text(name, data)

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
    return [_folder_dict(f) for f in rows]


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
