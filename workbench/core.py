"""Workflow rules: who may do what, and what a decision needs.

Everything the web layer does to a request goes through this class, so the rules
live in one place and the tests can exercise them without HTTP.
"""
from __future__ import annotations

import calendar
import csv
import re
from datetime import date
from pathlib import Path

from . import risk, vendor_risk
from .store import Store

DATA = Path(__file__).resolve().parent / "data"
ANSWERS = ("yes", "partial", "no", "unknown", "na")
DECISIONS = {"approve": "approved", "conditional": "conditional", "reject": "rejected"}
OPEN_STATES = ("submitted", "assessed")
MAX_LEN = {"tool_name": 100, "vendor": 100, "use_case": 1000, "note": 1000, "answer_note": 300}
STALE_RED_COUNT = 3    # this many stale open requests turns the indicator from amber to red
STALE_OPEN_DAYS = 14   # an open request older than this counts as stale (judgment call, DECISIONS D13)
REVIEW_SOON_DAYS = 30  # a review due within this many days counts as due soon
CONCENTRATION_TOOLS = 3     # a vendor supplying this many approved tools counts as a concentration (D14)
CONTRACT_REVIEW_MONTHS = 12  # a vendor contract review older than this is stale
MAX_COST_USD = 100_000_000
MAX_EXCEPTION_DAYS = 180    # a risk acceptance can run at most this long before someone must accept it again (D20)
EXCEPTION_SOON_DAYS = 30    # an acceptance ending within this many days counts as expiring
DECISION_TARGET_DAYS = 10   # a decision slower than this counts as slow (judgment call, D23)
REPEAT_RENEWALS = 2         # an acceptance renewed this many times is flagged: it may be a permanent exception
DEMO_REQUESTER = "demo.requester@example.test"
DEMO_REVIEWER = "demo.reviewer@example.test"


class PolicyError(Exception):
    """The action is not allowed. The message is safe to show to the user."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year, month = d.year + month // 12, month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def add_days(d: date, days: int) -> date:
    return date.fromordinal(d.toordinal() + days)


class Workbench:
    def __init__(self, store: Store, reviewers: set[str], second_reviewer_for_high: bool = True):
        self.store = store
        self.reviewers = {r.strip().lower() for r in reviewers if r.strip()}
        self.second_reviewer_for_high = second_reviewer_for_high
        self.questions = vendor_risk.load_questions(str(DATA / "questions.csv"))
        # The vendored scorer doesn't keep the "evidence to ask for" column, so read it here.
        with open(DATA / "questions.csv", newline="", encoding="utf-8") as f:
            self.evidence = {r["id"]: r["evidence"] for r in csv.DictReader(f)}

    def is_reviewer(self, user: str) -> bool:
        return user in self.reviewers

    # ---- key risk indicators --------------------------------------------
    def kri(self) -> dict:
        """Counts for the dashboard, worked out from the requests and the audit log. Read only."""
        today = date.fromisoformat(self.store.now()[:10])
        rows = self.store.list_requests()
        inventory = [r for r in rows if r["state"] in ("approved", "conditional")]
        open_ages = [(today - date.fromisoformat(r["created_at"][:10])).days
                     for r in rows if r["state"] in OPEN_STATES]
        soon = add_days(today, REVIEW_SOON_DAYS)
        due = [date.fromisoformat(r["review_due"]) for r in inventory]
        return {
            "total": len(rows),
            "by_state": {s: sum(r["state"] == s for r in rows)
                         for s in ("submitted", "assessed", "approved", "conditional", "rejected")},
            "inventory_by_tier": {t: sum(r["final_tier"] == t for r in inventory)
                                  for t in ("Low", "Medium", "High")},
            "open_count": len(open_ages),
            "open_stale": sum(a > STALE_OPEN_DAYS for a in open_ages),
            "oldest_open_days": max(open_ages, default=None),
            "reviews_overdue": sum(d < today for d in due),
            "reviews_due_soon": sum(today <= d <= soon for d in due),
            "risk_accepted": sum(bool(r["risk_acceptance"]) for r in inventory),
            "with_hard_stops": sum(bool(r["hard_stops"]) for r in inventory),
            "denied_attempts": self.store.count_audit("denied."),
            **self._record_counts(inventory),
            **self._exception_counts(),
            **self._latency_counts(inventory),
            "audit_chain_ok": self.store.verify_audit()[0],
        }

    def _record_counts(self, inventory: list[dict]) -> dict:
        cards = self.store.cards_by_request()
        costs = [cards[r["id"]]["annual_cost_usd"] for r in inventory if r["id"] in cards]
        vendors = [v for v in self.vendors() if v["tools"]]
        return {
            "without_card": sum(r["id"] not in cards for r in inventory),
            "cost_total": sum(c for c in costs if c is not None),
            "without_cost": len(inventory) - sum(c is not None for c in costs),
            "vendors_high_no_exit": sum(v["high_no_exit"] for v in vendors),
            "vendors_concentrated": sum(v["concentration"] for v in vendors),
            "vendors_contract_stale": sum(v["contract_stale"] for v in vendors),
        }

    def _latency_counts(self, inventory: list[dict]) -> dict:
        days = sorted(self.store.decision_days())
        mid = len(days) // 2
        median = None if not days else round(days[mid] if len(days) % 2 else (days[mid - 1] + days[mid]) / 2, 1)
        return {
            "decided_count": len(days),
            "median_days_to_decision": median,
            "slow_decisions": sum(d > DECISION_TARGET_DAYS for d in days),
            "approvals_decided": len(inventory),
            "clean_passes": sum(not r["hard_stops"] and not r["risk_acceptance"] for r in inventory),
        }

    def _exception_counts(self) -> dict:
        rows = self.exceptions()
        return {
            "exceptions_open": sum(e["status"] in ("in force", "expiring") for e in rows),
            "exceptions_expiring": sum(e["status"] == "expiring" for e in rows),
            "exceptions_reopened": sum(e["status"] == "reopened" for e in rows),
            "exceptions_repeat": sum(e["status"] != "closed" and e["renewals"] >= REPEAT_RENEWALS for e in rows),
        }

    def kri_rows(self) -> list[dict]:
        """The KRI table: label, value, what it means, and a status of green, amber or red.

        Statuses are a judgment (DECISIONS D13): any overdue review, broken audit chain or
        STALE_RED_COUNT stale requests is red; stale requests, reviews due soon and denied attempts
        are amber; everything else is green. Counts with no good or bad direction have status None.
        """
        k = self.kri()
        st, tiers = k["by_state"], k["inventory_by_tier"]

        def level(red: bool, amber: bool) -> str:
            return "red" if red else "amber" if amber else "green"

        return [
            {"label": "Requests, all time", "value": k["total"], "status": None,
             "note": "Every request ever submitted."},
            {"label": "Open requests", "value": k["open_count"], "status": None,
             "note": f"Submitted or assessed, no decision yet. Stale means older than {STALE_OPEN_DAYS} days."},
            {"label": "Median days from request to decision", "value": k["median_days_to_decision"], "status": None,
             "note": f"From the audit log, over {k['decided_count']} decided request(s). None means no decision yet."},
            {"label": f"Decisions that took more than {DECISION_TARGET_DAYS} days", "value": k["slow_decisions"],
             "status": level(k["slow_decisions"] >= STALE_RED_COUNT, k["slow_decisions"] > 0),
             "note": "Reviewers may be the bottleneck. The 10 day target is a judgment call."},
            {"label": "Approvals with no hard stop and no risk acceptance",
             "value": None if not k["approvals_decided"] else f"{k['clean_passes']} of {k['approvals_decided']}",
             "status": None,
             "note": "Tools that cleared every check with nothing waived. A proxy for how much of review could be routine."},
            {"label": "Stale open requests", "value": k["open_stale"],
             "status": level(k["open_stale"] >= STALE_RED_COUNT, k["open_stale"] > 0),
             "note": "People are waiting on a reviewer."},
            {"label": "Oldest open request (days)", "value": k["oldest_open_days"], "status": None,
             "note": "Age of the longest wait."},
            {"label": "Tools in the inventory", "value": st["approved"] + st["conditional"], "status": None,
             "note": f"Low {tiers['Low']}, Medium {tiers['Medium']}, High {tiers['High']}."},
            {"label": "Approved with conditions", "value": st["conditional"], "status": None,
             "note": "Conditions are in each decision note."},
            {"label": "Reviews overdue", "value": k["reviews_overdue"],
             "status": level(k["reviews_overdue"] > 0, False), "note": "Review date has passed."},
            {"label": f"Reviews due in {REVIEW_SOON_DAYS} days", "value": k["reviews_due_soon"],
             "status": level(False, k["reviews_due_soon"] > 0), "note": "Plan these now."},
            {"label": "Approved on a written risk acceptance", "value": k["risk_accepted"], "status": None,
             "note": "A person accepted the risk."},
            {"label": "Approved with an unmet hard stop", "value": k["with_hard_stops"], "status": None,
             "note": "Subset of the above, forced to High."},
            {"label": "Rejected", "value": st["rejected"], "status": None, "note": "Requests turned down."},
            {"label": "Approved tools without a model card", "value": k["without_card"],
             "status": level(False, k["without_card"] > 0), "note": "No recorded model, limits, oversight or monitoring."},
            {"label": "Recorded annual cost of approved tools (USD)", "value": k["cost_total"], "status": None,
             "note": f"{k['without_cost']} approved tool(s) have no cost recorded, so this is a floor."},
            {"label": "Vendors with a High tier tool and no exit plan", "value": k["vendors_high_no_exit"],
             "status": level(k["vendors_high_no_exit"] > 0, False), "note": "No written way to leave or replace them."},
            {"label": f"Vendors supplying {CONCENTRATION_TOOLS} or more approved tools", "value": k["vendors_concentrated"],
             "status": level(False, k["vendors_concentrated"] > 0), "note": "Concentration: one outage or change hits many tools."},
            {"label": "Vendors with no contract review in 12 months", "value": k["vendors_contract_stale"],
             "status": level(False, k["vendors_contract_stale"] > 0), "note": "Only vendors with an approved tool are counted."},
            {"label": "Risk acceptances in force", "value": k["exceptions_open"], "status": None,
             "note": "Written acceptances with an owner, an approver, a compensating control and an expiry date."},
            {"label": f"Risk acceptances expiring in {EXCEPTION_SOON_DAYS} days", "value": k["exceptions_expiring"],
             "status": level(False, k["exceptions_expiring"] > 0), "note": "Renew or close these before the date."},
            {"label": "Risk acceptances expired and not renewed", "value": k["exceptions_reopened"],
             "status": level(k["exceptions_reopened"] > 0, False),
             "note": "The date has passed, so the risk is open again until someone renews or closes it."},
            {"label": f"Risk acceptances renewed {REPEAT_RENEWALS} or more times", "value": k["exceptions_repeat"],
             "status": level(False, k["exceptions_repeat"] > 0),
             "note": "Repeated renewal can turn a temporary exception into a permanent one."},
            {"label": "Denied attempts in the audit log", "value": k["denied_attempts"],
             "status": level(False, k["denied_attempts"] > 0),
             "note": "Someone tried an action the rules forbid."},
            {"label": "Audit chain", "value": "intact" if k["audit_chain_ok"] else "BROKEN",
             "status": level(not k["audit_chain_ok"], False),
             "note": "Each log entry still matches the one before it."},
        ]

    # ---- risk acceptances (exceptions) ------------------------------------
    def _future_date(self, raw, label: str) -> str:
        today = date.fromisoformat(self.store.now()[:10])
        raw = str(raw).strip()
        try:
            # Only YYYY-MM-DD. Python also reads forms like 20270301, which the browser lab would refuse.
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                raise ValueError(raw)
            d = date.fromisoformat(raw)
        except ValueError:
            raise PolicyError(f"{label} must be a date like 2027-03-01.") from None
        if d <= today:
            raise PolicyError(f"{label} must be after today.")
        if d > add_days(today, MAX_EXCEPTION_DAYS):
            raise PolicyError(f"{label} can be at most {MAX_EXCEPTION_DAYS} days from today. Renew it later if it is still needed.")
        return d.isoformat()

    def _require_reviewer_for_exception(self, user: str, eid: int | None, action: str) -> dict | None:
        if not self.is_reviewer(user):  # checked first, so a requester can't probe which ids exist
            self.store.record_event(user, "denied.not_reviewer", None, {"attempted": action})
            raise PolicyError("Only reviewers can do that.", 403)
        if eid is None:
            return None
        row = self.store.get_exception(eid)
        if row is None:
            raise PolicyError("Risk acceptance not found.", 404)
        return row

    def _not_the_owner(self, user: str, owner: str, action: str) -> None:
        if owner.lower() == user:
            self.store.record_event(user, "denied.own_acceptance", None, {"attempted": action})
            raise PolicyError("The owner of the risk can't also be the person who accepts it.", 403)

    def exception_status(self, e: dict) -> str:
        """in force, expiring (within EXCEPTION_SOON_DAYS), reopened (past its date) or closed.

        Worked out from the date each time it is read. Nothing writes at the moment of expiry."""
        if e["status"] == "closed":
            return "closed"
        today = date.fromisoformat(self.store.now()[:10])
        end = date.fromisoformat(e["expires_on"])
        if end < today:
            return "reopened"
        return "expiring" if end <= add_days(today, EXCEPTION_SOON_DAYS) else "in force"

    def exceptions(self) -> list[dict]:
        today = date.fromisoformat(self.store.now()[:10])
        names = {r["id"]: r["tool_name"] for r in self.store.list_requests()}
        out = []
        for e in self.store.list_exceptions():
            out.append({**e, "status": self.exception_status(e),
                        "days_left": (date.fromisoformat(e["expires_on"]) - today).days,
                        "tool_name": names.get(e["request_id"])})
        order = {"reopened": 0, "expiring": 1, "in force": 2, "closed": 3}
        return sorted(out, key=lambda e: (order[e["status"]], e["expires_on"], e["id"]))

    def accept_risk(self, user: str, form: dict) -> int:
        """A reviewer records a written risk acceptance. The approver is the signed-in reviewer."""
        self._require_reviewer_for_exception(user, None, "accept_risk")
        t = self._text
        owner = t(form, "owner", "Owner", 3, 100)
        rid_raw = str(form.get("request_id", "")).strip()
        rid = None
        if rid_raw:
            if not rid_raw.isdigit() or len(rid_raw) > 9:
                raise PolicyError("The linked request must be a request number.")
            req = self.store.get_request(int(rid_raw))
            if req is None:
                raise PolicyError("The linked request was not found.")
            if req["state"] not in ("approved", "conditional"):
                raise PolicyError("A risk acceptance links to an approved tool, or to no request at all.")
            rid = req["id"]
            if req["requester"] == user:
                self.store.record_event(user, "denied.own_request", rid, {"attempted": "accept_risk"})
                raise PolicyError("You can't accept a risk on your own request.", 403)
        clean = {
            "title": t(form, "title", "Title", 5, 100),
            "risk": t(form, "risk", "The risk", 20),
            "owner": owner,
            "compensating_control": t(form, "compensating_control", "Compensating control", 20),
            "expires_on": self._future_date(form.get("expires_on", ""), "Expiry date"),
            "request_id": rid,
        }
        self._not_the_owner(user, owner, "accept_risk")
        return self.store.create_exception(user, clean)

    def renew_exception(self, user: str, eid: int, form: dict) -> None:
        """Extend an acceptance, including one that has already reopened. The renewing reviewer becomes the approver."""
        e = self._require_reviewer_for_exception(user, eid, "renew_exception")
        if e["status"] == "closed":
            raise PolicyError("A closed risk acceptance can't be renewed. Record a new one.")
        self._not_the_owner(user, e["owner"], "renew_exception")
        reason = self._text(form, "reason", "Reason for renewing", 10, 500)
        self.store.renew_exception(eid, user, self._future_date(form.get("expires_on", ""), "New expiry date"), reason)

    def close_exception(self, user: str, eid: int, form: dict) -> None:
        """End an acceptance because the risk is gone, engineered out or no longer wanted."""
        e = self._require_reviewer_for_exception(user, eid, "close_exception")
        if e["status"] == "closed":
            raise PolicyError("This risk acceptance is already closed.")
        self.store.close_exception(eid, user, self._text(form, "reason", "Reason for closing", 10, 500))

    # ---- model cards and use case records ---------------------------------
    @staticmethod
    def _text(form: dict, key: str, label: str, minimum: int = 0, maximum: int = 1000) -> str:
        value = " ".join(str(form.get(key, "")).split())
        if len(value) < minimum:
            raise PolicyError(f"{label} is required" + (f" (at least {minimum} characters)." if minimum > 1 else "."))
        if len(value) > maximum:
            raise PolicyError(f"{label} is too long (limit {maximum} characters).")
        if any(ord(ch) < 32 for ch in value):
            raise PolicyError(f"{label} contains characters that aren't allowed.")
        return value

    def _optional_date(self, form: dict, key: str, label: str, allow_future: bool) -> str | None:
        raw = str(form.get(key, "")).strip()
        if not raw:
            return None
        try:
            d = date.fromisoformat(raw)
        except ValueError:
            raise PolicyError(f"{label} must be a date like 2026-12-15.") from None
        if not allow_future and d > date.fromisoformat(self.store.now()[:10]):
            raise PolicyError(f"{label} can't be in the future.")
        return d.isoformat()

    def clean_card(self, form: dict) -> dict:
        t = self._text
        raw_cost = str(form.get("annual_cost_usd", "")).strip().replace(",", "")
        if raw_cost and (not raw_cost.isdigit() or int(raw_cost) > MAX_COST_USD):
            raise PolicyError(f"Annual cost must be a whole number of dollars, 0 to {MAX_COST_USD:,}.")
        return {
            "model_name": t(form, "model_name", "Model name", 1, 100),
            "model_version": t(form, "model_version", "Model version (write unknown if the vendor won't say)", 1, 100),
            "intended_use": t(form, "intended_use", "Intended use", 10),
            "out_of_scope": t(form, "out_of_scope", "Out of scope uses"),
            "known_limits": t(form, "known_limits", "Known limits", 10),
            "human_oversight": t(form, "human_oversight", "Human oversight", 10),
            "monitoring": t(form, "monitoring", "Monitoring", 10),
            "expected_benefit": t(form, "expected_benefit", "Expected benefit", 0, 500),
            "annual_cost_usd": int(raw_cost) if raw_cost else None,
            "evaluated_on": self._optional_date(form, "evaluated_on", "Last evaluated", False),
        }

    def save_card(self, user: str, rid: int, form: dict) -> None:
        """A reviewer records the model card for an approved tool. Not for their own request."""
        req = self.store.get_request(rid)
        if req is None:
            raise PolicyError("Request not found.", 404)
        if not self.is_reviewer(user):
            self.store.record_event(user, "denied.not_reviewer", rid, {"attempted": "card"})
            raise PolicyError("Only reviewers can do that.", 403)
        if req["requester"] == user:
            self.store.record_event(user, "denied.own_request", rid, {"attempted": "card"})
            raise PolicyError("You can't record the model card for your own request.", 403)
        if req["state"] not in ("approved", "conditional"):
            raise PolicyError("A model card is for an approved tool. Decide the request first.")
        self.store.save_card(rid, user, self.clean_card(form))

    # ---- third-party vendors ------------------------------------------------
    @staticmethod
    def vendor_key(name: str) -> str:
        return " ".join(str(name).lower().split())

    def clean_vendor_record(self, form: dict) -> dict:
        t = self._text
        return {
            "exit_plan": t(form, "exit_plan", "Exit plan", 10),
            "fallback": t(form, "fallback", "Fallback", 0, 500),
            "subprocessors": t(form, "subprocessors", "Subprocessors and model providers behind it", 0, 1000),
            "contract_review": self._optional_date(form, "contract_review", "Contract review date", False),
        }

    def save_vendor_record(self, user: str, vendor: str, form: dict) -> None:
        if not self.is_reviewer(user):
            self.store.record_event(user, "denied.not_reviewer", None, {"attempted": "vendor"})
            raise PolicyError("Only reviewers can do that.", 403)
        key = self.vendor_key(vendor)
        names = {self.vendor_key(r["vendor"]): r["vendor"] for r in self.store.list_requests()}
        if key not in names:
            raise PolicyError("Unknown vendor.", 404)
        self.store.save_vendor_record(key, names[key], user, self.clean_vendor_record(form))

    def vendors(self) -> list[dict]:
        """One entry per vendor, from the requests. Vendors are matched by name ignoring case and spacing,
        so 'Acme AI' and 'Acme  AI' are one vendor but 'Acme' and 'Acme Inc' are two (see README limits)."""
        today = date.fromisoformat(self.store.now()[:10])
        stale_before = add_months(today, -CONTRACT_REVIEW_MONTHS).isoformat()
        records = self.store.vendor_records()
        grouped: dict[str, dict] = {}
        for r in self.store.list_requests():
            v = grouped.setdefault(self.vendor_key(r["vendor"]), {
                "key": self.vendor_key(r["vendor"]), "name": r["vendor"], "tools": [], "rejected": 0, "open": 0})
            if r["state"] in ("approved", "conditional"):
                v["tools"].append({"id": r["id"], "name": r["tool_name"], "tier": r["final_tier"]})
            elif r["state"] == "rejected":
                v["rejected"] += 1
            else:
                v["open"] += 1
        out = []
        for v in grouped.values():
            rec = records.get(v["key"])
            v["record"] = rec
            v["has_high"] = any(t["tier"] == "High" for t in v["tools"])
            v["concentration"] = len(v["tools"]) >= CONCENTRATION_TOOLS
            v["high_no_exit"] = v["has_high"] and rec is None
            v["contract_stale"] = bool(v["tools"]) and (
                rec is None or rec["contract_review"] is None or rec["contract_review"] < stale_before)
            out.append(v)
        return sorted(out, key=lambda v: (not v["tools"], v["name"].lower()))

    # ---- intake ---------------------------------------------------------
    def clean_intake(self, form: dict) -> dict:
        def text(key: str, label: str, minimum: int = 1) -> str:
            value = " ".join(str(form.get(key, "")).split()) if key != "use_case" else str(form.get(key, "")).strip()
            if len(value) < minimum:
                raise PolicyError(f"{label} is required.")
            if len(value) > MAX_LEN[key]:
                raise PolicyError(f"{label} is too long (limit {MAX_LEN[key]} characters).")
            if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in value):
                raise PolicyError(f"{label} contains characters that aren't allowed.")
            return value

        data_classes = form.get("data_classes", [])
        if isinstance(data_classes, str):
            data_classes = [data_classes]
        if not data_classes:
            raise PolicyError("Choose at least one kind of data.")
        if any(c not in risk.DATA_CLASSES for c in data_classes):
            raise PolicyError("Unknown data type.")
        if form.get("autonomy") not in risk.AUTONOMY:
            raise PolicyError("Choose what the tool can do.")
        if form.get("scope") not in risk.SCOPE:
            raise PolicyError("Choose who will use it.")
        return {
            "tool_name": text("tool_name", "Tool name"),
            "vendor": text("vendor", "Vendor"),
            "use_case": text("use_case", "Use case", minimum=10),
            "data_classes": sorted(set(data_classes), key=list(risk.DATA_CLASSES).index),
            "autonomy": form["autonomy"],
            "scope": form["scope"],
        }

    def submit(self, user: str, form: dict) -> int:
        cleaned = self.clean_intake(form)
        tier = risk.inherent_tier(cleaned["data_classes"], cleaned["autonomy"], cleaned["scope"])
        return self.store.create_request(user, cleaned, tier)

    # ---- access ---------------------------------------------------------
    def visible(self, user: str, rid: int) -> dict:
        """A request the user may see: their own, or any if they are a reviewer."""
        req = self.store.get_request(rid)
        if req is None or not (req["requester"] == user or self.is_reviewer(user)):
            raise PolicyError("Request not found.", 404)
        return req

    def _require_reviewer(self, user: str, rid: int, action: str) -> dict:
        req = self.store.get_request(rid)
        if req is None:
            raise PolicyError("Request not found.", 404)
        if not self.is_reviewer(user):
            self.store.record_event(user, "denied.not_reviewer", rid, {"attempted": action})
            raise PolicyError("Only reviewers can do that.", 403)
        if req["requester"] == user:
            self.store.record_event(user, "denied.own_request", rid, {"attempted": action})
            raise PolicyError("You can't review your own request.", 403)
        if req["state"] not in OPEN_STATES:
            raise PolicyError("This request already has a decision.")
        return req

    # ---- assessment -----------------------------------------------------
    def clean_answers(self, form: dict) -> dict:
        answers = {}
        for q in self.questions:
            answer = str(form.get(f"a_{q.id}", "")).strip().lower()
            if answer not in ANSWERS:
                raise PolicyError(f"Answer question {q.id}.")
            note = " ".join(str(form.get(f"n_{q.id}", "")).split())
            if len(note) > MAX_LEN["answer_note"]:
                raise PolicyError(f"The note on question {q.id} is too long.")
            answers[q.id] = [answer, note]
        return answers

    def assess(self, user: str, rid: int, form: dict) -> dict:
        req = self._require_reviewer(user, rid, "assess")
        answers = self.clean_answers(form)
        result = vendor_risk.score(self.questions, {k: (v[0], v[1]) for k, v in answers.items()})
        final = risk.combine(req["inherent_tier"], result.tier)
        self.store.save_assessment(rid, user, answers, result.risk_pct, result.tier,
                                   [q.id for q, _, _ in result.hard_stops], final)
        return self.store.get_request(rid)

    # ---- decision -------------------------------------------------------
    def decide(self, user: str, rid: int, decision: str, note: str, risk_acceptance: str = "") -> dict:
        req = self._require_reviewer(user, rid, "decide")
        if decision not in DECISIONS:
            raise PolicyError("Choose approve, approve with conditions, or reject.")
        if req["state"] != "assessed":
            raise PolicyError("Complete the vendor assessment before deciding.")
        note = " ".join(str(note).split())
        risk_acceptance = " ".join(str(risk_acceptance).split())
        if len(note) < 10:
            raise PolicyError("Write a reason of at least 10 characters.")
        if len(note) > MAX_LEN["note"] or len(risk_acceptance) > MAX_LEN["note"]:
            raise PolicyError("The text is too long.")
        state = DECISIONS[decision]
        needs_acceptance = req["final_tier"] == "High" or bool(req["hard_stops"])
        if state != "rejected":
            if needs_acceptance and len(risk_acceptance) < 20:
                raise PolicyError(
                    "This request is High tier or has a hard stop that isn't fully met. "
                    "Approving needs a written risk acceptance (at least 20 characters)."
                )
            if (self.second_reviewer_for_high and req["final_tier"] == "High"
                    and req["assessed_by"] == user):
                self.store.record_event(user, "denied.same_reviewer", rid, {"attempted": "decide"})
                raise PolicyError("A High tier request needs a different reviewer to approve it than the one who assessed it.", 403)
        due = None
        if state != "rejected":
            due = add_months(date.fromisoformat(self.store.now()[:10]), risk.REVIEW_MONTHS[req["final_tier"]]).isoformat()
        self.store.save_decision(rid, user, state, note, risk_acceptance if state != "rejected" else "", due)
        return self.store.get_request(rid)

    # ---- demo data ------------------------------------------------------
    def seed_demo(self) -> bool:
        """Add two fictional example requests when the database is empty."""
        if self.store.count_requests():
            return False
        examples = [
            ("Scout", "Scout AI Ltd (fictional)",
             "Reads supplier files and drafts and sends customer emails for customer success.",
             ["internal", "customer"], "autonomous", "department", "scout-answers.csv", "reject",
             "Four hard stops: no tool-call logs, every tool on for every agent, no incident notice in the contract, "
             "and our data is not contractually excluded from training."),
            ("Clearpath Notes", "Clearpath (fictional)",
             "Summarizes internal meetings and posts notes to the team channel.",
             ["internal"], "read", "department", "clearpath-answers.csv", "conditional",
             "Approved if: the vendor adds change notice for AI features to the contract, and we set retention to the shortest option."),
        ]
        for name, vendor, use, classes, autonomy, scope, answer_file, decision, note in examples:
            tier = risk.inherent_tier(classes, autonomy, scope)
            rid = self.store.create_request(DEMO_REQUESTER, {
                "tool_name": name, "vendor": vendor, "use_case": use, "data_classes": classes,
                "autonomy": autonomy, "scope": scope}, tier, demo=True)
            with open(DATA / "examples" / answer_file, newline="", encoding="utf-8") as f:
                answers = {r["id"]: [r["answer"], r["note"]] for r in csv.DictReader(f)}
            result = vendor_risk.score(self.questions, {k: (v[0], v[1]) for k, v in answers.items()})
            final = risk.combine(tier, result.tier)
            self.store.save_assessment(rid, DEMO_REVIEWER, answers, result.risk_pct, result.tier,
                                       [q.id for q, _, _ in result.hard_stops], final)
            state = DECISIONS[decision]
            due = None if state == "rejected" else add_months(
                date.fromisoformat(self.store.now()[:10]), risk.REVIEW_MONTHS[final]).isoformat()
            self.store.save_decision(rid, DEMO_REVIEWER, state, note, "", due)
            if name == "Clearpath Notes":
                self._seed_demo_records(rid, vendor)
        return True

    def _seed_demo_records(self, rid: int, vendor: str) -> None:
        """A fictional model card and vendor record for the approved demo tool."""
        self.store.save_card(rid, DEMO_REVIEWER, {
            "model_name": "Clearpath summarizer (fictional)", "model_version": "unknown, vendor won't say",
            "intended_use": "Summaries of internal meetings for the team that held them.",
            "out_of_scope": "Legal, HR or customer meetings.",
            "known_limits": "Can miss action items and misattribute who said what. Not checked on accented speech.",
            "human_oversight": "The meeting owner reads each summary before it is posted.",
            "monitoring": "Owner samples five summaries a month against the recording.",
            "expected_benefit": "About 20 minutes saved per meeting (an estimate, not measured).",
            "annual_cost_usd": 3600, "evaluated_on": None})
        self.store.save_vendor_record(self.vendor_key(vendor), vendor, DEMO_REVIEWER, {
            "exit_plan": "Export notes monthly as text and switch to the manual notes template if the vendor fails.",
            "fallback": "Manual notes template.", "subprocessors": "Not disclosed by the vendor.",
            "contract_review": None})
