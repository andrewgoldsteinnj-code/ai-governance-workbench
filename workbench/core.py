"""Workflow rules: who may do what, and what a decision needs.

Everything the web layer does to a request goes through this class, so the rules
live in one place and the tests can exercise them without HTTP.
"""
from __future__ import annotations

import calendar
import csv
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
            "audit_chain_ok": self.store.verify_audit()[0],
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
            {"label": "Denied attempts in the audit log", "value": k["denied_attempts"],
             "status": level(False, k["denied_attempts"] > 0),
             "note": "Someone tried an action the rules forbid."},
            {"label": "Audit chain", "value": "intact" if k["audit_chain_ok"] else "BROKEN",
             "status": level(not k["audit_chain_ok"], False),
             "note": "Each log entry still matches the one before it."},
        ]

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
        return True
