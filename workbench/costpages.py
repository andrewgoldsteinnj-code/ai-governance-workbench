"""HTML for the reviewer-only /cost and /router pages (DECISIONS D16).

Both pages render the built-in synthetic sample (Harborline Insurance, fictional), not the live
inventory. The sample billing export is tagged with the sample's own request ids, which would
not match the ids in a live database, so joining them would produce nonsense. Each page says so at
the top. Nothing here writes anything, and every value is escaped.
"""

from __future__ import annotations

import tempfile
from datetime import date
from functools import lru_cache
from html import escape
from pathlib import Path

from . import aicost
from .aicost_sample import build_sample_store
from .router import demo_decisions, load_models

AS_OF = date.fromisoformat("2026-12-01")
MONTH = "2026-11"

SAMPLE_NOTE = ('<p class="note"><strong>Synthetic sample.</strong> This is Harborline Insurance, a fictional '
               "company, with made-up dollars. It is not your inventory and not real spend. "
               "See docs/ai-cost-and-routing.md.</p>")


def esc(value) -> str:
    return escape(str(value), quote=True)


@lru_cache(maxsize=1)
def _sample():
    with tempfile.TemporaryDirectory() as tmp:
        inventory = aicost.inventory_from_store(build_sample_store(str(Path(tmp) / "sample.db")))
    return inventory, aicost.month_lines(aicost.load_billing(), MONTH), aicost.load_claims()


def _status_cell(status: str) -> str:
    return f'<td class="{esc(status)}">{esc(status.upper())}</td>'


def cost_page() -> str:
    inventory, lines, claims = _sample()
    total = sum(ln.cost_usd for ln in lines)
    split = aicost.split_spend(lines, inventory)
    kris = aicost.compute_kris(lines, inventory, claims, AS_OF)

    head = (f"<p>AI spend for {esc(MONTH)}: <strong>${total:,.2f}</strong> across {len(lines)} billing lines. "
            f"Governed ${split[aicost.GOVERNED]:,.2f}, unapproved ${split[aicost.UNAPPROVED]:,.2f}, "
            f"unowned ${split[aicost.UNOWNED]:,.2f}. One month, so there is no trend. "
            "Thresholds are judgment calls (DECISIONS D15).</p>")

    k_rows = "".join(
        f"<tr><td>{esc(k.label)}</td><td>{esc(aicost.fmt_kri(k))}</td>{_status_cell(k.status)}"
        f"<td><small>{esc(k.basis)}</small></td></tr>" for k in kris)
    k_table = ("<h2>Key risk indicators</h2><table><tr><th>Indicator</th><th>Now</th><th>Status</th>"
               f"<th>Rests on</th></tr>{k_rows}</table>")

    u_rows = []
    for r in aicost.per_use_case(lines, inventory, claims):
        outcomes = "no claim" if r["outcomes"] is None else f"{r['outcomes']:,} {r['outcome_label']}"
        cpo = "no claim" if r["cost_per_outcome"] is None else f"${r['cost_per_outcome']:,.2f}"
        real = "not measured" if r["realisation"] is None else aicost._pct(r["realisation"])
        u_rows.append(
            f"<tr><td>{esc(r['name'])} (#{esc(r['id'])})</td><td>{esc(r['owner'])}</td><td>{esc(r['tier'] or '-')}</td>"
            f"<td>{esc(r['state'])}</td><td>${r['cost']:,.2f}</td><td>{esc(outcomes)}</td><td>{esc(cpo)}</td>"
            f"<td>{esc(aicost._money(r['claimed']))}</td><td>{esc(aicost._money(r['measured']))}</td>"
            f"<td>{esc(real)}</td></tr>")
    u_table = ("<h2>Spend by use case</h2><table><tr><th>Tool</th><th>Owner</th><th>Tier</th><th>Status</th>"
               "<th>Cost</th><th>Outcomes</th><th>Cost per outcome</th><th>Claimed value</th>"
               "<th>Measured value</th><th>Measured / claimed</th></tr>" + "".join(u_rows) + "</table>"
               "<p><small>Claimed value is the owner's own words until a measurement basis is filled in.</small></p>")

    t_rows = "".join(f"<tr><td>{esc(team)}</td><td>${cost:,.2f}</td><td>{count}</td></tr>"
                     for team, cost, count in aicost.unowned_by_team(lines, inventory))
    t_table = ("<h2>Spend with no owner</h2><table><tr><th>Team tag on the bill</th><th>Spend</th>"
               f"<th>Billing lines</th></tr>{t_rows}</table>")
    return SAMPLE_NOTE + head + k_table + u_table + t_table


def router_page() -> str:
    inventory, _, _ = _sample()
    decisions, n_calls, _router = demo_decisions(inventory, load_models(), AS_OF)
    rows = "".join(
        f"<tr><td>{esc(label)}</td><td>{esc(d.tier or '-')}</td><td class=\"out-{esc(d.outcome)}\">{esc(d.outcome.upper())}</td>"
        f"<td>{esc(d.model or 'none')}</td><td>${d.est_cost:,.4f}</td><td><small>{esc(d.reason)}</small></td></tr>"
        for label, d in decisions)
    routes = sum(d.outcome == "route" for _, d in decisions)
    return (SAMPLE_NOTE
            + "<p>Ten scripted requests run through the risk-aware router. The tier of the use case sets the quality "
              "bar. A caller can raise the bar but never lower it. A rejected tool, an unknown tool or a spent cap is refused. "
              "A request that no approved model can serve at the bar, or whose review is overdue, goes to a person. "
              "<strong>No model is called:</strong> the call is a counter.</p>"
            + "<table><tr><th>Request</th><th>Tier</th><th>Outcome</th><th>Model</th><th>Est. cost</th>"
              f"<th>Reason</th></tr>{rows}</table>"
            + f"<p>Calls made: {n_calls}, one per ROUTE row ({routes}). HUMAN and REFUSE rows made no call.</p>")
