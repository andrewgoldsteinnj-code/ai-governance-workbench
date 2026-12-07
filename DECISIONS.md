# Decisions

## D1: its own repo, same secure template (Dec 7, chosen by Andrew)
SHA-pinned Actions, read-only workflow token, CODEOWNERS, Dependabot, gitleaks, pytest Stop hook. main was seeded with one empty commit so the first PR has a base, as in the other repos.

## D2: tier rules (Dec 7)
Inherent tier: the highest of the data class level (public 0, internal 1, customer 2, employee 2, regulated 3) and the autonomy level (answers only 0, reads 1, acts with approval 2, acts alone 3), plus 1 if the whole company will use it. 0 to 1 is Low, 2 is Medium, 3 or more is High. The final tier is the higher of that and the vendor questionnaire tier, and any unmet hard stop forces High. Small enough to explain in one breath. Not calibrated against real reviews.

## D3: separation of duties (Dec 7)
A requester can't assess or decide their own request. A High tier request needs risk acceptance in writing, and a different reviewer to approve it than the one who assessed it. The second rule can be switched off with WORKBENCH_SECOND_REVIEWER=0 for a one-person demo, and the Azure script does that when only one reviewer is listed.

## D4: vendored scorer (Dec 7)
The questionnaire and scorer are copied from ai-vendor-risk, with the commit named at the top of the file, so this repo has no dependency on another repo at runtime. Changes are made in ai-vendor-risk and copied over.

## D5: App Service Free plan, not Container Apps (Dec 7)
The earlier plan named Container Apps with Key Vault and private endpoints. Checked on Dec 7: the Free plan costs nothing, supports Python on Linux and sign-in, and keeps files in /home between restarts. Container Apps needs a container registry (a monthly cost) and has no persistent disk without extra storage. So v0.1 drops Key Vault (there is no secret to keep: the form tokens are generated at startup and the sign-in secret lives in an app setting) and private endpoints (not available on Free, and they cost money). Both are in NEXT.md for a paid version.

## D6: tamper-evident, not tamper-proof (Dec 7)
The audit log chains hashes. It catches edits and middle deletions. It doesn't stop a full rewrite, and the README says so.

## D7: Google Cloud Run, private, with the app checking the token (Dec 7)
Azure sign-in was blocked by the college tenant, so there is a second target. The service is private (no unauthenticated access) and reached through `gcloud run services proxy`. IAP's login page was not chosen: Google's docs say its default only admits users in an organization (Andrew's account has none), it needs a hand-made OAuth client, and it signs with ES256, which the standard library cannot check. Google's own docs say a receiving service should verify the token it gets, so `workbench/gauth.py` verifies the RS256 Google ID token against Google's published keys, and checks issuer, audience, expiry and verified email. That is hand-written verification code, public-key side only, with a strict padding check and tests for forged, expired and wrong-audience tokens. It has not been audited and not been run against a real Google token. Storage is a SQLite file on the instance's disk, wiped on scale to zero, so it is a demo; Cloud SQL would cost money and is left in NEXT.md.

D7 addendum (Dec 7, after the first real run): a user's identity token from gcloud has gcloud's client ID as its audience, so the app accepts a list of audiences (the service URL and that client ID). Cloud Run's Invoker check still comes first. Finding (Dec 7, later): on a private service Cloud Run uses the `Authorization` header for its own Invoker check and the app never sees it (the live log said "no bearer token on the request"). A script can send the token in `X-Serverless-Authorization` as well, but a browser and `gcloud run services proxy` cannot, so per-user sign-in does not work while the service is private. The plan is to finish the app with an email allowlist (`WORKBENCH_ALLOWED_USERS`, required in googleiam mode; reviewers are added) and test it, then decide on opening the URL. Nothing has been opened. If it is opened, the allowlist and the hand-written token check become the only gate. A service account (`workbench-deployer`, no keys, roles that expire 2026-12-14, token creator for Andrew) was created for command line work; it has not been used to deploy yet.

D7 review note (Dec 7): an independent read of the token code found no way to forge a token or get past the audience check or the allowlist, and four low issues that are now fixed. The gcloud client ID audience means any Google user can mint a token that passes the audience check, so the allowlist (and Cloud Run's Invoker role, while private) are the real gates. The code is still hand-written and not formally audited.

D7 outcome (Dec 7): the merged version is deployed and stays private. Andrew chose not to open the URL yet, so browser sign-in is not usable and the Cloud Run and proxy path is untested. The card that asked had my recommendation marked wrongly as "keep it private" while my stated advice was to open it, so treat that choice as made on a mixed signal and ask again before opening.

## D8: deploy on merge with a Cloud Build trigger, approved per build (Dec 7)
Andrew asked for a safe way for Claude's changes to reach Cloud Run without a key or token in chat. Three routes were researched (docs/gcp-deploy-pipeline.md): Google's Cloud Run MCP server, Google's skills repo, and GitHub. Chosen: a Cloud Build trigger on main in Andrew's project, running as a keyless `workbench-ci` service account with rights on this one service, each build waiting for Andrew's approval, and a guard that refuses to deploy to a public or non-googleiam service. The MCP server acts as Andrew's own identity and skips review, so it is kept for a possible read-only view. GitHub Actions with Workload Identity Federation stores no secret at all and is preferred once Actions billing works again on GitHub; the trigger route stores one GitHub App token in Secret Manager. Approval per build matters because `main` cannot be protected on a private free-plan repo. Not yet run on Google Cloud.
