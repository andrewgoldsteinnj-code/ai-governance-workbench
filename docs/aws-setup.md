# Putting the workbench on AWS

You run these steps. Claude wrote `deploy/aws-lambda.sh` on 2026-12-07 and ran it against a local simulator (below), but has **not run it against a real AWS account**, so expect to fix something on the first run. The app's Cognito sign-in, the Lambda entry point and the script's settings are covered by `tests/test_aws.py`, which uses a throwaway signing key and fake events, not AWS. If a command fails, tell Claude what it printed.

## What you get
- **One Lambda function** running the same app code, on Python 3.13, 256 MB, with a **function URL**. The URL's auth type is `NONE`, because a browser has no AWS credentials to send. That means anyone who finds the URL reaches the app, and the app is the gate.
- **An Amazon Cognito user pool** on the Lite plan for sign-in. Self sign-up is off: only the emails you pass in `REVIEWERS` and `USERS` get an account, and Cognito emails each one a temporary password. The app also keeps its own allowlist (`WORKBENCH_ALLOWED_USERS`), so a pool account that is not on the list is still refused.
- **How sign-in works:** any page without a valid session sends you to Cognito's sign-in page. Cognito sends you back with a one-time code. The app swaps the code for an ID token (with PKCE, and no client secret exists), checks the token's signature against the pool's published keys plus issuer, audience, `token_use` and expiry, and keeps it in a `Secure; HttpOnly; SameSite=Lax` cookie for one hour. Every request checks the token again. The signature code is the same hand-written check used for Google (`workbench/gauth.py`), and it has not been independently audited.
- **Forms** still need the per-user CSRF token and a same-origin `Origin`. The key that signs those tokens is made by the script, stored only in the function's settings and never printed.
- **One IAM role** that may only write the function's logs (`AWSLambdaBasicExecutionRole`). The script makes no access keys.
- **At most one copy running** (reserved concurrency 1), which also caps what a flood of requests can cost. New accounts sometimes have too little concurrency to reserve any; the script warns and carries on.
- **Data is kept in `/tmp`** inside the running copy and is **lost when Lambda recycles it**, often after a few idle minutes. Demo data is added again each time. This is a demo, not a place to keep real decisions. Durable storage (for example DynamoDB) is in NEXT.md.

## Cost
Checked on 2026-12-07 on AWS's pages: Lambda's free tier is 1 million requests and 400,000 GB-seconds a month, and Cognito Lite and Essentials have a free tier of 10,000 monthly active users that does not expire. Log storage in CloudWatch is small but not zero; the script keeps logs for 14 days. Check the pricing pages before you rely on "free". **A budget alert tells you about spending. It doesn't stop it.**

## Step 1: AWS account (you)
Any account where you can create IAM roles, Lambda functions and Cognito user pools. Sign in to the console as yourself. Claude never enters your passwords or approves prompts for you.

## Step 2: set a $10 budget alert (you, before anything else)
Billing and Cost Management, then Budgets, then Create budget. Use the monthly cost budget template, $10, alerts sent to your email.

## Step 3: get the code into AWS CloudShell (you)
Open CloudShell (the `>_` icon at the top of the console) in the region you want, `us-east-1` by default. Clone the repo, then `cd` into it:
```
git clone https://github.com/andrewgoldsteinnj-code/ai-governance-workbench
cd ai-governance-workbench
```

## Step 4: run the script (you)
```
REVIEWERS="you@example.com" bash deploy/aws-lambda.sh
```
It asks two yes/no questions (budget alert, and account and region), then creates the role, the user pool and its sign-in domain, the function and its URL, and the app client. It adds the listed people and then checks from CloudShell that `/healthz` answers 200, that `/` and `/audit` send you to sign-in (303), and that a form post without sign-in gets 401. If any page answers without sign-in, it stops and prints the command that removes the URL. With one reviewer the second-reviewer rule for High tier is turned off. `USERS="a@example.com"` adds people who may sign in but are not reviewers.

Running the script again only uploads new code.

## Step 5: open it (you)
Open the URL the script prints. Sign in with your email and the temporary password from Cognito's email, then set a new password. `/auth/logout` signs you out of the app and of Cognito.

## Simulated run with moto (Dec 7)
At Andrew's request Claude ran the script against [moto](https://moto.readthedocs.io/), a free local AWS simulator, in a throwaway environment. moto is **not** a dependency of this repo. `tests/test_aws_moto.py` repeats the token part and is skipped unless moto is installed.

What it showed:
- Every AWS CLI command in the script ran in order: role, user pool (Lite, admin-only sign-up), domain, function (Python 3.13, arm64, 256 MB), URL (auth type NONE), both invoke permissions, app client (code flow, no secret, the right callback), settings, one reserved copy and three users. Running it again only uploaded code.
- **Bug found and fixed:** AWS CLI v1 downloads any argument that starts with `https://`, so the callback URLs broke the app client step. They now go in a JSON file. CloudShell's CLI v2 does not do this, but the script now works with both.
- An ID token signed by moto's Cognito passed the app's check; its access token and a token for another client were refused. A user in the pool but not on the allowlist was sent back to sign-in. Through the Lambda handler, with the settings the script wrote, a signed-in reviewer saw the requests page and a form post with the CSRF token was accepted.
- moto hands `email_verified` on as the text `"true"`. AWS documents it as `true`. The app now accepts both for Cognito, and nothing else.
- The final check can't reach a simulated URL, so the run ended with "Could not confirm the sign-in gate". That check now fails the run on any unexpected answer, not only on an open page.

What a simulator can't show: Cognito's real sign-in page and its redirect back, the `Host` header a real function URL sends, IAM propagation delays, Cognito's emails, real permission checks and real prices. Those still need the real run.

## Known risks of this untested path
- The URL is reachable by anyone. The only gates are Cognito sign-in, the app's token check and its allowlist. There is no rate limit beyond the single running copy, and no WAF. Putting CloudFront and AWS WAF in front costs money, so ask first (NEXT.md).
- If a form answers "Cross-site request refused", the function URL sent a `Host` the origin check does not expect. The check stays on. Tell Claude and it will be fixed with a test.
- The app fetches the user pool's public keys from Cognito on first use. If that fails, every sign-in is refused (fails closed).
- Cognito's own email sender has a low daily limit, which is fine for a handful of people.
- The ID token in the cookie is valid for an hour even after you remove someone from the pool. Removing them from `WORKBENCH_ALLOWED_USERS` takes effect on the next request.

## Take it down
Replace POOL_ID with the id the script printed (or find it under Cognito, User pools):
```
aws lambda delete-function --function-name ai-workbench
aws cognito-idp delete-user-pool-domain --user-pool-id POOL_ID --domain "$(aws cognito-idp describe-user-pool --user-pool-id POOL_ID --query UserPool.Domain --output text)"
aws cognito-idp delete-user-pool --user-pool-id POOL_ID
aws iam detach-role-policy --role-name ai-workbench-lambda --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam delete-role --role-name ai-workbench-lambda
aws logs delete-log-group --log-group-name /aws/lambda/ai-workbench
```
