# AI Governance Workbench (v0.1)

A small web app for approving AI tools. An employee asks to use a tool, a reviewer scores the vendor with a questionnaire, and the decision lands in an inventory with a review date and a tamper-evident audit log.

Built with Claude Code, reviewed by Andrew Goldstein.

## Why this exists
Most companies can't say which AI tools their staff use, who approved them, or when anyone last looked. This is the working version of the [AI vendor risk questionnaire](https://github.com/andrewgoldsteinnj-code/ai-vendor-risk): the questionnaire becomes the assessment step, and the rest of the process around it is code you can click through.

## What it does
1. **Intake.** A requester says what the tool is, what data it will see, what it can do and who will use it. The answers set an inherent risk tier (Low, Medium, High).
2. **Vendor assessment.** A different person, a reviewer, answers the 34-question vendor questionnaire from the vendor's evidence. Each question maps to NIST AI RMF and ISO/IEC 42001. The vendor score and the intake tier combine: the higher one wins, and a hard stop forces High.
3. **Decision.** Approve, approve with conditions, or reject, with a written reason. A High tier request, or one with an unmet hard stop, can only be approved with a written risk acceptance, and by a different reviewer than the one who assessed it.
4. **Inventory.** Approved tools with the date each must be reviewed again (Low 24 months, Medium 12, High 6).
5. **Key risk indicators.** A reviewer-only page (`/kri`) with counts worked out from the requests and the audit log: open and stale requests, tools in the inventory by tier, reviews overdue or due soon, approvals that rest on a written risk acceptance, denied attempts, median days to a decision and how many took over 10 days (from the audit log), how many approvals cleared with nothing waived, and whether the audit chain is intact. Each row has a green, amber or red status, shown as a word as well as a colour, and the table downloads as CSV (`/kri.csv`).
6. **Model cards and use case records.** For each approved tool, a reviewer (not the requester) records the model and version, intended and out of scope use, known limits, human oversight, how it is monitored, expected benefit, annual cost and the date it was last evaluated. Saved in the audit log. The cost feeds a total on the key risk indicators page.
7. **Vendors (third party AI risk).** A reviewer-only page that groups requests by vendor and flags concentration (3 or more approved tools), a High tier tool with no written exit plan, and a contract review that is missing or over 12 months old. Reviewers record an exit plan, a fallback, the subprocessors and model providers behind the vendor, and the contract review date.
8. **Risk acceptances.** A reviewer-only register (`/exceptions`). Each entry has an owner, the reviewer who accepted it, a compensating control and an end date of at most 180 days. After the date it shows as reopened until a reviewer renews it (with a reason) or closes it. Four rows on the key risk indicators page count them. Built, tested locally, sample data only. Also in the browser lab.
9. **Audit log.** Every step is recorded, including denied attempts. Each entry holds the hash of the one before it, so editing or removing an entry in the middle breaks the chain, and the log page says so.

## AI cost and return, and a router
Spend joined to the inventory (owner, tier, review date), shadow AI found by spend with no owner, key risk indicators, a one page executive report, and a small router that keeps each risk tier inside approved models and a quality bar. Synthetic data. Reviewers can see it at `/cost` and `/router`, read only, on the built-in sample and never on the live inventory. See [docs/ai-cost-and-routing.md](docs/ai-cost-and-routing.md).

## Bedrock gateway (prototype, mock only)
A governed gateway for drafting mortgage hardship letters with an Amazon Bedrock model: personal data masked before the model, a Guardrail and token cap on every call, a dollar cap, draft-only output that a second person approves, and Bedrock invocation logs joined to the cost tracker. Run only against a scripted mock. The one live attempt was refused by AWS before any model ran. See [docs/bedrock-gateway.md](docs/bedrock-gateway.md).

## Try it in your browser
A page you can use right now: pick a person, ask for a tool, score the vendor, decide, try the things the rules refuse, and tamper with the audit log to watch the chain break. It is a JavaScript copy of the rules, checked against this app's Python by a test, and runs with no server. It includes the risk acceptance register and the indicators that need only requests, the log and acceptances, with a clock control to watch an acceptance lapse. It leaves out model cards, vendors, cost, the Bedrock gateway and real sign-in. See [web/README.md](web/README.md).

## Recorded demo
A captioned video and a click-through replay of the whole flow, with fictional data, as plain static files. See [demo/README.md](demo/README.md). It is made for GitHub Pages.

## Run it on your computer
```
pip install -r requirements-dev.txt     # only needed for the tests
WORKBENCH_SEED_DEMO=1 python -m workbench
```
Open http://127.0.0.1:8000. In this local mode you are signed in as `dev@example.test`, who is both requester and reviewer, so the rule that you can't review your own request will stop you. To see the whole flow, send a different name with a request header, or run the tests (`pytest -q`), which do exactly that. Local mode only runs on 127.0.0.1 and refuses to start on any other address.

## Run it on Azure
See [docs/azure-setup.md](docs/azure-setup.md). It uses the App Service Free plan with Microsoft Entra sign-in. The deploy script was run by hand once on 2026-12-07: the web app deployed and starts, but Entra sign-in was not completed, so the signed-in pages have not been seen on Azure.

## Run it on Google Cloud
See [docs/gcp-setup.md](docs/gcp-setup.md). A private Cloud Run service with Google sign-in: the app verifies Google's ID token itself, using only the standard library. Running since 2026-12-07 as a private service that only listed Google accounts can open; anonymous callers get 403 from Google. Each merge to main is tested and deployed by Cloud Build. Signed-in pages are checked only as far as the notes in the guide say.

## Run it on AWS
See [docs/aws-setup.md](docs/aws-setup.md). One Lambda function with a function URL, and an Amazon Cognito user pool for sign-in with self sign-up turned off. The app runs the sign-in itself (code flow with PKCE, no client secret) and checks the Cognito ID token on every request, plus its own allowlist. Written on 2026-12-07 and **not yet run against a real AWS account**. The sign-in flow and the Lambda entry point are tested with fake events, and the script was run end to end against the moto simulator (see the guide for what that does and doesn't prove).

## How it's built
| Path | What it is |
|---|---|
| workbench/core.py | The rules: who may do what, what a decision needs |
| workbench/risk.py | Inherent tier from the intake form, and how tiers combine |
| workbench/store.py | SQLite storage and the hash-chained audit log |
| workbench/web.py | Sign-in identity, CSRF protection, pages, security headers |
| workbench/vendor_risk.py, workbench/data/ | The questionnaire and scorer, copied from ai-vendor-risk (commit named at the top of the file) |
| workbench/gauth.py | Checks a Google ID token (RS256) with the standard library, for Cloud Run |
| deploy/azure-appservice.sh | One script to create the Azure resources and deploy |
| workbench/aws_lambda.py | The AWS Lambda entry point. Feeds a function URL request to the same handler the local server uses |
| deploy/aws-lambda.sh | One script for AWS: the function, its URL, a Cognito user pool and a logs-only role. Not yet run |
| deploy/gcp-cloudrun.sh, Dockerfile | One script to deploy a private Cloud Run service |
| cloudbuild.yaml, deploy/gcp-cloudbuild-setup.sh | Deploy on merge with Cloud Build: tests, then a guard that refuses a public service, then deploy. Running since Dec 7 |
| skills/azure-ai-deployment-check/ | A Claude skill that reads an Azure AI deployment's settings and drafts answers to the questionnaire. Read only. Not yet run against a real deployment |
| workbench/costpages.py | The reviewer-only `/cost` and `/router` pages. They render the synthetic sample, not the live inventory |
| workbench/aicost.py, workbench/router.py, workbench/aicost_sample.py, workbench/data/aicost/ | Cost and return join, KRIs, one page report, and the risk-aware router. Synthetic sample data |
| tests/ | Rules, access control, escaping, CSRF, audit chain, and an end-to-end flow over real HTTP |

Standard library only. No dependencies to install or update. (The demo's recording script uses Playwright and ffmpeg on the developer's machine only; the app and the demo page do not.)

## Security choices worth knowing
- On Cloud Run, Google refuses callers without the Invoker role, and the app also verifies the ID token signature, audience, expiry and verified email. The signature check is hand-written (public-key side only) and has not been independently audited.
- Sign-in on Azure comes from App Service, which runs the Microsoft login before a request reaches the app. The app reads the identity from the headers the platform sets and refuses any request without them.
- Every form post needs a token tied to the signed-in user, and a cross-site `Origin` is refused.
- All user text is escaped on output, and the page policy blocks scripts and framing.
- Reviewers can't review their own requests, and denied attempts are written to the audit log.
- Only parameterized SQL is used. A test stores `'); DROP TABLE` as text.

## Checks
`scripts/check.sh` runs the tests, a gitleaks scan of the git history, OSV-Scanner and Semgrep, and prints PASS or FAIL for each. It needs bash, git, curl, python3 and Docker (for Semgrep). `scripts/check.sh --install-hook` runs it before every push.

## Known limits
- Review latency is measured on the sample requests only, so there is no real baseline, and the 10 day target is a judgment call. The second row is a clean-pass count, not a measure of automation.
- Risk acceptances reopen by date, computed when a page loads. Nothing runs at the moment of expiry, no audit row is written then, and nothing sends a reminder. One reviewer can accept; there is no approval chain, and the register does not decide which risks may be accepted. The 180 day cap and the repeat renewal flag are judgment calls.
- The key risk indicators are counts at this moment, not trends over time.
- Model cards and vendor records hold what a reviewer typed from vendor documents. Nothing checks them against the vendor, and the cost is a number someone entered, not a bill. The KRI total is a floor when some tools have no cost.
- Vendors are matched by name ignoring case and spacing, so "Acme" and "Acme Inc" are two vendors. Concentration counts approved tools per vendor, not shared subprocessors, so two vendors that rely on the same model provider are not flagged together.
- There is no tracking of actual spend, usage, incidents or vendor outages, and no automatic review of a model card when the vendor changes the model.
- The vendor thresholds (3 tools, 12 months) are judgment calls too. The demo video and replay page were recorded before the key risk indicator, model card and vendor pages and don't show them.
- Built for one small team. There is no email, no file upload, no comments and no role beyond requester and reviewer.
- The audit chain shows edits and deletions in the middle of the log. It can't stop someone with write access to the database file from rewriting the whole chain or cutting off the newest entries. Copying the log somewhere separate would be the fix.
- The risk rules, weights, review intervals and the key risk indicator thresholds are one practitioner's judgment and haven't been tested against real reviews.
- The questionnaire's framework mapping is at NIST AI RMF category level (GOVERN 6.1 and 6.2 at subcategory) and at ISO/IEC 42001 Annex A area level. See the vendor risk repo for details.
- SR 26-2 isn't claimed: it leaves generative and agentic AI out of scope, and this app doesn't claim compliance with it.
- Data lives in a SQLite file. On Azure that is on shared file storage, fine for a demo, not for production.
- Azure: deployed, but sign-in was not completed.
- On Google Cloud the signed-in pages through the proxy are not fully checked. On Cloud Run the SQLite file is wiped when the service scales to zero.
- The AWS script has not been run. On Lambda the SQLite file is in `/tmp` and lost when the function is recycled, and the function URL is reachable by anyone, with the app's Cognito sign-in as the gate.
- The browser lab in `web/` is a JavaScript copy of the core rules, not this app. A parity test compares them on scripted and random sessions, but a rule changed in Python without running that test will drift.
