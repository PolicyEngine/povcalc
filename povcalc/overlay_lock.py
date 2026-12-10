"""Exclusive writer locks for overlay caches."""

import datetime
import json
import os
import socket
from contextlib import contextmanager
from pathlib import Path

CACHE_LOCK_NAME = ".overlay-writer.lock"


def _lock_conflict(lock: Path) -> SystemExit:
    try:
        with lock.open(encoding="utf-8", errors="replace") as f:
            current = f.read(4096).strip()
    except OSError:
        current = ""
    return SystemExit(
        f"Overlay cache {lock.parent} is locked by "
        f"{current or 'a writer whose holder details are unavailable'}. "
        f"If the lock is stale, confirm that its holder has stopped "
        f"and remove {lock} by hand before retrying."
    )


def require_cache_write(path: Path, cache: Path) -> None:
    """Require the write target to resolve inside the held directory."""
    target = path.resolve()
    if target == cache or not target.is_relative_to(cache):
        raise SystemExit(
            f"Overlay write target {path} resolves to {target}, "
            f"which is outside locked directory {cache}."
        )


@contextmanager
def cache_writer_lock(cache: Path, subcommand: str):
    """Hold an exclusive writer lock and yield its resolved directory."""
    cache = Path(cache).resolve()
    for directory in (cache, *cache.parents):
        lock = directory / CACHE_LOCK_NAME
        try:
            lock.lstat()
        except FileNotFoundError:
            continue
        raise _lock_conflict(lock)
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
        raise _lock_conflict(lock) from None
    failure = None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(holder, f)
            f.write("\n")
        yield cache
    except BaseException as exc:
        failure = exc
        raise
    finally:
        try:
            lock.unlink(missing_ok=True)
        except BaseException as exc:
            if failure is None:
                raise
            failure.add_note(f"Could not release overlay lock {lock}: {exc}")
