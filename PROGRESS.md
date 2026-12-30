# Progress

## 2026-12-07: v0.1
- Intake, tiering, vendor assessment, decision, inventory and a hash-chained audit log.
- Rules for separation of duties, risk acceptance and review dates, with tests.
- Web layer with Entra sign-in headers, CSRF tokens, escaping and security headers, tested over real HTTP.
- Fictional demo data (Scout and Clearpath Notes) from the vendor risk examples.
- Azure Free plan deploy script and setup guide. Not yet run on Azure.

## 2026-12-07: local check
- Added `scripts/check.sh` (copied from appsec-pipeline PR #3) and `.appsec-check.env`: tests, gitleaks, OSV-Scanner and Semgrep run on the developer machine with the same pins and gates as CI. CI is unchanged. Ran it here: all stages PASS (Semgrep through a sandbox-only docker wrapper for the egress proxy CA, not in the repo).

## 2026-12-07: Azure first run and skill
- First real run on an Azure for Students subscription. Three script bugs fixed in PR 3 (runtime name, region, sign-in command). Web app deploys and starts. Sign-in blocked by the college tenant's admin approval, so `/whoami` and the demo data were not seen on Azure.
- Added `skills/azure-ai-deployment-check/`: a read-only Claude skill that maps an Azure AI account's settings to questionnaire answers, with tests that its commands are read only and its question IDs exist. Not yet run against a real deployment. Semgrep was skipped locally because Docker was not running.

## 2026-12-07: Google Cloud Run port
- Added `googleiam` sign-in: `workbench/gauth.py` verifies Google RS256 ID tokens with the standard library. Tests cover a good token and forged, expired, wrong-audience, wrong-algorithm, swapped-payload, loose-padding and unknown-key cases, plus sign-in through the real server. Test keys are generated in the test.
- Added `Dockerfile`, `deploy/gcp-cloudrun.sh` (budget gate, private, max 1 instance) and `docs/gcp-setup.md`. Not run on Google Cloud. No cloud resources were created.

## 2026-12-07: first Google Cloud deploy
- Deployed to Cloud Run in project My First Project through Cloud Shell. First run hit a build permission error, a wrong token audience (gcloud's client ID) and a script flag bug; the audience list and flag are fixed in this branch. Created the keyless `workbench-deployer` service account. Anonymous requests get 403.

## 2026-12-07: sign-in finding and allowlist
- Found that Cloud Run hides the `Authorization` header from the app on a private service. Added `WORKBENCH_ALLOWED_USERS` (required in googleiam mode), refusal reasons in the log (never the token), and tests for an unlisted but valid Google sign-in. Deploy script passes the allowlist. Service still private; not opened to the internet.

## 2026-12-07: independent review fixes
- A fresh reviewer who had not seen the earlier reasoning read `gauth.py` and the sign-in path and ran forged tokens against it. No forgery, audience or allowlist bypass was found. Fixed four low findings with tests: look-alike Unicode emails, list-valued `iss` or `aud` crashing the handler, NaN or infinite times, and control characters in request-log lines. The rest are in NEXT.md. The review did not cover a live server, real Google tokens, Cloud Run header handling or the store and SQL.

## 2026-12-07: local sign-in test
- Ran the merged app on localhost in Cloud Shell and sent it a real Google ID token: nine checks matched what was expected (see docs/gcp-setup.md). Cloud Run and the proxy were not part of this test. The live service is still private and still on the earlier code.

## 2026-12-07: deploy on merge (Cloud Build)
- Researched Google's Cloud Run MCP server, google/skills and GitHub deploy routes. Added `cloudbuild.yaml` (tests, guard, build, push, deploy, guard), `deploy/gcp-cloudbuild-setup.sh` (keyless `workbench-ci`, image repo with cleanup, GitHub connection, main-only trigger that needs approval) and `docs/gcp-deploy-pipeline.md`. The guard is tested with JSON fixtures and a fake `gcloud`. Nothing was created on Google Cloud.
## 2026-12-07: recorded demo
- Added `demo/`: a captioned walkthrough video (about 1 minute 50 seconds, no sound) and a click-through replay page, both static, both from a run of the real app with fictional people and vendors. The page has its own CSP and makes no network calls. The recording script is `demo/build/record.mjs`.
- Recording found a real bug: the app's `Referrer-Policy: no-referrer` made browsers send `Origin: null`, which the origin check refused, so every form failed in a real browser. Changed to `same-origin` with a test that keeps `null` refused (DECISIONS D8). Not yet re-checked on Azure or Cloud Run.
- Nothing was published. Putting it on GitHub Pages is a separate pull request on the public site repo.

## 2026-12-07: deploy on merge, first real run
- Ran `deploy/gcp-cloudbuild-setup.sh` in Cloud Shell. Created `workbench-ci`, the `workbench` image repo, the GitHub connection (limited to this repo) and the approval-gated trigger. Fixed two setup errors and split the guard into a gcloud read step and a Python check step after the first build failed closed at the guard. Nothing was deployed by the pipeline yet.
## 2026-12-07: first deploy by the pipeline, and no more approval click
- Build `985f823c` on `c9e0a69` passed all 8 steps and deployed revision `ai-workbench-00009-vc6`. Checked afterwards from Cloud Shell: guard passes, anonymous request gets 403. The stale build for `cce2098` was rejected.
- Dropped the approval step at Andrew's request (DECISIONS D10). Claude merges a PR on Andrew's yes after checks and a conflict check.
## 2026-12-07: demo voice, captions and a shorter script
- Added a synthetic narration (Kokoro, see DECISIONS D9), a closed caption track (WebVTT, also in the MP4) and a second file with captions burned in. Re-recorded about 1 minute 54 seconds, scenes timed to the narration.
- Cut the Azure and Google Cloud limit lines, the file name and the "not covered" list from the video and page. The README still lists the limits.

## 2026-12-07: ready to publish
- README tidied for a public audience (shorter checks section, stale deploy notes removed). Full history scanned with gitleaks before making the repo public: no leaks.

## 2026-12-07: new clean repo
- Recreated this repo from `main` only (DECISIONS D11). Old pull requests live in the private `ai-governance-workbench-archive`. Cloud Build re-pointed to this repo; this merge is the check that deploy on merge still works.

## 2026-12-07: AWS option (script and guide, not run)
- Added a `cognito` sign-in mode (`workbench/web.py`), Cognito token checks (`workbench/gauth.py`), a Lambda entry point (`workbench/aws_lambda.py`), `deploy/aws-lambda.sh` and `docs/aws-setup.md` (DECISIONS D12). `tests/test_aws.py` covers the sign-in flow, cookies, allowlist, CSRF and origin checks through fake Lambda events, and reads the script for its gates. Nothing was created on AWS.

## 2026-12-07: AWS script run against the moto simulator
- Ran `deploy/aws-lambda.sh` against a local moto server in a throwaway environment (moto is not a repo dependency). Fixed the app client step for AWS CLI v1, which downloads `https://` arguments; made the final check fail on any unexpected answer; accepted the exact string `"true"` for Cognito's `email_verified`. Added `tests/test_aws_moto.py`, skipped unless moto is installed. Details in docs/aws-setup.md.

## 2026-12-15: key risk indicators page (portfolio-ideas #27, first piece)
- Added `/kri` for reviewers, `Workbench.kri()` and `Store.count_audit()`, with tests in `tests/test_core.py` and `tests/test_web.py`. DECISIONS D13. Nothing deployed or merged.

## 2026-12-15: KRI statuses and CSV export
- Added green, amber and red statuses and `/kri.csv` to the key risk indicators page. 169 tests. Nothing deployed or merged.

## 2026-12-15: model cards, vendor records, more KRI rows
- Added `model_cards` and `vendor_records` tables, the card form on the request page, the `/vendors` page, five new KRI rows, demo data and docs. DECISIONS D14. 191 tests. Nothing deployed or merged.

## 2026-12-15: AI cost and return tracker, and a risk-aware router
- Added `workbench/aicost.py` (join of a tagged bill to the inventory, value claims, KRIs, one page report), `workbench/router.py` (tier limits, cheapest model inside them, budget caps, fail closed, hash-chained decision log), `workbench/aicost_sample.py` (fictional inventory built through the real workbench rules) and synthetic data in `workbench/data/aicost/`. Sample outputs in `examples/aicost/`, guide in `docs/ai-cost-and-routing.md`, decision D15.
- Not wired into the web app. All numbers and quality scores are synthetic. No model was run and nothing was deployed.

## 2026-12-15: stacked the KRI/cards/vendors branch and the cost tracker/router branch
- Merged both draft branches onto one branch so they can be reviewed and run together. The cost tracker and router decision was D13 on its branch; it is D15 here because D13 and D14 belong to the KRI, cards and vendors work. No code changed apart from that number in comments, the docs and the sample report. Nothing deployed or merged.

## 2026-12-16: cost and router pages, KRI display fixes
- Added reviewer-only `/cost` and `/router` (new `workbench/costpages.py`, `demo_decisions()` split out of `run_demo()` with the same output), nav links for reviewers, colour on status cells, and the KRI cost shown as `$3,600`. DECISIONS D16. Tests added in `tests/test_web.py`. Nothing deployed or merged.

## 2026-12-16: card text changes in the audit log
- `Store.save_card` now records each changed field with old and new text. Test written first and seen failing. 222 tests. Nothing deployed or merged.

## 2026-12-16: Bedrock gateway prototype (mock only)
- Added `workbench/bedrock_gateway.py` (masking, Guardrail and cap on every call, draft with second-person approval, invocation log to billing lines), `workbench/bedrock_demo.py`, a placeholder model catalog, `deploy/bedrock-governance.yaml` (not applied), `scripts/bedrock_smoke.py` (not run) and `docs/bedrock-gateway.md`. Tests in `tests/test_bedrock_gateway.py`. DECISIONS D17. No AWS call was made and nothing was created.


## 2026-12-16: Bedrock gateway, second pass (mock only)
- Added cue based name masking and a residual scan, a hash-chained review log for edits and approvals, flags that need acknowledgement, a fail-closed model error path and an input cap. Looked at LocalStack and did not use it (docs/bedrock-gateway.md). Still no AWS call and no spend.

## 2026-12-16: live attempt blocked by account verification
- Looked up prices (AWS Price List API), added `models-live.json` and a labelled no-Guardrail test mode. The first live Converse calls were refused because the AWS account is still being verified; the batch stopped after three failures. Spend $0. Fixed an email masking bug found while preparing the run (a known name inside an address cut the address apart).

- 2026-12-16: Removed 67 stray .whl files from the repo root (added by d421a7c, a pip download left behind) and ignored *.whl. History not rewritten; the files stay in old commits.

## 2026-12-16: in-browser lab
- Added `web/` (page, JS copy of the core rules, generated data), `scripts/make_web_data.py` and `tests/test_web_parity.py`. Parity holds on about 4,700 checks across about 255 sessions. Nothing in `workbench/` changed. See D18.

## 2026-12-16: portfolio wording cleanup
- Reworded README and docs for public reading (no account, billing or college detail); corrected the Bedrock status line.

## 2026-12-25: first-week kit
- Added `firstweek/` (intake form, tiering sheet, vendor triage, control and evidence checklist, one-page risk memo with a fictional example) and `tests/test_firstweek.py`. Docs only: nothing in `workbench/` changed, `web/` unchanged, the Docker image is unchanged. The tiering matrix and the vendor triage text are tested against `workbench/risk.py` and `workbench/data/questions.csv`. See D19.

## 2026-12-29: deploy hardening (repo side)
- Added secrets and deps steps to `cloudbuild.yaml`, `deploy/cloudbuild-osv.sh`, digest-pinned every image and the Dockerfile base, tests in `tests/test_cloudbuild.py`. DECISIONS D22. Not run on Google Cloud. The GCP-side steps are listed in the PR.

## 2026-12-25: routine templates and Friday scan
- Added `firstweek/routine-templates.md` (ten templates) and `firstweek/friday-scan.md` (method, source list, issue 1), linked from the kit README, with two tests. Docs only. See D20.

## 2026-12-29: risk acceptance register
- Added `exceptions` table, `Workbench.accept_risk`, `renew_exception`, `close_exception`, `exceptions()`, the reviewer-only `/exceptions` page, a nav link and four KRI rows. Tests in `tests/test_exceptions.py`, written first. DECISIONS D21. `web/` and the Docker image's file list are unchanged, but `workbench/` changed, so a merge to main deploys. No demo seed data yet.

## 2026-12-29: review-latency and clean-pass KRIs
- Added `Store.decision_days`, three KRI rows (median days to decision, decisions over 10 days, approvals with nothing waived), tests in `tests/test_latency_kri.py` written first. DECISIONS D23. Stacked on the risk acceptance branch.

## 2026-12-29: browser lab register and indicators
- `web/engine.js` and `web/app.js` gained the risk acceptance register, a table of 20 indicators and a clock control. Parity test extended (register scenario with snapshots on every day 0 to 80, random acceptances, indicator comparison). Fixed the audit request column on acceptance rows and made the expiry date strict YYYY-MM-DD in the app. DECISIONS D24. The five indicators about model cards, cost and vendors are still left out of the lab.

## 2026-12-29: container contract test
- `tests/test_container.py` builds the image and checks non-root user, image contents, `/healthz` on PORT, and that a request without a token is refused. Skips without Docker. DECISIONS D25. Confirmed the Cloud Build deploy of PR 17 completed with success.

## 2026-12-29: sample acceptance in the browser lab
- The lab now starts with one labelled sample risk acceptance (Clearpath retention, 60 days out) so the register is not empty. Browser lab only; the app's demo seed is unchanged. Not covered by the parity test, which starts from empty state.

## 2026-12-30: lab footer
- `web/index.html` footer now says "Built with Claude Code." The "reviewed by Andrew Goldstein" claim is dropped for the lab until he has read the risk acceptance and indicator sections. The README claim is unchanged.
