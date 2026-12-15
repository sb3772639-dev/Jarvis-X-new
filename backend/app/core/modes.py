"""Operating modes (spec Part 28) — research / assisted / authorized.

Stored inside Organization.settings (JSON Text column) — no migration
needed; dev SQLite column-patch also covers existing DBs.

Modes (agent ke liye — direct human API calls par asar nahi):
- research   : external/system side effects BLOCKED (email, WhatsApp,
               social publish, computer control, MCP). Read tools,
               web research (web_fetch) aur internal drafting chalte
               hain.
- assisted   : DEFAULT — har side-effect tool approval maangta hai
               (historic behaviour, unchanged).
- authorized : owner ne password se explicitly mode set kiya hai; uski
               jagah approvals auto-approve + execute hote hain aur HAR
               ek audit me `approval.auto_approved` likha jata hai.
               Emergency stop (hotkey/dashboard) ab bhi live hai, aur
               live-trading authorize-live gate ALAG hai (paper
               default unchanged).
"""
from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import Organization

MODES = ("research", "assisted", "authorized")
DEFAULT_MODE = "assisted"

# Research mode me ye tool-risks BLOCKED hain. "medium" (web_fetch) aur
# "safe" (list/read/draft/create_task) allowed — wahi to research hai.
BLOCKED_RISKS_IN_RESEARCH = frozenset(
    {"external", "system", "destructive", "financial"}
)

MODE_INFO: dict[str, dict[str, str]] = {
    "research": {
        "label": "Research",
        "summary": "Sirf parhna/likhna — koi external ya system action nahi.",
        "detail": (
            "Email, WhatsApp, social publish, computer control aur MCP tools "
            "BLOCKED. Research, web pages, drafts aur internal records chalte "
            "hain."
        ),
    },
    "assisted": {
        "label": "Assisted (default)",
        "summary": "Har action ke liye aapki approval — pehle jaisa.",
        "detail": (
            "Side-effect tools approval request banate hain; Approvals page "
            "ya voice se aap hi decide karte hain. Kuch bhi bina aapke "
            "approved nahi hota."
        ),
    },
    "authorized": {
        "label": "Authorized",
        "summary": "Owner-set: approvals auto-execute, sab audit me.",
        "detail": (
            "Mode change account password se hota hai. Har auto-execution "
            "audit me `approval.auto_approved`. E-stop (Ctrl+Alt+Shift+E) "
            "ab bhi live hai. Live trading ka alag authorize-live gate "
            "unchanged — paper default rehta hai."
        ),
    },
}


def mode_from_settings(raw: str | None) -> str:
    """Parse the mode out of Organization.settings; never raises."""
    if not raw:
        return DEFAULT_MODE
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return DEFAULT_MODE
    mode = str((data or {}).get("mode") or "")
    return mode if mode in MODES else DEFAULT_MODE


async def get_mode(db: AsyncSession, org_id: str) -> str:
    """Current operating mode for an org (default "assisted")."""
    org = await db.get(Organization, org_id)
    return mode_from_settings(org.settings if org else None)
