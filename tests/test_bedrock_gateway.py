import re
from pathlib import Path

import pytest

from workbench import bedrock_demo as demo
from workbench.bedrock_gateway import (Gateway, GatewayConfig, MockBedrock, invocation_log_to_billing, load_catalog,
                                       mask_pii, ready_for_live, unmask)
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


def test_same_value_gets_same_token():
    masked, m = mask_pii("Dana Whitfield wrote. dana whitfield again.", ["Dana Whitfield"])
    assert masked.count("[NAME_1]") == 2 and len(m) == 1


def test_masking_does_not_find_a_name_it_was_not_given():
    masked, _ = mask_pii("Hello, I am Priya Raman.")
    assert "Priya Raman" in masked  # known limit, stated in the README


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
    args = ["--cap-usd", "1", "--region", "us-east-1", "--guardrail-id", "g", "--guardrail-version", "1",
            "--small-model-id", "a", "--large-model-id", "b"]
    assert mod.main(args) == 2
    monkeypatch.setenv("BEDROCK_LIVE_OK", "yes")
    assert mod.main(args[:1] + ["50"] + args[2:]) == 2           # cap above 5 dollars
    assert mod.main(args) == 2                                   # prices not dated
    assert "price_checked_on" in capsys.readouterr().out
