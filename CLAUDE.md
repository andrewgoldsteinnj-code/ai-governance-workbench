# AI Governance Workbench: rules for Claude Code

Read DECISIONS.md before starting work. Log finished work in PROGRESS.md.

## Rules
- Build fresh. No code, configs or client details from any company or college. Vendors in demo data are fictional.
- No secrets ever. Never commit keys, tokens, connection strings or .env files. The app reads settings from environment variables only.
- Standard library only. Ask Andrew before adding any dependency or anything that costs money.
- Never create Azure resources. Andrew runs deploy/azure-appservice.sh himself. Keep the Free plan and the budget gate in that script.
- Treat every form value, header and sign-in name as untrusted. Escape on output, use parameterized SQL, keep the CSRF check on every POST.
- Rules about who may do what live in workbench/core.py and have tests. Change the test with the rule.
- `workbench/vendor_risk.py` and `workbench/data/` are copied from ai-vendor-risk. Don't edit them here.
- Plain writing: no em dashes, no filler. `tests/test_content.py` checks the em dash rule.
- Domains and addresses in demo data use the reserved `.example` or `.test` names.
- The README says it was built with Claude Code and reviewed by Andrew Goldstein, and lists known limits. Don't claim anything about Azure that wasn't run.
- Andrew reviews every change. Claude may merge a PR only after Andrew says yes to that PR in chat, GitHub shows no conflicts, and `scripts/check.sh` passes on it merged with the latest main (DECISIONS D10). A merge to main deploys to Cloud Run. Small and done beats big. New ideas go in NEXT.md.

## Workflow
- Work on a feature branch and open a draft PR. Never push to main.
- Tests must pass before finishing (a Stop hook runs `pytest -q`).
- Dev tools: `pip install -r requirements-dev.txt`.
- Before every push or PR, run `scripts/check.sh` (tests, secret scan, dependency scan, Semgrep, the same checks CI runs) and paste its summary block into the PR description. GitHub Actions may be unavailable, so don't rely on it. `scripts/check.sh --install-hook` runs it on every push.
