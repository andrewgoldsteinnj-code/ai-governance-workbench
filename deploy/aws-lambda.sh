#!/usr/bin/env bash
# Deploys the workbench to AWS: one Lambda function with a function URL, and an Amazon Cognito user pool
# for sign-in. Only accounts you list can sign in; nobody can sign themselves up.
#
# YOU run this, in AWS CloudShell. Claude did not run it and could not test it against a real AWS account.
# The app, its sign-in flow and the Lambda entry point are tested locally; this script is not.
# docs/aws-setup.md explains each step and how to take it all down.
#
# Usage (from the repo folder in AWS CloudShell):
#   REVIEWERS="you@example.com" bash deploy/aws-lambda.sh
#   Optional: USERS="other@example.com,..." (may sign in, but are not reviewers), REGION (default us-east-1)
# Running it again after the first time only uploads new code.
set -euo pipefail

: "${REVIEWERS:?Set REVIEWERS to the email you will sign in with, for example REVIEWERS=you@example.com}"
USERS="${USERS:-}"
NAME="${NAME:-ai-workbench}"
REGION="${REGION:-us-east-1}"
export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"
command -v aws >/dev/null || { echo "The AWS CLI is needed. AWS CloudShell has it."; exit 1; }
command -v python3 >/dev/null || { echo "python3 is needed. AWS CloudShell has it."; exit 1; }
[ -f workbench/aws_lambda.py ] || { echo "Run this from the repo folder."; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "AWS account and region this will use:"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
echo "  account $ACCOUNT, region $REGION"
echo
echo "This creates ONE Lambda function (256 MB, at most 1 copy running), its URL, one IAM role that can only"
echo "write logs, and one Cognito user pool on the Lite plan. Lambda and Cognito Lite have monthly free tiers"
echo "that a demo should stay inside. A budget alert is your safety net; it warns, it does not stop spending."
read -r -p 'Do you have a $10 monthly budget alert on this account (docs/aws-setup.md, step 2)? Type yes to continue: ' ok
[ "$ok" = "yes" ] || { echo "Create the budget first, then run this again."; exit 1; }
read -r -p "Use the account and region above? Type yes to continue: " ok
[ "$ok" = "yes" ] || { echo "Switch account or set REGION, then try again."; exit 1; }

# The code package: the workbench folder only, no caches, no tests, no settings files.
python3 - "$WORK/code.zip" <<'PY'
import sys, zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(Path("workbench").rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".json"):
            z.write(p, p.as_posix())
PY

if aws lambda get-function --function-name "$NAME" >/dev/null 2>&1; then
  echo "The function already exists. Uploading new code only; settings and users are left as they are."
  aws lambda update-function-code --function-name "$NAME" --zip-file "fileb://$WORK/code.zip" >/dev/null
  aws lambda wait function-updated-v2 --function-name "$NAME"
  echo "Done: $(aws lambda get-function-url-config --function-name "$NAME" --query FunctionUrl --output text)"
  exit 0
fi

SECOND_REVIEWER=1
case "$REVIEWERS" in *,*) ;; *) SECOND_REVIEWER=0; echo "Only one reviewer: the second-reviewer rule for High tier will be off." ;; esac

echo "Creating the IAM role (it may only write the function's logs)..."
ROLE="${NAME}-lambda"
cat > "$WORK/trust.json" <<'JSON'
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
JSON
if ! ROLE_ARN="$(aws iam get-role --role-name "$ROLE" --query Role.Arn --output text 2>/dev/null)"; then
  ROLE_ARN="$(aws iam create-role --role-name "$ROLE" --assume-role-policy-document "file://$WORK/trust.json" --query Role.Arn --output text)"
fi
aws iam attach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

echo "Creating the Cognito user pool (Lite plan, admin-created users only, no self sign-up)..."
POOL_ID="$(aws cognito-idp create-user-pool --pool-name "$NAME" --user-pool-tier LITE \
  --username-attributes email --auto-verified-attributes email \
  --admin-create-user-config AllowAdminCreateUserOnly=true \
  --policies 'PasswordPolicy={MinimumLength=12,RequireUppercase=true,RequireLowercase=true,RequireNumbers=true,RequireSymbols=false,TemporaryPasswordValidityDays=3}' \
  --account-recovery-setting 'RecoveryMechanisms=[{Priority=1,Name=verified_email}]' \
  --query UserPool.Id --output text)"
PREFIX="${NAME}-$(python3 -c 'import secrets; print(secrets.token_hex(4))')"
# Version 1 is the classic hosted sign-in page, which the Lite plan includes and which needs no branding setup.
aws cognito-idp create-user-pool-domain --user-pool-id "$POOL_ID" --domain "$PREFIX" --managed-login-version 1 >/dev/null
DOMAIN="https://${PREFIX}.auth.${REGION}.amazoncognito.com"
ISSUER="https://cognito-idp.${REGION}.amazonaws.com/${POOL_ID}"

echo "Creating the Lambda function (IAM can take a few seconds to see the new role)..."
for try in 1 2 3 4 5 6; do
  if aws lambda create-function --function-name "$NAME" --runtime python3.13 --architectures arm64 \
       --handler workbench.aws_lambda.handler --role "$ROLE_ARN" --memory-size 256 --timeout 15 \
       --zip-file "fileb://$WORK/code.zip" --environment 'Variables={WORKBENCH_AUTH=off}' >/dev/null 2>"$WORK/err"; then
    break
  fi
  [ "$try" = 6 ] && { cat "$WORK/err"; exit 1; }
  sleep 10
done
aws lambda wait function-active-v2 --function-name "$NAME"

# Auth type NONE: the URL reaches the function without AWS credentials, because browsers have none.
# The app itself refuses every page until Cognito sign-in succeeds (tested in tests/test_aws.py).
URL="$(aws lambda create-function-url-config --function-name "$NAME" --auth-type NONE --query FunctionUrl --output text)"
URL="${URL%/}"
aws lambda add-permission --function-name "$NAME" --statement-id url-invoke --principal '*' \
  --action lambda:InvokeFunctionUrl --function-url-auth-type NONE >/dev/null
aws lambda add-permission --function-name "$NAME" --statement-id url-invoke-function --principal '*' \
  --action lambda:InvokeFunction --invoked-via-function-url >/dev/null

echo "Creating the sign-in app client (no client secret; the app uses PKCE)..."
# The settings go in a JSON file: AWS CLI v1 treats any argument that starts with https:// as a URL to download
# (found by a run against moto), so the callback URLs cannot be passed as plain arguments.
URL="$URL" POOL_ID="$POOL_ID" NAME="$NAME" python3 - "$WORK/client.json" <<'PY'
import json, os, sys
e = os.environ
with open(sys.argv[1], "w") as f:
    json.dump({"UserPoolId": e["POOL_ID"], "ClientName": e["NAME"], "GenerateSecret": False,
               "AllowedOAuthFlowsUserPoolClient": True, "AllowedOAuthFlows": ["code"],
               "AllowedOAuthScopes": ["openid", "email"], "SupportedIdentityProviders": ["COGNITO"],
               "CallbackURLs": [e["URL"] + "/auth/callback"], "LogoutURLs": [e["URL"] + "/auth/signed-out"],
               "ExplicitAuthFlows": ["ALLOW_REFRESH_TOKEN_AUTH"], "PreventUserExistenceErrors": "ENABLED",
               "IdTokenValidity": 60, "AccessTokenValidity": 60,
               "TokenValidityUnits": {"IdToken": "minutes", "AccessToken": "minutes"}}, f)
PY
CLIENT_ID="$(aws cognito-idp create-user-pool-client --cli-input-json "file://$WORK/client.json" \
  --query UserPoolClient.ClientId --output text)"

echo "Setting the app's settings (the form-signing key is made here and never printed)..."
URL="$URL" DOMAIN="$DOMAIN" ISSUER="$ISSUER" CLIENT_ID="$CLIENT_ID" REVIEWERS="$REVIEWERS" USERS="$USERS" \
SECOND_REVIEWER="$SECOND_REVIEWER" python3 - "$WORK/env.json" <<'PY'
import json, os, secrets, sys
e = os.environ
allowed = ",".join(a for a in (e["REVIEWERS"] + "," + e["USERS"]).split(",") if a.strip())
env = {"WORKBENCH_AUTH": "cognito", "WORKBENCH_DB": "/tmp/workbench.db", "WORKBENCH_SEED_DEMO": "1",
       "WORKBENCH_SECOND_REVIEWER": e["SECOND_REVIEWER"], "WORKBENCH_REVIEWERS": e["REVIEWERS"],
       "WORKBENCH_ALLOWED_USERS": allowed, "WORKBENCH_COGNITO_DOMAIN": e["DOMAIN"],
       "WORKBENCH_COGNITO_ISSUER": e["ISSUER"], "WORKBENCH_COGNITO_CLIENT_ID": e["CLIENT_ID"],
       "WORKBENCH_PUBLIC_URL": e["URL"], "WORKBENCH_CSRF_KEY": secrets.token_hex(32)}
with open(sys.argv[1], "w") as f:
    json.dump({"Variables": env}, f)
PY
aws lambda update-function-configuration --function-name "$NAME" --environment "file://$WORK/env.json" >/dev/null
aws lambda wait function-updated-v2 --function-name "$NAME"

# One copy at most: the data lives in that copy's /tmp, and it caps what a flood of requests can cost.
if ! aws lambda put-function-concurrency --function-name "$NAME" --reserved-concurrent-executions 1 >/dev/null 2>&1; then
  echo "WARNING: could not limit the function to one copy (new accounts often have too little concurrency to"
  echo "reserve any). It still works, but two copies would each have their own demo data. See docs/aws-setup.md."
fi

echo "Adding the people who may sign in. Cognito emails each one a temporary password..."
for who in $(echo "$REVIEWERS,$USERS" | tr ',' ' '); do
  aws cognito-idp admin-create-user --user-pool-id "$POOL_ID" --username "$who" \
    --user-attributes Name=email,Value="$who" Name=email_verified,Value=true \
    --desired-delivery-mediums EMAIL >/dev/null 2>&1 || echo "  $who was not added (already there?)"
done

echo "Checking that nothing opens without sign-in..."
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
HEALTH="$(code "$URL/healthz")"
HOME_CODE="$(code "$URL/")"
AUDIT_CODE="$(code "$URL/audit")"
POST_CODE="$(code -X POST --data 'x=1' "$URL/requests")"
echo "  /healthz $HEALTH (want 200), / $HOME_CODE (want 303), /audit $AUDIT_CODE (want 303), POST $POST_CODE (want 401)"
aws logs put-retention-policy --log-group-name "/aws/lambda/$NAME" --retention-in-days 14 2>/dev/null || true
if [ "$HOME_CODE" = 200 ] || [ "$AUDIT_CODE" = 200 ] || [ "$POST_CODE" = 200 ] || [ "$POST_CODE" = 303 ]; then
  echo "STOP: a page answered without sign-in. Remove the URL now:"
  echo "  aws lambda delete-function-url-config --function-name $NAME"
  exit 1
fi
if [ "$HEALTH" != 200 ] || [ "$HOME_CODE" != 303 ] || [ "$AUDIT_CODE" != 303 ] || [ "$POST_CODE" != 401 ]; then
  # Not an open page, but not the answers expected either (a run against a simulator ends here too).
  echo "Could not confirm the sign-in gate: the answers above are not the expected ones. Check the function's"
  echo "logs in CloudWatch before using it, and tell Claude what they say."
  exit 1
fi

echo
echo "Done. Open $URL and sign in with the email and temporary password Cognito sent you."
echo "Take it all down with the commands in docs/aws-setup.md (user pool id $POOL_ID)."
