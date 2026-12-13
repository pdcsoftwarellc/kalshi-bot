"""Hold a separate writer lock for each trading ledger for the lifetime of its runner."""
from contextlib import contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path

from research.api_cost import timestamp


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


def scan_game_recordings(state, raw, series, observe):
    """Advance the raw cursor and the paper ledger together. Leave a partial last line unread."""
    markers = tuple(prefix.encode() for prefix in series)
    start = state["started"]
    cursor = state.get("cursor", {})
    first = cursor.get("file", datetime.fromtimestamp(start, UTC).strftime("%Y-%m-%d.jsonl"))
    advanced = False
    for path in sorted(raw.glob("*.jsonl")):
        if path.name < first:
            continue
        offset, index = (cursor["offset"], cursor["line"]) if path.name == cursor.get("file") else (0, 0)
        size = path.stat().st_size
        if size < offset:
            raise ValueError(f"Recorder file truncated: {path.name}")
        if size == offset:
            continue
        with path.open("rb") as f:
            f.seek(offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                offset += len(line)
                index += 1
                if not any(marker in line for marker in markers):
                    continue
                row = json.loads(line)
                event = row["event"]
                if not event.startswith(series) or row["ts"] < start:
                    continue
                if event not in state["games"]:
                    if not row.get("start") or timestamp(row["start"]) < start:
                        continue
                    state["games"][event] = {"scheduled_start": row["start"]}
                observe(state["games"][event], row, f"{path.name}:{index}")
        new_cursor = dict(file=path.name, offset=offset, line=index)
        if new_cursor != state.get("cursor"):
            state["cursor"] = new_cursor
            advanced = True
    return advanced
