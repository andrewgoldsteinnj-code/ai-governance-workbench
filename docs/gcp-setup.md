# Putting the workbench on Google Cloud Run

You can do these steps yourself. On 2026-12-07 Claude ran them for you in your own Cloud Shell, at your request, and showed you what it ran. Claude never enters your passwords, clicks permission prompts for you or sees your card. `deploy/gcp-cloudrun.sh` was run once on 2026-12-07 in Cloud Shell, with fixes after the first run (below). It has **not been run against a real Google Cloud project end to end in one go**, and sign-in through `gcloud run services proxy` is only partly checked. If a command fails, tell Claude what it printed.

## What you get
- One Cloud Run service that is **private**. Google checks who is calling before a request reaches the app, and anyone without the Cloud Run Invoker role gets a 403 from Google. Nothing is open to the internet.
- The app checks the Google ID token itself as a second layer: signature against Google's published keys, issuer, audience, expiry and verified email. See DECISIONS D7 and `workbench/gauth.py`.
- Scale to zero and at most one instance, so a quiet demo should cost about nothing. Prices and free allowances were **not** checked for this guide. Look at the Cloud Run pricing page before relying on "free". **A budget alert tells you about spending. It doesn't stop it.**
- Data is kept in a SQLite file on the container's own disk, which is **wiped when the service scales to zero or restarts**. Demo data is added again each time. This is a demo setup, not a place to keep real decisions. Cloud Storage mounts have no file locking, so SQLite is not put there. Durable storage is in NEXT.md.

## Step 1: Google Cloud account (you)
A free trial account with a project. Andrew's has one billing account and no organization, which is fine for this design because it does not use IAP.

## Step 2: set the $10 budget alert (you, before anything else)
Billing, then Budgets and alerts, then Create budget. Monthly, $10, alerts at 50%, 90% and 100%, sent to the billing admins. Budgets only warn.

## Step 3: get the code into Cloud Shell (you)
Open Cloud Shell (the `>_` icon, top right of console.cloud.google.com). Clone the repo or upload a ZIP, then `cd` into the folder. Pick the project:
```
gcloud config set project YOUR_PROJECT_ID
```

## Step 4: run the script (you)
```
REVIEWERS="you@gmail.com,second@gmail.com" bash deploy/gcp-cloudrun.sh
```
It asks two yes/no questions (budget alert and project), enables three APIs, builds from the `Dockerfile` with Cloud Build, deploys, and gives the listed accounts the Invoker role. With one reviewer the second-reviewer rule for High tier is turned off. `USERS="a@gmail.com"` adds people who may open it but are not reviewers.

## Step 5: open it (you)
```
gcloud run services proxy ai-workbench --region us-central1 --port 8080
```
Use Cloud Shell's Web Preview on port 8080. The proxy adds your Google token to each request.

## Things that went wrong on the first real run (Dec 7)
- **Build permission:** the first deploy failed with "does not have storage.objects.get access". The default compute account that Cloud Build runs as needed the Cloud Run Builder role (`roles/run.builder`) on the project. Granted once by hand; the script does not do it yet, see NEXT.md.
- **Wrong audience:** a signed-in user's identity token has gcloud's own client ID as its audience, not the service URL, so the app answered 401. The script now sets both as accepted audiences (`WORKBENCH_AUDIENCE` takes a comma separated list).
- **Script bug:** `-o none` is not accepted by `add-iam-policy-binding`. Removed.
- **No identity reaches the app on a private service:** Cloud Run keeps the `Authorization` header for its own check, so the app answered 401 "no bearer token on the request" even with a good token. Google documents `X-Serverless-Authorization` for scripts, but browsers and the proxy cannot set it. The fix in progress is an email allowlist in the app plus a decision to open the URL. Until that is done the live service is private and the app cannot be signed in to.
- **Service URL:** `status.url` returned the older hash style address (`ai-workbench-xxxx-uc.a.run.app`), not the guessed one, so the script's correction step ran and updated the setting.

## Local sign-in test with a real Google token (Dec 7)
Run in Cloud Shell on localhost only, nothing exposed. The app ran in googleiam mode with the gcloud client ID as an accepted audience and one allowed email, and was sent a real Google ID token minted by `gcloud auth print-identity-token`. Results: no token 401, junk token 401, real token on the allowlist 200 (so the real Google signing keys verified the token), page form carried a 64 character CSRF token, a same-origin POST and a POST without Origin were accepted (303), a POST from another origin and a POST with a wrong CSRF token were refused (403), and a POST with a matching proxy-style Host and Origin was accepted. The app log held no token text and no email. A valid Google sign-in from an email that is not on the allowlist was only tested with generated test keys, not a second real account.

Not covered: the Cloud Run front end and `gcloud run services proxy` themselves. On a private service Cloud Run still hides the token from the app, so that path needs the URL opened first, which has not been done.

## Known risks of this partly tested path
- `WORKBENCH_ALLOWED_USERS` (the script fills it from REVIEWERS and USERS) is required in googleiam mode. A valid Google sign-in from anyone else is refused after the token check. If the Invoker role is ever removed so the URL is public, this list and the hand-written token check are the only gate.
- If forms answer "Cross-site request refused", the proxy changes the Host header in a way the app's origin check does not expect. The check is kept on. Tell Claude and it will be fixed with a test.
- Accepting gcloud's client ID as an audience means any Google user token from gcloud passes the app's audience check. Cloud Run still refuses anyone without the Invoker role before a request reaches the app, so the audience check is the second layer, not the only one.
- The app fetches Google's public keys over the internet on first use. If that fails, every request is refused (fails closed).
- Cloud Build stores the built image in Artifact Registry, which has a small storage cost. Delete it when you tear down.

## Deploy on merge
After the service exists, `deploy/gcp-cloudbuild-setup.sh` sets up a Cloud Build trigger so a merge to main deploys new code once you approve it. See [gcp-deploy-pipeline.md](gcp-deploy-pipeline.md).

## Take it down
```
gcloud run services delete ai-workbench --region us-central1
gcloud artifacts repositories delete cloud-run-source-deploy --location us-central1
```
