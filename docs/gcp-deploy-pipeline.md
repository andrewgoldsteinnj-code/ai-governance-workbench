# Deploy on merge with Cloud Build (DECISIONS D8)

Researched and written by Claude on 2026-12-07. **Not yet run on Google Cloud.** The scripts were checked with `bash -n` and the guard with tests that fake `gcloud` (`tests/test_cloudbuild.py`). If a command fails, tell Claude what it printed.

## The question
How can Claude get changes onto the Cloud Run service without anyone pasting a key, a token or a password into a chat or a file?

## Three routes looked at

**1. Google's Cloud Run MCP server.** Google runs one at `https://run.googleapis.com/mcp` ([guide](https://docs.cloud.google.com/run/docs/use-cloud-run-mcp)). It signs in with OAuth and IAM, and does not accept API keys. Its tools list and describe services and deploy from an image, a source archive or inline files. To use it from Claude you would make an OAuth client in the project and add a custom connector to your Claude account. Calls would run as *you* (an Owner), limited by the OAuth scope (`run` or `run.readonly`) and the `roles/mcp.toolUser` role. Good for a read-only status view later. Not chosen for deploys: it acts with your own identity, it skips the review and merge step, and I could not confirm how Claude's connector handles Google's redirect address.

**2. Google's skills repo** ([google/skills](https://github.com/google/skills)). Read `cloud-run-basics`, `google-cicd-deploy` and `google-cloud-recipe-auth`. They are guidance, not access. They agree with this plan: no service account keys, impersonation for people, Workload Identity Federation for outside systems, and the role list for image deploys. Two things to know before installing them: they tell an agent to tag every `gcloud` command with a usage label (the skill and version only, no user data, and you can ask for it to be left off), and `cloud-run-basics` recommends `--no-invoker-iam-check` for public services. That flag makes a service public without an `allUsers` entry, so the guard below checks for it too.

**3. GitHub as the deployer.** Two ways:
- *GitHub Actions with Workload Identity Federation.* No stored secret at all: GitHub's signed job token is swapped for a one-hour Google token. The cleanest. But it needs GitHub Actions, which were not available for this repo, so it was not used.
- *A Cloud Build trigger connected to the repo.* Google watches the repo and runs `cloudbuild.yaml` in your project, on your credits. You approve the Cloud Build GitHub App in your browser, and Google keeps the GitHub token it gets in Secret Manager in your project ([how the connection works](https://docs.cloud.google.com/build/docs/automating-builds/github/connect-repo-github)). Builds get 2,500 free build-minutes a month at the default size ([pricing](https://cloud.google.com/build/pricing)). No Google credential ever goes to GitHub or to Claude.

## Choice: Cloud Build trigger, deploy on merge
- Claude never holds a Google credential. Claude opens a PR, Andrew says yes, the PR is merged, Google tests and deploys.
- Until Dec 7 each build also waited for Andrew to click Approve in Google Cloud. That step was dropped at Andrew's request (DECISIONS D10); see "What deploys without a click" below.
- It does not need GitHub Actions.
- It keeps the rule that nothing merges without Andrew's yes.
- Trade-off: one stored secret exists (the GitHub App token), held by Google in your project and read only by Google's Cloud Build agent. The Actions route has none, and is the better option if Actions become available (NEXT.md).

## Improvements found while planning, and built in
- **Approval on every build (dropped Dec 7, D10).** `main` cannot be protected on this repo's GitHub plan, so anyone with write access, including Claude's GitHub access, could push to `main`. `--require-approval` made every build wait for a click in Google Cloud. It is now off.
- **Guard before and after the deploy** (`deploy/cloudbuild-guard.sh`, `deploy/cloudbuild_guard.py`). Refuses if the service is public (an `allUsers` or `allAuthenticatedUsers` entry, or the Invoker check turned off), is not in `googleiam` mode, has an empty allowlist, or allows more than one instance. It never creates a service.
- **Code only.** The deploy step sets the image and `--max-instances=1`. It does not touch settings, the allowlist or who may open the app, so no emails sit in the repo or the trigger.
- **Least privilege.** `workbench-ci` gets Cloud Run Developer on this one service (it can update the service but cannot change who may call it), Artifact Registry Writer on one repository, Service Account User on the service's own identity, and log writing. No keys, no Owner or Editor, and its roles do not expire, unlike `workbench-deployer`'s.
- **Tests before deploy**, the image tagged with the commit, and an image cleanup policy (keep the newest 5, delete older than 14 days) so storage stays near zero.

## Steps (you, in Cloud Shell)
1. Merge this PR, then get the new code into Cloud Shell (`git pull`, or upload as before).
2. Run `bash deploy/gcp-cloudbuild-setup.sh`. It asks about the budget alert and the project, then creates the pieces above. During the GitHub step, open the link it prints, authorize the Cloud Build GitHub App, and choose **Only select repositories** with just this repo.
3. Start the first run: `gcloud builds triggers run workbench-deploy-main --region us-central1 --branch main`, or merge anything to main.
4. If it fails, send Claude the step name and the error. If the deploy step says permission denied, grant `roles/run.developer` on the project instead of the one service (a wider grant), and tell Claude.

## First real run (Dec 7)
Claude drove Cloud Shell; Andrew clicked the GitHub and approval prompts.
- The runtime account already had a conditional grant, so adding Service Account User needed `--condition=None`. Fixed in the script.
- Creating the GitHub connection failed until Google's Cloud Build agent (`service-PROJECT_NUMBER@gcp-sa-cloudbuild.iam.gserviceaccount.com`) had Secret Manager Admin, so it can store the GitHub token. The script now grants it.
- The Cloud Build GitHub App was first installed on all repositories by mistake and was changed to this repository only a few minutes later, before any trigger existed.
- First approved build (`4eec8c1`): tests passed in Cloud Build, then the guard stopped the build because Google's slim gcloud image has no `python3`. It failed closed and nothing was deployed. The guard is now two steps: read with gcloud, check with Python. The Python check was run by hand in Cloud Shell against the live service and passed (private, googleiam, allowlist, 1 instance). Anonymous requests still get 403.

- Second approved build (`c9e0a69`): all 8 steps passed, both guards included. Revision `ai-workbench-00009-vc6` serves image tag `c9e0a69`. A check from Cloud Shell afterwards: guard passes, anonymous request gets 403.

## What deploys without a click (D10)
Google's pipeline checks only this, on every push to main: the tests pass, the service is still private and in `googleiam` mode with an allowlist and one instance at most (before and after the deploy), and the deploy changes the image only. It does not check for merge conflicts, secrets, vulnerable dependencies or what the code does.

Those checks happen before the merge instead. Before Claude asks Andrew for a yes, it runs `scripts/check.sh` (tests, secret scan, dependency scan, Semgrep when Docker runs) on the PR branch merged with the latest main, confirms GitHub reports the PR as mergeable, and puts the results in the PR. Claude merges only after Andrew says yes to that PR in chat.

What this gives up: nothing on Google's side now stops a push to `main` that skipped Andrew, including one made with Claude's GitHub access. Only Claude's rules (never push to main, merge only on Andrew's yes) stand in the way. The guard still keeps the service private, but the deployed code runs as the service's identity, the project's default compute account, whose roles were not checked. To put the click back: `gcloud builds triggers update github workbench-deploy-main --region us-central1 --require-approval`.

## Risks and limits
- The role list follows Google's docs and skills and worked on one real project.
- Every image in `cloudbuild.yaml` and the `Dockerfile` is pinned by digest (looked up Dec 29, 2026). A pinned image stops getting security fixes until someone bumps it, so Dependabot or a monthly check has to do that. Dependabot's Docker support reads the `Dockerfile` only, not `cloudbuild.yaml`, so the build images are bumped by hand.
- The build now runs a secret scan (gitleaks, over the checked-out files, not the git history) and a dependency scan (OSV-Scanner, pinned and checksum checked, on `requirements-dev.txt`) before it builds. Neither has run on Google Cloud yet. The dependency scan downloads one binary from GitHub at build time.
- Still on the GCP side, for Andrew: give the build its own least-privilege service account and check the roles of the default compute account the service runs as (see NEXT.md).
- Without the approval step, a push to `main` deploys. Review happens at the yes in chat, before the merge.
- The trigger's GitHub token in Secret Manager can read the repos you allowed the app to see.

## Take it down
```
gcloud builds triggers delete workbench-deploy-main --region us-central1
gcloud builds repositories delete ai-governance-workbench --connection workbench-github --region us-central1
gcloud builds connections delete workbench-github --region us-central1
gcloud artifacts repositories delete workbench --location us-central1
gcloud iam service-accounts delete workbench-ci@PROJECT_ID.iam.gserviceaccount.com
```
Then delete the GitHub token secret the connection made (`gcloud secrets list` shows it) and uninstall the Cloud Build GitHub App on GitHub (Settings, Applications). Deleting the service account also drops its role grants.
