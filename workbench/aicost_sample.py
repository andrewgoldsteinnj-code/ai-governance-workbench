"""Builds the fictional inventory the cost report and router demos run on.

It goes through the real Workbench rules (intake, assessment, decision), with a
fixed clock per step, so the tiers and review dates come from the same code the
web app uses. Every name here is fictional. The addresses use the reserved
.test name.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone

from . import vendor_risk
from .core import DATA, Workbench
from .store import Store

R1 = "reviewer.one@example.test"
R2 = "reviewer.two@example.test"

# id order matters: the sample billing and claims files refer to these ids.
# (tool, vendor, use case, data classes, autonomy, scope, requester, answers, decision, decided on)
SAMPLE = [
    ("Clearpath Notes", "Clearpath (fictional)", "Summarizes internal meetings and posts notes to the team channel.",
     ["internal"], "read", "department", "ops.lead@example.test", "clearpath-answers.csv", "conditional", "2026-09-14"),
    ("Scout", "Scout AI Ltd (fictional)", "Reads supplier files and drafts and sends customer emails for customer success.",
     ["internal", "customer"], "autonomous", "department", "cs.lead@example.test", "scout-answers.csv", "reject", "2026-06-02"),
    ("DraftDesk", "Draftwell (fictional)", "Drafts claim letters for adjusters to edit and send.",
     ["customer"], "write_with_approval", "department", "claims.lead@example.test", "clearpath-answers.csv", "approve", "2025-10-20"),
    ("SupportAssist", "Helpnest (fictional)", "Answers customer support tickets and drafts replies from the knowledge base.",
     ["customer"], "read", "company", "support.lead@example.test", "clearpath-answers.csv", "approve", "2026-08-10"),
    ("CodeHelper", "Pairwise (fictional)", "Suggests code changes to engineers inside the editor.",
     ["internal"], "none", "team", "it.lead@example.test", "all-yes", "approve", "2026-03-03"),
    ("TicketTagger", "Labelr (fictional)", "Adds category labels to incoming IT tickets from public help text.",
     ["public"], "none", "team", "it.lead@example.test", "all-yes", "approve", "2026-05-18"),
]


def build_sample_store(path: str) -> Store:
    """Create the sample inventory in a new SQLite file at path. Returns the store."""
    current = [datetime(2025, 1, 1, tzinfo=timezone.utc)]
    store = Store(path, clock=lambda: current[0])
    wb = Workbench(store, {R1, R2})
    for (tool, vendor, use, classes, autonomy, scope, requester, answers, decision, decided_on) in SAMPLE:
        day = datetime.fromisoformat(decided_on).replace(tzinfo=timezone.utc)
        current[0] = day
        rid = wb.submit(requester, {"tool_name": tool, "vendor": vendor, "use_case": use,
                                    "data_classes": classes, "autonomy": autonomy, "scope": scope})
        if answers == "all-yes":
            form = {f"a_{q.id}": "yes" for q in wb.questions}
        else:
            with open(DATA / "examples" / answers, newline="", encoding="utf-8") as f:
                form = {f"a_{r['id']}": r["answer"] for r in csv.DictReader(f)}
        wb.assess(R1, rid, form)
        req = store.get_request(rid)
        acceptance = ""
        if decision != "reject" and (req["final_tier"] == "High" or req["hard_stops"]):
            acceptance = "Sample risk acceptance: the owner accepts the residual risk for this fictional tool."
        wb.decide(R2, rid, decision, "Sample decision for the cost and routing demo.", acceptance)
    return store
