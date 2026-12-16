"""The in-browser workbench (web/) matches the Python app's rules.

web/engine.js is a port of workbench/risk.py, the scorer, the intake, assess and decide rules
in core.py, and the audit chain in store.py, so it can drift. These tests drive the real
Workbench (with a real SQLite store) and the JavaScript through the same scripted sessions:
a few hundred random ones that mix valid and invalid forms, every user role, wrong order
steps, month-end dates and non-ASCII text. They compare each refusal message and status, every
request field and every audit row including its hash, and what happens when a log row is
edited. They fail on any difference. Needs node (v18 or later).
"""
import json
import random
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from workbench import risk, vendor_risk
from workbench.core import PolicyError, Workbench
from workbench.store import Store

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = ROOT / "workbench" / "data"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

REQUESTER = "dana.requester@example.test"
RILEY = "riley.reviewer@example.test"
SAM = "sam.reviewer@example.test"
OTHER = "alex.other@example.test"
ODD = "Zoë Ünï@example.test"
USERS = [REQUESTER, REQUESTER, RILEY, RILEY, SAM, OTHER, ODD]
REVIEWERS = [RILEY, SAM]
QUESTIONS = vendor_risk.load_questions(str(DATA / "questions.csv"))
QIDS = [q.id for q in QUESTIONS]
EXAMPLES = {}
for _name in ("scout", "clearpath"):
    import csv
    with open(DATA / "examples" / f"{_name}-answers.csv", newline="", encoding="utf-8") as _f:
        EXAMPLES[_name] = {r["id"]: [r["answer"], r["note"]] for r in csv.DictReader(_f)}

NAMES = ["Scout", "Clearpath Notes", "Café Writer ✓", "Emoji Bot \U0001F600", "  spaced   out  ", "", "x" * 101, "Tab\tTool", "Bell\x07Tool"]
USE_CASES = ["Summarizes internal meetings for the team.", "short", "", "Reads files\nand drafts emails for customers.", "y" * 1001,
             "  padded use case with spaces  ", "Uses an emoji \U0001F600 and an accent é in text."]
STARTS = ["2026-12-16T10:00:00", "2026-08-31T09:00:00", "2026-12-31T23:30:00", "2027-08-31T00:00:00", "2027-02-28T12:00:00", "2027-09-30T18:00:00"]


def intake_form(rng):
    form = {
        "tool_name": rng.choice(NAMES[:5] + NAMES[:5] + NAMES[5:]),
        "vendor": rng.choice(["Scout AI Ltd (fictional)", "Clearpath (fictional)", "Acme", "Café Corp", "", "z" * 101]),
        "use_case": rng.choice(USE_CASES[:1] + USE_CASES[3:4] + USE_CASES[5:] + USE_CASES[:7]),
        "data_classes": rng.sample(list(risk.DATA_CLASSES), rng.randint(0, 3)) if rng.random() < 0.93 else ["secret"],
        "autonomy": rng.choice(list(risk.AUTONOMY) + ["bogus"] * (rng.random() < 0.06)),
        "scope": rng.choice(list(risk.SCOPE) + ["bogus"] * (rng.random() < 0.06)),
    }
    if rng.random() < 0.05:
        form["data_classes"] = rng.choice(list(risk.DATA_CLASSES))  # a bare string, as a browser sends one box
    if rng.random() < 0.05:
        del form[rng.choice(["tool_name", "vendor", "use_case", "autonomy", "scope"])]
    return form


def answer_form(rng):
    profile = rng.choice(["yes", "scout", "clearpath", "random", "random", "na", "partial_mix"])
    form = {}
    for q in QUESTIONS:
        if profile == "yes":
            a, n = "yes", ""
        elif profile in ("scout", "clearpath"):
            a, n = EXAMPLES[profile][q.id]
        elif profile == "na":
            a, n = rng.choice(["na", "na", "yes", "na"]), ""
        elif profile == "partial_mix":
            a, n = rng.choice(["yes", "partial"]), ""
        else:
            a, n = rng.choice(["yes", "partial", "no", "unknown", "na", "YES ", " No"]), rng.choice(["", "ok", "  two   spaces ", "café ✓", "n" * 301])
        form[f"a_{q.id}"] = a
        form[f"n_{q.id}"] = n
    roll = rng.random()
    if roll < 0.04:
        form[f"a_{rng.choice(QIDS)}"] = "maybe"
    elif roll < 0.08:
        del form[f"a_{rng.choice(QIDS)}"]
    return form


NOTES = ["Approved if the vendor adds change notice.", "short", "  lots   of   space   in this note  ", "Rejected: no tool call logs, and a café ✓.", "q" * 1001, ""]
ACCEPTANCES = ["", "I accept the risk for six months while the vendor fixes this.", "too short", "a" * 1001]


def make_scenario(rng, n_steps):
    start = datetime.fromisoformat(rng.choice(STARTS)).replace(tzinfo=timezone.utc)
    steps, t = [], start
    for _ in range(n_steps):
        t += timedelta(minutes=rng.randint(1, 600))
        op = rng.choices(["submit", "assess", "decide"], [3, 4, 5])[0]
        step = {"op": op, "user": rng.choice(USERS), "at": t.strftime("%Y-%m-%dT%H:%M:%SZ")}
        if op == "submit":
            step["form"] = intake_form(rng)
        else:
            step["rid"] = rng.choice([1, 1, 2, 2, 3, 4, 99])
            if op == "assess":
                step["form"] = answer_form(rng)
            else:
                step.update(decision=rng.choice(["approve", "conditional", "reject", "approve", "maybe"]),
                            note=rng.choice(NOTES), risk_acceptance=rng.choice(ACCEPTANCES))
        steps.append(step)
    return {"reviewers": REVIEWERS, "second": rng.random() < 0.7, "steps": steps}


def smooth_scenario(second=True, strong=False):
    """A session that gets through: intake, assessment, decision, so later steps have something to act on."""
    t = datetime(2026, 8, 31, 9, 0, tzinfo=timezone.utc)
    form = {"tool_name": "Clearpath Notes", "vendor": "Clearpath (fictional)", "use_case": "Summarizes internal meetings.",
            "data_classes": ["internal"], "autonomy": "read", "scope": "department"}
    profile = {q.id: ["yes", ""] for q in QUESTIONS} if strong else EXAMPLES["clearpath"]
    answers = {}
    for qid, (a, n) in profile.items():
        answers[f"a_{qid}"], answers[f"n_{qid}"] = a, n
    steps = [
        {"op": "submit", "user": REQUESTER, "form": form},
        {"op": "decide", "user": RILEY, "rid": 1, "decision": "approve", "note": "Looks fine to me.", "risk_acceptance": ""},
        {"op": "assess", "user": REQUESTER, "rid": 1, "form": answers},
        {"op": "assess", "user": OTHER, "rid": 1, "form": answers},
        {"op": "assess", "user": RILEY, "rid": 1, "form": answers},
        {"op": "decide", "user": REQUESTER, "rid": 1, "decision": "approve", "note": "Approving my own request.", "risk_acceptance": ""},
        {"op": "decide", "user": RILEY, "rid": 1, "decision": "conditional", "note": "Approved with conditions on retention.", "risk_acceptance": "I accept the risk of the open hard stops for six months."},
        {"op": "decide", "user": SAM, "rid": 1, "decision": "reject", "note": "Already decided, trying again.", "risk_acceptance": ""},
    ]
    for i, s in enumerate(steps):
        s["at"] = (t + timedelta(minutes=i * 7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"reviewers": REVIEWERS, "second": second, "steps": steps}


def high_tier_scenario(second):
    """A High tier request assessed by one reviewer, then approved by the same or a different one."""
    t = datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc)
    form = {"tool_name": "Scout", "vendor": "Scout AI Ltd (fictional)", "use_case": "Reads files and sends emails for customers.",
            "data_classes": ["internal", "customer"], "autonomy": "autonomous", "scope": "department"}
    answers = {}
    for qid, (a, n) in EXAMPLES["scout"].items():
        answers[f"a_{qid}"], answers[f"n_{qid}"] = a, n
    accept = "I accept the risk of the hard stops for six months, with a retest."
    steps = [
        {"op": "submit", "user": REQUESTER, "form": form},
        {"op": "assess", "user": RILEY, "rid": 1, "form": answers},
        {"op": "decide", "user": RILEY, "rid": 1, "decision": "approve", "note": "Approving what I assessed.", "risk_acceptance": accept},
        {"op": "decide", "user": SAM, "rid": 1, "decision": "approve", "note": "A second reviewer approves it.", "risk_acceptance": "no"},
        {"op": "decide", "user": SAM, "rid": 1, "decision": "approve", "note": "A second reviewer approves it.", "risk_acceptance": accept},
    ]
    for i, s in enumerate(steps):
        s["at"] = (t + timedelta(minutes=i * 3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"reviewers": REVIEWERS, "second": second, "steps": steps}


def reject_scenario():
    """Scout is assessed and rejected, which needs no risk acceptance."""
    scn = high_tier_scenario(True)
    scn["steps"] = scn["steps"][:2] + [
        {"op": "decide", "user": RILEY, "rid": 1, "decision": "reject", "note": "Four hard stops, rejected.", "risk_acceptance": "",
         "at": "2027-01-01T08:06:00Z"}]
    return scn


def run_python(scn, db):
    state = {"now": None}
    store = Store(str(db), clock=lambda: state["now"])
    wb = Workbench(store, set(scn["reviewers"]), second_reviewer_for_high=scn["second"])
    results = []
    for step in scn["steps"]:
        state["now"] = datetime.fromisoformat(step["at"].replace("Z", "+00:00"))
        try:
            if step["op"] == "submit":
                wb.submit(step["user"], step["form"])
            elif step["op"] == "assess":
                wb.assess(step["user"], step["rid"], step["form"])
            else:
                wb.decide(step["user"], step["rid"], step["decision"], step["note"], step["risk_acceptance"])
            results.append({"ok": True})
        except PolicyError as e:
            results.append({"error": str(e), "status": e.status})
    fields = ("id created_at requester tool_name vendor use_case data_classes autonomy scope inherent_tier state final_tier "
              "answers vendor_risk_pct vendor_tier hard_stops assessed_by decision_by decision_note risk_acceptance review_due").split()
    requests = [{f: r[f] for f in fields} for r in reversed(store.list_requests())]
    audit = [{k: r[k] for k in ("id", "ts", "actor", "action", "request_id", "detail", "prev_hash", "hash")} for r in reversed(store.audit_rows())]
    out = dict(scn, results=results, requests=requests, audit=audit, tampers=[])
    rng = random.Random(len(audit) * 7 + len(requests))
    if audit:
        for field, value in (("actor", "someone.else@example.test"), ("detail", "{}"), ("hash", "0" * 64), ("prev_hash", "f" * 64), ("action", "request.approved")):
            row = rng.choice(audit)
            import sqlite3
            conn = sqlite3.connect(str(db))
            conn.execute(f"UPDATE audit SET {field} = ? WHERE id = ?", (value, row["id"]))
            conn.commit()
            conn.close()
            ok, bad = store.verify_audit()
            out["tampers"].append({"id": row["id"], "field": field, "value": value, "ok": ok, "bad_id": bad})
            conn = sqlite3.connect(str(db))
            conn.execute(f"UPDATE audit SET {field} = ? WHERE id = ?", (row[field], row["id"]))
            conn.commit()
            conn.close()
    return out


def json_cases(rng):
    pieces = ["a", "café", "✓", "\U0001F600", "\n", "\t", "\x00", "\x1f", "\x7f", "\"", "\\", "/", " ", "<>&", " ", "퟿", "￿"]
    cases = []
    for _ in range(300):
        s = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))
        value = {"b": s, "a": [s, None, True, False, 7, -3], "n": {"z": s, "y": 0}}
        for sort in (True, False):
            for compact in (True, False):
                cases.append({"value": value, "sort": sort, "compact": compact,
                              "expect": json.dumps(value, sort_keys=sort, separators=(",", ":") if compact else None)})
    return cases


def tier_cases():
    import itertools
    cases = []
    classes = list(risk.DATA_CLASSES)
    for n in range(1, len(classes) + 1):
        for combo in itertools.combinations(classes, n):
            for autonomy in risk.AUTONOMY:
                for scope in risk.SCOPE:
                    cases.append({"data": list(combo), "autonomy": autonomy, "scope": scope, "inherent": "Low", "vendor": None,
                                  "expect": [risk.inherent_tier(list(combo), autonomy, scope), risk.combine("Low", None)]})
    for a in risk.TIERS:
        for b in [None, *risk.TIERS]:
            cases.append({"data": ["public"], "autonomy": "none", "scope": "team", "inherent": a, "vendor": b,
                          "expect": [risk.inherent_tier(["public"], "none", "team"), risk.combine(a, b)]})
    return cases


def score_cases(rng):
    cases = []
    for i in range(1500):
        weights_na = rng.choice([0.0, 0.2, 0.9, 1.0])
        yes_bias = rng.choice([0.2, 0.6, 0.95])
        answers = {}
        for q in QUESTIONS:
            if rng.random() < weights_na:
                a = "na"
            elif rng.random() < yes_bias:
                a = "yes"
            else:
                a = rng.choice(["partial", "no", "unknown"])
            answers[q.id] = [a, ""]
        res = vendor_risk.score(QUESTIONS, {k: (v[0], v[1]) for k, v in answers.items()})
        cases.append({"label": f"random {i}", "answers": answers, "expect": {
            "risk_pct": res.risk_pct, "tier": res.tier, "hard_stops": [q.id for q, _, _ in res.hard_stops],
            "gaps": [q.id for q, _, _ in res.gaps], "by_area": res.by_area}})
    return cases


def build_golden(tmp_path, n_random=250):
    rng = random.Random(20261216)
    scenarios = [smooth_scenario(True), smooth_scenario(False, strong=True), high_tier_scenario(True), high_tier_scenario(False), reject_scenario()]
    scenarios += [make_scenario(rng, rng.randint(3, 14)) for _ in range(n_random)]
    done = [run_python(s, tmp_path / f"s{i}.db") for i, s in enumerate(scenarios)]
    return {"json": json_cases(rng), "tiers": tier_cases(), "scores": score_cases(rng), "scenarios": done}


@needs_node
def test_javascript_rules_match_python(tmp_path):
    golden = tmp_path / "golden.json"
    golden.write_text(json.dumps(build_golden(tmp_path)))
    result = subprocess.run([NODE, str(WEB / "parity-check.js"), str(golden)], capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "checks match" in result.stdout


def test_the_sessions_reach_every_outcome(tmp_path):
    g = build_golden(tmp_path, n_random=250)
    errors = {r["error"] for s in g["scenarios"] for r in s["results"] if "error" in r}
    wanted = ["Only reviewers can do that.", "You can't review your own request.", "Request not found.",
              "This request already has a decision.", "Complete the vendor assessment before deciding.",
              "A High tier request needs a different reviewer to approve it than the one who assessed it."]
    for message in wanted:
        assert message in errors, message
    assert any(m.startswith("Approving needs") or "risk acceptance" in m for m in errors)
    assert any(m.startswith("Answer question") for m in errors)
    states = {r["state"] for s in g["scenarios"] for r in s["requests"]}
    assert {"submitted", "assessed", "approved", "conditional", "rejected"} <= states
    actions = {a["action"] for s in g["scenarios"] for a in s["audit"]}
    assert {"denied.not_reviewer", "denied.own_request", "denied.same_reviewer", "request.assessed"} <= actions
    dues = {r["review_due"][5:] for s in g["scenarios"] for r in s["requests"] if r["review_due"]}
    assert any(d.endswith("02-28") or d.endswith("02-29") or d.endswith("-30") for d in dues), "month-end clamping not exercised"
    assert any(not t["ok"] for s in g["scenarios"] for t in s["tampers"])


def test_web_data_is_up_to_date():
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_web_data.py"), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, "web/data.js is out of date: run python scripts/make_web_data.py"


def test_the_page_stays_offline_and_safe():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    assert "default-src 'none'" in csp and "connect-src 'none'" in csp
    assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    for path in WEB.glob("*"):
        if path.suffix not in {".html", ".js", ".css"} or path.name == "parity-check.js":
            continue
        text = path.read_text(encoding="utf-8")
        if path.name != "data.js":  # data.js holds questionnaire text, shown as text and never loaded
            loads = re.sub(r"<a [^>]*>", "", text)
            assert not re.search(r"https?://", loads), f"{path.name} names an outside address"
            for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                           "fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "WebSocket", "document.cookie"):
                assert banned not in text, f"{path.name} uses {banned}"
