#!/usr/bin/env bash
# Deploys the workbench to Google Cloud Run as a PRIVATE service (Google sign-in, nothing open to the internet).
#
# YOU run this, in Google Cloud Shell. Claude did not run it and could not test it against a real
# Google Cloud project. The app and its token checks are tested locally; this script is not.
# docs/gcp-setup.md has the same steps by hand.
#
# Usage (from the repo folder in Cloud Shell):
#   REVIEWERS="you@gmail.com" bash deploy/gcp-cloudrun.sh
#   Optional: USERS="other@gmail.com,..." (may open the app, but are not reviewers)
set -euo pipefail

: "${REVIEWERS:?Set REVIEWERS to your Google account email, for example REVIEWERS=you@gmail.com}"
USERS="${USERS:-}"
SERVICE="${SERVICE:-ai-workbench}"
REGION="${REGION:-us-central1}"
PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
[ -n "$PROJECT" ] || { echo "No project set. Run: gcloud config set project <id>"; exit 1; }

echo "Project this will use:"
gcloud projects describe "$PROJECT" --format="value(projectId,name)"
echo
echo "This enables three APIs and deploys ONE Cloud Run service: private, at most 1 instance,"
echo "scale to zero, 256 MiB. At demo scale it should cost about nothing. A budget alert is your safety net."
read -r -p 'Do you have a $10 budget alert on the billing account (docs/gcp-setup.md, step 2)? Type yes to continue: ' ok
[ "$ok" = "yes" ] || { echo "Create the budget first, then run this again."; exit 1; }
read -r -p "Use the project above? Type yes to continue: " ok
[ "$ok" = "yes" ] || { echo "Run 'gcloud config set project <id>' and try again."; exit 1; }

SECOND_REVIEWER=1
case "$REVIEWERS" in *,*) ;; *) SECOND_REVIEWER=0; echo "Only one reviewer: the second-reviewer rule for High tier will be off." ;; esac

NUM="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
# Cloud Run's URL for a new service is https://SERVICE-PROJECTNUMBER.REGION.run.app. The sign-in token must be
# issued for exactly this address. It is checked against the real URL after the deploy.
AUDIENCE="https://${SERVICE}-${NUM}.${REGION}.run.app"
# `gcloud run services proxy` signs in as you, and a user's identity token carries gcloud's own client ID as its
# audience (seen in Cloud Shell on 2026-12-07), not the service URL. Cloud Run has already checked the Invoker role.
GCLOUD_AUD="618104708054-9r9s1c4alg36erliucho9t52n32n6dgq.apps.googleusercontent.com"

echo "Enabling APIs (Cloud Run, Cloud Build, Artifact Registry)..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project "$PROJECT"

echo "Building and deploying (this takes a few minutes)..."
gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --source . \
  --no-allow-unauthenticated --min-instances 0 --max-instances 1 --memory 256Mi --cpu 1 \
  --set-env-vars "^|^WORKBENCH_AUTH=googleiam|HOST=0.0.0.0|WORKBENCH_DB=/tmp/workbench.db|WORKBENCH_SEED_DEMO=1|WORKBENCH_SECOND_REVIEWER=${SECOND_REVIEWER}|WORKBENCH_REVIEWERS=${REVIEWERS}|WORKBENCH_ALLOWED_USERS=${REVIEWERS},${USERS}|WORKBENCH_AUDIENCE=${AUDIENCE},${GCLOUD_AUD}"

URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)')"
if [ "$URL" != "$AUDIENCE" ]; then
  echo "Service URL is $URL, not the guessed $AUDIENCE. Updating the audience setting."
  gcloud run services update "$SERVICE" --project "$PROJECT" --region "$REGION" \
    --update-env-vars "^|^WORKBENCH_AUDIENCE=${URL},${GCLOUD_AUD}"
fi

echo "Letting these accounts open the app (Cloud Run Invoker)..."
for who in $(echo "$REVIEWERS,$USERS" | tr ',' ' '); do
  gcloud run services add-iam-policy-binding "$SERVICE" --project "$PROJECT" --region "$REGION" \
    --member "user:${who}" --role roles/run.invoker --quiet >/dev/null
done

echo
echo "Done. Nothing is public: anyone without access gets 403 from Google."
echo "To open it, run this and then visit http://localhost:8080 in the Cloud Shell web preview (port 8080):"
echo "  gcloud run services proxy $SERVICE --project $PROJECT --region $REGION --port 8080"
echo "To remove it:  gcloud run services delete $SERVICE --project $PROJECT --region $REGION"
