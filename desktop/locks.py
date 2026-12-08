"""Single-instance locking that survives crashes and PID reuse.

A plain "PID file" is not enough: Windows re-issues the same PID to an
unrelated process seconds after a crash, so a stale file can block the real
instance forever (that actually happened — a dead voice.py PID was handed to
another process and the listener refused to start).

An OS-level lock is released by the kernel the moment the owner dies, so it
is always correct:

* Windows  -> ``msvcrt.locking`` byte-range lock (mandatory, per handle)
* POSIX    -> ``fcntl.flock``

Usage::

    ok, handle = acquire("voice", CONFIG_DIR)
    if not ok:
        return 0            # another instance is running
    ...
    release(handle)         # or just exit — the kernel releases it anyway
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import IO

__all__ = ["acquire", "release"]


def acquire(name: str, config_dir: Path) -> tuple[bool, IO[str] | None]:
    """Try to take the exclusive lock named *name*.

    Returns ``(True, handle)`` when this process owns the lock,
    ``(False, None)`` when another live instance owns it, and
    ``(True, None)`` when locking is impossible on this machine — a broken
    lock must never stop the app from starting.
    """
    path = config_dir / f"{name}.lock"
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
        fh: IO[str] = open(path, "a+", encoding="utf-8", errors="replace")
    except OSError:
        return True, None  # cannot lock here; run anyway rather than block

    try:
        fh.write(str(os.getpid()))
        fh.flush()
        fh.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, ValueError):
        try:
            fh.close()
        except OSError:  # pragma: no cover - defensive
            pass
        return False, None  # someone else holds it right now
    return True, fh


def release(fh: IO[str] | None) -> None:
    """Drop the lock. Safe to call twice, and safe with ``None``."""
    if fh is None:
        return
    try:
        fh.close()  # kernel releases the lock with the handle
    except OSError:  # pragma: no cover - defensive
        pass
