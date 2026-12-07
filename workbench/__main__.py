"""Run the workbench: python -m workbench

Settings come from environment variables (nothing is read from files, and no
secret is ever printed):
  WORKBENCH_AUTH        easyauth (Azure App Service sign-in), googleiam (Cloud Run, Google sign-in)
                        or dev (local only). Default dev.
  WORKBENCH_AUDIENCE    googleiam only: the Cloud Run service URL the ID token must be issued for.
  WORKBENCH_REVIEWERS   comma-separated sign-in names of reviewers.
  WORKBENCH_ALLOWED_USERS  googleiam only: comma-separated emails that may sign in. Reviewers are added.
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
    cfg = Config(mode, env.get("HOST", "127.0.0.1"), int(env.get("PORT", "8000")),
                 secrets.token_bytes(32), env.get("WORKBENCH_DEV_USER", "dev@example.test"),
                 env.get("WORKBENCH_AUDIENCE", ""), allowed=allowed)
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
