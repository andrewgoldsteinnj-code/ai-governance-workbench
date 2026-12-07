#!/usr/bin/env bash
# Pipeline guard, part 1 (cloudbuild.yaml). Reads the Cloud Run service and its IAM policy into OUTDIR.
# Part 2, deploy/cloudbuild_guard.py, runs in a Python image and decides. Google's slim gcloud image
# has no python3 (first real run, Dec 7), so the two parts run as separate steps.
# Usage: bash deploy/cloudbuild-guard.sh SERVICE REGION PROJECT OUTDIR
set -euo pipefail
SERVICE="$1" REGION="$2" PROJECT="$3" OUT="$4"
mkdir -p "$OUT"
rm -f "$OUT/service.json" "$OUT/policy.json"
if ! gcloud run services describe "$SERVICE" --region "$REGION" --project "$PROJECT" --format=json > "$OUT/service.json"; then
  echo "GUARD: service $SERVICE not found in $REGION. This pipeline only updates a service that deploy/gcp-cloudrun.sh created." >&2
  exit 1
fi
gcloud run services get-iam-policy "$SERVICE" --region "$REGION" --project "$PROJECT" --format=json > "$OUT/policy.json"
echo "GUARD: read $SERVICE settings and IAM policy."
