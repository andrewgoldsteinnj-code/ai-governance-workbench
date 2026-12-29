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
CREATE TABLE IF NOT EXISTS model_cards (
  request_id INTEGER PRIMARY KEY,
  model_name TEXT NOT NULL,
  model_version TEXT NOT NULL,
  intended_use TEXT NOT NULL,
  out_of_scope TEXT NOT NULL,
  known_limits TEXT NOT NULL,
  human_oversight TEXT NOT NULL,
  monitoring TEXT NOT NULL,
  expected_benefit TEXT NOT NULL,
  annual_cost_usd INTEGER,
  evaluated_on TEXT,
  updated_by TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vendor_records (
  vendor_key TEXT PRIMARY KEY,
  vendor_name TEXT NOT NULL,
  exit_plan TEXT NOT NULL,
  fallback TEXT NOT NULL,
  subprocessors TEXT NOT NULL,
  contract_review TEXT,
  updated_by TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exceptions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  request_id INTEGER,
  title TEXT NOT NULL,
  risk TEXT NOT NULL,
  owner TEXT NOT NULL,
  approver TEXT NOT NULL,
  compensating_control TEXT NOT NULL,
  expires_on TEXT NOT NULL,
  status TEXT NOT NULL,
  renewals INTEGER NOT NULL DEFAULT 0,
  renewal_reason TEXT,
  updated_at TEXT NOT NULL,
  closed_by TEXT,
  closed_at TEXT,
  close_note TEXT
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

CARD_FIELDS = ("model_name model_version intended_use out_of_scope known_limits human_oversight"
               " monitoring expected_benefit annual_cost_usd evaluated_on").split()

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

    # ---- model cards and vendor records ---------------------------------
    def save_card(self, rid: int, user: str, card: dict) -> None:
        cols = list(CARD_FIELDS)
        with self._tx() as c:
            old = c.execute("SELECT * FROM model_cards WHERE request_id = ?", (rid,)).fetchone()
            # Every field that differs from what was stored, with both values, so a rewrite of
            # "Known limits" shows in the log. The first save lists every field as new.
            changed = {k: {"from": old[k] if old else None, "to": card[k]}
                       for k in cols if (old[k] if old else None) != card[k]}
            c.execute(
                f"INSERT OR REPLACE INTO model_cards (request_id, {', '.join(cols)}, updated_by, updated_at)"
                f" VALUES (?, {', '.join('?' for _ in cols)}, ?, ?)",
                (rid, *[card[k] for k in cols], user, self.now()),
            )
            self._audit(c, user, "card.saved", rid, {"annual_cost_usd": card["annual_cost_usd"],
                                                     "evaluated_on": card["evaluated_on"],
                                                     "changed": changed})

    def get_card(self, rid: int) -> dict | None:
        with self._read() as c:
            row = c.execute("SELECT * FROM model_cards WHERE request_id = ?", (rid,)).fetchone()
        return dict(row) if row else None

    def cards_by_request(self) -> dict[int, dict]:
        with self._read() as c:
            rows = c.execute("SELECT * FROM model_cards").fetchall()
        return {r["request_id"]: dict(r) for r in rows}

    def save_vendor_record(self, key: str, name: str, user: str, rec: dict) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO vendor_records (vendor_key, vendor_name, exit_plan, fallback,"
                " subprocessors, contract_review, updated_by, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (key, name, rec["exit_plan"], rec["fallback"], rec["subprocessors"],
                 rec["contract_review"], user, self.now()),
            )
            self._audit(c, user, "vendor.saved", None, {"vendor": name, "contract_review": rec["contract_review"]})

    def vendor_records(self) -> dict[str, dict]:
        with self._read() as c:
            rows = c.execute("SELECT * FROM vendor_records").fetchall()
        return {r["vendor_key"]: dict(r) for r in rows}

    # ---- risk acceptances (exceptions) ---------------------------------
    def create_exception(self, approver: str, e: dict) -> int:
        with self._tx() as c:
            now = self.now()
            cur = c.execute(
                "INSERT INTO exceptions (created_at, request_id, title, risk, owner, approver,"
                " compensating_control, expires_on, status, updated_at) VALUES (?,?,?,?,?,?,?,?,'open',?)",
                (now, e["request_id"], e["title"], e["risk"], e["owner"], approver,
                 e["compensating_control"], e["expires_on"], now),
            )
            eid = cur.lastrowid
            # The audit line has ids, the owner and dates only. The free text stays in the table.
            # The audit "request" column holds the linked request, not the acceptance's own id.
            self._audit(c, approver, "exception.accepted", e["request_id"],
                        {"exception_id": eid, "owner": e["owner"], "expires_on": e["expires_on"]})
            return eid

    def get_exception(self, eid: int) -> dict | None:
        with self._read() as c:
            row = c.execute("SELECT * FROM exceptions WHERE id = ?", (eid,)).fetchone()
        return dict(row) if row else None

    def list_exceptions(self) -> list[dict]:
        with self._read() as c:
            rows = c.execute("SELECT * FROM exceptions ORDER BY expires_on, id").fetchall()
        return [dict(r) for r in rows]

    def renew_exception(self, eid: int, approver: str, expires_on: str, reason: str) -> None:
        with self._tx() as c:
            old = c.execute("SELECT expires_on, approver, request_id FROM exceptions WHERE id = ?", (eid,)).fetchone()
            c.execute(
                "UPDATE exceptions SET expires_on=?, approver=?, renewals=renewals+1, renewal_reason=?,"
                " updated_at=? WHERE id=?", (expires_on, approver, reason, self.now(), eid))
            self._audit(c, approver, "exception.renewed", old["request_id"],
                        {"exception_id": eid, "from_expiry": old["expires_on"], "to_expiry": expires_on,
                         "previous_approver": old["approver"]})

    def close_exception(self, eid: int, user: str, note: str) -> None:
        with self._tx() as c:
            now = self.now()
            old = c.execute("SELECT request_id FROM exceptions WHERE id = ?", (eid,)).fetchone()
            c.execute("UPDATE exceptions SET status='closed', closed_by=?, closed_at=?, close_note=?,"
                      " updated_at=? WHERE id=?", (user, now, note, now, eid))
            self._audit(c, user, "exception.closed", old["request_id"], {"exception_id": eid})

    # ---- audit ----------------------------------------------------------
    def count_audit(self, action_prefix: str) -> int:
        """How many audit rows have an action that starts with the prefix, such as 'denied.'."""
        with self._read() as c:
            return c.execute("SELECT COUNT(*) FROM audit WHERE substr(action, 1, ?) = ?",
                             (len(action_prefix), action_prefix)).fetchone()[0]

    def decision_days(self) -> list[float]:
        """Days from the request.submitted audit row to its decision row, one number per decided request."""
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        with self._read() as c:
            rows = c.execute(
                "SELECT request_id, action, ts FROM audit WHERE request_id IS NOT NULL AND action IN"
                " ('request.submitted','request.approved','request.conditional','request.rejected') ORDER BY id"
            ).fetchall()
        start, end = {}, {}
        for r in rows:
            (start if r["action"] == "request.submitted" else end).setdefault(r["request_id"], r["ts"])
        return [(datetime.strptime(end[i], fmt) - datetime.strptime(start[i], fmt)).total_seconds() / 86400
                for i in end if i in start]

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
