"""Exclusive writer locks for overlay caches."""

import datetime
import json
import os
import socket
from contextlib import contextmanager
from pathlib import Path

CACHE_LOCK_NAME = ".overlay-writer.lock"


@contextmanager
def cache_writer_lock(cache: Path, subcommand: str):
    """Hold one exclusive writer lock until the command exits."""
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    lock = cache / CACHE_LOCK_NAME
    holder = {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "subcommand": subcommand,
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        try:
            with lock.open(encoding="utf-8", errors="replace") as f:
                current = f.read(4096).strip()
        except OSError:
            current = ""
        raise SystemExit(
            f"Overlay cache {cache} is locked by "
            f"{current or 'a writer whose holder details are unavailable'}. "
            f"If the lock is stale, confirm that its holder has stopped "
            f"and remove {lock} by hand before retrying."
        ) from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(holder, f)
            f.write("\n")
        yield
    finally:
        lock.unlink()
