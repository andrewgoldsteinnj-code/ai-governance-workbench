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


# ---- model cards, vendors and the KRI rows that use them ---------------------
CARD = {"model_name": "Notes model", "model_version": "2026-11", "intended_use": "Summaries of team meetings.",
        "out_of_scope": "", "known_limits": "Misses action items sometimes.",
        "human_oversight": "Owner reads every summary.", "monitoring": "Monthly sample of five summaries.",
        "expected_benefit": "", "annual_cost_usd": "3,600", "evaluated_on": "2026-12-01"}
VENDOR = {"exit_plan": "Export monthly and fall back to manual notes.", "fallback": "", "subprocessors": "",
          "contract_review": "2026-06-30"}


def approve(wb, vendor="Acme", tool="Notes AI", **answer_overrides):
    rid = wb.submit(REQUESTER, {**FORM, "vendor": vendor, "tool_name": tool})
    wb.assess(REVIEWER, rid, answers(wb, **answer_overrides))
    decider = REVIEWER2 if answer_overrides else REVIEWER  # a High tier needs a second reviewer
    wb.decide(decider, rid, "approve", "All answers checked.",
              "Owner accepts the missing logs for now." if answer_overrides else "")
    return rid


def test_card_is_saved_audited_and_replaced(wb):
    rid = approve(wb)
    wb.save_card(REVIEWER2, rid, CARD)
    card = wb.store.get_card(rid)
    assert card["annual_cost_usd"] == 3600 and card["evaluated_on"] == "2026-12-01"
    assert card["updated_by"] == REVIEWER2
    wb.save_card(REVIEWER2, rid, {**CARD, "model_version": "2026-12"})
    assert wb.store.get_card(rid)["model_version"] == "2026-12"
    assert [r["action"] for r in wb.store.audit_rows()].count("card.saved") == 2
    assert wb.store.verify_audit()[0]


def test_card_text_changes_are_in_the_audit_log(wb):
    import json
    rid = approve(wb)
    wb.save_card(REVIEWER2, rid, CARD)
    wb.save_card(REVIEWER2, rid, {**CARD, "known_limits": "Rewritten: no known limits."})
    rows = [r for r in wb.store.audit_rows() if r["action"] == "card.saved"]
    first, latest = rows[1], rows[0]  # newest first
    d_first, d_latest = json.loads(first["detail"]), json.loads(latest["detail"])
    assert d_first["changed"].keys() >= {"known_limits", "model_name"}  # first save: every field is new
    assert d_latest["changed"] == {"known_limits": {"from": CARD["known_limits"], "to": "Rewritten: no known limits."}}
    wb.save_card(REVIEWER2, rid, {**CARD, "known_limits": "Rewritten: no known limits."})
    same = [r for r in wb.store.audit_rows() if r["action"] == "card.saved"][0]
    assert json.loads(same["detail"])["changed"] == {}
    assert wb.store.verify_audit()[0]


def test_card_rules(wb):
    open_id = submitted(wb)
    with pytest.raises(PolicyError, match="approved tool"):
        wb.save_card(REVIEWER, open_id, CARD)
    rid = approve(wb)
    with pytest.raises(PolicyError) as e:
        wb.save_card(REQUESTER, rid, CARD)
    assert e.value.status == 403
    with pytest.raises(PolicyError, match="own request"):
        wb2 = wb
        own = wb2.submit(REVIEWER, {**FORM, "tool_name": "Mine"})
        wb2.assess(REVIEWER2, own, answers(wb2))
        wb2.decide(REVIEWER2, own, "approve", "All answers checked.")
        wb2.save_card(REVIEWER, own, CARD)
    with pytest.raises(PolicyError, match="not found"):
        wb.save_card(REVIEWER, 999, CARD)
    actions = [r["action"] for r in wb.store.audit_rows()]
    assert "denied.not_reviewer" in actions and "denied.own_request" in actions


@pytest.mark.parametrize("change,message", [
    ({"model_name": ""}, "Model name"), ({"intended_use": "short"}, "Intended use"),
    ({"known_limits": ""}, "Known limits"), ({"monitoring": "x" * 1001}, "too long"),
    ({"annual_cost_usd": "-5"}, "whole number"), ({"annual_cost_usd": "12.5"}, "whole number"),
    ({"annual_cost_usd": "999999999999"}, "whole number"), ({"evaluated_on": "yesterday"}, "date"),
    ({"evaluated_on": "2027-01-01"}, "future"), ({"human_oversight": "bad \x00 text here"}, "aren't allowed"),
])
def test_bad_card_input_is_refused(wb, change, message):
    rid = approve(wb)
    with pytest.raises(PolicyError, match=message):
        wb.save_card(REVIEWER, rid, {**CARD, **change})
    assert wb.store.get_card(rid) is None


def test_card_text_is_stored_as_text(wb):
    rid = approve(wb)
    wb.save_card(REVIEWER, rid, {**CARD, "known_limits": "'); DROP TABLE requests; --"})
    assert wb.store.get_card(rid)["known_limits"] == "'); DROP TABLE requests; --"
    assert wb.store.count_requests() == 1


def test_vendor_view_groups_by_name_ignoring_case_and_spacing(wb):
    approve(wb, vendor="Acme AI", tool="One")
    approve(wb, vendor="  acme   ai ", tool="Two")
    approve(wb, vendor="Other Co", tool="Three")
    names = {v["key"]: len(v["tools"]) for v in wb.vendors()}
    assert names == {"acme ai": 2, "other co": 1}


def test_vendor_flags_and_record(wb):
    for i in range(3):
        approve(wb, vendor="Acme", tool=f"Tool {i}")
    approve(wb, vendor="Risky Co", tool="Risky", L1="no")
    by = {v["key"]: v for v in wb.vendors()}
    assert by["acme"]["concentration"] and not by["acme"]["has_high"]
    assert by["acme"]["contract_stale"]
    assert by["risky co"]["high_no_exit"]
    wb.save_vendor_record(REVIEWER, "RISKY  co", VENDOR)
    by = {v["key"]: v for v in wb.vendors()}
    assert not by["risky co"]["high_no_exit"] and not by["risky co"]["contract_stale"]
    assert by["risky co"]["record"]["vendor_name"] == "Risky Co"
    wb.save_vendor_record(REVIEWER, "Risky Co", {**VENDOR, "contract_review": "2025-01-01"})
    assert {v["key"]: v for v in wb.vendors()}["risky co"]["contract_stale"]


def test_vendor_record_rules(wb):
    approve(wb)
    with pytest.raises(PolicyError) as e:
        wb.save_vendor_record(REQUESTER, "Acme", VENDOR)
    assert e.value.status == 403
    with pytest.raises(PolicyError, match="Unknown vendor"):
        wb.save_vendor_record(REVIEWER, "Nobody Inc", VENDOR)
    with pytest.raises(PolicyError, match="Exit plan"):
        wb.save_vendor_record(REVIEWER, "Acme", {**VENDOR, "exit_plan": "later"})
    with pytest.raises(PolicyError, match="date"):
        wb.save_vendor_record(REVIEWER, "Acme", {**VENDOR, "contract_review": "soon"})
    assert wb.store.vendor_records() == {}


def test_kri_rows_use_cards_cost_and_vendors(wb):
    def value(label):
        return next(r for r in wb.kri_rows() if r["label"] == label)

    a = approve(wb, vendor="Acme", tool="One")
    approve(wb, vendor="Risky Co", tool="Risky", L1="no")
    assert value("Approved tools without a model card")["value"] == 2
    assert value("Approved tools without a model card")["status"] == "amber"
    assert value("Vendors with a High tier tool and no exit plan")["status"] == "red"
    wb.save_card(REVIEWER, a, CARD)
    wb.save_vendor_record(REVIEWER, "Risky Co", VENDOR)
    cost = value("Recorded annual cost of approved tools (USD)")
    assert cost["value"] == 3600 and "1 approved tool(s) have no cost" in cost["note"]
    assert value("Approved tools without a model card")["value"] == 1
    assert value("Vendors with a High tier tool and no exit plan")["status"] == "green"


def test_demo_data_has_a_card_and_a_vendor_record(wb):
    wb.seed_demo()
    cards = wb.store.cards_by_request()
    assert len(cards) == 1 and next(iter(cards.values()))["annual_cost_usd"] == 3600
    assert list(wb.store.vendor_records()) == ["clearpath (fictional)"]
    assert wb.store.verify_audit()[0]
