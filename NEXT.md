# Next

- Make `deploy/gcp-cloudrun.sh` grant `roles/run.builder` to the compute account (it was granted by hand on the first run) or check for it first.
- Try a deploy as `workbench-deployer` through impersonation, and trim its roles to what is really needed.
- Run `deploy/gcp-cloudrun.sh` on Google Cloud, check sign-in through the proxy, and fix what it gets wrong (the proxy and the CSRF origin check are the likeliest). Check the Google ID token against a real token.
- Get the signature check in `workbench/gauth.py` reviewed by someone who does crypto, or swap it for a vetted library (needs Andrew's OK).
- Still open (kept private on Dec 7): decide how to gate the Cloud Run URL: open it behind the app allowlist (after a security review of `gauth.py` and a test with a real token from the browser path) or keep it private. Rate limits are not built in; max one instance caps cost.
- From the Dec 7 independent review of the token code (all low, none bypass the gate): expire cached Google keys after about an hour; bind the allowlist to the Google subject (`sub`) on first sign-in, so a reassigned mailbox does not inherit access; pin the expected Host for the origin check (a DNS rebinding page could otherwise reach the local proxy); refuse `|` and `*` in REVIEWERS and USERS in the deploy script.
- Durable storage on Google Cloud (Cloud SQL or Firestore). Costs money, so ask first.
- Look at GPU or batch work (Cloud Run GPUs or jobs) once the trial is upgraded, if other models are wanted.
- Finish the Azure run: get sign-in past the admin approval (or use a directory Andrew controls), then check `/whoami` and the demo data. Re-run the fixed script end to end on a clean group.
- Run the Azure skill against a real AI deployment and fix what the commands get wrong.
- Send audit entries to a separate store so a full rewrite of the log can be detected.
- Paid version: Key Vault for settings, private endpoints, a container or Azure SQL, Application Insights.
- Entra groups for reviewers instead of a list of names.
- Email or Teams message to the requester when a decision is made.
- Reminders when a review date is close.
- Model card and AI use case records (the AI governance plan's intake fields).
- Map each tier to the NIST AI RMF and ISO/IEC 42001 controls the program should apply.
- Pull the questionnaire in from ai-vendor-risk with a script instead of copying by hand.
