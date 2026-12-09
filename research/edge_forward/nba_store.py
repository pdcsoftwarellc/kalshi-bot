"""Durable write-ahead log and anonymous, allowlisted public GET transport."""

from __future__ import annotations
import gzip, hashlib, json, os, sqlite3, tempfile, time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://external-api.kalshi.com/trade-api/v2"
DEFAULT = Path.home() / "code/kalshi-bot/data/raw/edge-forward-nba-v1"


def utc(t):
    return (
        datetime.fromtimestamp(t, timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
        if t is not None
        else None
    )


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def dump(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "observations.sqlite", timeout=20)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS events(ticker TEXT PRIMARY KEY,data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,stage TEXT,sent REAL,received REAL,path TEXT,params TEXT,status INTEGER,body_hash TEXT,server_date TEXT,age TEXT);
        CREATE TABLE IF NOT EXISTS schedule_versions(event TEXT,received REAL,tip REAL,milestone TEXT,request_id INTEGER);
        CREATE TABLE IF NOT EXISTS heartbeats(time REAL PRIMARY KEY,kind TEXT,detail TEXT);
        CREATE TABLE IF NOT EXISTS incidents(time REAL,operation TEXT,detail TEXT);
        """)

    def get(self, k, default=None):
        v = self.db.execute("SELECT data FROM meta WHERE key=?", (k,)).fetchone()
        return json.loads(v[0]) if v else default

    def set(self, k, v):
        with self.db:
            self.db.execute(
                "INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data",
                (k, dump(v)),
            )

    def put(self, r):
        with self.db:
            self.db.execute(
                "INSERT INTO events VALUES(?,?) ON CONFLICT(ticker) DO UPDATE SET data=excluded.data",
                (r["event"], dump(r)),
            )

    def events(self):
        return [
            json.loads(x[0])
            for x in self.db.execute("SELECT data FROM events ORDER BY ticker")
        ]

    def beat(self, now, kind, detail=None):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO heartbeats VALUES(?,?,?)",
                (now, kind, dump(detail)),
            )

    def lastbeat(self, d):
        return self.db.execute(
            "SELECT MAX(time) FROM heartbeats WHERE time<=?", (d,)
        ).fetchone()[0]

    def incident(self, scope, error):
        with self.db:
            self.db.execute(
                "INSERT INTO incidents VALUES(?,?,?)",
                (time.time(), scope, str(error)[:900]),
            )

    def revision(self, r, mid, receipt):
        with self.db:
            self.db.execute(
                "INSERT INTO schedule_versions VALUES(?,?,?,?,?)",
                (r["event"], receipt["received"], r["tip"], mid, receipt["id"]),
            )

    def receipt(self, stage, sent, received, path, params, code, body, headers):
        digest = hashlib.sha256(body).hexdigest()
        p = self.root / "responses" / digest[:2] / (digest + ".json.gz")
        if not p.exists():
            atomic(p, gzip.compress(body, mtime=0))
        with self.db:
            k = self.db.execute(
                "INSERT INTO requests(stage,sent,received,path,params,status,body_hash,server_date,age) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    stage,
                    sent,
                    received,
                    path,
                    dump(params),
                    code,
                    digest,
                    headers.get("Date"),
                    headers.get("Age"),
                ),
            ).lastrowid
        return {
            "id": k,
            "sent": sent,
            "received": received,
            "body_hash": digest,
            "status": code,
        }

    def raw(self, receipt):
        s = receipt["body_hash"]
        body = gzip.decompress(
            (self.root / "responses" / s[:2] / (s + ".json.gz")).read_bytes()
        )
        if hashlib.sha256(body).hexdigest() != s:
            raise ValueError("receipt content hash mismatch")
        return json.loads(body)


class API:
    def __init__(self, store):
        self.store = store
        self.last = 0
        self.blocked_until = 0

    def get(self, stage, path, params=(), deadline=None):
        import re

        if not re.fullmatch(
            r"/(?:events(?:/fee_changes)?|markets(?:/orderbooks|/KXNBAPTS-[A-Z0-9-]+)?|series/(?:KXNBAPTS|fee_changes)|historical/(?:cutoff|markets/KXNBAPTS-[A-Z0-9-]+))",
            path,
        ):
            raise ValueError("outside anonymous public-read allowlist")
        params = list(params.items()) if isinstance(params, dict) else list(params)
        wait = max(
            0, self.last + 0.40 - time.monotonic(), self.blocked_until - time.time()
        )
        if deadline and time.time() + wait >= deadline:
            raise TimeoutError("receipt deadline reached")
        if wait:
            time.sleep(wait)
        url = BASE + path + ("?" + urlencode(params, doseq=True) if params else "")
        sent = time.time()
        self.last = time.monotonic()
        headers = {}
        code = 0
        body = b""
        try:
            r = urlopen(
                Request(
                    url,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": "KalshiBot-ReadOnly-Research/1",
                    },
                    method="GET",
                ),
                timeout=max(0.1, min(9, deadline - sent)) if deadline else 9,
            )
            with r:
                body = r.read()
                headers = r.headers
                code = r.status
        except HTTPError as exc:
            code = exc.code
            headers = exc.headers
            body = exc.read()
        except Exception as exc:
            self.store.receipt(
                stage, sent, time.time(), path, params, 0, str(exc).encode(), headers
            )
            raise
        received = time.time()
        receipt = self.store.receipt(
            stage, sent, received, path, params, code, body, headers
        )
        if code == 429:
            try:
                retry = float(headers.get("Retry-After", 3))
            except (TypeError, ValueError):
                retry = 3
            self.blocked_until = time.time() + max(1, min(retry, 30))
        if code == 404:
            return None, receipt
        if code != 200:
            raise RuntimeError(
                f"public GET {path} returned {code}, receipt {receipt['id']}"
            )
        if deadline and received >= deadline:
            raise TimeoutError(f"late receipt {receipt['id']}")
        if path == "/markets/orderbooks":
            # Date is HTTP-second precision. Reject a demonstrably cached response; a GET
            # timestamp cannot make data known to be older than the decision window fresh.
            server_at = headers.get("Date")
            if (
                not server_at
                or parsedate_to_datetime(server_at).timestamp() + 1 < int(sent)
                or float(headers.get("Age", 0) or 0) > 0
            ):
                raise ValueError(
                    f"uncertain or stale orderbook origin time, receipt {receipt['id']}"
                )
        return json.loads(body), receipt

    def pages(self, stage, path, params, field, deadline=None):
        q = dict(params)
        records = []
        refs = []
        seen = set()
        raw = []
        while True:
            data, ref = self.get(stage, path, q, deadline)
            if data is None or not isinstance(data.get(field), list):
                raise ValueError("incomplete paginated response")
            records.extend(data[field])
            refs.append(ref)
            raw.append(data)
            cursor = data.get("cursor")
            if not cursor:
                return records, refs, raw
            if cursor in seen:
                raise ValueError("repeated page cursor")
            seen.add(cursor)
            q["cursor"] = cursor
