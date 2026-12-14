"""v1 API router aggregation."""
from fastapi import APIRouter

from app.api.v1 import (
    agents,
    ai,
    auth,
    billing,
    crm,
    documents,
    finance,
    health,
    hr,
    integrations,
    inventory,
    orgs,
    outreach,
    security,
    social,
    tasks,
    video,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(orgs.router)
api_router.include_router(tasks.router)
api_router.include_router(crm.router)
api_router.include_router(hr.router)
api_router.include_router(finance.router)
api_router.include_router(inventory.router)
api_router.include_router(documents.router)
api_router.include_router(ai.router)
api_router.include_router(agents.router)
api_router.include_router(billing.router)
api_router.include_router(integrations.router)
api_router.include_router(security.router)
api_router.include_router(video.router)
api_router.include_router(social.router)
api_router.include_router(outreach.router)
