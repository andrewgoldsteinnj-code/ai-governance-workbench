#!/usr/bin/env bash
# Pipeline guard (cloudbuild.yaml). Fails the build unless the Cloud Run service exists, is private
# and signs people in with googleiam. Runs before and after the deploy.
# Usage: bash deploy/cloudbuild-guard.sh SERVICE REGION PROJECT
set -euo pipefail
SERVICE="$1" REGION="$2" PROJECT="$3"
dir="$(mktemp -d)"
trap 'rm -rf "$dir"' EXIT
if ! gcloud run services describe "$SERVICE" --region "$REGION" --project "$PROJECT" --format=json > "$dir/service.json"; then
  echo "GUARD: service $SERVICE not found in $REGION. This pipeline only updates a service that deploy/gcp-cloudrun.sh created." >&2
  exit 1
fi
gcloud run services get-iam-policy "$SERVICE" --region "$REGION" --project "$PROJECT" --format=json > "$dir/policy.json"
python3 -I "$(dirname "$0")/cloudbuild_guard.py" "$dir/service.json" "$dir/policy.json"
