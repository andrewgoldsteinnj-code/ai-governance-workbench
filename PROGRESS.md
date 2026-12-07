# Progress

## 2026-12-07: v0.1
- Intake, tiering, vendor assessment, decision, inventory and a hash-chained audit log.
- Rules for separation of duties, risk acceptance and review dates, with tests.
- Web layer with Entra sign-in headers, CSRF tokens, escaping and security headers, tested over real HTTP.
- Fictional demo data (Scout and Clearpath Notes) from the vendor risk examples.
- Azure Free plan deploy script and setup guide. Not yet run on Azure.

## 2026-12-07: local check
- Added `scripts/check.sh` (copied from appsec-pipeline PR #3) and `.appsec-check.env`: tests, gitleaks, OSV-Scanner and Semgrep run on the developer machine with the same pins and gates as CI. CI is unchanged. Ran it here: all stages PASS (Semgrep through a sandbox-only docker wrapper for the egress proxy CA, not in the repo).
