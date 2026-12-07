# Putting the workbench on Google Cloud Run

You do these steps yourself. Claude never creates Google Cloud resources, enters your passwords or sees your card. `deploy/gcp-cloudrun.sh` has **not been run against a real Google Cloud project**. If a command fails, tell Claude what it printed.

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

## Known risks of this untested path
- If forms answer "Cross-site request refused", the proxy changes the Host header in a way the app's origin check does not expect. The check is kept on. Tell Claude and it will be fixed with a test.
- The token's audience is the service URL. The script checks the real URL after deploy and corrects the setting if the guess was wrong.
- The app fetches Google's public keys over the internet on first use. If that fails, every request is refused (fails closed).
- Cloud Build stores the built image in Artifact Registry, which has a small storage cost. Delete it when you tear down.

## Take it down
```
gcloud run services delete ai-workbench --region us-central1
gcloud artifacts repositories delete cloud-run-source-deploy --location us-central1
```
