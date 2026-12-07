# Security

This repo holds a small web app, tests and a deploy script. The app is meant to run behind Azure App Service sign-in.

## Reporting a problem
Please don't open a public issue for a vulnerability. Once the repo is public, use GitHub's "Report a vulnerability" button on the Security tab.

## What CI blocks
- A secret in any commit (gitleaks, full history).
- A failed test (pytest).

## Adding a dependency
Ask Andrew first (CLAUDE.md). The app is standard library only on purpose.

## Don'ts
- Don't run the app on a public address in dev mode. It refuses to start, and the refusal is tested.
- Don't commit a database file. The `.gitignore` excludes `*.db`.
