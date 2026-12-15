import csv
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from workbench import aicost
from workbench.aicost import BillingLine, ValueClaim, UseCase
from workbench.aicost_sample import build_sample_store

ROOT = Path(__file__).resolve().parent.parent
AS_OF = date(2026, 12, 1)


@pytest.fixture(scope="module")
def inventory(tmp_path_factory):
    store = build_sample_store(str(tmp_path_factory.mktemp("db") / "s.db"))
    return aicost.inventory_from_store(store)


@pytest.fixture(scope="module")
def lines():
    return aicost.month_lines(aicost.load_billing(), "2026-11")


def line(i, rid, cost, team="x"):
    return BillingLine(f"T{i}", "2026-11", rid, team, "m", 1, 1, 1, cost)


def uc(i, state="approved", tier="Medium", due="2027-01-01"):
    return UseCase(i, f"tool{i}", "o@example.test", "v", tier, state, due)


def test_sample_inventory_comes_from_the_workbench_rules(inventory):
    by_name = {u.name: u for u in inventory.values()}
    assert by_name["SupportAssist"].tier == "High"
    assert by_name["Scout"].state == "rejected"
    assert by_name["TicketTagger"].tier == "Low"
    assert by_name["DraftDesk"].review_due == "2026-10-20"


def test_spend_splits_three_ways_and_adds_up(lines, inventory):
    split = aicost.split_spend(lines, inventory)
    assert split["governed"] + split["unapproved"] + split["unowned"] == pytest.approx(sum(l.cost_usd for l in lines))
    assert split["unapproved"] == pytest.approx(230.0)  # Scout, rejected, still billing
    assert split["unowned"] == pytest.approx(192.98)  # no tag, or tag 99 which is not in the inventory


def test_unknown_tag_counts_as_unowned_not_governed():
    inv = {1: uc(1)}
    assert aicost.classify(line(1, 99, 5), inv) == "unowned"
    assert aicost.classify(line(2, None, 5), inv) == "unowned"
    assert aicost.classify(line(3, 1, 5), inv) == "governed"
    assert aicost.classify(line(4, 1, 5), {1: uc(1, "submitted")}) == "unapproved"
    assert aicost.classify(line(5, 1, 5), {1: uc(1, "rejected")}) == "unapproved"


def test_missing_values_are_none_never_zero(lines, inventory):
    rows = {r["name"]: r for r in aicost.per_use_case(lines, inventory, aicost.load_claims())}
    assert rows["DraftDesk"]["measured"] is None
    assert rows["DraftDesk"]["realisation"] is None
    assert rows["DraftDesk"]["return_on_cost"] is None
    assert rows["SupportAssist"]["realisation"] == pytest.approx(0.5)
    # a use case with a claim but no billing line still shows, with a real zero cost
    assert rows["TicketTagger"]["cost"] == 0.0 and rows["TicketTagger"]["cost_per_outcome"] == 0.0


def test_cost_per_outcome_needs_outcomes():
    inv = {1: uc(1)}
    claims = [ValueClaim(1, "things", 0, 10.0, None, "")]
    row = aicost.per_use_case([line(1, 1, 10)], inv, claims)[0]
    assert row["cost_per_outcome"] is None


def test_kris_on_the_sample(lines, inventory):
    k = {x.key: x for x in aicost.compute_kris(lines, inventory, aicost.load_claims(), AS_OF)}
    assert k["unowned_spend"].status == "amber"
    assert k["unapproved_spend"].status == "red"
    assert k["overdue_review_spend"].status == "red"
    assert k["overdue_review_spend"].value == pytest.approx(1397.5 / sum(l.cost_usd for l in lines))
    assert k["unmeasured_claims"].status == "amber"
    assert k["claim_realisation"].status == "amber"
    assert "3 of 6" in k["claim_realisation"].basis


def test_overdue_depends_on_the_report_date(lines, inventory):
    early = {x.key: x for x in aicost.compute_kris(lines, inventory, aicost.load_claims(), date(2026, 10, 1))}
    assert early["overdue_review_spend"].value == 0.0 and early["overdue_review_spend"].status == "green"


def test_kri_with_nothing_to_measure_is_not_computed():
    k = {x.key: x for x in aicost.compute_kris([line(1, 1, 5)], {1: uc(1)}, [], AS_OF)}
    assert k["claim_realisation"].value is None and k["claim_realisation"].status == "n/a"
    assert k["unmeasured_claims"].status == "n/a"


def test_report_matches_committed_example():
    out = subprocess.run([sys.executable, "-m", "workbench.aicost", "report"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out == (ROOT / "examples/aicost/executive-report-2026-11.md").read_text()


def test_report_says_synthetic_and_names_its_basis():
    text = (ROOT / "examples/aicost/executive-report-2026-11.md").read_text()
    assert "synthetic" in text.lower() and "Rests on" in text and "not measured" in text


def test_loader_rejects_bad_numbers_and_duplicates(tmp_path):
    head = "line_id,month,request_id,team_tag,model,requests,input_tokens,output_tokens,cost_usd\n"
    for body in ["L1,2026-11,,t,m,1,1,1,-5\n", "L1,2026-11,,t,m,1,1,1,abc\n", "L1,2026-11,,t,m,1,1,1,nan\n",
                 "L1,2026-11,,t,m,1,1,1,1\nL1,2026-11,,t,m,1,1,1,1\n"]:
        p = tmp_path / "b.csv"
        p.write_text(head + body)
        with pytest.raises(ValueError):
            aicost.load_billing(p)
    p = tmp_path / "c.csv"
    p.write_text("request_id,outcome_label,outcomes,claimed_value_usd,measured_value_usd,measured_basis\n"
                 "1,a,1,1,,\n1,b,1,1,,\n")
    with pytest.raises(ValueError):
        aicost.load_claims(p)


def test_unknown_month_is_an_error(lines):
    with pytest.raises(ValueError):
        aicost.month_lines(lines, "2030-01")


def test_billing_costs_match_the_synthetic_catalog():
    import json
    price = {m["name"]: m for m in json.loads((ROOT / "workbench/data/aicost/models.json").read_text())["models"]}
    for l in aicost.load_billing():
        m = price[l.model]
        expected = l.input_tokens / 1e6 * m["input_per_mtok"] + l.output_tokens / 1e6 * m["output_per_mtok"]
        assert l.cost_usd == pytest.approx(expected, abs=0.01), l.line_id


def test_sample_files_are_labelled_synthetic():
    import json
    assert json.loads((ROOT / "workbench/data/aicost/models.json").read_text())["label"].startswith("SYNTHETIC")
    doc = (ROOT / "docs/ai-cost-and-routing.md").read_text()
    assert "synthetic" in doc.lower() and "## Known limits" in doc
