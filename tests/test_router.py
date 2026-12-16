import json
from datetime import date
from pathlib import Path

import pytest

from workbench import aicost
from workbench.aicost import UseCase
from workbench.aicost_sample import build_sample_store
from workbench.router import GENESIS, Request, Router, load_models, run_demo

ROOT = Path(__file__).resolve().parent.parent
AS_OF = date(2026, 12, 1)


@pytest.fixture(scope="module")
def inventory(tmp_path_factory):
    return aicost.inventory_from_store(build_sample_store(str(tmp_path_factory.mktemp("db") / "s.db")))


@pytest.fixture
def ids(inventory):
    return {u.name: u.id for u in inventory.values()}


def make(inventory, models=None, budget=500.0, caps=None):
    return Router(inventory, models or load_models(), AS_OF, budget, caps or {})


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, name):
        self.calls.append(name)
        return f"reply from {name}"


def test_high_tier_with_no_model_over_the_bar_makes_no_call(inventory, ids):
    models = [m for m in load_models() if m.name != "cloud-large"]  # the only model approved for High
    spy = Spy()
    d, result = make(inventory, models).handle(Request(ids["SupportAssist"], 1000, 200), spy)
    assert d.outcome == "human" and d.tier == "High"
    assert spy.calls == [] and result is None
    assert ("cloud-mid", "not approved for High tier") in d.excluded


def test_high_tier_uses_only_models_approved_for_high(inventory, ids):
    d = make(inventory).decide(Request(ids["SupportAssist"], 1000, 200))
    assert d.outcome == "route" and d.model == "cloud-large"
    assert dict(d.excluded)["cloud-unvetted"] == "not approved for High tier"  # scores 88, still not allowed


def test_cheapest_model_that_clears_the_bar_wins(inventory, ids):
    d = make(inventory).decide(Request(ids["Clearpath Notes"], 6000, 800))
    assert d.tier == "Medium" and d.model == "cloud-mid"  # cloud-small is cheaper but scores 68 < 75
    d = make(inventory).decide(Request(ids["CodeHelper"], 4000, 1000))
    assert d.model == "local-small"


def test_a_request_can_raise_the_bar_but_not_lower_it(inventory, ids):
    r = make(inventory)
    assert r.decide(Request(ids["Clearpath Notes"], 100, 100, 10)).bar == 75
    d = r.decide(Request(ids["CodeHelper"], 1000, 100, 85))
    assert d.bar == 85 and d.model in {"cloud-unvetted", "cloud-mid", "cloud-large"}
    assert r.decide(Request(ids["SupportAssist"], 100, 100, 97)).outcome == "human"


def test_unknown_rejected_and_pending_use_cases_are_refused(inventory, ids):
    spy = Spy()
    r = make(inventory)
    assert r.handle(Request(999, 10, 10), spy)[0].outcome == "refuse"
    assert r.handle(Request(ids["Scout"], 10, 10), spy)[0].outcome == "refuse"
    pending = dict(inventory)
    pending[50] = UseCase(50, "Pending", "o@example.test", "v", "Low", "assessed", None)
    d = make(pending).handle(Request(50, 10, 10), spy)[0]
    assert d.outcome == "refuse" and "not approved" in d.reason
    assert spy.calls == []


def test_overdue_review_goes_to_a_person(inventory, ids):
    spy = Spy()
    d, _ = make(inventory).handle(Request(ids["DraftDesk"], 100, 100), spy)
    assert d.outcome == "human" and "2026-10-20" in d.reason and spy.calls == []


def test_budget_caps_refuse_and_cannot_be_exceeded(inventory, ids):
    spy = Spy()
    r = make(inventory, budget=0.015)
    req = Request(ids["Clearpath Notes"], 6000, 800)  # about $0.0092 each
    assert r.handle(req, spy)[0].outcome == "route"
    d, _ = r.handle(req, spy)
    assert d.outcome == "refuse" and "budget" in d.reason
    assert len(spy.calls) == 1 and r.spent_total <= 0.015
    capped = make(inventory, caps={ids["Clearpath Notes"]: 0.01})
    assert capped.handle(req, spy)[0].outcome == "route"
    assert "cap" in capped.handle(req, spy)[0].reason


def test_a_fault_in_the_rules_fails_closed(inventory, ids):
    class Broken(dict):
        def get(self, *a):
            raise RuntimeError("boom")
    spy = Spy()
    d, _ = make(Broken()).handle(Request(ids["CodeHelper"], 10, 10), spy)
    assert d.outcome == "refuse" and "fault" in d.reason and spy.calls == []


def test_negative_token_counts_are_refused(inventory, ids):
    assert make(inventory).decide(Request(ids["CodeHelper"], -5, 10)).outcome == "refuse"


def test_every_decision_is_logged_and_the_chain_detects_edits(inventory, ids):
    r = make(inventory)
    for name in ("CodeHelper", "SupportAssist", "Scout"):
        r.handle(Request(ids[name], 100, 100), Spy())
    assert len(r.log.entries) == 3 and r.log.entries[0]["prev"] == GENESIS and r.log.verify()
    r.log.entries[1]["reason"] = "edited"
    assert not r.log.verify()


def test_log_holds_no_prompt_text_only_counts_and_reasons(inventory, ids):
    r = make(inventory)
    r.handle(Request(ids["CodeHelper"], 100, 100), lambda name: "SECRET reply text")
    assert "SECRET" not in r.log.to_jsonl()
    assert set(json.loads(r.log.to_jsonl().splitlines()[0])) == {
        "seq", "date", "use_case_id", "tier", "outcome", "model", "est_cost_usd", "bar", "reason", "excluded", "prev", "hash"}


def test_catalog_validation(tmp_path):
    p = tmp_path / "m.json"
    base = {"name": "a", "input_per_mtok": 1, "output_per_mtok": 1, "quality": 50, "approved_tiers": ["Low"]}
    for bad in [{**base, "approved_tiers": ["Huge"]}, {**base, "quality": 101}, {**base, "input_per_mtok": -1}]:
        p.write_text(json.dumps({"models": [bad]}))
        with pytest.raises(ValueError):
            load_models(p)
    p.write_text(json.dumps({"models": [base, base]}))
    with pytest.raises(ValueError):
        load_models(p)


def test_demo_matches_committed_example_and_calls_only_routed(inventory):
    text, router = run_demo(inventory, load_models(), AS_OF)
    assert text + "\n" == (ROOT / "examples/aicost/router-demo.md").read_text()
    assert router.log.verify()
    assert "HUMAN and REFUSE rows made no call" in text
