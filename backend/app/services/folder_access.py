"""Folder-level sharing ACL for the File Room (shared by API + AI agent tools).

Rules (honest & simple):
- A folder with ZERO share rows is open to every org member (classic
  behaviour — nothing changes for existing folders).
- A folder with >=1 share row is RESTRICTED: only users with a share row
  can see/use it; admin/owner roles bypass every restriction (org oversight).
- Subfolders inherit: if any ancestor is restricted and the user has no
  share on THAT ancestor, the subtree is hidden too.
- "view" share = read files inside; "manage" share = also rename/move/
  upload/delete/share the folder. Sharing endpoints still require the
  org-level `doc.manage` permission (enforced by the route deps).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.documents import DocumentFolder, DocumentFolderShare

ADMIN_ROLES = {"admin", "owner"}
SHARE_PERMISSIONS = {"view", "manage"}


async def _folder_map(db: AsyncSession, org_id: str) -> dict[str, str | None]:
    """folder id -> parent id for the whole org tree."""
    rows = (
        await db.scalars(
            select(DocumentFolder).where(DocumentFolder.organization_id == org_id)
        )
    ).all()
    return {f.id: f.parent_id for f in rows}


async def shared_folder_ids(db: AsyncSession, org_id: str) -> set[str]:
    """Folders that carry at least one share row (i.e. restricted ones)."""
    rows = await db.scalars(
        select(DocumentFolderShare.folder_id)
        .where(DocumentFolderShare.organization_id == org_id)
        .distinct()
    )
    return set(rows.all())


async def visible_folder_ids(
    db: AsyncSession, *, org_id: str, user_id: str, role: str,
) -> set[str] | None:
    """Folder ids this user may VIEW, subtree-aware.

    Returns None = unrestricted (admin/owner bypass, or nothing shared).
    """
    if role in ADMIN_ROLES:
        return None
    parents = await _folder_map(db, org_id)
    shared = await shared_folder_ids(db, org_id)
    if not shared:
        return None
    mine = set(
        (
            await db.scalars(
                select(DocumentFolderShare.folder_id).where(
                    DocumentFolderShare.organization_id == org_id,
                    DocumentFolderShare.user_id == user_id,
                )
            )
        ).all()
    )

    def visible(fid: str) -> bool:
        seen: set[str] = set()
        cur: str | None = fid
        while cur is not None and cur not in seen:
            if cur in shared and cur not in mine:
                return False
            seen.add(cur)
            cur = parents.get(cur)
        return True

    return {fid for fid in parents if visible(fid)}


def _chain(fid: str, parents: dict[str, str | None]) -> list[str]:
    """fid + all ancestors (cycle-safe)."""
    out: list[str] = []
    seen: set[str] = set()
    cur: str | None = fid
    while cur is not None and cur not in seen:
        out.append(cur)
        seen.add(cur)
        cur = parents.get(cur)
    return out


async def can_view_folder(
    db: AsyncSession, folder: DocumentFolder, *, org_id: str,
    user_id: str, role: str,
) -> bool:
    if role in ADMIN_ROLES:
        return True
    parents = await _folder_map(db, org_id)
    shared = await shared_folder_ids(db, org_id)
    if not shared:
        return True
    mine = set(
        (
            await db.scalars(
                select(DocumentFolderShare.folder_id).where(
                    DocumentFolderShare.organization_id == org_id,
                    DocumentFolderShare.user_id == user_id,
                )
            )
        ).all()
    )
    return all(f in mine for f in _chain(folder.id, parents) if f in shared)


async def can_manage_folder(
    db: AsyncSession, folder: DocumentFolder, *, org_id: str,
    user_id: str, role: str,
) -> bool:
    """Manage = view + a 'manage' share on EVERY restricted folder in the
    chain (admin/owner bypass; open folders only need the org-level
    doc.manage permission the route already checks)."""
    if role in ADMIN_ROLES:
        return True
    parents = await _folder_map(db, org_id)
    shared = await shared_folder_ids(db, org_id)
    if not shared:
        return True
    restricted = [f for f in _chain(folder.id, parents) if f in shared]
    if not restricted:
        return True
    if not await can_view_folder(
        db, folder, org_id=org_id, user_id=user_id, role=role
    ):
        return False
    rows = (
        await db.scalars(
            select(DocumentFolderShare).where(
                DocumentFolderShare.folder_id.in_(restricted),
                DocumentFolderShare.user_id == user_id,
            )
        )
    ).all()
    by_folder = {r.folder_id: r.permission for r in rows}
    return all(by_folder.get(f) == "manage" for f in restricted)
