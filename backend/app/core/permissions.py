"""Role-based access control — permission matrix.

Roles (hierarchy): viewer < employee < manager < admin < owner
Permissions are dotted strings, e.g. "crm.deal.edit". Wildcards supported:
"crm.*" covers every crm.* permission; "*" covers everything.
"""
from __future__ import annotations

ROLE_HIERARCHY = ["viewer", "employee", "manager", "admin", "owner"]

# Permission catalogue (documented for the admin UI & API docs)
PERMISSIONS: dict[str, str] = {
    # identity / org
    "org.view": "View organization profile",
    "org.edit": "Edit organization profile",
    "org.delete": "Delete / transfer organization (owner only)",
    "member.view": "View members",
    "member.invite": "Invite members",
    "member.edit": "Change member roles",
    "member.remove": "Remove members",
    "dept.manage": "Manage departments",
    # work
    "task.view": "View tasks",
    "task.create": "Create tasks",
    "task.edit": "Edit tasks",
    "task.assign": "Assign tasks to others",
    "task.delete": "Delete tasks",
    "project.manage": "Manage projects",
    "workflow.manage": "Manage automation workflows",
    "approval.decide": "Approve / reject pending actions",
    # crm
    "crm.view": "View CRM data",
    "crm.lead.manage": "Create/edit leads",
    "crm.deal.manage": "Manage deals & pipeline",
    "crm.customer.manage": "Manage customers",
    # hr
    "hr.view": "View HR records",
    "hr.employee.manage": "Manage employee records",
    "hr.attendance.manage": "Manage attendance & leave",
    "hr.recruit.manage": "Manage recruitment pipeline",
    # finance
    "finance.view": "View financials",
    "finance.invoice.manage": "Create invoices & quotations",
    "finance.report.manage": "Generate financial reports",
    # inventory
    "inventory.view": "View inventory",
    "inventory.manage": "Manage stock & products",
    # documents
    "doc.view": "View documents",
    "doc.manage": "Upload/organize documents",
    "doc.delete": "Delete documents",
    # ai / agents
    "ai.chat": "Use AI assistant",
    "ai.agents.manage": "Configure AI agents",
    "computer.use": "Authorize desktop computer control",
    # video automation
    "video.create": "Generate AI videos",
    "video.upload": "Upload videos to YouTube",
    "social.create": "Create social media posts",
    "social.publish": "Publish approved social media posts",
    # billing
    "billing.view": "View subscription & usage",
    "billing.manage": "Manage plan, payments, licenses",
    # integrations
    "integration.view": "View integrations",
    "integration.manage": "Connect / disconnect integrations",
    # security
    "security.view": "View audit logs & security center",
    "security.manage": "Security settings, emergency stop",
    # trading (paper-first; live needs trading.manage + admin/owner)
    "trading.view": "View trading dashboard, signals & journal",
    "trading.manage": "Place paper orders, edit risk limits, backtests",
    # dropshipping
    "dropship.view": "View dropshipping research, products & orders",
    "dropship.manage": "Add products, suppliers, manage orders",
    "report.view": "View analytics & reports",
    "report.manage": "Create shared reports",
}

_ADMIN_ONLY = {"org.delete"}
_MANAGER_PLUS = {
    "task.assign",
    "project.manage",
    "workflow.manage",
    "approval.decide",
    "crm.lead.manage",
    "crm.deal.manage",
    "crm.customer.manage",
    "hr.employee.manage",
    "hr.attendance.manage",
    "hr.recruit.manage",
    "finance.invoice.manage",
    "finance.report.manage",
    "inventory.manage",
    "doc.manage",
    "doc.delete",
    "ai.agents.manage",
    "computer.use",
    "billing.manage",
    "integration.manage",
    "video.upload",
    "social.publish",
    "security.manage",
    "trading.manage",
    "dropship.manage",
    "member.invite",
    "member.edit",
    "report.manage",
    "dept.manage",
}
_EMPLOYEE_PLUS = {
    "task.view",
    "task.create",
    "task.edit",
    "project.manage" ,  # scoped to own projects in service layer
    "crm.view",
    "crm.lead.manage",
    "hr.view",
    "hr.attendance.manage",   # own leave requests
    "finance.view",
    "inventory.view",
    "doc.view",
    "doc.manage",
    "ai.chat",
    "video.create",
    "social.create",
    "report.view",
    "trading.view",
    "dropship.view",
    "org.view",
    "member.view",
    "integration.view",
    "billing.view",
    "security.view",          # own session activity
}
_VIEWER = {
    "task.view",
    "crm.view",
    "doc.view",
    "report.view",
    "trading.view",
    "dropship.view",
    "org.view",
    "member.view",
    "inventory.view",
    "finance.view",
    "hr.view",
    "ai.chat",
}


def _expand(role: str) -> set[str]:
    perms: set[str] = set()
    if role in ("viewer",):
        perms |= _VIEWER
    if role in ("employee", "manager", "admin", "owner"):
        perms |= _EMPLOYEE_PLUS
    if role in ("manager", "admin", "owner"):
        perms |= _MANAGER_PLUS
    if role in ("admin", "owner"):
        perms |= set(PERMISSIONS) - _ADMIN_ONLY
    if role == "owner":
        perms |= _ADMIN_ONLY
    return perms


_ROLE_CACHE: dict[str, set[str]] = {r: _expand(r) for r in ROLE_HIERARCHY}


def has_permission(role: str, permission: str) -> bool:
    perms = _ROLE_CACHE.get(role)
    if perms is None:
        return False
    if permission in perms:
        return True
    # wildcard: "crm.*" style entries
    root = permission.split(".")[0]
    return f"{root}.*" in perms or "*" in perms


def role_rank(role: str) -> int:
    try:
        return ROLE_HIERARCHY.index(role)
    except ValueError:
        return -1
