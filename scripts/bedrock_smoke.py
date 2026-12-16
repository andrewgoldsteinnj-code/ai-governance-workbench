"""Live smoke test of the Bedrock gateway. NOT RUN. It spends real money, so it refuses to start unless
you give it a dollar cap and say yes twice.

    BEDROCK_LIVE_OK=yes python scripts/bedrock_smoke.py --cap-usd 5 --region us-east-1 \
        --guardrail-id gr-... --guardrail-version 1 --small-model-id ... --large-model-id ... --calls 20

boto3 is not a dependency of this repo (standard library only, DECISIONS D17). Install it yourself in a
throwaway environment before a live run. The prices in data/bedrock/models.json are made-up stand-ins:
replace them with prices you checked, and set price_checked_on, or the run stops.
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

from workbench.bedrock_demo import CASE, INVENTORY  # noqa: E402
from workbench.bedrock_gateway import Gateway, GatewayConfig, load_catalog  # noqa: E402
from workbench.router import Router  # noqa: E402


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
    ap.add_argument("--guardrail-id", required=True)
    ap.add_argument("--guardrail-version", required=True)
    ap.add_argument("--small-model-id", required=True)
    ap.add_argument("--large-model-id", required=True)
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
    models, _ = load_catalog()
    raw = json.loads((Path(__file__).resolve().parent.parent / "workbench/data/bedrock/models.json").read_text())
    if not raw.get("price_checked_on"):
        print("Refusing: price_checked_on is empty. Enter checked prices and the date first.")
        return 2
    ids = {"bedrock-small": a.small_model_id, "bedrock-large": a.large_model_id}
    cfg = GatewayConfig(a.region, a.guardrail_id, a.guardrail_version, 400, ids)
    gw = Gateway(Router(INVENTORY, models, date.today(), a.cap_usd), cfg, LiveClient(a.region))
    start = time.monotonic()
    for i in range(a.calls):
        if time.monotonic() - start > a.timeout_s:
            print(f"Stopped: timeout of {a.timeout_s:g} seconds reached after {i} calls.")
            break
        d = gw.draft(1, "agent.one@example.test", CASE, known_names=["Dana Whitfield"])
        print(i + 1, d.outcome, d.model, f"${d.cost_usd:.6f}", d.reason)
        if d.outcome == "refuse" and "cap" in d.reason:
            break
    print(f"Finished in {time.monotonic() - start:.1f} seconds. Spent about ${gw.router.spent_total:.4f} of ${a.cap_usd:.2f}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
