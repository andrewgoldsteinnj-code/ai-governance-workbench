# Putting the workbench on Azure (free tier)

You do these steps yourself. Claude never creates Azure resources or sees your card. The script in `deploy/` has not been tested against a real Azure account, so if a command fails, use the portal version of that step.

## What this costs, and what's checked
- The web app runs on the **App Service Free (F1) plan**. Microsoft's limits page lists Free as Linux code-only, 1 GB storage, 60 CPU minutes a day, and sign-in (Authentication and Authorization) available on every tier including Free. Source: [Azure subscription and service limits](https://learn.microsoft.com/azure/azure-resource-manager/management/azure-subscription-service-limits#azure-app-service-limits).
- When you go over the daily CPU quota, the app stops and answers 403 until midnight UTC. Source: [App Service quotas](https://learn.microsoft.com/azure/app-service/web-sites-monitor).
- The free account gives a **$200 credit for 30 days** and some services free for 12 months, but you must switch to pay-as-you-go within 30 days or when the credit runs out to keep using the free services. Source: [Azure free account offer](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0017g/). You don't need to switch for this app to run on F1 during the first 30 days.
- There's no Key Vault, private endpoint or container registry in this setup, because those cost money or aren't available on the Free plan. See DECISIONS D5.
- **A budget alert tells you about spending. It doesn't stop it.**

## Step 1: create the free account (you)
1. Go to azure.microsoft.com/free and sign in with a Microsoft account.
2. Enter a phone number and a card. Microsoft uses the card to verify you; the free account doesn't charge it unless you upgrade.
3. Finish sign-up and open portal.azure.com.

## Step 2: set the $10 budget alert (you, before anything else)
1. In the portal search bar, type **Cost Management** and open it.
2. Choose **Budgets**, then **Add**.
3. Scope: your subscription. Name: `ten-dollar-guard`. Reset period: Monthly. Amount: **10**.
4. Alert conditions: add three, at **50%**, **80%** and **100%** of the budget, type **Actual**. Put your email address in the alert recipients.
5. Save. Budgets are checked about once a day, so an alert can arrive late.

If the portal says budgets aren't available for your subscription type, tell Claude. Don't continue without some spending check; the Cost analysis page is the fallback, checked daily.

## Step 3: get the code into Cloud Shell (you)
1. On GitHub, open the repo, choose **Code, Download ZIP**.
2. In the Azure portal, click the **Cloud Shell** icon (`>_`, top bar). Choose **Bash**. If it asks for storage, accept the default.
3. Use the Cloud Shell upload button to upload the ZIP.
4. Run:
   ```
   unzip ai-governance-workbench-*.zip
   cd ai-governance-workbench-*/
   ```

## Step 4: run the script (you)
In Cloud Shell, use your own sign-in name. If you aren't sure what it is, use the email you signed up with. Step 5 shows what the site actually sees.
```
REVIEWERS="you@example.com" bash deploy/azure-appservice.sh
```
It asks you to confirm the budget and the subscription, then creates one resource group, one Free plan and one web app, sets up Microsoft Entra sign-in for your own directory only, and uploads the code. The sign-in secret goes straight into an app setting and is never printed.

## Step 5: check it
1. Open the address the script prints. Sign in. The first load can take a minute, because the Free plan sleeps when idle.
2. Open `/whoami`. If it says you aren't a reviewer, copy the name it shows into **Settings, Environment variables, WORKBENCH_REVIEWERS** in the portal, and save.
3. Two fictional demo requests, Scout and Clearpath Notes, are there to look at. They're marked demo.

## After the first 30 days
The credit expires. Either delete everything (`az group delete -n rg-ai-workbench --yes --no-wait`) or upgrade to pay-as-you-go to keep the free services, with the budget alert already in place. Decide on day 25, not day 31.

## Things that went wrong on the first real run (Dec 7)
- Azure for Students only allows a short list of regions. East US was refused with a policy error, so the script's default region was changed. North Central US then failed because the student subscription had 0 free-plan (F1) instances there, so the working run used `LOCATION=swedencentral`. Check the list with `az policy assignment list --query "[].parameters.listOfAllowedLocations.value"` and set `LOCATION=` if yours differs.
- The runtime name check failed because the CLI prints names like `PYTHON|3.12`, not `PYTHON:3.12`. Fixed in the script.
- The first deploy leaves an empty resource group behind if the plan step fails. Delete it with `az group delete -n rg-ai-workbench --yes` before running again with a different region.
- The sign-in step used `az webapp auth update --action RedirectToLoginPage`, which the CLI rejects on a new app. The script now writes one auth v2 settings file and applies it with the `authV2` CLI extension, and the app secret goes into an app setting, not a command argument.
- Sign-in then stopped at "Approval required": the college tenant does not let ordinary users consent to a new app, so a tenant admin has to approve it, or the app has to live in a directory you control.
- A new subscription has to register the `Microsoft.Web` provider on first use. It happens by itself and can take a few minutes.

## Known limits of this setup
- The data (a SQLite file in `/home/data`) lives on App Service's shared file storage. It survives restarts, but SQLite on network storage can hit locking problems under heavy use. This is a single-user demo, not a production database.
- Free plan: no custom domain with TLS, no Always On, no private networking, one instance.
- Anyone in your Entra directory can sign in as a requester. On a new free account that is only you.
