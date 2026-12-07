"""Security primitives: password hashing, JWT, MFA, encrypted credential vault."""
from __future__ import annotations

import base64
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

logger = logging.getLogger(__name__)

# Argon2id — OWASP recommended. Low memory cost keeps 8 GB dev machines happy.
_hasher = PasswordHasher(time_cost=2, memory_cost=64 * 1024, parallelism=2)

ALGORITHM = "HS256"


# ---------------------------------------------------------------- passwords
def hash_password(plain: str) -> str:
    return _hasher.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, plain)
    except (InvalidHashError, VerificationError):
        return False


def password_strength_ok(plain: str) -> tuple[bool, str]:
    if len(plain) < 10:
        return False, "Password must be at least 10 characters long."
    checks = [
        any(c.islower() for c in plain),
        any(c.isupper() for c in plain),
        any(c.isdigit() for c in plain),
        any(c in "!@#$%^&*()_-+=?.,:;" for c in plain),
    ]
    if sum(checks) < 3:
        return False, "Use upper, lower, digit and a symbol (3 of 4 required)."
    return True, "ok"


# ---------------------------------------------------------------- JWT
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_token(
    subject: str,
    token_type: str,
    ttl: timedelta,
    *,
    org_id: str | None = None,
    role: str | None = None,
    session_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    now = _utcnow()
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": now + ttl,
        "jti": hashlib.sha256(f"{subject}{now.timestamp()}".encode()).hexdigest()[:16],
    }
    if org_id:
        payload["org"] = org_id
    if role:
        payload["role"] = role
    if session_id:
        payload["sid"] = session_id
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    """Decode & validate. Raises jwt.PyJWTError on invalid/expired/wrong-type."""
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[ALGORITHM])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("wrong token type")
    return payload


def issue_token_pair(
    *, user_id: str, org_id: str, role: str, session_id: str
) -> dict[str, str]:
    access = create_token(
        user_id,
        "access",
        timedelta(minutes=settings.jwt_access_ttl_min),
        org_id=org_id,
        role=role,
        session_id=session_id,
    )
    refresh = create_token(
        user_id,
        "refresh",
        timedelta(days=settings.jwt_refresh_ttl_days),
        org_id=org_id,
        session_id=session_id,
    )
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer"}


# ---------------------------------------------------------------- MFA (TOTP)
def mfa_secret_generate() -> str:
    return pyotp.random_base32()


def mfa_verify(secret: str, code: str) -> bool:
    return pyotp.TOTP(secret).verify(code.replace(" ", ""), valid_window=1)


def mfa_provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(
        name=email, issuer_name=settings.app_name
    )


# ---------------------------------------------------------------- vault
def _fernet() -> Fernet:
    """Credential vault key: CREDENTIALS_KEY if set, else derived from SECRET_KEY.

    Deriving from SECRET_KEY is a documented dev fallback; production MUST set
    CREDENTIALS_KEY (see .env.example).
    """
    if settings.credentials_key:
        key = settings.credentials_key.encode()
        if not key.startswith(b"gAAAA"):  # raw passphrases → derive proper key
            key = base64.urlsafe_b64encode(
                hashlib.sha256(key).digest()
            )
        return Fernet(key)
    logger.warning(
        "CREDENTIALS_KEY not set — deriving vault key from SECRET_KEY (dev only)."
    )
    return Fernet(
        base64.urlsafe_b64encode(
            hashlib.sha256(settings.secret_key.encode()).digest()
        )
    )


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Cannot decrypt credential — vault key mismatch.") from exc
