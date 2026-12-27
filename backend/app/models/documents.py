"""Document & knowledge models — file registry, meeting notes, extraction results."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class Document(Base):
    """Metadata registry for uploaded files (actual bytes on disk / object store)."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(500))
    storage_path: Mapped[str] = mapped_column(String(1024))
    mime_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    category: Mapped[str] = mapped_column(String(50), default="general")
    # general | contract | invoice | resume | policy | report
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    scan_status: Mapped[str] = mapped_column(String(20), default="pending")
    # pending | clean | suspicious | blocked
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON array
    # File Room: NULL = root; otherwise the containing DocumentFolder id.
    folder_id: Mapped[str | None] = mapped_column(
        UUID, nullable=True, index=True
    )
    # Excel/CSV preview: {"sheets": [{"name": ..., "rows": [[...]]}]} (bounded).
    sheet_data: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Content version: 1 until the same filename is re-uploaded with new
    # content (old bytes are snapshotted into document_versions first).
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    uploaded_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentVersion(Base):
    """Snapshot of a document's PREVIOUS content (file versioning).

    The current content always lives on the Document row itself; this
    table only holds history, so deleting/restoring never loses bytes —
    a restore snapshots the current content first (append-only).
    """

    __tablename__ = "document_versions"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    document_id: Mapped[str] = mapped_column(UUID, index=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(String(1024))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scan_status: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # "replaced by re-upload" | "restored from vN" | manual upload note
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class DocumentFolder(Base):
    """Company folder tree for the File Room (org-scoped, max depth 5)."""

    __tablename__ = "document_folders"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(200))
    parent_id: Mapped[str | None] = mapped_column(UUID, nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class DocumentFolderShare(Base):
    """Folder-level ACL entry (File Room sharing).

    A folder with ZERO share rows is open to every org member (classic
    behaviour). A folder with one or more rows is RESTRICTED: only the
    shared users (and admin/owner roles) can see or touch it.
    permission: "view" (read files inside) | "manage" (rename/move/upload).
    """

    __tablename__ = "document_folder_shares"
    __table_args__ = (
        UniqueConstraint("folder_id", "user_id", name="uq_folder_share_user"),
    )

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    folder_id: Mapped[str] = mapped_column(UUID, index=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    user_id: Mapped[str] = mapped_column(UUID, index=True)
    permission: Mapped[str] = mapped_column(String(10), default="view")
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class MeetingNote(Base):
    __tablename__ = "meeting_notes"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    title: Mapped[str] = mapped_column(String(500))
    meeting_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    participants: Mapped[list] = mapped_column(JSON, default=list)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    action_items: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
