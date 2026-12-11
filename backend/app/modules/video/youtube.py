"""YouTube upload — OAuth2 flow + resumable video insert.

Credentials: a Google Cloud OAuth client (Settings → YouTube API → see
docs/VIDEO_AUTOMATION.md for the step-by-step). The client id/secret live
in GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET; each organization's refresh
token is stored in integration_connections (provider='youtube', Fernet
encrypted).
"""
from __future__ import annotations

import json
import logging
import secrets
import urllib.parse
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret
from app.models.integrations import IntegrationConnection

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
PROVIDER = "youtube"


def is_configured() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def _client_config() -> dict:
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [],
        }
    }


async def _get_conn(db: AsyncSession, org_id: str) -> IntegrationConnection | None:
    return await db.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == org_id,
            IntegrationConnection.provider == PROVIDER,
        )
    )


async def status(db: AsyncSession, org_id: str) -> dict:
    if not is_configured():
        return {"configured": False, "connected": False,
                "hint": "GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET set nahi hain."}
    conn = await _get_conn(db, org_id)
    connected = bool(conn and conn.status == "connected" and conn.credentials_enc)
    return {"configured": True, "connected": connected,
            "account": (conn.meta or {}).get("account") if conn else None}


async def start_auth(db: AsyncSession, org_id: str) -> str:
    """Build the Google consent URL; random state is stored for callback verify.

    The redirect URI always comes from settings so the authorization and
    token-exchange legs can never disagree.
    """
    from google_auth_oauthlib.flow import Flow

    redirect_uri = settings.youtube_redirect_uri
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES)
    flow.redirect_uri = redirect_uri
    # state = "<org_id>.<random>" so the callback can find the org AND
    # verify the round-trip (both halves must match the stored value).
    state = f"{org_id}.{secrets.token_urlsafe(16)}"
    conn = await _get_conn(db, org_id)
    if conn is None:
        conn = IntegrationConnection(
            id=secrets.token_urlsafe(16)[:36], organization_id=org_id,
            provider=PROVIDER, status="awaiting_auth", scopes=SCOPES,
            meta={"state": state},
        )
        db.add(conn)
    else:
        meta = dict(conn.meta or {})
        meta["state"] = state
        conn.meta = meta
        conn.status = "awaiting_auth"
    await db.commit()
    url, _ = flow.authorization_url(
        access_type="offline", include_granted_scopes="true",
        prompt="consent", state=state,
    )
    return url


async def finish_auth(db: AsyncSession, org_id: str, state: str, code: str) -> None:
    """Exchange the callback code for tokens; encrypt + store the refresh token."""
    from google_auth_oauthlib.flow import Flow

    conn = await _get_conn(db, org_id)
    if conn is None or (conn.meta or {}).get("state") != state:
        raise ValueError("invalid oauth state — start the connection again")

    flow = Flow.from_client_config(_client_config(), scopes=SCOPES)
    flow.redirect_uri = settings.youtube_redirect_uri
    flow.fetch_token(code=code)
    creds = flow.credentials
    if not creds.refresh_token:
        raise ValueError(
            "Google ne refresh token nahi diya — dobara connect karein "
            "(browser mein 'Advanced' → Go to... allow karein)."
        )
    conn.credentials_enc = encrypt_secret(creds.to_json())
    meta = dict(conn.meta or {})
    meta.pop("state", None)
    meta["account"] = "YouTube channel"
    conn.meta = meta
    conn.status = "connected"
    conn.error = None
    await db.commit()
    logger.info("youtube connected for org %s", org_id)


def _credentials(conn: IntegrationConnection):
    from google.oauth2.credentials import Credentials

    data = json.loads(decrypt_secret(conn.credentials_enc))
    return Credentials.from_authorized_user_info(data, scopes=SCOPES)


async def upload(db: AsyncSession, org_id: str, file_path: Path,
                 title: str, description: str, tags: list[str]) -> tuple[str, str]:
    """Upload the MP4; returns (video_id, watch_url). Blocking → run in thread."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    conn = await _get_conn(db, org_id)
    if conn is None or conn.status != "connected" or not conn.credentials_enc:
        raise ValueError("YouTube connected nahi hai — pehle Connect karein.")

    creds = _credentials(conn)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4800],
            "tags": tags[:15],
            "categoryId": "22",  # People & Blogs
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }

    def _do_upload() -> str:
        yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
        media = MediaFileUpload(str(file_path), chunksize=-1, resumable=True)
        request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            _, response = request.next_chunk()
        return response["id"]

    video_id = await __import__("asyncio").to_thread(_do_upload)
    url = f"https://www.youtube.com/watch?v={video_id}"
    logger.info("youtube upload ok: %s", url)
    return video_id, url
