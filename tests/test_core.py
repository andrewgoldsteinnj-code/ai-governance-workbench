import sqlite3
from datetime import datetime, timezone

import pytest

from workbench.core import PolicyError, Workbench, add_months
from workbench.store import Store

REVIEWER, REVIEWER2, REQUESTER = "rev@example.test", "rev2@example.test", "req@example.test"
FORM = {"tool_name": "Notes AI", "vendor": "Acme", "use_case": "Summarize our meetings.",
        "data_classes": ["internal"], "autonomy": "read", "scope": "department"}


@pytest.fixture
def wb(tmp_path):
    clock = lambda: datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)  # noqa: E731
    return Workbench(Store(str(tmp_path / "t.db"), clock=clock), {REVIEWER, REVIEWER2})


def answers(wb, value="yes", **overrides):
    out = {}
    for q in wb.questions:
        out[f"a_{q.id}"] = overrides.get(q.id, value)
        out[f"n_{q.id}"] = ""
    return out


def submitted(wb, **changes):
    return wb.submit(REQUESTER, {**FORM, **changes})


# ---- intake ----------------------------------------------------------------
@pytest.mark.parametrize("change", [
    {"tool_name": ""}, {"vendor": "  "}, {"use_case": "short"}, {"data_classes": []},
    {"data_classes": ["secret"]}, {"autonomy": "root"}, {"scope": "world"}, {"tool_name": "x" * 101},
    {"use_case": "bad \x00 char in the use case"},
])
def test_bad_intake_is_rejected(wb, change):
    with pytest.raises(PolicyError):
        submitted(wb, **change)
    assert wb.store.count_requests() == 0


def test_submit_sets_inherent_tier_and_audits(wb):
    rid = submitted(wb, data_classes=["customer"], autonomy="none", scope="company")
    req = wb.store.get_request(rid)
    assert (req["inherent_tier"], req["final_tier"], req["state"]) == ("High", "High", "submitted")
    assert [r["action"] for r in wb.store.audit_rows()] == ["request.submitted"]


# ---- who may do what ---------------------------------------------------------
def test_requester_cannot_assess_or_decide(wb):
    rid = submitted(wb)
    with pytest.raises(PolicyError) as e:
        wb.assess(REQUESTER, rid, answers(wb))
    assert e.value.status == 403
    assert "denied.not_reviewer" in [r["action"] for r in wb.store.audit_rows()]


def test_reviewer_cannot_review_their_own_request(wb):
    rid = wb.submit(REVIEWER, FORM)
    with pytest.raises(PolicyError) as e:
        wb.assess(REVIEWER, rid, answers(wb))
    assert e.value.status == 403
    assert "denied.own_request" in [r["action"] for r in wb.store.audit_rows()]


def test_visibility(wb):
    rid = submitted(wb)
    assert wb.visible(REQUESTER, rid)["id"] == rid
    assert wb.visible(REVIEWER, rid)["id"] == rid
    with pytest.raises(PolicyError) as e:
        wb.visible("other@example.test", rid)
    assert e.value.status == 404


def test_decision_needs_an_assessment_first(wb):
    rid = submitted(wb)
    with pytest.raises(PolicyError, match="assessment"):
        wb.decide(REVIEWER, rid, "approve", "Looks fine to me.")


# ---- assessment and decision -----------------------------------------------
def test_incomplete_answers_are_rejected(wb):
    rid = submitted(wb)
    form = answers(wb)
    del form["a_D1"]
    with pytest.raises(PolicyError, match="D1"):
        wb.assess(REVIEWER, rid, form)
    form["a_D1"] = "maybe"
    with pytest.raises(PolicyError, match="D1"):
        wb.assess(REVIEWER, rid, form)


def test_all_yes_is_low_and_approval_sets_review_date(wb):
    rid = submitted(wb)
    req = wb.assess(REVIEWER, rid, answers(wb))
    assert (req["vendor_tier"], req["final_tier"], req["hard_stops"]) == ("Low", "Low", [])
    done = wb.decide(REVIEWER, rid, "approve", "All answers checked.")
    assert (done["state"], done["review_due"]) == ("approved", "2028-12-07")


def test_medium_gets_twelve_month_review(wb):
    rid = submitted(wb, data_classes=["customer"], autonomy="none", scope="team")
    wb.assess(REVIEWER, rid, answers(wb))
    done = wb.decide(REVIEWER, rid, "conditional", "Approved if retention is shortened.")
    assert (done["final_tier"], done["state"], done["review_due"]) == ("Medium", "conditional", "2027-12-07")


def test_hard_stop_forces_high_and_needs_risk_acceptance(wb):
    rid = submitted(wb)
    req = wb.assess(REVIEWER, rid, answers(wb, L1="no"))
    assert req["final_tier"] == "High" and req["hard_stops"] == ["L1"]
    with pytest.raises(PolicyError, match="risk acceptance"):
        wb.decide(REVIEWER2, rid, "approve", "We need this tool badly.")
    done = wb.decide(REVIEWER2, rid, "approve", "We need this tool badly.",
                     "Business owner accepts no tool-call logs until Q2 when the vendor ships them.")
    assert (done["state"], done["review_due"]) == ("approved", "2027-06-07")


def test_high_tier_needs_a_different_reviewer_than_the_assessor(wb):
    rid = submitted(wb)
    wb.assess(REVIEWER, rid, answers(wb, L1="no"))
    with pytest.raises(PolicyError) as e:
        wb.decide(REVIEWER, rid, "approve", "Approving my own assessment.",
                  "Accepting the risk of no tool call logs for now.")
    assert e.value.status == 403
    assert "denied.same_reviewer" in [r["action"] for r in wb.store.audit_rows()]


def test_second_reviewer_rule_can_be_turned_off(tmp_path):
    wb = Workbench(Store(str(tmp_path / "t.db")), {REVIEWER}, second_reviewer_for_high=False)
    rid = wb.submit(REQUESTER, FORM)
    wb.assess(REVIEWER, rid, answers(wb, L1="no"))
    assert wb.decide(REVIEWER, rid, "approve", "Single reviewer setup.",
                     "Accepting the risk of no tool call logs for now.")["state"] == "approved"


def test_rejection_needs_no_risk_acceptance_and_has_no_review_date(wb):
    rid = submitted(wb)
    wb.assess(REVIEWER, rid, answers(wb, L1="no"))
    done = wb.decide(REVIEWER, rid, "reject", "Not without tool call logs.")
    assert (done["state"], done["review_due"]) == ("rejected", None)
    assert wb.store.inventory() == []


def test_a_decided_request_is_closed(wb):
    rid = submitted(wb)
    wb.assess(REVIEWER, rid, answers(wb))
    wb.decide(REVIEWER, rid, "approve", "All answers checked.")
    with pytest.raises(PolicyError, match="already has a decision"):
        wb.decide(REVIEWER, rid, "reject", "Changed my mind later.")
    with pytest.raises(PolicyError, match="already has a decision"):
        wb.assess(REVIEWER, rid, answers(wb))


def test_decision_needs_a_reason(wb):
    rid = submitted(wb)
    wb.assess(REVIEWER, rid, answers(wb))
    with pytest.raises(PolicyError, match="reason"):
        wb.decide(REVIEWER, rid, "approve", "ok")


def test_add_months_clamps_day():
    from datetime import date
    assert add_months(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert add_months(date(2026, 12, 7), 12) == date(2027, 12, 7)


# ---- demo data -------------------------------------------------------------
def test_seed_demo_once(wb):
    assert wb.seed_demo() is True and wb.seed_demo() is False
    by_name = {r["tool_name"]: r for r in wb.store.list_requests()}
    assert by_name["Scout"]["final_tier"] == "High" and by_name["Scout"]["state"] == "rejected"
    assert by_name["Clearpath Notes"]["final_tier"] == "Medium" and by_name["Clearpath Notes"]["state"] == "conditional"
    assert all(r["demo"] for r in by_name.values())
    assert wb.store.verify_audit() == (True, None)


# ---- audit chain -----------------------------------------------------------
def test_audit_chain_detects_edits_and_middle_deletions(wb):
    rid = submitted(wb)
    wb.assess(REVIEWER, rid, answers(wb))
    wb.decide(REVIEWER, rid, "approve", "All answers checked.")
    assert wb.store.verify_audit() == (True, None)
    path = wb.store.path

    con = sqlite3.connect(path)
    con.execute("UPDATE audit SET actor='someone.else@example.test' WHERE id=2")
    con.commit()
    assert wb.store.verify_audit() == (False, 2)
    con.execute("UPDATE audit SET actor=? WHERE id=2", (REVIEWER,))
    con.commit()
    assert wb.store.verify_audit() == (True, None)

    con.execute("DELETE FROM audit WHERE id=2")
    con.commit()
    ok, bad = wb.store.verify_audit()
    assert ok is False and bad == 3
    con.close()


def test_sql_injection_text_is_stored_as_text(wb):
    rid = submitted(wb, tool_name="x'); DROP TABLE requests;--")
    assert wb.store.get_request(rid)["tool_name"] == "x'); DROP TABLE requests;--"
    assert wb.store.count_requests() == 1


# ---- key risk indicators -----------------------------------------------------
def make_wb(tmp_path, day):
    clock = lambda: datetime(2026, 12, day, 12, 0, tzinfo=timezone.utc)  # noqa: E731
    return Workbench(Store(str(tmp_path / "k.db"), clock=clock), {REVIEWER, REVIEWER2})


def test_kri_on_an_empty_workbench(wb):
    k = wb.kri()
    assert k["total"] == 0 and k["open_count"] == 0
    assert k["oldest_open_days"] is None
    assert k["audit_chain_ok"] is True and k["denied_attempts"] == 0


def test_kri_counts_states_tiers_and_risk_acceptances(wb):
    low = submitted(wb)
    wb.assess(REVIEWER, low, answers(wb))
    wb.decide(REVIEWER, low, "approve", "All answers checked.")
    high = submitted(wb, tool_name="Agent X")
    wb.assess(REVIEWER, high, answers(wb, L1="no"))
    wb.decide(REVIEWER2, high, "approve", "Needed for the pilot.", "Business owner accepts no tool call logs until Q2.")
    rejected = submitted(wb, tool_name="Bad tool")
    wb.assess(REVIEWER, rejected, answers(wb))
    wb.decide(REVIEWER, rejected, "reject", "Vendor will not sign the data terms.")
    submitted(wb, tool_name="Waiting tool")
    k = wb.kri()
    assert k["total"] == 4
    assert k["by_state"] == {"submitted": 1, "assessed": 0, "approved": 2, "conditional": 0, "rejected": 1}
    assert k["inventory_by_tier"] == {"Low": 1, "Medium": 0, "High": 1}
    assert (k["risk_accepted"], k["with_hard_stops"]) == (1, 1)
    assert (k["open_count"], k["open_stale"], k["oldest_open_days"]) == (1, 0, 0)


def test_kri_open_requests_go_stale_after_fourteen_days(tmp_path):
    early = make_wb(tmp_path, 1)
    early.submit(REQUESTER, FORM)
    early.submit(REQUESTER, {**FORM, "tool_name": "Second"})
    def on_day(day):
        clock = lambda: datetime(2026, 12, day, 12, 0, tzinfo=timezone.utc)  # noqa: E731
        return Workbench(Store(str(tmp_path / "k.db"), clock=clock), {REVIEWER})

    exactly_fourteen = on_day(15).kri()
    assert (exactly_fourteen["open_stale"], exactly_fourteen["oldest_open_days"]) == (0, 14)
    k = on_day(16).kri()
    assert (k["open_count"], k["open_stale"], k["oldest_open_days"]) == (2, 2, 15)


def test_kri_reviews_overdue_and_due_soon(tmp_path):
    wb = make_wb(tmp_path, 7)
    rid = wb.submit(REQUESTER, FORM)
    wb.assess(REVIEWER, rid, answers(wb))
    wb.decide(REVIEWER, rid, "approve", "All answers checked.")  # review due 2028-12-07
    with sqlite3.connect(wb.store.path) as c:
        c.execute("UPDATE requests SET review_due = ? WHERE id = ?", ("2026-12-20", rid))
    assert (wb.kri()["reviews_overdue"], wb.kri()["reviews_due_soon"]) == (0, 1)
    with sqlite3.connect(wb.store.path) as c:
        c.execute("UPDATE requests SET review_due = ? WHERE id = ?", ("2026-12-06", rid))
    assert (wb.kri()["reviews_overdue"], wb.kri()["reviews_due_soon"]) == (1, 0)
    with sqlite3.connect(wb.store.path) as c:
        c.execute("UPDATE requests SET review_due = ? WHERE id = ?", ("2027-02-01", rid))
    assert (wb.kri()["reviews_overdue"], wb.kri()["reviews_due_soon"]) == (0, 0)


def test_kri_counts_denied_attempts_and_flags_a_broken_chain(wb):
    rid = submitted(wb)
    with pytest.raises(PolicyError):
        wb.assess(REQUESTER, rid, answers(wb))
    assert wb.kri()["denied_attempts"] >= 1
    with sqlite3.connect(wb.store.path) as c:
        c.execute("UPDATE audit SET actor = 'someone.else' WHERE id = 1")
    assert wb.kri()["audit_chain_ok"] is False


def kri_status(wb, label):
    return next(r["status"] for r in wb.kri_rows() if r["label"] == label)


def test_kri_statuses_start_green_and_go_amber_then_red(tmp_path):
    def on_day(day):
        clock = lambda: datetime(2026, 12, day, 12, 0, tzinfo=timezone.utc)  # noqa: E731
        return Workbench(Store(str(tmp_path / "s.db"), clock=clock), {REVIEWER})

    assert on_day(1).kri_rows()  # empty store works
    assert kri_status(on_day(1), "Stale open requests") == "green"
    for i in range(3):
        on_day(1).submit(REQUESTER, {**FORM, "tool_name": f"Tool {i}"})
    assert kri_status(on_day(10), "Stale open requests") == "green"
    assert kri_status(on_day(20), "Stale open requests") == "red"
    wb = on_day(20)
    with sqlite3.connect(wb.store.path) as c:
        c.execute("DELETE FROM requests WHERE id > 1")
    assert kri_status(wb, "Stale open requests") == "amber"


def test_kri_overdue_review_and_broken_chain_are_red(wb):
    rid = submitted(wb)
    wb.assess(REVIEWER, rid, answers(wb))
    wb.decide(REVIEWER, rid, "approve", "All answers checked.")
    assert kri_status(wb, "Reviews overdue") == "green"
    with sqlite3.connect(wb.store.path) as c:
        c.execute("UPDATE requests SET review_due = '2026-01-01' WHERE id = ?", (rid,))
        c.execute("UPDATE audit SET actor = 'x' WHERE id = 1")
    assert kri_status(wb, "Reviews overdue") == "red"
    assert kri_status(wb, "Audit chain") == "red"
