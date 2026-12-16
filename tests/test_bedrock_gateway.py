import re
from pathlib import Path

import pytest

from workbench import bedrock_demo as demo
from workbench.bedrock_gateway import (Gateway, GatewayConfig, MockBedrock, invocation_log_to_billing, load_catalog,
                                       mask_pii, ready_for_live, residual_flags, unmask)
from workbench.router import Router

ROOT = Path(__file__).resolve().parent.parent
IDS = {"bedrock-small": "mock.small-v1", "bedrock-large": "mock.large-v1"}


def make(budget=0.05, guardrail=("gr-1", "1")):
    models, _ = load_catalog()
    client = MockBedrock()
    cfg = GatewayConfig("us-east-1", guardrail[0], guardrail[1], 600, IDS)
    return Gateway(Router(demo.INVENTORY, models, demo.AS_OF, budget), cfg, client), client, models


# ---- masking
def test_mask_removes_each_kind_and_round_trips():
    masked, m = mask_pii(demo.CASE, ["Dana Whitfield"])
    for private in ("Dana", "4471902238", "dana.whitfield@example.test", "555-014-2299", "123-45-6789", "42 Maple"):
        assert private not in masked
    assert unmask(masked, m).replace(" ", "") == demo.CASE.replace(" ", "")


def test_email_is_masked_whole_even_when_it_contains_a_known_name():
    masked, _ = mask_pii("Write to dana.whitfield@example.test please", ["Dana Whitfield"])
    assert "example.test" not in masked and "[EMAIL_1]" in masked


def test_same_value_gets_same_token():
    masked, m = mask_pii("Dana Whitfield wrote. dana whitfield again.", ["Dana Whitfield"])
    assert masked.count("[NAME_1]") == 2 and len(m) == 1


@pytest.mark.parametrize("text,private", [
    ("Hello, I am Priya Raman and my husband Tomas lost his job.", ["Priya", "Raman", "Tomas"]),
    ("This is Mrs. O'Brien. Please help.", ["O'Brien"]),
    ("DOB 04/12/1975. SSN 123456789. Acct 99887766.", ["04/12/1975", "123456789", "99887766"]),
    ("I live at 12 oak lane, Apt 4B. Thanks, Wei Chen", ["12 oak lane", "Wei Chen"]),
    ("Send it to PO Box 4471. Routing 021000021.", ["4471", "021000021"]),
])
def test_cue_and_pattern_names_and_numbers_are_masked(text, private):
    masked, _ = mask_pii(text)
    for p in private:
        assert p not in masked


def test_name_with_no_cue_is_caught_by_the_residual_scan_not_the_masker():
    masked, _ = mask_pii("The account holder Priya Raman cannot pay.")
    assert "Priya" in masked and "Priya" in residual_flags(masked)


def test_known_miss_lowercase_name_with_no_cue():
    # Documented limit: nothing catches this. The README says so.
    masked, _ = mask_pii("please call jose garcia about the loan")
    assert "jose garcia" in masked and residual_flags(masked) == []


def test_places_are_flagged_and_dates_are_not():
    assert residual_flags("I live near Trenton.") == ["Trenton"]
    assert residual_flags("I missed work in November and December.") == []


# ---- gateway
def test_model_never_sees_private_values():
    gw, client, _ = make()
    d = gw.draft(1, demo.STAFF, demo.CASE, ["Dana Whitfield"])
    sent = client.sent[0]["messages"][0]["content"][0]["text"]
    assert d.outcome == "draft" and "Dana" not in sent and "4471902238" not in sent
    assert "Dana Whitfield" in d.text  # put back for the staff member only


def test_every_call_has_guardrail_cap_and_tags():
    gw, client, _ = make()
    gw.draft(1, demo.STAFF, demo.CASE, ["Dana Whitfield"])
    kw = client.sent[0]
    assert kw["guardrailConfig"]["guardrailIdentifier"] == "gr-1"
    assert kw["inferenceConfig"] == {"maxTokens": 600, "temperature": 0.0}
    assert kw["requestMetadata"] == {"use_case_id": "1", "tier": "Medium"}


@pytest.mark.parametrize("guardrail", [("", "1"), ("gr-1", ""), ("", "")])
def test_no_guardrail_no_call(guardrail):
    gw, client, _ = make(guardrail=guardrail)
    d = gw.draft(1, demo.STAFF, demo.CASE)
    assert d.outcome == "refuse" and client.sent == []


def test_tier_picks_model():
    gw, client, _ = make()
    assert gw.draft(1, demo.STAFF, "hello").model == "bedrock-small"
    assert gw.draft(2, demo.STAFF, "hello").model == "bedrock-large"


@pytest.mark.parametrize("uc,outcome", [(3, "human"), (4, "refuse"), (99, "refuse")])
def test_no_call_when_inventory_says_no(uc, outcome):
    gw, client, _ = make()
    d = gw.draft(uc, demo.STAFF, "hello")
    assert d.outcome == outcome and client.sent == []


def test_guardrail_intervention_gives_no_draft():
    gw, _, _ = make()
    d = gw.draft(1, demo.STAFF, demo.INJECTION, ["Dana Whitfield"])
    assert d.outcome == "blocked" and d.text == "" and d.status == "none"
    with pytest.raises(PermissionError):
        d.approve("someone.else@example.test")


def test_dollar_cap_stops_the_next_call():
    gw, client, _ = make(budget=0.0006)
    first = gw.draft(1, demo.STAFF, "hello")
    second = gw.draft(1, demo.STAFF, "hello")
    assert first.outcome in ("draft", "refuse")
    assert second.outcome == "refuse" and "cap" in second.reason
    assert len(client.sent) <= 1


def test_actual_usage_replaces_the_estimate():
    gw, _, _ = make()
    d = gw.draft(1, demo.STAFF, "hello")
    assert gw.router.spent_total == pytest.approx(d.cost_usd)


def test_requester_cannot_approve_own_draft():
    gw, _, _ = make()
    d = gw.draft(1, demo.STAFF, "hello")
    with pytest.raises(PermissionError):
        d.approve(demo.STAFF.upper())
    d.approve(demo.REVIEWER)
    assert d.status == "approved"


def test_editor_cannot_approve_and_edit_clears_approval():
    gw, _, _ = make()
    d = gw.draft(1, demo.STAFF, "hello")
    d.approve(demo.REVIEWER)
    d.edit("reviewer.three@example.test", d.text + " Extra line.", "test")
    assert d.status == "awaiting_approval" and d.approved_by is None
    with pytest.raises(PermissionError):
        d.approve("reviewer.three@example.test")
    d.approve(demo.REVIEWER)  # the first reviewer did not edit, so they may approve the new text
    assert d.status == "approved"


def test_review_log_has_counts_and_hashes_but_no_text_and_detects_tampering():
    gw, _, _ = make()
    d = gw.draft(1, demo.STAFF, "hello")
    d.edit(demo.STAFF, d.text.replace("Dear", "Hello"), "tone")
    d.approve(demo.REVIEWER)
    log = gw.review_log
    assert [e["event"] for e in log.entries] == ["created", "edited", "approved"]
    assert "Thank you for telling us" not in str(log.entries)
    assert log.entries[1]["detail"]["chars_added"] > 0 and log.verify()
    log.entries[1]["detail"]["chars_added"] = 0
    assert not log.verify()


def test_flagged_draft_needs_an_acknowledgement():
    class Chatty(MockBedrock):
        def converse(self, **kw):
            r = super().converse(**kw)
            r["output"]["message"]["content"][0]["text"] = "You will be approved for a modification. Hi [NAME_9]."
            return r
    models, _ = load_catalog()
    gw = Gateway(Router(demo.INVENTORY, models, demo.AS_OF, 0.05), GatewayConfig("us-east-1", "g", "1", 600, IDS), Chatty())
    d = gw.draft(1, demo.STAFF, "hello")
    assert len(d.flags) == 2
    with pytest.raises(PermissionError):
        d.approve(demo.REVIEWER)
    d.approve(demo.REVIEWER, acknowledge_flags=True)
    assert d.status == "approved" and gw.review_log.entries[-1]["detail"]["flags_acknowledged"] is True


def test_rejected_draft_cannot_be_approved():
    gw, _, _ = make()
    d = gw.draft(1, demo.STAFF, "hello")
    d.reject(demo.REVIEWER, "wrong tone")
    with pytest.raises(PermissionError):
        d.approve("someone.else@example.test")


def test_failed_model_call_is_a_refusal_that_keeps_the_reservation_and_leaks_nothing():
    class Boom(MockBedrock):
        def converse(self, **kw):
            raise RuntimeError("secret prompt text 4471902238")
    models, _ = load_catalog()
    router = Router(demo.INVENTORY, models, demo.AS_OF, 0.05)
    d = Gateway(router, GatewayConfig("us-east-1", "g", "1", 600, IDS), Boom()).draft(1, demo.STAFF, "hello")
    assert d.outcome == "refuse" and "RuntimeError" in d.reason and "4471902238" not in d.reason
    assert router.spent_total > 0


def test_residual_words_stop_the_call_in_strict_mode_only():
    gw, client, _ = make()
    d = gw.draft(1, demo.STAFF, "I live near Trenton.")
    assert d.outcome == "human" and client.sent == []
    models, _ = load_catalog()
    loose = Gateway(Router(demo.INVENTORY, models, demo.AS_OF, 0.05),
                    GatewayConfig("us-east-1", "g", "1", 600, IDS, strict_residual=False), client)
    assert loose.draft(1, demo.STAFF, "I live near Trenton.").outcome == "draft"


def test_overlong_message_is_refused_before_masking_or_calling():
    gw, client, _ = make()
    d = gw.draft(1, demo.STAFF, "x" * 9000)
    assert d.outcome == "refuse" and client.sent == []


# ---- invocation log
def test_untagged_calls_are_unowned_spend():
    models, _ = load_catalog()
    rec = {"timestamp": "2026-12-16T01:00:00Z", "modelId": "mock.small-v1", "input": {"inputTokenCount": 10},
           "output": {"outputTokenCount": 5}, "requestMetadata": {}}
    (line,) = invocation_log_to_billing([rec], models, IDS, "2026-12")
    assert line.request_id is None


def test_unknown_model_id_is_an_error_not_free():
    models, _ = load_catalog()
    rec = {"timestamp": "2026-12-16T01:00:00Z", "modelId": "other.model", "input": {"inputTokenCount": 1},
           "output": {"outputTokenCount": 1}, "requestMetadata": {}}
    with pytest.raises(ValueError):
        invocation_log_to_billing([rec], models, IDS, "2026-12")


def test_catalog_ids_are_placeholders_until_filled():
    _, ids = load_catalog()
    assert len(ready_for_live(ids)) == 2


# ---- demo output and deploy files
def test_demo_matches_example_file():
    assert demo.EXAMPLE.read_text(encoding="utf-8") == demo.run()
    assert "Private values found in that text: 0." in demo.run()


def test_template_gates():
    t = (ROOT / "deploy/bedrock-governance.yaml").read_text(encoding="utf-8")
    assert "NOT APPLIED" in t
    assert "bedrock:GuardrailIdentifier" in t and "EnableKeyRotation: true" in t and "bedrock-runtime" in t
    assert re.search(r'Action:\s*"?\*"?\s*$', t, re.M) is None
    assert 'Resource: "*"' not in t.split("GatewayRole:")[1]


def test_smoke_script_refuses_without_confirmation(monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("smoke", ROOT / "scripts/bedrock_smoke.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.delenv("BEDROCK_LIVE_OK", raising=False)
    args = ["--cap-usd", "1", "--region", "us-east-1"]
    assert mod.main(args) == 2
    monkeypatch.setenv("BEDROCK_LIVE_OK", "yes")
    assert mod.main(args[:1] + ["50"] + args[2:]) == 2           # cap above 5 dollars
    assert mod.main(args) == 2                                   # no guardrail and no test-only flag


def test_no_guardrail_test_mode_is_labelled_and_sends_no_guardrail_config():
    models, _ = load_catalog()
    client = MockBedrock()
    cfg = GatewayConfig("us-east-1", "", "", 600, IDS, no_guardrail_test_only=True)
    d = Gateway(Router(demo.INVENTORY, models, demo.AS_OF, 0.05), cfg, client).draft(1, demo.STAFF, "hello")
    assert d.outcome == "draft" and d.flags[0].startswith("NO GUARDRAIL, TEST ONLY")
    assert "guardrailConfig" not in client.sent[0]
    with pytest.raises(PermissionError):
        d.approve(demo.REVIEWER)  # the label must be acknowledged


def test_placeholder_model_ids_stop_a_call():
    models, ids = load_catalog()
    cfg = GatewayConfig("us-east-1", "g", "1", 600, ids)  # the synthetic catalog's ids are placeholders
    d = Gateway(Router(demo.INVENTORY, models, demo.AS_OF, 0.05), cfg, MockBedrock()).draft(1, demo.STAFF, "hello")
    assert d.outcome == "refuse" and "placeholder" in d.reason


def test_live_catalog_is_dated_and_has_real_looking_ids():
    import json
    raw = json.loads((ROOT / "workbench/data/bedrock/models-live.json").read_text())
    assert raw["price_checked_on"] and all(m["bedrock_model_id"].startswith("us.anthropic.") for m in raw["models"])


def test_batch_runs_finite_and_stops_at_the_cap(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("smoke2", ROOT / "scripts/bedrock_smoke.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    res = mod.run_batch(MockBedrock(), cap_usd=0.0002, calls=12, timeout_s=30, region="us-east-1")
    assert len(res["rows"]) <= 12 and res["stopped_because"] == "dollar cap reached"
    assert res["guardrail"].startswith("NONE") and res["router_total_usd"] <= 0.0002 + 1e-9
    full = mod.run_batch(MockBedrock(), cap_usd=2.0, calls=12, timeout_s=30, region="us-east-1")
    assert len(full["rows"]) == 12 and full["review_log_ok"]
    assert any(r["outcome"] == "human" for r in full["rows"])  # the Trenton message never reaches the model
