"""Exclusive flock locks preventing conflicting concurrent backend operations."""
from __future__ import annotations

import contextlib
import fcntl
import os
import threading
from typing import Iterator

from .config import get_state_dir
from .errors import ConflictError
from .files import ensure_dir

_held = threading.local()

VALID_LOCK_GROUPS = {
    "ssh",
    "storage",
    "docker",
    "immich",
    "seafile",
    "samba",
    "tailscale",
    "nginx",
    "system",
    "backup",
    "apt",
    "updates",
}


@contextlib.contextmanager
def operation_lock(group: str, *, blocking: bool = False) -> Iterator[None]:
    if group not in VALID_LOCK_GROUPS:
        raise ValueError(f"Unknown lock group: {group}")
    # A worker may call a service which also protects its synchronous API.
    # Only the owning thread in the same process can reuse this lock.
    identity = (os.getpid(), get_state_dir(), group)
    held = getattr(_held, "keys", set())
    if identity in held:
        yield
        return
    lock_dir = ensure_dir(get_state_dir() / "locks", mode=0o700)
    lock_path = lock_dir / f"{group}.lock"
    with lock_path.open("a", encoding="utf-8") as stream:
        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(stream.fileno(), flags)
        except BlockingIOError as exc:
            raise ConflictError(
                f"Inna operacja w grupie „{group}” jest już w trakcie wykonywania.",
                details={"lock_group": group},
                remediation="Poczekaj na zakończenie aktywnego zadania w dzienniku operacji.",
            ) from exc
        _held.keys = held | {identity}
        try:
            yield
        finally:
            _held.keys = held
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
