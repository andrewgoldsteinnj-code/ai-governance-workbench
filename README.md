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
5. **Audit log.** Every step is recorded, including denied attempts. Each entry holds the hash of the one before it, so editing or removing an entry in the middle breaks the chain, and the log page says so.

## Recorded demo
A captioned video and a click-through replay of the whole flow, with fictional data, as plain static files. See [demo/README.md](demo/README.md). It is meant for GitHub Pages on the public portfolio site, not for this private repo.

## Run it on your computer
```
pip install -r requirements-dev.txt     # only needed for the tests
WORKBENCH_SEED_DEMO=1 python -m workbench
```
Open http://127.0.0.1:8000. In this local mode you are signed in as `dev@example.test`, who is both requester and reviewer, so the rule that you can't review your own request will stop you. To see the whole flow, send a different name with a request header, or run the tests (`pytest -q`), which do exactly that. Local mode only runs on 127.0.0.1 and refuses to start on any other address.

## Run it on Azure
See [docs/azure-setup.md](docs/azure-setup.md). It uses the App Service Free plan with Microsoft Entra sign-in. It was run by hand once on 2026-12-07 on an Azure for Students subscription: the web app deployed and starts, but sign-in stopped at a college admin approval screen, so the signed-in pages have not been seen on Azure.

## Run it on Google Cloud
See [docs/gcp-setup.md](docs/gcp-setup.md). A private Cloud Run service with Google sign-in: the app verifies Google's ID token itself, using only the standard library. Written after Azure sign-in was blocked by the college tenant. Deployed once on 2026-12-07 in Cloud Shell: the service is private and anonymous callers get 403 from Google. Signed-in pages are checked only as far as the notes in the guide say.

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
| deploy/gcp-cloudrun.sh, Dockerfile | One script to deploy a private Cloud Run service |
| cloudbuild.yaml, deploy/gcp-cloudbuild-setup.sh | Deploy on merge with Cloud Build: tests, then a guard that refuses a public service, then deploy. Ran on Dec 7 (revision 00009) |
| skills/azure-ai-deployment-check/ | A Claude skill that reads an Azure AI deployment's settings and drafts answers to the questionnaire. Read only. Not yet run against a real deployment |
| tests/ | Rules, access control, escaping, CSRF, audit chain, and an end-to-end flow over real HTTP |

Standard library only. No dependencies to install or update. (The demo's recording script uses Playwright and ffmpeg on the developer's machine only; the app and the demo page do not.)

## Security choices worth knowing
- On Cloud Run, Google refuses callers without the Invoker role, and the app also verifies the ID token signature, audience, expiry and verified email. The signature check is hand-written (public-key side only) and has not been independently audited.
- Sign-in on Azure comes from App Service, which runs the Microsoft login before a request reaches the app. The app reads the identity from the headers the platform sets and refuses any request without them.
- Every form post needs a token tied to the signed-in user, and a cross-site `Origin` is refused.
- All user text is escaped on output, and the page policy blocks scripts and framing.
- Reviewers can't review their own requests, and denied attempts are written to the audit log.
- Only parameterized SQL is used. A test stores `'); DROP TABLE` as text.

## Check locally before you push

GitHub Actions can be unavailable, so run the checks on your own machine first. `scripts/check.sh` runs the tests, a gitleaks history scan, OSV-Scanner and Semgrep with the same pins and blocking rules as the shared pipeline ([appsec-pipeline](https://github.com/andrewgoldsteinnj-code/appsec-pipeline)), and prints a PASS or FAIL line per stage. Paste that summary into the PR description.

```
pip install -r requirements-dev.txt
scripts/check.sh                 # all stages
scripts/check.sh --install-hook  # run it on every git push (skip once with git push --no-verify)
```

It needs bash, git, curl, python3 and Docker (Semgrep runs in its pinned image). A missing Docker is a FAIL, and `--skip sast` is shown as SKIPPED. Settings are in `.appsec-check.env`. The CI workflow is unchanged. The script is a copy from appsec-pipeline and can fall behind its pins.

## Known limits
- Built for one small team. There is no email, no file upload, no comments and no role beyond requester and reviewer.
- The audit chain shows edits and deletions in the middle of the log. It can't stop someone with write access to the database file from rewriting the whole chain or cutting off the newest entries. Copying the log somewhere separate would be the fix.
- The risk rules, weights and review intervals are one practitioner's judgment and haven't been tested against real reviews.
- The questionnaire's framework mapping is at NIST AI RMF category level (GOVERN 6.1 and 6.2 at subcategory) and at ISO/IEC 42001 Annex A area level. See the vendor risk repo for details.
- SR 26-2 isn't claimed: it leaves generative and agentic AI out of scope, and this app doesn't claim compliance with it.
- Data lives in a SQLite file. On Azure that is on shared file storage, fine for a demo, not for production.
- Partly run on Azure: deployed, sign-in not completed (see the Azure section).
- Deploy on merge (`cloudbuild.yaml`) is written and tested with a fake `gcloud` only, not run on Google Cloud.
- Google Cloud is only partly run: deployed once with fixes after the first run, and the signed-in pages through the proxy are not fully checked. On Cloud Run the SQLite file is wiped when the service scales to zero.
