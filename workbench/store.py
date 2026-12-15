"""SQLite storage with a tamper-evident audit log.

Every change to a request writes an audit row in the same transaction. Each
audit row stores the hash of the row before it, so editing or removing a row in
the middle of the log breaks the chain (verify_audit finds it). This does not
stop someone with write access to the database file from rewriting the whole
chain; see the README's known limits.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  requester TEXT NOT NULL,
  tool_name TEXT NOT NULL,
  vendor TEXT NOT NULL,
  use_case TEXT NOT NULL,
  data_classes TEXT NOT NULL,
  autonomy TEXT NOT NULL,
  scope TEXT NOT NULL,
  inherent_tier TEXT NOT NULL,
  state TEXT NOT NULL,
  answers TEXT,
  vendor_risk_pct REAL,
  vendor_tier TEXT,
  hard_stops TEXT,
  final_tier TEXT NOT NULL,
  assessed_by TEXT,
  assessed_at TEXT,
  decision_by TEXT,
  decision_at TEXT,
  decision_note TEXT,
  risk_acceptance TEXT,
  review_due TEXT,
  demo INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  request_id INTEGER,
  detail TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL
);
"""

REQUEST_COLUMNS = (
    "created_at requester tool_name vendor use_case data_classes autonomy scope "
    "inherent_tier state final_tier demo"
).split()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_hash(prev: str, ts: str, actor: str, action: str, request_id, detail: str) -> str:
    payload = json.dumps([ts, actor, action, request_id, detail], separators=(",", ":"))
    return hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str, clock=utcnow):
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        with self._tx() as c:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    c.execute(statement)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _tx(self):
        """One write transaction. The lock keeps audit hash chaining in order."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    @contextmanager
    def _read(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def now(self) -> str:
        return iso(self.clock())

    def _audit(self, conn, actor: str, action: str, request_id, detail: dict) -> None:
        last = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        prev = last["hash"] if last else GENESIS
        ts = self.now()
        detail_json = json.dumps(detail, sort_keys=True, separators=(",", ":"))
        conn.execute(
            "INSERT INTO audit (ts, actor, action, request_id, detail, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
            (ts, actor, action, request_id, detail_json, prev, row_hash(prev, ts, actor, action, request_id, detail_json)),
        )

    # ---- requests -------------------------------------------------------
    def create_request(self, requester: str, f: dict, inherent: str, demo: bool = False) -> int:
        with self._tx() as c:
            cur = c.execute(
                "INSERT INTO requests (created_at, requester, tool_name, vendor, use_case, data_classes,"
                " autonomy, scope, inherent_tier, state, final_tier, demo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.now(), requester, f["tool_name"], f["vendor"], f["use_case"],
                 json.dumps(f["data_classes"]), f["autonomy"], f["scope"], inherent, "submitted", inherent, int(demo)),
            )
            rid = cur.lastrowid
            self._audit(c, requester, "request.submitted", rid,
                        {"tool": f["tool_name"], "vendor": f["vendor"], "inherent_tier": inherent})
            return rid

    def get_request(self, rid: int) -> dict | None:
        with self._read() as c:
            row = c.execute("SELECT * FROM requests WHERE id = ?", (rid,)).fetchone()
        return self._decode(row) if row else None

    def list_requests(self, requester: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM requests", ()
        if requester is not None:
            sql, args = sql + " WHERE requester = ?", (requester,)
        with self._read() as c:
            rows = c.execute(sql + " ORDER BY id DESC", args).fetchall()
        return [self._decode(r) for r in rows]

    def inventory(self) -> list[dict]:
        with self._read() as c:
            rows = c.execute(
                "SELECT * FROM requests WHERE state IN ('approved','conditional') ORDER BY review_due, id"
            ).fetchall()
        return [self._decode(r) for r in rows]

    def count_requests(self) -> int:
        with self._read() as c:
            return c.execute("SELECT COUNT(*) FROM requests").fetchone()[0]

    @staticmethod
    def _decode(row) -> dict:
        d = dict(row)
        d["data_classes"] = json.loads(d["data_classes"])
        d["answers"] = json.loads(d["answers"]) if d["answers"] else {}
        d["hard_stops"] = json.loads(d["hard_stops"]) if d["hard_stops"] else []
        return d

    def save_assessment(self, rid: int, reviewer: str, answers: dict, risk_pct: float,
                        vendor_tier: str, hard_stops: list[str], final_tier: str) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE requests SET answers=?, vendor_risk_pct=?, vendor_tier=?, hard_stops=?, final_tier=?,"
                " state='assessed', assessed_by=?, assessed_at=? WHERE id=?",
                (json.dumps(answers, sort_keys=True), risk_pct, vendor_tier, json.dumps(hard_stops),
                 final_tier, reviewer, self.now(), rid),
            )
            self._audit(c, reviewer, "request.assessed", rid,
                        {"vendor_risk_pct": risk_pct, "vendor_tier": vendor_tier,
                         "hard_stops": hard_stops, "final_tier": final_tier})

    def save_decision(self, rid: int, reviewer: str, state: str, note: str,
                      risk_acceptance: str, review_due: str | None) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE requests SET state=?, decision_by=?, decision_at=?, decision_note=?,"
                " risk_acceptance=?, review_due=? WHERE id=?",
                (state, reviewer, self.now(), note, risk_acceptance or None, review_due, rid),
            )
            self._audit(c, reviewer, f"request.{state}", rid,
                        {"note": note, "risk_acceptance": bool(risk_acceptance), "review_due": review_due})

    def record_event(self, actor: str, action: str, request_id, detail: dict) -> None:
        """Audit-only event, for example a denied attempt."""
        with self._tx() as c:
            self._audit(c, actor, action, request_id, detail)

    # ---- audit ----------------------------------------------------------
    def count_audit(self, action_prefix: str) -> int:
        """How many audit rows have an action that starts with the prefix, such as 'denied.'."""
        with self._read() as c:
            return c.execute("SELECT COUNT(*) FROM audit WHERE substr(action, 1, ?) = ?",
                             (len(action_prefix), action_prefix)).fetchone()[0]

    def audit_rows(self, limit: int = 500) -> list[dict]:
        with self._read() as c:
            rows = c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def verify_audit(self) -> tuple[bool, int | None]:
        """Return (ok, id of the first row that doesn't match its chain)."""
        prev = GENESIS
        with self._read() as c:
            for r in c.execute("SELECT * FROM audit ORDER BY id"):
                expected = row_hash(prev, r["ts"], r["actor"], r["action"], r["request_id"], r["detail"])
                if r["prev_hash"] != prev or r["hash"] != expected:
                    return False, r["id"]
                prev = r["hash"]
        return True, None
