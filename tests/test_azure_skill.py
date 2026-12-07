import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "azure-ai-deployment-check" / "SKILL.md"
QUESTIONS = ROOT / "workbench" / "data" / "questions.csv"

WRITE_VERBS = re.compile(
    r"\baz\b[^\n`]*\b(create|update|delete|set|add|remove|regenerate|import|restore|purge|invoke)\b"
    r"|keys\s+list|list-keys|regenerate-key",
    re.IGNORECASE,
)


def _text():
    return SKILL.read_text(encoding="utf-8")


def _questions():
    with open(QUESTIONS, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def test_skill_has_name_and_description():
    head = _text().split("---")[1]
    assert re.search(r"^name: azure-ai-deployment-check$", head, re.M)
    assert re.search(r"^description: .{40,}", head, re.M)


def test_skill_commands_are_read_only():
    commands = [l for l in _text().splitlines() if l.startswith("az ")]
    assert commands, "the skill should list the commands it runs"
    for c in commands:
        assert not WRITE_VERBS.search(c), c


def test_every_question_id_it_cites_exists():
    ids = set(re.findall(r"\b([DMSTLGX][1-5])\b", _text()))
    assert ids, "the skill should cite question IDs"
    assert ids <= set(_questions()), ids - set(_questions())


def test_hard_stops_named_match_the_questionnaire():
    q = _questions()
    real = {i for i, r in q.items() if r["hard_stop"] == "yes"}
    line = next(l for l in _text().splitlines() if "hard stop question" in l)
    named = set(re.findall(r"\b([DMSTLGX][1-5])\b", line))
    assert named == real, (named, real)


def test_says_it_is_not_yet_run_and_names_reviewer():
    t = _text()
    assert "Not yet run against a real AI deployment" in t
    assert "reviewed by Andrew Goldstein" in t
