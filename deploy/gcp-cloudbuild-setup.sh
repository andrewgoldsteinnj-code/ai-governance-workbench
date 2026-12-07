#!/usr/bin/env bash
# Sets up deploy on merge for the workbench (DECISIONS D8, docs/gcp-deploy-pipeline.md).
# After this, a merge to main starts a Cloud Build that tests, checks the service is still private,
# builds and deploys the new code to the existing private service with cloudbuild.yaml.
#
# YOU run this, in Google Cloud Shell, after deploy/gcp-cloudrun.sh has created the service.
# Claude wrote it and checked it with bash -n and tests, but could not run it on a real project.
#
# What it creates. Nothing is public, and no key is made or downloaded:
#   - service account workbench-ci: may update this one service, push images to one repository
#     and write logs. Nothing else.
#   - Artifact Registry repository "workbench", with a cleanup policy (keeps the newest 5 images)
#   - a Cloud Build connection to GitHub. You approve the Cloud Build GitHub App in your browser;
#     Google keeps the GitHub token it gets in Secret Manager in this project
#   - trigger workbench-deploy-main: pushes to main only. No approval step (DECISIONS D10): the
#     merge is the review, and Claude merges only after Andrew says yes in chat
#
# Usage (from the repo folder in Cloud Shell):
#   bash deploy/gcp-cloudbuild-setup.sh
set -euo pipefail

SERVICE="${SERVICE:-ai-workbench}"
REGION="${REGION:-us-central1}"
PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
GITHUB_REPO="${GITHUB_REPO:-andrewgoldsteinnj-code/ai-governance-workbench}"
CONNECTION="${CONNECTION:-workbench-github}"
SA_NAME="workbench-ci"
AR_REPO="workbench"
TRIGGER="workbench-deploy-main"
[ -n "$PROJECT" ] || { echo "No project set. Run: gcloud config set project <id>"; exit 1; }
case "$GITHUB_REPO" in */*) ;; *) echo "GITHUB_REPO must look like owner/name"; exit 1 ;; esac

echo "Project this will use:"
gcloud projects describe "$PROJECT" --format="value(projectId,name)"
echo
echo "This creates a service account, an image repository, a GitHub connection and a build trigger."
echo "Builds use Cloud Build's free monthly minutes at this size; storage above the free tier costs cents."
read -r -p 'Do you have a $10 budget alert on the billing account (docs/gcp-setup.md, step 2)? Type yes to continue: ' ok
[ "$ok" = "yes" ] || { echo "Create the budget first, then run this again."; exit 1; }
read -r -p "Use the project above and the GitHub repo $GITHUB_REPO? Type yes to continue: " ok
[ "$ok" = "yes" ] || { echo "Set PROJECT or GITHUB_REPO and try again."; exit 1; }

NUM="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"

echo "Enabling APIs (Cloud Build, Secret Manager, Artifact Registry, Cloud Run)..."
gcloud services enable cloudbuild.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com run.googleapis.com --project "$PROJECT"

if ! gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1; then
  echo "Service $SERVICE not found in $REGION. Create it first with deploy/gcp-cloudrun.sh."; exit 1
fi
RUNTIME_SA="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --format='value(spec.template.spec.serviceAccountName)')"
[ -n "$RUNTIME_SA" ] || RUNTIME_SA="${NUM}-compute@developer.gserviceaccount.com"

echo "Service account $SA (no keys)..."
if ! gcloud iam service-accounts describe "$SA" --project "$PROJECT" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$SA_NAME" --project "$PROJECT" \
    --display-name "Workbench deploy pipeline (Cloud Build, no keys)"
fi

echo "Image repository $AR_REPO with a cleanup policy..."
if ! gcloud artifacts repositories describe "$AR_REPO" --project "$PROJECT" --location "$REGION" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$AR_REPO" --project "$PROJECT" --location "$REGION" \
    --repository-format docker --description "Workbench images built by Cloud Build"
fi
policy="$(mktemp)"
trap 'rm -f "$policy"' EXIT
cat > "$policy" <<'JSON'
[
  {"name": "keep-newest-5", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 5}},
  {"name": "delete-older-than-14-days", "action": {"type": "Delete"}, "condition": {"olderThan": "14d"}}
]
JSON
gcloud artifacts repositories set-cleanup-policies "$AR_REPO" --project "$PROJECT" --location "$REGION" \
  --policy "$policy" >/dev/null

echo "Granting workbench-ci only what the pipeline needs..."
# Update this one service (not set who may call it: that needs run.admin, which it does not get).
gcloud run services add-iam-policy-binding "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --member "serviceAccount:$SA" --role roles/run.developer --quiet >/dev/null
# Run the new revision as the service's existing identity.
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" --project "$PROJECT" \
  --member "serviceAccount:$SA" --role roles/iam.serviceAccountUser --condition=None --quiet >/dev/null
# Push images to this one repository.
gcloud artifacts repositories add-iam-policy-binding "$AR_REPO" --project "$PROJECT" --location "$REGION" \
  --member "serviceAccount:$SA" --role roles/artifactregistry.writer --quiet >/dev/null
# Write build logs, and call enabled APIs.
for role in roles/logging.logWriter roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" --role "$role" \
    --condition=None --quiet >/dev/null
done

echo "GitHub connection $CONNECTION..."
# Google's own Cloud Build agent stores the GitHub token in Secret Manager. The gcloud flow does not grant
# this by itself (first real run, Dec 7: "could not assert Secret Manager permissions").
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member "serviceAccount:service-${NUM}@gcp-sa-cloudbuild.iam.gserviceaccount.com" \
  --role roles/secretmanager.admin --condition=None --quiet >/dev/null
if ! gcloud builds connections describe "$CONNECTION" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1; then
  echo "gcloud will print a link. Open it, sign in to GitHub and authorize the Cloud Build GitHub App."
  echo "When GitHub asks which repositories, choose 'Only select repositories' and pick $GITHUB_REPO only."
  gcloud builds connections create github "$CONNECTION" --project "$PROJECT" --region "$REGION"
fi
while :; do
  stage="$(gcloud builds connections describe "$CONNECTION" --project "$PROJECT" --region "$REGION" \
    --format='value(installationState.stage)')"
  [ "$stage" = "COMPLETE" ] && break
  echo "Connection is at stage $stage. Finish this step in the browser:"
  gcloud builds connections describe "$CONNECTION" --project "$PROJECT" --region "$REGION" \
    --format='value(installationState.message,installationState.actionUri)'
  read -r -p "Press Enter when done (Ctrl-C to stop): " _
done

REPO_NAME="${GITHUB_REPO#*/}"
if ! gcloud builds repositories describe "$REPO_NAME" --connection "$CONNECTION" --project "$PROJECT" \
    --region "$REGION" >/dev/null 2>&1; then
  gcloud builds repositories create "$REPO_NAME" --connection "$CONNECTION" --project "$PROJECT" \
    --region "$REGION" --remote-uri "https://github.com/${GITHUB_REPO}.git"
fi

echo "Trigger $TRIGGER (main only)..."
if gcloud builds triggers describe "$TRIGGER" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1; then
  echo "Trigger already exists. Leaving it as it is. To drop an old approval step:"
  echo "  gcloud builds triggers update github $TRIGGER --region $REGION --no-require-approval"
else
  gcloud builds triggers create github --name "$TRIGGER" --project "$PROJECT" --region "$REGION" \
    --repository "projects/${PROJECT}/locations/${REGION}/connections/${CONNECTION}/repositories/${REPO_NAME}" \
    --branch-pattern '^main$' --build-config cloudbuild.yaml \
    --service-account "projects/${PROJECT}/serviceAccounts/${SA}"
fi

echo
echo "Done. Next merge to main tests and deploys. Watch builds here:"
echo "  https://console.cloud.google.com/cloud-build/builds;region=${REGION}?project=${PROJECT}"
echo "Or run the first one now:  gcloud builds triggers run $TRIGGER --region $REGION --branch main"
echo "To undo it all, see 'Take it down' in docs/gcp-deploy-pipeline.md."
