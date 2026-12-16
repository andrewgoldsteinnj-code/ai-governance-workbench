"""A small risk-aware model router.

Each request names an inventory use case. The use case's tier decides which
models may be used and how good they must be. Inside those limits the router
picks the cheapest model. It cannot loosen the limits to save money, and a
request can only raise the quality bar, never lower it.

Three outcomes, and in the last two no model is called at all:
  route   a model passed every check; the caller may use it
  human   a person must decide (review overdue, or a High tier request that no model clears)
  refuse  not allowed (not in the inventory, rejected, not yet approved, nothing clears the bar for
          Low or Medium, or the budget cap is reached)

If anything in the decision code fails, the answer is refuse. Every decision is
written to a hash-chained log. The log holds token counts and reasons, never
prompt or reply text.

The model catalog is synthetic (data/aicost/models.json). Quality scores are
stand-ins for results from a test harness, and are only as good as that harness.
Standard library only.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import risk
from .aicost import DATA, GOVERNED_STATES, UseCase

# Minimum quality score by tier. A judgment call (DECISIONS D15).
TIER_BAR = {"Low": 60, "Medium": 75, "High": 90}
GENESIS = "0" * 64


@dataclass(frozen=True)
class Model:
    name: str
    input_per_mtok: float
    output_per_mtok: float
    quality: float
    approved_tiers: frozenset

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1_000_000


@dataclass(frozen=True)
class Request:
    use_case_id: int
    input_tokens: int
    output_tokens: int
    min_quality: float | None = None  # can raise the bar for this request, never lower it


@dataclass(frozen=True)
class Decision:
    outcome: str  # route, human or refuse
    reason: str
    use_case_id: int
    tier: str | None = None
    model: str | None = None
    est_cost: float = 0.0
    bar: float | None = None
    excluded: tuple = ()  # (model name, why it was left out)


def load_models(path: Path | str = DATA / "models.json") -> list[Model]:
    cat = json.loads(Path(path).read_text(encoding="utf-8"))
    models = []
    for m in cat["models"]:
        tiers = frozenset(m["approved_tiers"])
        if not tiers <= set(risk.TIERS):
            raise ValueError(f"{m['name']}: unknown tier in {sorted(tiers)}")
        if not 0 <= m["quality"] <= 100 or m["input_per_mtok"] < 0 or m["output_per_mtok"] < 0:
            raise ValueError(f"{m['name']}: quality must be 0 to 100 and prices zero or more")
        models.append(Model(m["name"], float(m["input_per_mtok"]), float(m["output_per_mtok"]),
                            float(m["quality"]), tiers))
    if len({m.name for m in models}) != len(models):
        raise ValueError("Duplicate model name in the catalog.")
    return models


class DecisionLog:
    """Append-only list of decisions. Each entry carries the hash of the one before it."""

    def __init__(self):
        self.entries: list[dict] = []

    def add(self, as_of: str, d: Decision) -> dict:
        prev = self.entries[-1]["hash"] if self.entries else GENESIS
        body = {"seq": len(self.entries) + 1, "date": as_of, "use_case_id": d.use_case_id, "tier": d.tier,
                "outcome": d.outcome, "model": d.model, "est_cost_usd": round(d.est_cost, 6),
                "bar": d.bar, "reason": d.reason, "excluded": [list(x) for x in d.excluded]}
        body["prev"] = prev
        body["hash"] = hashlib.sha256((prev + json.dumps(body, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()
        self.entries.append(body)
        return body

    def verify(self) -> bool:
        prev = GENESIS
        for e in self.entries:
            core = {k: v for k, v in e.items() if k != "hash"}
            ok = e["prev"] == prev and e["hash"] == hashlib.sha256(
                (prev + json.dumps(core, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()
            if not ok:
                return False
            prev = e["hash"]
        return True

    def to_jsonl(self) -> str:
        return "".join(json.dumps(e, sort_keys=True) + "\n" for e in self.entries)


@dataclass
class Router:
    inventory: dict
    models: list
    as_of: date
    monthly_budget_usd: float
    use_case_caps: dict = field(default_factory=dict)  # use case id -> monthly cap in dollars
    log: DecisionLog = field(default_factory=DecisionLog)
    spent_total: float = 0.0
    spent_by_use_case: dict = field(default_factory=dict)

    # ---- the decision, with no side effects ----------------------------------
    def decide(self, req: Request) -> Decision:
        uc: UseCase | None = self.inventory.get(req.use_case_id)
        if uc is None:
            return Decision("refuse", "Not in the AI inventory.", req.use_case_id)
        if uc.state not in GOVERNED_STATES:
            return Decision("refuse", f"Use case is {uc.state}, not approved.", uc.id, uc.tier)
        if uc.review_due and date.fromisoformat(uc.review_due) < self.as_of:
            return Decision("human", f"Review was due {uc.review_due}. A person must confirm the use case still stands.",
                            uc.id, uc.tier)
        if req.input_tokens < 0 or req.output_tokens < 0:
            return Decision("refuse", "Token counts must be zero or more.", uc.id, uc.tier)
        bar = max(TIER_BAR[uc.tier], req.min_quality or 0)
        ok, excluded = [], []
        for m in self.models:
            if uc.tier not in m.approved_tiers:
                excluded.append((m.name, f"not approved for {uc.tier} tier"))
            elif m.quality < bar:
                excluded.append((m.name, f"quality {m.quality:g} is below the bar of {bar:g}"))
            else:
                ok.append(m)
        if not ok:
            reason = f"No model is approved for {uc.tier} tier and scores at least {bar:g}."
            return Decision("human" if uc.tier == "High" else "refuse", reason, uc.id, uc.tier, bar=bar,
                            excluded=tuple(excluded))
        best = min(ok, key=lambda m: (m.cost(req.input_tokens, req.output_tokens), -m.quality, m.name))
        cost = best.cost(req.input_tokens, req.output_tokens)
        cap = self.use_case_caps.get(uc.id)
        if self.spent_total + cost > self.monthly_budget_usd:
            return Decision("refuse", "Monthly budget cap reached.", uc.id, uc.tier, bar=bar, excluded=tuple(excluded))
        if cap is not None and self.spent_by_use_case.get(uc.id, 0.0) + cost > cap:
            return Decision("refuse", "This use case's monthly cap is reached.", uc.id, uc.tier, bar=bar,
                            excluded=tuple(excluded))
        return Decision("route", f"Cheapest of {len(ok)} model(s) that clear the {uc.tier} tier bar of {bar:g}.",
                        uc.id, uc.tier, best.name, cost, bar, tuple(excluded))

    # ---- decide, log, reserve spend, and only then let the caller act -----------
    def handle(self, req: Request, call=None):
        """Returns (decision, result). `call(model_name)` runs only when the outcome is route."""
        try:
            d = self.decide(req)
        except Exception as exc:  # fail closed: any fault in the rules is a refusal
            d = Decision("refuse", f"Router fault, refused ({type(exc).__name__}).", getattr(req, "use_case_id", -1))
        self.log.add(self.as_of.isoformat(), d)
        if d.outcome != "route":
            return d, None
        self.spent_total += d.est_cost
        self.spent_by_use_case[d.use_case_id] = self.spent_by_use_case.get(d.use_case_id, 0.0) + d.est_cost
        return d, (call(d.model) if call else None)


# ---- demo --------------------------------------------------------------------

def demo_decisions(inventory, models, as_of: date) -> tuple[list[tuple[str, Decision]], int, Router]:
    """Scripted requests against the sample inventory. Returns (label, decision) pairs, the
    number of model calls made, and the router with its decision log. No model is really called: the call is a counter."""
    called: list[str] = []
    ids = {u.name: u.id for u in inventory.values()}
    router = Router(inventory, models, as_of, monthly_budget_usd=500.0, use_case_caps={ids["Clearpath Notes"]: 0.01})
    no_large = Router(inventory, [m for m in models if m.name != "cloud-large"], as_of, monthly_budget_usd=500.0)
    cases = [
        ("Low tier, ordinary request", router, Request(ids["CodeHelper"], 4000, 1000)),
        ("Medium tier", router, Request(ids["Clearpath Notes"], 6000, 800)),
        ("Same Medium use case again (its $0.01 cap)", router, Request(ids["Clearpath Notes"], 6000, 800)),
        ("High tier", router, Request(ids["SupportAssist"], 3000, 700)),
        ("High tier, caller asks for quality 97", router, Request(ids["SupportAssist"], 3000, 700, 97)),
        ("High tier, the only approved model is switched off", no_large, Request(ids["SupportAssist"], 3000, 700)),
        ("Low tier, caller asks for quality 10 (cannot lower the bar)", router, Request(ids["TicketTagger"], 4000, 1000, 10)),
        ("Rejected tool", router, Request(ids["Scout"], 1000, 200)),
        ("Review overdue", router, Request(ids["DraftDesk"], 5000, 900)),
        ("Not in the inventory", router, Request(99, 1000, 200)),
    ]
    out = []
    for label, r, req in cases:
        d, _ = r.handle(req, call=called.append)
        out.append((label, d))
    return out, len(called), router


def run_demo(inventory, models, as_of: date) -> tuple[str, Router]:
    """The same scripted requests as a markdown table. Also returns a router for callers that want one."""
    decisions, n_calls, router = demo_decisions(inventory, models, as_of)
    lines = ["| Request | Tier | Outcome | Model | Est. cost | Reason |", "|---|---|---|---|---|---|"]
    for label, d in decisions:
        lines.append(f"| {label} | {d.tier or '-'} | {d.outcome.upper()} | {d.model or 'none'} | "
                     f"${d.est_cost:,.4f} | {d.reason} |")
    routes = sum(1 for _, d in decisions if d.outcome == "route")
    lines += ["", f"Model calls made: {n_calls}. That is one per ROUTE row ({routes}). "
                  "HUMAN and REFUSE rows made no call.", ""]
    return "\n".join(lines), router
