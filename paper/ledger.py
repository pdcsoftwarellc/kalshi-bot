"""Hold a separate writer lock for each trading ledger for the lifetime of its runner."""
from contextlib import contextmanager
import os
from pathlib import Path


@contextmanager
def ledger_writer(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # State snapshots are replaced atomically, so lock a stable sibling file.
    with path.with_suffix(".writer.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except PermissionError:
                raise SystemExit(f"Another runner is writing {path}") from None
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit(f"Another runner is writing {path}") from None
        yield
