"""The risk acceptance register: owner, approver, compensating control, expiry, reopening."""
import re
from datetime import datetime, timezone

import pytest

from test_web import call, start
from workbench import core
from workbench.core import PolicyError, Workbench
from workbench.store import Store

REVIEWER, REVIEWER2, REQUESTER = "rev@example.test", "rev2@example.test", "req@example.test"
OWNER = "pat.owner@example.test"
FORM = {"tool_name": "Notes AI", "vendor": "Acme", "use_case": "Summarize our meetings.",
        "data_classes": ["internal"], "autonomy": "read", "scope": "department"}
RISK = {
    "title": "Pilot agent can email any address",
    "risk": "The pilot agent can send email to any external address, so a fooled agent could leak a document.",
    "owner": OWNER,
    "compensating_control": "Outbound mail from the agent is copied to the mail team and reviewed every Friday.",
    "expires_on": "2027-03-01",
}


class Clock:
    def __init__(self, day=(2026, 12, 29)):
        self.day = day

    def __call__(self):
        return datetime(*self.day, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def wb(tmp_path, clock):
    return Workbench(Store(str(tmp_path / "e.db"), clock=clock), {REVIEWER, REVIEWER2})


def answers(wb, value="yes"):
    return {**{f"a_{q.id}": value for q in wb.questions}, **{f"n_{q.id}": "" for q in wb.questions}}


def approved_request(wb, requester=REQUESTER):
    rid = wb.submit(requester, FORM)
    wb.assess(REVIEWER, rid, answers(wb))
    wb.decide(REVIEWER, rid, "approve", "All answers checked.")
    return rid


def actions(wb):
    return [r["action"] for r in reversed(wb.store.audit_rows())]


# ---- recording an acceptance -----------------------------------------------
def test_a_reviewer_records_an_acceptance_and_it_is_audited(wb):
    eid = wb.accept_risk(REVIEWER, RISK)
    e = wb.store.get_exception(eid)
    assert (e["approver"], e["owner"], e["status"], e["expires_on"], e["renewals"]) == (
        REVIEWER, OWNER, "open", "2027-03-01", 0)
    assert actions(wb) == ["exception.accepted"]
    detail = wb.store.audit_rows()[0]["detail"]
    assert OWNER in detail and "2027-03-01" in detail and '"exception_id":1' in detail
    assert "leak a document" not in detail  # the audit line carries no free text from the risk


def test_audit_request_column_is_the_linked_request_not_the_acceptance_id(wb):
    rid = approved_request(wb)
    wb.accept_risk(REVIEWER2, {**RISK, "request_id": str(rid)})
    wb.accept_risk(REVIEWER2, RISK)
    rows = [r for r in wb.store.audit_rows() if r["action"] == "exception.accepted"]
    assert [r["request_id"] for r in reversed(rows)] == [rid, None]


def test_only_a_plain_iso_date_is_read(wb):
    for bad in ("20270301", "2027-W09-1", "2027-3-1", " ", "2027-03-01T00:00"):
        with pytest.raises(PolicyError):
            wb.accept_risk(REVIEWER, {**RISK, "expires_on": bad})


def test_the_approver_is_the_signed_in_reviewer_not_a_form_field(wb):
    eid = wb.accept_risk(REVIEWER, {**RISK, "approver": "someone.else@example.test"})
    assert wb.store.get_exception(eid)["approver"] == REVIEWER


def test_only_a_reviewer_can_accept_and_the_attempt_is_logged(wb):
    with pytest.raises(PolicyError) as err:
        wb.accept_risk(REQUESTER, RISK)
    assert err.value.status == 403
    assert wb.store.list_exceptions() == []
    assert actions(wb) == ["denied.not_reviewer"]


def test_the_owner_cannot_also_be_the_approver(wb):
    with pytest.raises(PolicyError) as err:
        wb.accept_risk(REVIEWER, {**RISK, "owner": REVIEWER.upper()})
    assert err.value.status == 403
    assert wb.store.list_exceptions() == []
    assert actions(wb) == ["denied.own_acceptance"]


@pytest.mark.parametrize("change", [
    {"title": ""}, {"title": "x" * 101}, {"risk": "too short"}, {"owner": ""},
    {"owner": "x" * 101}, {"compensating_control": "none"},
    {"expires_on": ""}, {"expires_on": "soon"}, {"title": "bad \x00 char"},
])
def test_incomplete_or_bad_input_is_refused(wb, change):
    with pytest.raises(PolicyError):
        wb.accept_risk(REVIEWER, {**RISK, **change})
    assert wb.store.list_exceptions() == []


def test_expiry_must_be_in_the_future_and_at_most_180_days_out(wb):
    for bad in ("2026-12-29", "2026-12-28", "2027-06-28"):  # today, yesterday, 181 days
        with pytest.raises(PolicyError):
            wb.accept_risk(REVIEWER, {**RISK, "expires_on": bad})
    assert core.MAX_EXCEPTION_DAYS == 180
    wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2026-12-30"})
    wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2027-06-27"})  # exactly 180 days
    assert len(wb.store.list_exceptions()) == 2


def test_a_linked_request_must_exist_and_be_approved(wb):
    with pytest.raises(PolicyError):
        wb.accept_risk(REVIEWER, {**RISK, "request_id": "999"})
    open_rid = wb.submit(REQUESTER, FORM)
    with pytest.raises(PolicyError):
        wb.accept_risk(REVIEWER, {**RISK, "request_id": str(open_rid)})
    with pytest.raises(PolicyError):
        wb.accept_risk(REVIEWER, {**RISK, "request_id": "abc"})
    rid = approved_request(wb)
    eid = wb.accept_risk(REVIEWER, {**RISK, "request_id": str(rid)})
    assert wb.store.get_exception(eid)["request_id"] == rid


def test_a_reviewer_cannot_accept_a_risk_on_their_own_request(wb):
    rid = approved_request(wb, requester=REVIEWER2)
    with pytest.raises(PolicyError) as err:
        wb.accept_risk(REVIEWER2, {**RISK, "request_id": str(rid)})
    assert err.value.status == 403
    assert actions(wb)[-1] == "denied.own_request"
    wb.accept_risk(REVIEWER, {**RISK, "request_id": str(rid)})  # another reviewer may


def test_sql_text_is_stored_as_text(wb):
    eid = wb.accept_risk(REVIEWER, {**RISK, "title": "x'); DROP TABLE exceptions;--"})
    assert wb.store.get_exception(eid)["title"].startswith("x')")
    assert wb.store.list_exceptions()


# ---- expiry and reopening --------------------------------------------------
def test_status_follows_the_clock_and_reopens_after_the_expiry_date(wb, clock):
    eid = wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2027-01-28"})  # 30 days out

    def status():
        return next(e for e in wb.exceptions() if e["id"] == eid)["status"]

    assert status() == "expiring"          # exactly 30 days out
    clock.day = (2027, 1, 28)
    assert status() == "expiring"          # the expiry date itself is the last day in force
    clock.day = (2027, 1, 29)
    assert status() == "reopened"          # the day after, the acceptance no longer covers the risk
    assert wb.store.get_exception(eid)["status"] == "open"  # stored state is unchanged, nothing wrote on read


def test_a_far_expiry_is_just_in_force(wb):
    wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2027-01-29"})  # 31 days
    assert wb.exceptions()[0]["status"] == "in force"


def test_renewing_sets_a_new_expiry_and_keeps_both_approvers_in_the_log(wb, clock):
    eid = wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2027-01-10"})
    clock.day = (2027, 1, 20)  # reopened
    assert wb.exceptions()[0]["status"] == "reopened"
    wb.renew_exception(REVIEWER2, eid, {"expires_on": "2027-04-01", "reason": "Control still working, mail team agrees."})
    e = wb.exceptions()[0]
    assert (e["status"], e["expires_on"], e["renewals"], e["approver"]) == ("in force", "2027-04-01", 1, REVIEWER2)
    renewed = wb.store.audit_rows()[0]
    assert renewed["action"] == "exception.renewed"
    assert '"from_expiry":"2027-01-10"' in renewed["detail"] and '"to_expiry":"2027-04-01"' in renewed["detail"]
    assert REVIEWER in wb.store.audit_rows()[1]["actor"]  # the first acceptance is still in the log


def test_renewal_rules(wb, clock):
    eid = wb.accept_risk(REVIEWER, RISK)
    with pytest.raises(PolicyError) as err:
        wb.renew_exception(REQUESTER, eid, {"expires_on": "2027-02-01", "reason": "Still needed for the pilot."})
    assert err.value.status == 403
    with pytest.raises(PolicyError) as err:
        wb.renew_exception(REVIEWER, 999, {"expires_on": "2027-02-01", "reason": "Still needed for the pilot."})
    assert err.value.status == 404
    for bad in ({"expires_on": "2026-12-29", "reason": "Still needed for the pilot."},
                {"expires_on": "2027-12-01", "reason": "Still needed for the pilot."},
                {"expires_on": "2027-02-01", "reason": "short"}):
        with pytest.raises(PolicyError):
            wb.renew_exception(REVIEWER, eid, bad)
    assert wb.store.get_exception(eid)["renewals"] == 0
    # the owner may not approve their own renewal either
    owner_reviewer = Workbench(wb.store, {REVIEWER, OWNER})
    with pytest.raises(PolicyError) as err:
        owner_reviewer.renew_exception(OWNER, eid, {"expires_on": "2027-02-01", "reason": "Still needed for the pilot."})
    assert err.value.status == 403


def test_closing_ends_the_acceptance_and_it_cannot_be_renewed(wb, clock):
    eid = wb.accept_risk(REVIEWER, RISK)
    wb.close_exception(REVIEWER2, eid, {"reason": "Mail is now limited to the company domain."})
    e = wb.exceptions()[0]
    assert (e["status"], e["closed_by"]) == ("closed", REVIEWER2)
    assert actions(wb)[-1] == "exception.closed"
    with pytest.raises(PolicyError):
        wb.renew_exception(REVIEWER, eid, {"expires_on": "2027-02-01", "reason": "Changed my mind about this."})
    with pytest.raises(PolicyError):
        wb.close_exception(REVIEWER, eid, {"reason": "Closing it a second time."})
    with pytest.raises(PolicyError):
        wb.close_exception(REVIEWER, eid + 5, {"reason": "There is no such one."})
    with pytest.raises(PolicyError) as err:
        wb.close_exception(REQUESTER, eid, {"reason": "Requesters can't close these."})
    assert err.value.status == 403
    clock.day = (2028, 1, 1)
    assert wb.exceptions()[0]["status"] == "closed"  # a closed acceptance never reopens


def test_a_note_is_needed_to_close(wb):
    eid = wb.accept_risk(REVIEWER, RISK)
    with pytest.raises(PolicyError):
        wb.close_exception(REVIEWER, eid, {"reason": ""})


def test_the_audit_chain_still_verifies_after_all_of_it(wb):
    eid = wb.accept_risk(REVIEWER, RISK)
    wb.renew_exception(REVIEWER2, eid, {"expires_on": "2027-04-01", "reason": "Control still working."})
    wb.close_exception(REVIEWER, eid, {"reason": "Engineered out in release 4."})
    assert wb.store.verify_audit() == (True, None)


# ---- key risk indicators ---------------------------------------------------
def kri(wb, label):
    return next(r for r in wb.kri_rows() if r["label"] == label)


def test_kri_rows_for_exceptions(wb, clock):
    assert kri(wb, "Risk acceptances in force")["value"] == 0
    wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2027-01-10"})   # 12 days: expiring
    wb.accept_risk(REVIEWER, {**RISK, "expires_on": "2027-03-01"})   # in force
    k = wb.kri()
    assert (k["exceptions_open"], k["exceptions_expiring"], k["exceptions_reopened"]) == (2, 1, 0)
    assert kri(wb, "Risk acceptances in force")["value"] == 2
    assert kri(wb, "Risk acceptances expiring in 30 days")["status"] == "amber"
    assert kri(wb, "Risk acceptances expired and not renewed")["status"] == "green"
    clock.day = (2027, 1, 11)
    assert kri(wb, "Risk acceptances expired and not renewed")["value"] == 1
    assert kri(wb, "Risk acceptances expired and not renewed")["status"] == "red"
    assert kri(wb, "Risk acceptances in force")["value"] == 1  # reopened ones are not counted as covered


def test_repeated_renewals_turn_amber(wb):
    eid = wb.accept_risk(REVIEWER, RISK)
    wb.renew_exception(REVIEWER, eid, {"expires_on": "2027-02-01", "reason": "Needed one more month."})
    assert kri(wb, "Risk acceptances renewed 2 or more times")["status"] == "green"
    wb.renew_exception(REVIEWER, eid, {"expires_on": "2027-03-01", "reason": "Needed another month."})
    assert kri(wb, "Risk acceptances renewed 2 or more times")["value"] == 1
    assert kri(wb, "Risk acceptances renewed 2 or more times")["status"] == "amber"


def test_closed_acceptances_are_not_counted(wb):
    eid = wb.accept_risk(REVIEWER, RISK)
    wb.close_exception(REVIEWER, eid, {"reason": "Engineered out in release 4."})
    assert wb.kri()["exceptions_open"] == 0


# ---- the web pages -----------------------------------------------------------
@pytest.fixture
def srv(tmp_path):
    server, handler = start(tmp_path)
    yield server, handler
    server.shutdown()
    server.server_close()


def csrf(server, user):
    return re.search(r'name="csrf" value="([0-9a-f]+)"', call(server, "GET", "/new", user)[1]).group(1)


def test_requesters_get_403_on_every_exceptions_route(srv):
    server, _ = srv
    token = csrf(server, "user@example.test")
    assert call(server, "GET", "/exceptions", "user@example.test")[0] == 403
    for path in ("/exceptions", "/exceptions/1/renew", "/exceptions/1/close"):
        assert call(server, "POST", path, "user@example.test", {"csrf": token})[0] == 403


def test_the_page_records_renews_and_closes_and_escapes_text(srv):
    server, handler = srv
    token = csrf(server, REVIEWER)
    status, _, headers = call(server, "POST", "/exceptions", REVIEWER, {
        **RISK, "title": "<script>alert(1)</script>", "owner": "o@example.test", "csrf": token,
        "expires_on": "2099-01-01"})
    assert status == 400  # far too late for the date rule, nothing stored
    assert handler.wb.store.list_exceptions() == []
    today = handler.wb.store.now()[:10]
    soon = core.add_days(core.date.fromisoformat(today), 30).isoformat()
    status, _, headers = call(server, "POST", "/exceptions", REVIEWER, {
        **RISK, "title": "<script>alert(1)</script>", "expires_on": soon, "csrf": token})
    assert status == 303 and headers["Location"] == "/exceptions"
    page = call(server, "GET", "/exceptions", REVIEWER)[1]
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
    assert OWNER in page and REVIEWER in page and "Compensating control" in page
    later = core.add_days(core.date.fromisoformat(today), 90).isoformat()
    assert call(server, "POST", "/exceptions/1/renew", REVIEWER2,
                {"expires_on": later, "reason": "Control is working, agreed.", "csrf": csrf(server, REVIEWER2)})[0] == 303
    assert call(server, "POST", "/exceptions/1/close", REVIEWER,
                {"reason": "Engineered out in release 4.", "csrf": token})[0] == 303
    assert "closed" in call(server, "GET", "/exceptions", REVIEWER)[1]
    assert call(server, "POST", "/exceptions", REVIEWER, {**RISK, "expires_on": soon})[0] == 403  # no csrf token


def test_the_exceptions_link_and_kri_rows_show_for_reviewers_only(srv):
    server, _ = srv
    assert 'href="/exceptions"' in call(server, "GET", "/", REVIEWER)[1]
    assert 'href="/exceptions"' not in call(server, "GET", "/", "user@example.test")[1]
    assert "Risk acceptances in force" in call(server, "GET", "/kri", REVIEWER)[1]
    assert "Risk acceptances in force" in call(server, "GET", "/kri.csv", REVIEWER)[1]
