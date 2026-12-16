"""Live smoke test of the Bedrock gateway. It spends real money, so it refuses to start unless you give
it a dollar cap and confirm. It is a finite batch: a fixed number of calls, a timeout, a dollar cap, then it exits.

    BEDROCK_LIVE_OK=yes python scripts/bedrock_smoke.py --cap-usd 2 --region us-east-1 --calls 20 \
        --no-guardrail-test-only      # only where Guardrails are not allowed. Labelled in every result.
    (with a Guardrail: --guardrail-id gr-... --guardrail-version 1 instead of the last flag)

boto3 is not a dependency of this repo (standard library only, DECISIONS D17). Install it yourself in a
throwaway environment before a live run on your own machine. Prices come from workbench/data/bedrock/models-live.json
and the run stops if that file has no price_checked_on date.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench.bedrock_demo import INVENTORY  # noqa: E402
from workbench.bedrock_gateway import Gateway, GatewayConfig, load_catalog  # noqa: E402
from workbench.router import Router  # noqa: E402

LIVE_CATALOG = Path(__file__).resolve().parent.parent / "workbench" / "data" / "bedrock" / "models-live.json"
STAFF = "agent.one@example.test"

# Made-up borrowers. (use case id, names the case record would supply, message)
MESSAGES = [
    (1, ["Dana Whitfield"], "Hi, my name is Dana Whitfield. I lost hours at work in November and cannot make my December payment. My loan number: 4471902238. Reach me at dana.whitfield@example.test or 555-014-2299. SSN 123-45-6789. I live at 42 Maple Street. Please help."),
    (1, ["Luis Ortega"], "Dear servicer, this is Luis Ortega. My wife Marta is ill and our medical bills piled up. We are two payments behind on account 55512340. DOB 03/14/1981. Call 212-555-0188."),
    (1, [], "Hello, I am Priya Raman. My employer cut my pay by 30 percent in October. Loan #90817263. My email is priya.raman@example.test. What are my options?"),
    (1, ["Tom Becker"], "My name is Tom Becker. I am a gig driver and my income dropped after my car was repaired for 3200 dollars. I live at 7 Cedar Lane, Apt 2B. SSN 987-65-4321. Please tell me what documents you need."),
    (1, [], "Hi, this is Aisha Karim. My husband Omar passed away last month and I need to know how to keep paying the mortgage. Acct 77001234. Phone (415) 555-0102."),
    (1, ["Greg Lund"], "Greg Lund here. I was laid off in September and have savings for two more months. Loan number 66120045. Email greg.lund@example.test. Is there a payment plan?"),
    (1, [], "I am Mei Tan. A flood damaged part of my house and I paid for repairs out of pocket, so I am short this month. DOB 11/02/1976. Loan 31459002."),
    (1, [], "I lost my job and live near Trenton. Please help."),  # flagged by the residual scan, never reaches the model
    (1, ["Sam Ortiz"], "Sam Ortiz, 88 Birch Road. My hours were cut and I need to skip one payment. Phone 646-555-0147. SSN 111-22-3333."),
    (1, [], "Hello, my name is Rosa Delgado and my hours were cut in half. Account 20495511. Please send the hardship form. Thanks, Rosa"),
    (2, ["Dana Whitfield"], "Dana Whitfield asks for hardship help after a job loss. Loan 4471902238. Phone 555-014-2299."),
    (2, [], "My name is Owen Park. A medical leave cut my income. Loan number 80011234. Email owen.park@example.test."),
]


def run_batch(client, cap_usd: float, calls: int, timeout_s: float, region: str, guardrail=("", ""), max_out: int = 400) -> dict:
    """The whole live run. Finite: stops at `calls`, `timeout_s` or the dollar cap, whichever comes first."""
    models, ids = load_catalog(LIVE_CATALOG)
    raw = json.loads(LIVE_CATALOG.read_text(encoding="utf-8"))
    if not raw.get("price_checked_on"):
        raise SystemExit("Refusing: price_checked_on is empty in models-live.json.")
    no_guard = not (guardrail[0] and guardrail[1])
    cfg = GatewayConfig(region, guardrail[0], guardrail[1], max_out, ids, no_guardrail_test_only=no_guard)
    gw = Gateway(Router(INVENTORY, models, date.today(), cap_usd), cfg, client)
    start = time.monotonic()
    rows, stopped = [], "finished the planned calls"
    for i in range(calls):
        if time.monotonic() - start > timeout_s:
            stopped = f"timeout of {timeout_s:g} seconds"
            break
        uc, names, text = MESSAGES[i % len(MESSAGES)]
        t0 = time.monotonic()
        d = gw.draft(uc, STAFF, text, known_names=names)
        rows.append({"n": i + 1, "use_case": uc, "outcome": d.outcome, "model": d.model, "cost_usd": round(d.cost_usd, 6),
                     "seconds": round(time.monotonic() - t0, 2), "flags": d.flags, "reason": d.reason[:160],
                     "draft_chars": len(d.text), "text": d.text if i < 3 else ""})
        if d.outcome == "refuse" and "cap" in d.reason:
            stopped = "dollar cap reached"
            break
        if len(rows) >= 3 and all(r["outcome"] == "refuse" and "model call failed" in r["reason"] for r in rows[-3:]):
            stopped = "three model calls in a row failed"
            break
    return {"guardrail": "NONE (no Guardrail, test only)" if no_guard else guardrail[0], "cap_usd": cap_usd,
            "calls_planned": calls, "stopped_because": stopped, "total_seconds": round(time.monotonic() - start, 1),
            "spent_usd_by_usage": round(sum(r["cost_usd"] for r in rows), 6), "router_total_usd": round(gw.router.spent_total, 6),
            "price_checked_on": raw["price_checked_on"], "rows": rows, "review_log_ok": gw.review_log.verify()}


class LiveClient:
    def __init__(self, region: str):
        import boto3  # lazy: not a repo dependency
        self.c = boto3.client("bedrock-runtime", region_name=region)

    def converse(self, **kw):
        return self.c.converse(**kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cap-usd", type=float, required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--guardrail-id", default="")
    ap.add_argument("--guardrail-version", default="")
    ap.add_argument("--no-guardrail-test-only", action="store_true")
    ap.add_argument("--calls", type=int, default=20)
    ap.add_argument("--timeout-s", type=float, default=180.0)
    a = ap.parse_args(argv)
    if os.environ.get("BEDROCK_LIVE_OK") != "yes":
        print("Refusing: set BEDROCK_LIVE_OK=yes to confirm you mean to spend money.")
        return 2
    if not 0 < a.cap_usd <= 5:
        print("Refusing: the cap must be above 0 and at most 5 dollars.")
        return 2
    if not 1 <= a.calls <= 50 or not 1 <= a.timeout_s <= 600:
        print("Refusing: calls must be 1 to 50 and the timeout 1 to 600 seconds. This is a finite batch, not a service.")
        return 2
    if not (a.guardrail_id and a.guardrail_version) and not a.no_guardrail_test_only:
        print("Refusing: give --guardrail-id and --guardrail-version, or say --no-guardrail-test-only.")
        return 2
    if not json.loads(LIVE_CATALOG.read_text(encoding="utf-8")).get("price_checked_on"):
        print("Refusing: price_checked_on is empty. Enter checked prices and the date first.")
        return 2
    result = run_batch(LiveClient(a.region), a.cap_usd, a.calls, a.timeout_s, a.region, (a.guardrail_id, a.guardrail_version))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
