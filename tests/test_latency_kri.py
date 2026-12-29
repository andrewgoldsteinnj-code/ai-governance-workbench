"""Review-latency and clean-pass KRIs, worked out from the audit log (DECISIONS D23)."""
from datetime import datetime, timedelta, timezone

import pytest

from workbench import core
from workbench.core import Workbench
from workbench.store import Store

REVIEWER, REVIEWER2, REQUESTER = "rev@example.test", "rev2@example.test", "req@example.test"
FORM = {"tool_name": "Notes AI", "vendor": "Acme", "use_case": "Summarize our meetings.",
        "data_classes": ["internal"], "autonomy": "read", "scope": "department"}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def wb(tmp_path, clock):
    return Workbench(Store(str(tmp_path / "l.db"), clock=clock), {REVIEWER, REVIEWER2})


def answers(wb, **overrides):
    out = {}
    for q in wb.questions:
        out[f"a_{q.id}"] = overrides.get(q.id, "yes")
        out[f"n_{q.id}"] = ""
    return out


def decide_after(wb, clock, days, decision="approve", hard_stop=False, acceptance="", name="Tool"):
    rid = wb.submit(REQUESTER, {**FORM, "tool_name": name})
    clock.advance(days=days)
    wb.assess(REVIEWER, rid, answers(wb, L1="no") if hard_stop else answers(wb))
    wb.decide(REVIEWER2 if hard_stop else REVIEWER, rid, decision, "Reason is written down.", acceptance)
    return rid


def row(wb, label):
    return next(r for r in wb.kri_rows() if r["label"] == label)


def test_no_decisions_means_none_not_zero(wb):
    k = wb.kri()
    assert k["decided_count"] == 0
    assert k["median_days_to_decision"] is None and k["slow_decisions"] == 0
    assert row(wb, "Median days from request to decision")["value"] is None
    assert row(wb, "Approvals with no hard stop and no risk acceptance")["value"] is None


def test_median_days_come_from_the_audit_log(wb, clock):
    decide_after(wb, clock, 2, name="A")
    decide_after(wb, clock, 4, name="B")
    decide_after(wb, clock, 9, name="C")
    k = wb.kri()
    assert k["decided_count"] == 3 and k["median_days_to_decision"] == 4.0
    assert row(wb, "Median days from request to decision")["value"] == 4.0


def test_even_count_median_is_the_mean_of_the_middle_two(wb, clock):
    decide_after(wb, clock, 2, name="A")
    decide_after(wb, clock, 5, name="B")
    assert wb.kri()["median_days_to_decision"] == 3.5


def test_rejections_count_as_decided(wb, clock):
    decide_after(wb, clock, 3, decision="reject", name="No")
    assert wb.kri()["decided_count"] == 1 and wb.kri()["median_days_to_decision"] == 3.0


def test_open_requests_are_not_counted_as_decided(wb, clock):
    wb.submit(REQUESTER, FORM)
    clock.advance(days=30)
    assert wb.kri()["decided_count"] == 0


def test_slow_decisions_are_over_ten_days_and_go_amber_then_red(wb, clock):
    assert core.DECISION_TARGET_DAYS == 10
    label = f"Decisions that took more than {core.DECISION_TARGET_DAYS} days"
    decide_after(wb, clock, 10, name="exactly ten")
    assert row(wb, label)["value"] == 0 and row(wb, label)["status"] == "green"
    decide_after(wb, clock, 11, name="eleven")
    assert (row(wb, label)["value"], row(wb, label)["status"]) == (1, "amber")
    decide_after(wb, clock, 12, name="twelve")
    decide_after(wb, clock, 13, name="thirteen")
    assert (row(wb, label)["value"], row(wb, label)["status"]) == (3, "red")


def test_clean_pass_share(wb, clock):
    decide_after(wb, clock, 1, name="clean one")
    decide_after(wb, clock, 1, name="clean two")
    decide_after(wb, clock, 1, hard_stop=True, acceptance="Business owner accepts no logs until Q2.", name="forced")
    decide_after(wb, clock, 1, decision="reject", name="rejected, not counted")
    k = wb.kri()
    assert (k["clean_passes"], k["approvals_decided"]) == (2, 3)
    r = row(wb, "Approvals with no hard stop and no risk acceptance")
    assert r["value"] == "2 of 3" and r["status"] is None


def test_latency_uses_audit_rows_only(wb, clock):
    # Changing the requests table by hand does not change the number, the audit log is the source.
    import sqlite3
    rid = decide_after(wb, clock, 4, name="A")
    with sqlite3.connect(wb.store.path) as c:
        c.execute("UPDATE requests SET created_at='2026-01-01T00:00:00Z' WHERE id=?", (rid,))
    assert wb.kri()["median_days_to_decision"] == 4.0
