"""End-to-end tests through a real HTTP server on localhost."""
import http.client
import re
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

import pytest

from workbench import web
from workbench.core import Workbench
from workbench.store import Store

REVIEWER, REVIEWER2, USER, OTHER = "rev@example.test", "rev2@example.test", "user@example.test", "other@example.test"


def start(tmp_path, mode="dev", reviewers=(REVIEWER, REVIEWER2)):
    cfg = web.Config(mode, "127.0.0.1", 0, b"k" * 32)
    handler = type("H", (web.Handler,), {"wb": Workbench(Store(str(tmp_path / "w.db")), set(reviewers)), "cfg": cfg})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, handler


@pytest.fixture
def srv(tmp_path):
    server, handler = start(tmp_path)
    yield server, handler
    server.shutdown()
    server.server_close()


def call(server, method, path, user=None, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    h = dict(headers or {})
    if user:
        h["X-Dev-User"] = user
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else urlencode(body, doseq=True).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    conn.request(method, path, body=data, headers=h)
    resp = conn.getresponse()
    text = resp.read().decode()
    out = (resp.status, text, dict(resp.getheaders()))
    conn.close()
    return out


def token_for(server, user):
    _, html, _ = call(server, "GET", "/new", user)
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


INTAKE = {"tool_name": "Notes AI", "vendor": "Acme", "use_case": "Summarize our meetings.",
          "data_classes": ["internal"], "autonomy": "read", "scope": "department"}


def submit(server, user=USER, **changes):
    body = {**INTAKE, **changes, "csrf": token_for(server, user)}
    status, _, headers = call(server, "POST", "/requests", user, body)
    assert status == 303
    return int(headers["Location"].rsplit("/", 1)[1])


def answers(handler, **overrides):
    body = {}
    for q in handler.wb.questions:
        body[f"a_{q.id}"] = overrides.get(q.id, "yes")
        body[f"n_{q.id}"] = ""
    return body


# ---- sign-in ---------------------------------------------------------------
def test_easyauth_mode_requires_platform_headers(tmp_path):
    server, _ = start(tmp_path, mode="easyauth")
    try:
        assert call(server, "GET", "/")[0] == 401
        assert call(server, "GET", "/", headers={"X-MS-CLIENT-PRINCIPAL-NAME": USER})[0] == 401
        ok = call(server, "GET", "/", headers={"X-MS-CLIENT-PRINCIPAL-NAME": USER, "X-MS-CLIENT-PRINCIPAL-ID": "abc"})
        assert ok[0] == 200
        # The dev header means nothing in easyauth mode.
        assert call(server, "GET", "/", user=REVIEWER)[0] == 401
    finally:
        server.shutdown()
        server.server_close()


def test_dev_mode_refuses_a_public_bind():
    with pytest.raises(ValueError, match="127.0.0.1"):
        web.Config("dev", "0.0.0.0", 8000, b"k" * 32)
    with pytest.raises(ValueError):
        web.Config("anything", "127.0.0.1", 8000, b"k" * 32)


def test_bad_user_names_are_refused(srv):
    server, _ = srv
    assert call(server, "GET", "/", user="bad<script>@x")[0] == 401


def test_healthz_and_css_need_no_sign_in(tmp_path):
    server, _ = start(tmp_path, mode="easyauth")
    try:
        assert call(server, "GET", "/healthz")[:2] == (200, "ok")
        assert call(server, "GET", "/static/style.css")[0] == 200
    finally:
        server.shutdown()
        server.server_close()


# ---- CSRF and request hygiene ----------------------------------------------
def test_post_without_csrf_token_is_refused(srv):
    server, handler = srv
    status, _, _ = call(server, "POST", "/requests", USER, INTAKE)
    assert status == 403
    status, _, _ = call(server, "POST", "/requests", USER, {**INTAKE, "csrf": "0" * 64})
    assert status == 403
    assert handler.wb.store.count_requests() == 0


def test_csrf_token_is_per_user(srv):
    server, handler = srv
    stolen = token_for(server, OTHER)
    assert call(server, "POST", "/requests", USER, {**INTAKE, "csrf": stolen})[0] == 403


def test_cross_origin_post_is_refused(srv):
    server, handler = srv
    body = {**INTAKE, "csrf": token_for(server, USER)}
    status, _, _ = call(server, "POST", "/requests", USER, body, headers={"Origin": "https://evil.example"})
    assert status == 403 and handler.wb.store.count_requests() == 0


def test_null_origin_post_is_still_refused(srv):
    server, handler = srv
    body = {**INTAKE, "csrf": token_for(server, USER)}
    status, _, _ = call(server, "POST", "/requests", USER, body, headers={"Origin": "null"})
    assert status == 403 and handler.wb.store.count_requests() == 0


def test_oversize_and_wrong_type_bodies(srv):
    server, _ = srv
    big = b"a=" + b"x" * (web.MAX_BODY + 10)
    assert call(server, "POST", "/requests", USER, big)[0] == 413
    assert call(server, "POST", "/requests", USER, b'{"a":1}', headers={"Content-Type": "application/json"})[0] == 415


def test_security_headers(srv):
    server, _ = srv
    _, _, h = call(server, "GET", "/", USER)
    assert "default-src 'none'" in h["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
    assert h["Cache-Control"] == "no-store" and h["Referrer-Policy"] == "same-origin"
    assert "Python" not in h.get("Server", "")


def test_unknown_page_and_method_are_404(srv):
    server, _ = srv
    assert call(server, "GET", "/nope", USER)[0] == 404
    assert call(server, "GET", "/requests/abc", USER)[0] == 404
    assert call(server, "GET", "/requests/99", USER)[0] == 404


# ---- output escaping -------------------------------------------------------
def test_user_text_is_escaped_everywhere(srv):
    server, _ = srv
    payload = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'
    rid = submit(server, tool_name=payload, vendor=payload, use_case=payload + " use case")
    for path in ("/", f"/requests/{rid}", f"/requests/{rid}"):
        _, html, _ = call(server, "GET", path, REVIEWER)
        assert "<script>alert(1)" not in html and "<img src=x" not in html
        assert "&lt;script&gt;alert(1)" in html
    _, html, _ = call(server, "GET", "/audit", REVIEWER)
    assert "<script>alert(1)" not in html


def test_assessment_notes_are_escaped(srv):
    server, handler = srv
    rid = submit(server)
    body = answers(handler, L1="no")
    body["n_L1"] = "<b onmouseover=alert(1)>"
    body["csrf"] = token_for(server, REVIEWER)
    assert call(server, "POST", f"/requests/{rid}/assess", REVIEWER, body)[0] == 303
    _, html, _ = call(server, "GET", f"/requests/{rid}", REVIEWER)
    assert "<b onmouseover" not in html and "&lt;b onmouseover" in html


# ---- access control --------------------------------------------------------
def test_requester_sees_only_their_own_requests(srv):
    server, _ = srv
    rid = submit(server, USER)
    assert call(server, "GET", f"/requests/{rid}", USER)[0] == 200
    assert call(server, "GET", f"/requests/{rid}", OTHER)[0] == 404
    _, html, _ = call(server, "GET", "/", OTHER)
    assert "Notes AI" not in html
    assert call(server, "GET", f"/requests/{rid}", REVIEWER)[0] == 200


def test_audit_log_is_reviewers_only(srv):
    server, _ = srv
    assert call(server, "GET", "/audit", USER)[0] == 403
    assert call(server, "GET", "/audit", REVIEWER)[0] == 200


def test_requester_gets_no_review_forms_and_cannot_post_to_them(srv):
    server, handler = srv
    rid = submit(server)
    _, html, _ = call(server, "GET", f"/requests/{rid}", USER)
    assert "Vendor assessment" not in html and "Decision" not in html
    body = {**answers(handler), "csrf": token_for(server, USER)}
    assert call(server, "POST", f"/requests/{rid}/assess", USER, body)[0] == 403
    assert handler.wb.store.get_request(rid)["state"] == "submitted"


# ---- the whole flow ---------------------------------------------------------
def test_full_flow_through_http(srv):
    server, handler = srv
    rid = submit(server, USER, data_classes=["customer"], autonomy="none", scope="team")
    body = {**answers(handler), "csrf": token_for(server, REVIEWER)}
    assert call(server, "POST", f"/requests/{rid}/assess", REVIEWER, body)[0] == 303
    _, html, _ = call(server, "GET", f"/requests/{rid}", REVIEWER)
    assert "Decision" in html and "Medium" in html
    decision = {"decision": "conditional", "note": "Approved if retention is shortened.", "csrf": token_for(server, REVIEWER)}
    assert call(server, "POST", f"/requests/{rid}/decide", REVIEWER, decision)[0] == 303
    _, inv, _ = call(server, "GET", "/inventory", USER)
    assert "Notes AI" in inv and "Approved with conditions" in inv
    _, audit, _ = call(server, "GET", "/audit", REVIEWER)
    assert "request.assessed" in audit and "request.conditional" in audit and "every row matches" in audit


def test_policy_errors_show_a_message_not_a_stack_trace(srv):
    server, _ = srv
    body = {**INTAKE, "use_case": "short", "csrf": token_for(server, USER)}
    status, html, _ = call(server, "POST", "/requests", USER, body)
    assert status == 400 and "Use case is too short" not in html and "required" in html
    assert "Traceback" not in html


def test_guest_style_sign_in_names_are_accepted(tmp_path):
    server, _ = start(tmp_path, mode="easyauth")
    try:
        h = {"X-MS-CLIENT-PRINCIPAL-NAME": "live.com#Someone@Example.test", "X-MS-CLIENT-PRINCIPAL-ID": "abc"}
        status, html, _ = call(server, "GET", "/whoami", headers=h)
        assert status == 200 and "live.com#someone@example.test" in html and "not a reviewer" in html
    finally:
        server.shutdown()
        server.server_close()


def test_whoami_tells_reviewers_apart(srv):
    server, _ = srv
    assert "You are a reviewer" in call(server, "GET", "/whoami", REVIEWER)[1]
    assert "not a reviewer" in call(server, "GET", "/whoami", USER)[1]


def test_kri_page_is_reviewers_only_and_escapes(srv):
    server, handler = srv
    assert call(server, "GET", "/kri", USER)[0] == 403
    rid = submit(server)
    status, html, _ = call(server, "GET", "/kri", REVIEWER)
    assert status == 200 and "Key risk indicators" in html
    assert "Audit chain" in html and "intact" in html
    assert 'href="/kri"' in call(server, "GET", "/", REVIEWER)[1]
    assert 'href="/kri"' not in call(server, "GET", "/", USER)[1]
    assert rid == 1


def test_kri_page_shows_status_words_and_csv_is_reviewers_only(srv):
    server, _ = srv
    submit(server)
    status, html, _ = call(server, "GET", "/kri", REVIEWER)
    assert "GREEN" in html and "green." in html and "/kri.csv" in html
    assert call(server, "GET", "/kri.csv", USER)[0] == 403
    status, text, headers = call(server, "GET", "/kri.csv", REVIEWER)
    assert status == 200 and headers["Content-Type"].startswith("text/csv")
    assert "attachment" in headers["Content-Disposition"]
    lines = text.splitlines()
    assert lines[0] == "as_of_utc,indicator,value,status"
    assert any(line.endswith("Audit chain,intact,green") for line in lines)


def test_cost_and_router_pages_are_reviewers_only_and_labelled_as_sample(srv):
    server, _ = srv
    for path in ("/cost", "/router"):
        assert call(server, "GET", path, USER)[0] == 403
        status, html, _ = call(server, "GET", path, REVIEWER)
        assert status == 200 and "Synthetic sample" in html and "not your inventory" in html
        assert f'href="{path}"' in call(server, "GET", "/", REVIEWER)[1]
        assert f'href="{path}"' not in call(server, "GET", "/", USER)[1]
        assert call(server, "POST", path, REVIEWER, {})[0] in (403, 404)


def test_cost_page_shows_the_sample_numbers_and_router_page_makes_no_call(srv):
    server, _ = srv
    _, html, _ = call(server, "GET", "/cost", REVIEWER)
    assert "Spend with no owner (shadow AI)" in html and "Harborline" in html
    assert "RED" in html and 'class="red"' in html
    _, html, _ = call(server, "GET", "/router", REVIEWER)
    assert "REFUSE" in html and "HUMAN" in html and "ROUTE" in html
    assert "No model is called" in html and "HUMAN and REFUSE rows made no call" in html


def test_kri_page_shows_cost_as_dollars_and_colours_statuses(srv):
    server, _ = srv
    submit(server)
    _, html, _ = call(server, "GET", "/kri", REVIEWER)
    assert 'class="green">GREEN' in html
    assert "<td>$0</td>" in html.split("Recorded annual cost")[1][:200]


CARD_FORM = {"model_name": "Notes model", "model_version": "2026-11", "intended_use": "Summaries of team meetings.",
             "out_of_scope": "", "known_limits": "Misses action items sometimes.",
             "human_oversight": "Owner reads every summary.", "monitoring": "Monthly sample of five summaries.",
             "expected_benefit": "", "annual_cost_usd": "3600", "evaluated_on": ""}


def approved(server, handler, **changes):
    rid = submit(server, USER, **changes)
    assert call(server, "POST", f"/requests/{rid}/assess", REVIEWER,
                {**answers(handler), "csrf": token_for(server, REVIEWER)})[0] == 303
    body = {"decision": "approve", "note": "All answers checked.", "csrf": token_for(server, REVIEWER)}
    assert call(server, "POST", f"/requests/{rid}/decide", REVIEWER, body)[0] == 303
    return rid


def test_model_card_form_save_and_escape(srv):
    server, handler = srv
    rid = approved(server, handler)
    _, page, _ = call(server, "GET", f"/requests/{rid}", REVIEWER2)
    assert "No model card recorded yet" in page and 'action="/requests/%d/card"' % rid in page
    _, owner_page, _ = call(server, "GET", f"/requests/{rid}", USER)
    assert "No model card recorded yet" in owner_page and "/card" not in owner_page
    body = {**CARD_FORM, "known_limits": "<script>alert(1)</script> and more text", "csrf": token_for(server, REVIEWER2)}
    assert call(server, "POST", f"/requests/{rid}/card", REVIEWER2, body)[0] == 303
    _, page, _ = call(server, "GET", f"/requests/{rid}", USER)
    assert "&lt;script&gt;" in page and "<script>alert" not in page and "$3,600 a year" in page


def test_model_card_needs_csrf_a_reviewer_and_an_approved_tool(srv):
    server, handler = srv
    rid = approved(server, handler)
    assert call(server, "POST", f"/requests/{rid}/card", REVIEWER2, CARD_FORM)[0] == 403
    body = {**CARD_FORM, "csrf": token_for(server, USER)}
    assert call(server, "POST", f"/requests/{rid}/card", USER, body)[0] == 403
    open_rid = submit(server, USER)
    body = {**CARD_FORM, "csrf": token_for(server, REVIEWER2)}
    assert call(server, "POST", f"/requests/{open_rid}/card", REVIEWER2, body)[0] == 400
    assert handler.wb.store.get_card(rid) is None


def test_vendor_page_is_reviewers_only_and_saves_a_record(srv):
    server, handler = srv
    approved(server, handler, vendor="Acme <b>Inc</b>")
    assert call(server, "GET", "/vendors", USER)[0] == 403
    status, page, _ = call(server, "GET", "/vendors", REVIEWER)
    assert status == 200 and "Acme &lt;b&gt;Inc&lt;/b&gt;" in page and "<b>Inc" not in page
    body = {"vendor": "Acme <b>Inc</b>", "exit_plan": "Export monthly, then use the manual template.",
            "fallback": "", "subprocessors": "", "contract_review": "2026-06-30", "csrf": token_for(server, REVIEWER)}
    assert call(server, "POST", "/vendors", REVIEWER, body)[0] == 303
    _, page, _ = call(server, "GET", "/vendors", REVIEWER)
    assert "Export monthly" in page and "2026-06-30" in page
    denied = {**body, "csrf": token_for(server, USER)}
    assert call(server, "POST", "/vendors", USER, denied)[0] == 403
    assert call(server, "POST", "/vendors", REVIEWER, {**body, "vendor": "Nobody"})[0] in (400, 404)


def test_nav_links_for_reviewers_only(srv):
    server, _ = srv
    assert 'href="/vendors"' in call(server, "GET", "/", REVIEWER)[1]
    assert 'href="/vendors"' not in call(server, "GET", "/", USER)[1]
