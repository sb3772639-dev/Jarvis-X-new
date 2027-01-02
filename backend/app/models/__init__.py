"""Central model registry — importing this module registers ALL tables."""
from app.core.audit import AuditLog  # noqa: F401
from app.models.ai import (  # noqa: F401
    AgentRun,
    Conversation,
    MemoryEntry,
    Message,
)
from app.models.billing import (  # noqa: F401
    License,
    Plan,
    Subscription,
    SupportTicket,
    TicketReply,
    UsageRecord,
)
from app.models.crm import Customer, Deal, Lead  # noqa: F401
from app.models.documents import (  # noqa: F401
    Document, DocumentFolder, DocumentFolderShare, DocumentVersion, MeetingNote,
)
from app.models.dropship import (  # noqa: F401
    DropOrder,
    DropProduct,
    DropResearchQuery,
    DropSupplier,
)
from app.models.email import OutboxMessage  # noqa: F401
from app.models.finance import Invoice, Quotation  # noqa: F401
from app.models.hr import Attendance, Candidate, Employee, LeaveRequest  # noqa: F401
from app.models.identity import (  # noqa: F401
    Department,
    Membership,
    Organization,
    User,
    UserSession,
)
from app.models.notifications import Notification  # noqa: F401
from app.models.monitors import (  # noqa: F401
    DailySummaryLog,
    SiteMonitor,
    SiteMonitorCheck,
)
from app.models.integrations import (  # noqa: F401
    IntegrationConnection,
    McpTool,
    McpServer,
    WebhookEndpoint,
)
from app.models.jobs import JobTracker  # noqa: F401
from app.models.queue import JobQueue  # noqa: F401
from app.models.inventory import Product, StockMovement  # noqa: F401
from app.models.social import SocialPost  # noqa: F401
from app.models.trading import (  # noqa: F401
    MarketCandle,
    TradingAccount,
    TradingJournal,
    TradingOrder,
    TradingPosition,
    TradingRiskLimit,
    TradingSignal,
    TradingStrategy,
)
from app.models.video import VideoJob  # noqa: F401
from app.models.work import (  # noqa: F401
    Approval,
    EmergencyStop,
    Project,
    Task,
    TaskGraphRun,
    Workflow,
)

__all__ = [
    "AuditLog", "Organization", "User", "Membership", "UserSession", "Department",
    "Project", "Task", "Workflow", "Approval", "EmergencyStop",
    "TaskGraphRun",
    "Lead", "Customer", "Deal",
    "Employee", "Attendance", "LeaveRequest", "Candidate",
    "Invoice", "Quotation",
    "Product", "StockMovement",
    "Document", "DocumentFolder", "DocumentFolderShare", "DocumentVersion", "MeetingNote", "OutboxMessage",
    "Conversation", "Message", "MemoryEntry", "AgentRun",
    "Plan", "Subscription", "UsageRecord", "License", "SupportTicket", "TicketReply",
    "IntegrationConnection", "WebhookEndpoint", "McpTool", "McpServer",
    "VideoJob", "SocialPost",
    "TradingAccount", "TradingRiskLimit", "TradingStrategy", "TradingSignal",
    "TradingOrder", "TradingPosition", "TradingJournal", "MarketCandle",
    "DropProduct", "DropSupplier", "DropOrder", "DropResearchQuery",
    "Notification",
    "SiteMonitor", "SiteMonitorCheck", "DailySummaryLog",
    "JobTracker",
    "JobQueue",
]
