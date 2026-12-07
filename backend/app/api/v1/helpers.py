"""Shared serialization / pagination helpers for v1 routers."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Iterable

from fastapi import Query


def new_id() -> str:
    return str(uuid.uuid4())


def iso(dt: datetime | date | None) -> str | None:
    return dt.isoformat() if dt else None


def dump(obj: Any, fields: Iterable[str]) -> dict:
    """Serialize a model subset to a plain dict (explicit field contract)."""
    out: dict[str, Any] = {}
    for f in fields:
        v = getattr(obj, f, None)
        if isinstance(v, datetime | date):
            out[f] = v.isoformat()
        else:
            out[f] = v
    return out


class Pagination:
    def __init__(
        self,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> None:
        self.limit = limit
        self.offset = offset

    @classmethod
    def dep(cls):
        return cls
