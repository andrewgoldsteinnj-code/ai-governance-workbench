"""Run the workbench: python -m workbench

Settings come from environment variables (nothing is read from files, and no
secret is ever printed):
  WORKBENCH_AUTH        easyauth (Azure App Service sign-in), googleiam (Cloud Run, Google sign-in),
                        cognito (AWS Lambda, Amazon Cognito sign-in) or dev (local only). Default dev.
  WORKBENCH_AUDIENCE    googleiam only: the Cloud Run service URL the ID token must be issued for.
  WORKBENCH_REVIEWERS   comma-separated sign-in names of reviewers.
  WORKBENCH_ALLOWED_USERS  googleiam and cognito: comma-separated emails that may sign in. Reviewers are added.
  WORKBENCH_COGNITO_DOMAIN, WORKBENCH_COGNITO_ISSUER, WORKBENCH_COGNITO_CLIENT_ID, WORKBENCH_PUBLIC_URL
                        cognito only: the user pool's sign-in domain, its issuer URL, the app client ID
                        and this app's own https address. See deploy/aws-lambda.sh.
  WORKBENCH_CSRF_KEY    64 hex characters. Signs form tokens so every instance accepts them. Required in
                        cognito mode, where Lambda can run more than one copy. Otherwise a random key per start.
  WORKBENCH_DB          path to the SQLite file. Default ./workbench.db
  HOST, PORT            bind address and port. Default 127.0.0.1:8000
  WORKBENCH_DEV_USER    the signed-in user in dev mode.
  WORKBENCH_SEED_DEMO   1 to add two fictional example requests when the database is empty.
  WORKBENCH_SECOND_REVIEWER  0 to let one reviewer assess and approve a High tier request. Default 1.
"""
from __future__ import annotations

import os
import secrets
import sys
from http.server import ThreadingHTTPServer

from .core import Workbench
from .store import Store
from .web import Config, Handler


def build(env=os.environ) -> tuple[Workbench, Config]:
    mode = env.get("WORKBENCH_AUTH", "dev")
    reviewers = {r for r in env.get("WORKBENCH_REVIEWERS", "").split(",") if r.strip()}
    if mode == "dev" and not reviewers:
        reviewers = {env.get("WORKBENCH_DEV_USER", "dev@example.test")}
    if not reviewers:
        raise SystemExit("WORKBENCH_REVIEWERS is required, or nobody can review requests.")
    allowed = {a for a in env.get("WORKBENCH_ALLOWED_USERS", "").split(",") if a.strip()} | reviewers
    csrf_hex = env.get("WORKBENCH_CSRF_KEY", "")
    if csrf_hex:
        try:
            csrf_key = bytes.fromhex(csrf_hex)
        except ValueError:
            raise ValueError("WORKBENCH_CSRF_KEY must be hex") from None
        if len(csrf_key) < 32:
            raise ValueError("WORKBENCH_CSRF_KEY must be at least 64 hex characters")
    elif mode == "cognito":
        raise ValueError("WORKBENCH_CSRF_KEY is required in cognito mode")
    else:
        csrf_key = secrets.token_bytes(32)
    cognito = {"domain": env.get("WORKBENCH_COGNITO_DOMAIN"), "issuer": env.get("WORKBENCH_COGNITO_ISSUER"),
               "client_id": env.get("WORKBENCH_COGNITO_CLIENT_ID"), "public_url": env.get("WORKBENCH_PUBLIC_URL")}
    cfg = Config(mode, env.get("HOST", "127.0.0.1"), int(env.get("PORT", "8000")),
                 csrf_key, env.get("WORKBENCH_DEV_USER", "dev@example.test"),
                 env.get("WORKBENCH_AUDIENCE", ""), allowed=allowed, cognito=cognito)
    db_path = env.get("WORKBENCH_DB", "workbench.db")
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    store = Store(db_path)
    wb = Workbench(store, reviewers, env.get("WORKBENCH_SECOND_REVIEWER", "1") != "0")
    if env.get("WORKBENCH_SEED_DEMO") == "1":
        wb.seed_demo()
    return wb, cfg


def main() -> None:
    try:
        wb, cfg = build()
    except ValueError as e:
        raise SystemExit(f"error: {e}") from None
    Handler.wb, Handler.cfg = wb, cfg
    server = ThreadingHTTPServer((cfg.host, cfg.port), Handler)
    sys.stderr.write(f"workbench listening on {cfg.host}:{cfg.port} (auth={cfg.mode}, reviewers={len(wb.reviewers)})\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
