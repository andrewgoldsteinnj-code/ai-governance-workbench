# Vendored from andrewgoldsteinnj-code/ai-vendor-risk@775d059. Do not edit here; change it there and copy it over again.
"""Score a vendor's answers to the AI vendor risk questionnaire.

Usage:
    python vendor_risk.py questionnaire/questions.csv examples/scout-answers.csv --vendor "Scout platform"

Answers: yes, partial, no, unknown, na. Unknown scores like no: an unanswered
question is a gap. A missing row counts as unknown. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass

POINTS = {"yes": 0, "partial": 1, "no": 2, "unknown": 2}
VALID_ANSWERS = set(POINTS) | {"na"}
# Tier cut points on the weighted risk percentage (DECISIONS D3).
TIERS = ((20.0, "Low"), (40.0, "Medium"))
HIGH = "High"


@dataclass(frozen=True)
class Question:
    id: str
    area: str
    question: str
    weight: int
    hard_stop: bool
    nist_ai_rmf: str
    iso_42001: str


@dataclass(frozen=True)
class Result:
    risk_pct: float
    tier: str
    hard_stops: list
    gaps: list
    by_area: dict


def load_questions(path: str) -> list[Question]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    questions, seen = [], set()
    for r in rows:
        if r["id"] in seen:
            raise ValueError(f"duplicate question id {r['id']}")
        seen.add(r["id"])
        weight = int(r["weight"])
        if weight not in (1, 2, 3):
            raise ValueError(f"{r['id']}: weight must be 1, 2 or 3")
        if r["hard_stop"] not in ("yes", "no"):
            raise ValueError(f"{r['id']}: hard_stop must be yes or no")
        questions.append(Question(r["id"], r["area"], r["question"], weight,
                                  r["hard_stop"] == "yes", r["nist_ai_rmf"], r["iso_42001_annex_a"]))
    return questions


def load_answers(path: str, questions: list[Question]) -> dict[str, tuple[str, str]]:
    known = {q.id for q in questions}
    answers = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            qid, ans = r["id"].strip(), r["answer"].strip().lower()
            if qid not in known:
                raise ValueError(f"answer for unknown question {qid}")
            if ans not in VALID_ANSWERS:
                raise ValueError(f"{qid}: answer must be one of {sorted(VALID_ANSWERS)}")
            answers[qid] = (ans, (r.get("note") or "").strip())
    return answers


def score(questions: list[Question], answers: dict[str, tuple[str, str]]) -> Result:
    got = maxi = 0
    hard_stops, gaps = [], []
    by_area: dict[str, list[int]] = {}
    for q in questions:
        ans, note = answers.get(q.id, ("unknown", "No answer given"))
        if ans == "na":
            continue
        pts = POINTS[ans]
        got += pts * q.weight
        maxi += 2 * q.weight
        area = by_area.setdefault(q.area, [0, 0])
        area[0] += pts * q.weight
        area[1] += 2 * q.weight
        if pts:
            gaps.append((q, ans, note))
        # A hard stop fires on anything short of a full yes.
        if q.hard_stop and ans != "yes":
            hard_stops.append((q, ans, note))
    risk = round(100 * got / maxi, 1) if maxi else 0.0
    tier = next((name for cut, name in TIERS if risk < cut), HIGH)
    if hard_stops:
        tier = HIGH
    gaps.sort(key=lambda g: (-g[0].weight * POINTS[g[1]], g[0].id))
    pct = {a: round(100 * v[0] / v[1], 1) for a, v in by_area.items()}
    return Result(risk, tier, hard_stops, gaps, pct)


def report(result: Result, vendor: str) -> str:
    lines = [f"# AI vendor risk report: {vendor}", "",
             f"**Tier:** {result.tier}{' (hard stop)' if result.hard_stops else ''}  ",
             f"**Weighted risk:** {result.risk_pct}% (0 is best)", ""]
    if result.hard_stops:
        lines += ["## Hard stops", "Each must be fixed or formally accepted before approval.", "",
                  "| ID | Question | Answer | Note |", "|---|---|---|---|"]
        lines += [f"| {q.id} | {q.question} | {a} | {n} |" for q, a, n in result.hard_stops]
        lines.append("")
    lines += ["## Risk by area", "", "| Area | Risk % |", "|---|---|"]
    lines += [f"| {a} | {p} |" for a, p in result.by_area.items()]
    lines += ["", "## Gaps, biggest first", "",
              "| ID | Weight | Answer | NIST AI RMF | ISO/IEC 42001 | Note |", "|---|---|---|---|---|---|"]
    lines += [f"| {q.id} | {q.weight} | {a} | {q.nist_ai_rmf} | {q.iso_42001} | {n} |" for q, a, n in result.gaps]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("questions")
    p.add_argument("answers")
    p.add_argument("--vendor", default="Unnamed vendor")
    args = p.parse_args(argv)
    try:
        qs = load_questions(args.questions)
        res = score(qs, load_answers(args.answers, qs))
    except (ValueError, KeyError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(report(res, args.vendor))
    return 0


if __name__ == "__main__":
    sys.exit(main())
