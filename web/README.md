# Browser lab

A static page that lets you play every role in the approval process for a fictional AI tool. Plain HTML, CSS and JavaScript. No server, no build step, no network calls, no storage, no third-party scripts. The page's own Content-Security-Policy enforces that. Close the tab and everything is gone.

| File | What it is |
|---|---|
| index.html, style.css, app.js | The page |
| engine.js | A JavaScript copy of the workbench rules: intake tiers, the 34-question scorer, who may do what, review dates, risk acceptances (record, renew, close, expiry worked out on read), the indicators that need only requests, the audit log and acceptances, and the hash-chained audit log |
| data.js | The questions, weights, labels and two example answer sets, written from `workbench/data/` by `python scripts/make_web_data.py` |
| parity-check.js | Run by `tests/test_web_parity.py` with node. Not used by the page |

## View it
`python3 -m http.server -d web 8080` and open http://127.0.0.1:8080/.

## The clock
The +30, +90 and +180 day buttons move the page's own date, not your computer's. Risk acceptances lapse and indicators change on the shifted date, so a reviewer can watch an acceptance go from in force to expiring to reopened. Start over puts the clock back.

## What is tested
`tests/test_web_parity.py` drives the real `Workbench` and `Store` through scripted and random sessions with a fixed clock (smooth runs, High tier runs, rejections, month end review dates, unicode text, tampered logs, risk acceptances recorded, renewed and closed, with the register and indicators compared on every day from 0 to 80 days out and at later dates in the random runs) and runs `engine.js` on the same steps. It fails on any difference in tiers, scores, refusals, stored requests or audit hashes. A second test checks every session reaches every outcome, a third fails if `data.js` is out of date, and a fourth fails if the page loads anything from outside, uses `innerHTML`, `eval`, `fetch` or storage, or allows inline scripts.

## Known limits
- It is a copy of the Python rules, kept honest by the parity test, not the web app itself. It leaves out the five indicators about model cards, cost and vendors, model cards, vendor records, the cost and router pages, the Bedrock gateway, real sign-in, the SQLite file and every cloud deployment.
- People are picked from a list. There is no sign-in, so it says nothing about how identity is checked in the real app.
- The audit chain shows edits and removals in the middle of the log. It can't stop someone who rewrites the whole log, same as the app.
- Tier rules, weights and review intervals are judgment calls, not tested against real reviews.
