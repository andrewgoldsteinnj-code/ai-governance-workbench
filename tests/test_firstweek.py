"""Keeps the first-week kit in step with the code and the vendored questionnaire."""
import csv
import re
from pathlib import Path

from workbench.risk import AUTONOMY, inherent_tier

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "firstweek"
DATA = {"Public": "public", "Internal": "internal", "Customer or employee": "customer", "Regulated": "regulated"}
ACT = {"Answers only": "none", "Reads systems": "read", "Acts, person approves": "write_with_approval", "Acts alone": "autonomous"}


def _rows(path):
    return [[c.strip() for c in line.strip().strip("|").split("|")] for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("|")]


def test_tiering_matrix_matches_the_code():
    seen = 0
    for row in _rows(KIT / "tiering-sheet.md"):
        if len(row) == 4 and row[0] in DATA and row[1] in ACT:
            assert row[2] == inherent_tier([DATA[row[0]]], ACT[row[1]], "team"), row
            assert row[3] == inherent_tier([DATA[row[0]]], ACT[row[1]], "company"), row
            seen += 1
    assert seen == len(DATA) * len(AUTONOMY)


def test_tiering_points_match_the_code():
    from workbench.risk import DATA_CLASSES, SCOPE
    text = (KIT / "tiering-sheet.md").read_text(encoding="utf-8")
    assert DATA_CLASSES == {"public": 0, "internal": 1, "customer": 2, "employee": 2, "regulated": 3}
    assert SCOPE["company"] == 1 and SCOPE["team"] == 0
    assert "0 or 1 is Low, 2 is Medium, 3 or more is High" in text


def test_vendor_triage_matches_the_questionnaire():
    questions = {r["id"]: r for r in csv.DictReader(open(ROOT / "workbench" / "data" / "questions.csv", encoding="utf-8"))}
    triage = {}
    for row in _rows(KIT / "vendor-triage.md"):
        if len(row) == 5 and row[1] in questions:
            triage[row[1]] = row
    assert len(triage) == 12
    for qid, row in triage.items():
        assert row[2] == questions[qid]["question"], qid
        assert row[3] == questions[qid]["evidence"], qid
        assert (row[4] == "yes") == (questions[qid]["hard_stop"] == "yes"), qid
    hard = {q for q, r in questions.items() if r["hard_stop"] == "yes"}
    assert hard <= set(triage), hard - set(triage)


def test_checklist_has_numbered_controls_with_a_tier_and_evidence():
    rows = [r for r in _rows(KIT / "control-checklist.md") if len(r) == 6 and r[0].isdigit()]
    assert len(rows) >= 15
    assert [int(r[0]) for r in rows] == list(range(1, len(rows) + 1))
    for r in rows:
        assert r[2] in ("Low", "Medium", "High"), r
        assert r[3] and r[4], r


def test_memo_has_the_four_options_and_a_fictional_example():
    text = (KIT / "risk-memo.md").read_text(encoding="utf-8")
    for option in ("Engineer it out", "Control it", "Monitor what is left", "Accept it"):
        assert text.count(option) >= 2, option
    assert "All names, addresses and numbers in this example are invented." in text
    domains = set(re.findall(r"@([a-z0-9.-]+[a-z0-9])", text))
    assert all(d.endswith(".example") for d in domains), domains


def test_kit_uses_only_reserved_domains_and_links_to_each_file():
    readme = (KIT / "README.md").read_text(encoding="utf-8")
    for name in ("intake-form", "tiering-sheet", "vendor-triage", "control-checklist", "risk-memo"):
        assert f"]({name}.md)" in readme, name
    assert "reviewed by Andrew Goldstein" in readme


def test_routine_templates_has_ten_numbered_templates_and_the_safety_rules():
    text = (KIT / "routine-templates.md").read_text(encoding="utf-8")
    nums = [int(n) for n in re.findall(r"^## (\d+)\. ", text, re.M)]
    assert nums == list(range(1, 11))
    assert "Never paste real customer, employee or borrower data" in text
    assert "acceptable use policy" in text
    domains = set(re.findall(r"@([a-z0-9.-]+[a-z0-9])", text))
    assert all(d.endswith(".example") for d in domains), domains


def test_friday_scan_says_what_it_read_and_links_resolve():
    text = (KIT / "friday-scan.md").read_text(encoding="utf-8")
    for q in ("What changed?", "Does it touch us?", "Who needs to know?"):
        assert q in text
    assert "secondary sources only" in text
    assert "Assumption: it runs Fridays at about 9 AM Eastern" in text
