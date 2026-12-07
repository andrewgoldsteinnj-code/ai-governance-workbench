#!/usr/bin/env bash
# Deploys the workbench to Azure App Service (Free F1, Linux) with Microsoft Entra sign-in.
#
# YOU run this, in Azure Cloud Shell (Bash). Claude did not run it and could not test it
# against a real Azure account. The app is tested locally; this script is not. If a step
# fails, docs/azure-setup.md has the same step in the portal.
#
# Usage (from the unzipped repo folder):
#   REVIEWERS="you@yourtenant.onmicrosoft.com" bash deploy/azure-appservice.sh
set -euo pipefail

: "${REVIEWERS:?Set REVIEWERS to your sign-in name, for example REVIEWERS=you@yourtenant.onmicrosoft.com}"
SUFFIX="${RANDOM}${RANDOM}"
APP="${APP:-aiwb-${SUFFIX}}"          # must be unique across Azure
RG="${RG:-rg-ai-workbench}"
PLAN="${PLAN:-plan-ai-workbench}"
LOCATION="${LOCATION:-swedencentral}"
RUNTIME="${RUNTIME:-PYTHON|3.12}"

echo "Subscription this will use:"
az account show --query "{name:name, id:id, state:state}" -o table
echo
echo "This creates one resource group, one FREE (F1) App Service plan and one web app."
echo "It should cost nothing, but a budget alert is your safety net."
read -r -p 'Have you created a $10 budget alert in Cost Management (docs/azure-setup.md, step 2)? Type yes to continue: ' ok
[ "$ok" = "yes" ] || { echo "Create the budget first, then run this again."; exit 1; }
read -r -p "Use the subscription above? Type yes to continue: " ok
[ "$ok" = "yes" ] || { echo "Run 'az account set --subscription <id>' and try again."; exit 1; }

if ! az webapp list-runtimes --os linux -o tsv | cut -f1 | grep -qxF "$RUNTIME"; then
  echo "Runtime $RUNTIME isn't offered. Pick one from this list and set RUNTIME=...:"
  az webapp list-runtimes --os linux -o tsv | grep -i python || true
  exit 1
fi

# One reviewer can't satisfy the "different person approves a High tier request" rule.
SECOND_REVIEWER=1
case "$REVIEWERS" in *,*) ;; *) SECOND_REVIEWER=0; echo "Only one reviewer: the second-reviewer rule for High tier will be off." ;; esac

echo "Creating resource group, plan and web app..."
az group create -n "$RG" -l "$LOCATION" -o none
az appservice plan create -g "$RG" -n "$PLAN" --is-linux --sku F1 -o none
az webapp create -g "$RG" -p "$PLAN" -n "$APP" --runtime "$RUNTIME" -o none

echo "Hardening and configuring..."
az webapp update -g "$RG" -n "$APP" --https-only true -o none
az webapp config set -g "$RG" -n "$APP" --min-tls-version 1.2 --ftps-state Disabled \
  --startup-file "python -m workbench" -o none
az webapp config appsettings set -g "$RG" -n "$APP" -o none --settings \
  WORKBENCH_AUTH=easyauth \
  "WORKBENCH_REVIEWERS=$REVIEWERS" \
  WORKBENCH_SECOND_REVIEWER="$SECOND_REVIEWER" \
  WORKBENCH_DB=/home/data/workbench.db \
  WORKBENCH_SEED_DEMO=1 \
  HOST=0.0.0.0 PORT=8000 WEBSITES_PORT=8000 \
  SCM_DO_BUILD_DURING_DEPLOYMENT=false

echo "Setting up Microsoft Entra sign-in..."
TENANT="$(az account show --query tenantId -o tsv)"
HOST_NAME="$(az webapp show -g "$RG" -n "$APP" --query defaultHostName -o tsv)"
CLIENT_ID="$(az ad app create --display-name "$APP" --sign-in-audience AzureADMyOrg \
  --web-redirect-uris "https://${HOST_NAME}/.auth/login/aad/callback" \
  --enable-id-token-issuance true --query appId -o tsv)"
# The secret goes straight into an app setting. It is never printed or written to a file.
SECRET="$(az ad app credential reset --id "$CLIENT_ID" --years 1 --query password -o tsv 2>/dev/null)"
az webapp config appsettings set -g "$RG" -n "$APP" -o none \
  --settings "MICROSOFT_PROVIDER_AUTHENTICATION_SECRET=$SECRET"
unset SECRET
# The sign-in settings are written as one auth v2 document. The older per-flag commands
# (az webapp auth update --action ...) fail on a new app, so this does not use them.
AUTH_JSON="$(mktemp)"
python3 -c "import json,sys;t,c=sys.argv[1:3];json.dump({'platform':{'enabled':True},'globalValidation':{'requireAuthentication':True,'unauthenticatedClientAction':'RedirectToLoginPage','redirectToProvider':'azureactivedirectory'},'identityProviders':{'azureActiveDirectory':{'enabled':True,'registration':{'openIdIssuer':'https://login.microsoftonline.com/'+t+'/v2.0','clientId':c,'clientSecretSettingName':'MICROSOFT_PROVIDER_AUTHENTICATION_SECRET'}}},'login':{'tokenStore':{'enabled':False}},'httpSettings':{'requireHttps':True}},open(sys.argv[3],'w'))" "$TENANT" "$CLIENT_ID" "$AUTH_JSON"
az extension add --name authV2 --only-show-errors
az webapp auth config-version upgrade -g "$RG" -n "$APP" -o none
az webapp auth set -g "$RG" -n "$APP" --body "@$AUTH_JSON" -o none
rm -f "$AUTH_JSON"

echo "Deploying the code..."
rm -f /tmp/workbench-app.zip
zip -qr /tmp/workbench-app.zip workbench -x '*/__pycache__/*'
az webapp deploy -g "$RG" -n "$APP" --src-path /tmp/workbench-app.zip --type zip -o none

echo
echo "Done. Open https://${HOST_NAME} and sign in (the first load can take a minute)."
echo "Then open https://${HOST_NAME}/whoami and check you are listed as a reviewer."
echo "To remove everything later:  az group delete -n $RG --yes --no-wait"
