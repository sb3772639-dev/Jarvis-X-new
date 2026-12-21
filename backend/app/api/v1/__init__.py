"""v1 API router aggregation."""
from fastapi import APIRouter

from app.api.v1 import (
    agents,
    ai,
    auth,
    billing,
    browser,
    crm,
    documents,
    dropship,
    finance,
    health,
    hr,
    integrations,
    inventory,
    jobs,
    monitors,
    notifications,
    orgs,
    outreach,
    security,
    social,
    tasks,
    trading,
    video,
    voice,
    ws,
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
api_router.include_router(browser.router)
api_router.include_router(ws.router)
api_router.include_router(monitors.router)
api_router.include_router(jobs.router)
api_router.include_router(trading.router)
api_router.include_router(dropship.router)
api_router.include_router(notifications.router)
api_router.include_router(voice.router)
