"""AI cost and return, joined to the governance inventory.

A billing export has lines tagged with an inventory request id. This module
joins each line to the inventory (owner, tier, state, review date), and splits
spend into three kinds:

  governed    the tag points to an approved or conditional request
  unapproved  the tag points to a request that was rejected or is still open
  unowned     no tag, or a tag that matches nothing (shadow AI)

It also lines up claimed value against measured value, computes cost per
outcome, and turns the result into key risk indicators and a one page report.

Every derived number says what it rests on. A missing figure is None and prints
as "not measured", never as zero. Standard library only. All sample data in this
repo is synthetic (see docs/ai-cost-and-routing.md).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "aicost"
GOVERNED_STATES = ("approved", "conditional")
UNOWNED = "unowned"
GOVERNED = "governed"
UNAPPROVED = "unapproved"


@dataclass(frozen=True)
class UseCase:
    id: int
    name: str
    owner: str
    vendor: str
    tier: str
    state: str
    review_due: str | None


@dataclass(frozen=True)
class BillingLine:
    line_id: str
    month: str
    request_id: int | None
    team_tag: str
    model: str
    requests: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True)
class ValueClaim:
    request_id: int
    outcome_label: str
    outcomes: int
    claimed_value_usd: float
    measured_value_usd: float | None
    measured_basis: str


@dataclass(frozen=True)
class Kri:
    key: str
    label: str
    value: float | None
    unit: str  # "share" or "usd"
    amber: float
    red: float
    worse_if: str  # "above" or "below"
    status: str  # green, amber, red, or n/a
    basis: str


# ---- loading -----------------------------------------------------------------

def inventory_from_store(store) -> dict[int, UseCase]:
    """Every request in the workbench store, whatever its state, keyed by id."""
    return {
        r["id"]: UseCase(r["id"], r["tool_name"], r["requester"], r["vendor"],
                         r["final_tier"], r["state"], r["review_due"])
        for r in store.list_requests()
    }


def _rows(path: Path, columns: tuple[str, ...]) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in columns if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing columns {missing}")
        return list(reader)


def _number(value: str, what: str, where: str, whole: bool = False) -> float | int:
    try:
        n = int(value) if whole else float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{where}: {what} is not a number: {value!r}") from None
    if n != n or n < 0 or n == float("inf"):
        raise ValueError(f"{where}: {what} must be zero or more: {value!r}")
    return n


def load_billing(path: Path | str = DATA / "billing-2026-11.csv") -> list[BillingLine]:
    path = Path(path)
    cols = ("line_id", "month", "request_id", "team_tag", "model", "requests",
            "input_tokens", "output_tokens", "cost_usd")
    lines, seen = [], set()
    for i, r in enumerate(_rows(path, cols), start=2):
        where = f"{path.name} line {i}"
        if r["line_id"] in seen:
            raise ValueError(f"{where}: duplicate line_id {r['line_id']!r}")
        seen.add(r["line_id"])
        rid = r["request_id"].strip()
        lines.append(BillingLine(
            r["line_id"], r["month"], int(_number(rid, "request_id", where, True)) if rid else None,
            r["team_tag"].strip(), r["model"].strip(),
            int(_number(r["requests"], "requests", where, True)),
            int(_number(r["input_tokens"], "input_tokens", where, True)),
            int(_number(r["output_tokens"], "output_tokens", where, True)),
            float(_number(r["cost_usd"], "cost_usd", where))))
    return lines


def load_claims(path: Path | str = DATA / "value-claims-2026-11.csv") -> list[ValueClaim]:
    path = Path(path)
    cols = ("request_id", "outcome_label", "outcomes", "claimed_value_usd",
            "measured_value_usd", "measured_basis")
    claims, seen = [], set()
    for i, r in enumerate(_rows(path, cols), start=2):
        where = f"{path.name} line {i}"
        rid = int(_number(r["request_id"], "request_id", where, True))
        if rid in seen:
            raise ValueError(f"{where}: two claims for request {rid}")
        seen.add(rid)
        measured = r["measured_value_usd"].strip()
        claims.append(ValueClaim(
            rid, r["outcome_label"].strip(), int(_number(r["outcomes"], "outcomes", where, True)),
            float(_number(r["claimed_value_usd"], "claimed_value_usd", where)),
            float(_number(measured, "measured_value_usd", where)) if measured else None,
            r["measured_basis"].strip()))
    return claims


# ---- the join ----------------------------------------------------------------

def classify(line: BillingLine, inventory: dict[int, UseCase]) -> str:
    if line.request_id is None or line.request_id not in inventory:
        return UNOWNED
    return GOVERNED if inventory[line.request_id].state in GOVERNED_STATES else UNAPPROVED


def month_lines(lines: list[BillingLine], month: str) -> list[BillingLine]:
    chosen = [ln for ln in lines if ln.month == month]
    if not chosen:
        raise ValueError(f"No billing lines for {month}.")
    return chosen


def split_spend(lines, inventory) -> dict[str, float]:
    out = {GOVERNED: 0.0, UNAPPROVED: 0.0, UNOWNED: 0.0}
    for ln in lines:
        out[classify(ln, inventory)] += ln.cost_usd
    return out


def per_use_case(lines, inventory, claims) -> list[dict]:
    """One row per inventory request that has spend or a claim, largest spend first."""
    claim_by_id = {c.request_id: c for c in claims}
    ids = {ln.request_id for ln in lines if ln.request_id in inventory} | (set(claim_by_id) & set(inventory))
    rows = []
    for rid in ids:
        uc, c = inventory[rid], claim_by_id.get(rid)
        mine = [ln for ln in lines if ln.request_id == rid]
        cost = sum(ln.cost_usd for ln in mine)
        outcomes = c.outcomes if c else None
        measured = c.measured_value_usd if c else None
        rows.append({
            "id": rid, "name": uc.name, "owner": uc.owner, "tier": uc.tier, "state": uc.state,
            "review_due": uc.review_due, "cost": cost, "requests": sum(ln.requests for ln in mine),
            "tokens": sum(ln.input_tokens + ln.output_tokens for ln in mine),
            "outcome_label": c.outcome_label if c else None, "outcomes": outcomes,
            "cost_per_outcome": (cost / outcomes) if outcomes else None,
            "claimed": c.claimed_value_usd if c else None, "measured": measured,
            "basis": c.measured_basis if c else "",
            "realisation": (measured / c.claimed_value_usd) if (c and measured is not None and c.claimed_value_usd) else None,
            "return_on_cost": ((measured - cost) / cost) if (measured is not None and cost) else None,
        })
    return sorted(rows, key=lambda r: (-r["cost"], r["id"]))


def unowned_by_team(lines, inventory) -> list[tuple[str, float, int]]:
    """Unowned spend grouped by the team tag the bill carries (or '(no tag)')."""
    totals: dict[str, list] = {}
    for ln in lines:
        if classify(ln, inventory) == UNOWNED:
            t = totals.setdefault(ln.team_tag or "(no tag)", [0.0, 0])
            t[0] += ln.cost_usd
            t[1] += 1
    return sorted(((k, v[0], v[1]) for k, v in totals.items()), key=lambda x: (-x[1], x[0]))


# ---- key risk indicators -----------------------------------------------------
# Thresholds are judgment calls (DECISIONS D15), not industry standards.

def _status(value, amber, red, worse_if) -> str:
    if value is None:
        return "n/a"
    if worse_if == "above":
        return "red" if value >= red else "amber" if value > amber else "green"
    return "red" if value < red else "amber" if value < amber else "green"


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def compute_kris(lines, inventory, claims, as_of: date) -> list[Kri]:
    total = sum(ln.cost_usd for ln in lines)
    split = split_spend(lines, inventory)
    n = len(lines)

    def share(part: float) -> float | None:
        return part / total if total else None

    overdue = sum(
        ln.cost_usd for ln in lines
        if classify(ln, inventory) == GOVERNED and inventory[ln.request_id].review_due
        and date.fromisoformat(inventory[ln.request_id].review_due) < as_of)
    high = sum(ln.cost_usd for ln in lines
               if ln.request_id in inventory and inventory[ln.request_id].tier == "High"
               and inventory[ln.request_id].state in GOVERNED_STATES)
    in_inv = [c for c in claims if c.request_id in inventory]
    claimed_all = sum(c.claimed_value_usd for c in in_inv)
    unmeasured = sum(c.claimed_value_usd for c in in_inv if c.measured_value_usd is None)
    measured_rows = [c for c in in_inv if c.measured_value_usd is not None and c.claimed_value_usd]
    realisation = (sum(c.measured_value_usd for c in measured_rows)
                   / sum(c.claimed_value_usd for c in measured_rows)) if measured_rows else None

    def make(key, label, value, unit, amber, red, worse_if, basis):
        return Kri(key, label, value, unit, amber, red, worse_if, _status(value, amber, red, worse_if), basis)

    return [
        make("unowned_spend", "Spend with no owner (shadow AI)", share(split[UNOWNED]), "share", 0.02, 0.05, "above",
             f"${split[UNOWNED]:,.2f} of ${total:,.2f} total spend, {n} billing lines"),
        make("unapproved_spend", "Spend on tools that are rejected or not yet approved", share(split[UNAPPROVED]),
             "share", 0.0, 0.01, "above",
             f"${split[UNAPPROVED]:,.2f} of ${total:,.2f} total spend"),
        make("overdue_review_spend", "Spend on approved tools past their review date", share(overdue), "share", 0.0, 0.10,
             "above", f"${overdue:,.2f} of ${total:,.2f} total spend, review dates compared with {as_of.isoformat()}"),
        make("unmeasured_claims", "Claimed value with no measurement behind it",
             (unmeasured / claimed_all) if claimed_all else None, "share", 0.25, 0.50, "above",
             f"${unmeasured:,.2f} of ${claimed_all:,.2f} claimed, {len(in_inv)} claims"),
        make("claim_realisation", "Measured value as a share of claimed value (measured claims only)", realisation,
             "share", 0.80, 0.50, "below",
             f"{len(measured_rows)} of {len(in_inv)} claims have a measurement"),
        make("high_tier_spend", "Spend on High tier tools", share(high), "share", 0.30, 0.50, "above",
             f"${high:,.2f} of ${total:,.2f} total spend"),
    ]


def fmt_kri(k: Kri) -> str:
    if k.value is None:
        return "not computed"
    return _pct(k.value)


# ---- the one page report -----------------------------------------------------

def _money(x) -> str:
    return "not measured" if x is None else f"${x:,.2f}"


def render_report(lines, inventory, claims, month: str, as_of: date, company: str = "Harborline Insurance (fictional)") -> str:
    total = sum(ln.cost_usd for ln in lines)
    split = split_spend(lines, inventory)
    rows = per_use_case(lines, inventory, claims)
    kris = compute_kris(lines, inventory, claims, as_of)
    in_inv = [c for c in claims if c.request_id in inventory]
    measured = [c for c in in_inv if c.measured_value_usd is not None]
    out = [
        f"# AI cost and return, {month}",
        "",
        f"**{company}.** Report date {as_of.isoformat()}. **All figures are synthetic sample data** "
        "(see docs/ai-cost-and-routing.md). Costs are in made-up dollars and are not real prices.",
        "",
        "## Headline",
        f"- Total AI spend: **${total:,.2f}** across {len(lines)} billing lines.",
        f"- Governed (owner, tier and review date on file): ${split[GOVERNED]:,.2f} ({_pct(split[GOVERNED] / total)}).",
        f"- Unapproved (tag matches a rejected or open request): ${split[UNAPPROVED]:,.2f} ({_pct(split[UNAPPROVED] / total)}).",
        f"- Unowned (no tag, or a tag that matches nothing): ${split[UNOWNED]:,.2f} ({_pct(split[UNOWNED] / total)}).",
        f"- {len(measured)} of {len(in_inv)} value claims have a measurement behind them.",
        "",
        "## Key risk indicators",
        "| Indicator | Value | Amber at | Red at | Status | Rests on |",
        "|---|---|---|---|---|---|",
    ]
    for k in kris:
        cmp_ = ">" if k.worse_if == "above" else "<"
        out.append(f"| {k.label} | {fmt_kri(k)} | {cmp_} {_pct(k.amber)} | {'>=' if k.worse_if == 'above' else '<'} {_pct(k.red)} "
                   f"| {k.status.upper()} | {k.basis} |")
    out += [
        "",
        "Thresholds are one practitioner's judgment (DECISIONS D15). One month of data, so there is no trend yet.",
        "",
        "## Spend by use case",
        "| Tool | Owner | Tier | Status | Review due | Cost | Outcomes | Cost per outcome | Claimed value | Measured value | Measured / claimed |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        outc = "no claim" if r["outcomes"] is None else f"{r['outcomes']:,} {r['outcome_label']}"
        cpo = "no claim" if r["cost_per_outcome"] is None else f"${r['cost_per_outcome']:,.2f}"
        real = "not measured" if r["realisation"] is None else _pct(r["realisation"])
        out.append(f"| {r['name']} (#{r['id']}) | {r['owner']} | {r['tier']} | {r['state']} | {r['review_due'] or 'none'} "
                   f"| ${r['cost']:,.2f} | {outc} | {cpo} | {_money(r['claimed'])} | {_money(r['measured'])} | {real} |")
    out += ["", "## Spend with no owner", "| Team tag on the bill | Spend | Billing lines |", "|---|---|---|"]
    for team, cost, count in unowned_by_team(lines, inventory):
        out.append(f"| {team} | ${cost:,.2f} | {count} |")
    out += ["", "## Questions for owners"]
    asks = []
    for r in rows:
        if r["state"] == "rejected":
            asks.append(f"- #{r['id']} {r['name']} was rejected in review but is still billing ${r['cost']:,.2f}. Who turned it on?")
        elif r["state"] not in GOVERNED_STATES:
            asks.append(f"- #{r['id']} {r['name']} has no decision yet but is billing ${r['cost']:,.2f}.")
        elif r["review_due"] and date.fromisoformat(r["review_due"]) < as_of:
            asks.append(f"- #{r['id']} {r['name']} was due for review on {r['review_due']}. Book it.")
        if r["state"] in GOVERNED_STATES and r["claimed"] is not None and r["measured"] is None:
            asks.append(f"- #{r['id']} {r['name']} claims {_money(r['claimed'])} of value with nothing measured. What would count as proof?")
    out += asks or ["- None."]
    out += ["", "Basis for every number: the billing export and value claims file named in the README, joined to the workbench inventory by request id. "
            "Value claims are the owners' own words until a measurement basis is filled in.", ""]
    return "\n".join(out)


# ---- command line ------------------------------------------------------------

def main(argv=None) -> int:
    """python -m workbench.aicost report|router  (runs on the built-in synthetic sample)."""
    import sys
    import tempfile

    from .aicost_sample import build_sample_store
    from .router import load_models, run_demo

    args = list(sys.argv[1:] if argv is None else argv)
    what = args[0] if args else "report"
    as_of = date.fromisoformat("2026-12-01")
    with tempfile.TemporaryDirectory() as tmp:
        inventory = inventory_from_store(build_sample_store(str(Path(tmp) / "sample.db")))
    if what == "report":
        print(render_report(month_lines(load_billing(), "2026-11"), inventory, load_claims(), "2026-11", as_of))
    elif what == "router":
        print(run_demo(inventory, load_models(), as_of)[0])
    else:
        print("usage: python -m workbench.aicost [report|router]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
