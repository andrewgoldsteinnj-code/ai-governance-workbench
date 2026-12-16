# AI cost and return, and a risk-aware router

Two small modules that sit on the workbench inventory. Reviewers can see both in the web app at `/cost` and `/router` (D16). Those pages are read only and show the built-in synthetic sample, not the live inventory, because the sample bill is tagged with the sample's own request ids. They can also run from the command line and the tests.

Built with Claude Code, reviewed by Andrew Goldstein.

## Why the join is the point
AI cost dashboards are everywhere. What most of them cannot say is who owns a line of spend, how risky that use case was judged to be, and whether its review is overdue. The inventory already has those answers. This joins the bill to it, so spend with no owner shows up as shadow AI, and spend on a rejected tool shows up as a finding.

## Cost and return (`workbench/aicost.py`)
Input: a billing export where each line carries the inventory request id as a tag, and a file of value claims (what the owner says the tool is worth, and what has been measured).

It splits spend three ways:
- **Governed:** the tag matches an approved or conditional request.
- **Unapproved:** the tag matches a request that was rejected or is still open.
- **Unowned:** no tag, or a tag that matches nothing.

Per use case it gives cost, outcomes, cost per outcome, claimed value, measured value and measured over claimed. A figure nobody measured prints as "not measured" and is `None` in code, never zero. Six key risk indicators (unowned spend, unapproved spend, spend past a review date, unmeasured claims, claim realisation, High tier concentration) each carry their basis and a green, amber or red status.

```
python -m workbench.aicost report     # the one page report on the sample data
```
Sample output: [examples/aicost/executive-report-2026-11.md](../examples/aicost/executive-report-2026-11.md). A test fails if the file and the code disagree.

## Router (`workbench/router.py`)
Each request names an inventory use case. Its tier sets which models may be used and a minimum quality score (Low 60, Medium 75, High 90). Inside those limits the router picks the cheapest model. It cannot trade quality or approval for price, and a request can only raise the bar.

| Outcome | When | Model called? |
|---|---|---|
| route | a model is approved for the tier, clears the bar and fits the budget | yes, the cheapest one |
| human | review overdue, or a High tier request that no model clears | no |
| refuse | not in the inventory, rejected or not yet approved, nothing clears the bar (Low, Medium), or a budget cap is reached | no |

A fault inside the rules is a refusal. Every decision goes to a hash-chained log with the tier, the bar, the models left out and why. The log holds token counts and reasons, not prompt or reply text.

```
python -m workbench.aicost router     # ten scripted requests, no model is really called
```
Sample output: [examples/aicost/router-demo.md](../examples/aicost/router-demo.md).

## Sample data
One fictional company (Harborline Insurance), six tools, one month (November 2026) of billing, one value claims file and a five model catalog. All of it is in `workbench/data/aicost/` and **is synthetic**. The six tools go through the real intake, assessment and decision code to get their tiers and review dates (`workbench/aicost_sample.py`). Report date is fixed at 2026-12-01 so output does not change from day to day.

## Known limits
- **The numbers are made up.** Spend, token counts, prices and claimed and measured values are invented to exercise the code. The prices are not any provider's prices. Nothing here says what AI costs.
- **Quality scores are stand-ins.** The router trusts a number in a catalog file. Real ones would come from a test harness (for example ai-eval-harness), and a score is only as good as the test behind it. No real model was run for this.
- **Thresholds and bars are judgment calls.** KRI levels and tier bars are one practitioner's choices (DECISIONS D15), untested against real programs. One month of data means no trend.
- **Value claims are the owner's word** until a measurement basis is filled in. The report shows the gap and does not decide who is right.
- **Cost in the router is an estimate** from token counts and catalog prices. It is reserved before the call and never reconciled with the real bill.
- **The log is in memory.** It is tamper-evident, not tamper-proof, and the demo does not save it anywhere. The router has no sign-in, no web page and no real model client: the caller supplies the function that makes the call.
- **Tags decide ownership.** A wrong tag on the bill puts spend on the wrong use case, and the join cannot tell. Untagged spend is only as complete as the billing export.
- **Not run against a real bill.** The loader reads one simple CSV shape, not any provider's export format.
- The workbench's own KRI page (a separate open pull request) is about review status. These indicators are about spend and value, and the two are not merged.
