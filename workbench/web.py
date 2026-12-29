"""The web layer: sign-in identity, CSRF, routing and server-rendered pages.

No framework. Identity comes from Azure App Service sign-in headers (easyauth
mode), from a Google-signed ID token checked here (googleiam mode, for Cloud
Run), from an Amazon Cognito sign-in that this app runs itself (cognito mode,
for AWS Lambda) or, for local use only, from an environment variable (dev mode).
"""
from __future__ import annotations

import base64
import csv
import io
import hashlib
import hmac
import json
import re
import secrets
import sys
import urllib.request
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlencode, urlsplit

from . import costpages, risk
from .gauth import GoogleKeys, TokenError, cognito_keys, verify_cognito_token, verify_id_token
from .core import ANSWERS, MAX_EXCEPTION_DAYS, REVIEW_SOON_DAYS, STALE_OPEN_DAYS, PolicyError, Workbench

MAX_BODY = 128 * 1024
# Sign-in names look like name@domain, or live.com#name@domain for some guest accounts.
USER_RE = re.compile(r"^[\w.+\-@'#~ ]{1,200}$")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
SESSION_COOKIE = "wb_id"     # cognito mode: the Cognito ID token, checked on every request
LOGIN_COOKIE = "wb_login"    # cognito mode: state and PKCE verifier while sign-in is in progress
COGNITO_DOMAIN_RE = re.compile(r"^https://[a-z0-9-]{1,63}\.auth\.[a-z0-9-]{1,30}\.amazoncognito\.com$")
COGNITO_ISSUER_RE = re.compile(r"^https://cognito-idp\.[a-z0-9-]{1,30}\.amazonaws\.com/[\w-]{1,60}$")

CSS = """
body{font:16px/1.5 system-ui,sans-serif;margin:0;color:#1b1f24;background:#f6f7f9}
header{background:#14213d;color:#fff;padding:.7rem 1.2rem;display:flex;gap:1.2rem;align-items:center;flex-wrap:wrap}
header a{color:#fff;text-decoration:none}header a:hover{text-decoration:underline}
header .who{margin-left:auto;font-size:.9rem;opacity:.85}
main{max-width:60rem;margin:1.2rem auto;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.15rem;margin-top:1.6rem}
table{border-collapse:collapse;width:100%;background:#fff}
th,td{border:1px solid #d5d9df;padding:.4rem .6rem;text-align:left;vertical-align:top}
th{background:#eceff3}
.tier{display:inline-block;padding:.05rem .5rem;border-radius:.6rem;font-weight:600;font-size:.85rem}
.Low{background:#d9f2e3;color:#14532d}.Medium{background:#fdf0c4;color:#713f12}.High{background:#fbd5d5;color:#7f1d1d}
.badge{background:#e0e7ff;color:#1e3a8a;border-radius:.4rem;padding:0 .4rem;font-size:.8rem}
.err{background:#fbd5d5;border:1px solid #b91c1c;padding:.6rem 1rem;border-radius:.4rem}
.note{background:#eef2ff;border:1px solid #a5b4fc;padding:.6rem 1rem;border-radius:.4rem}
label{display:block;margin:.7rem 0 .2rem;font-weight:600}
input[type=text],textarea,select{width:100%;max-width:100%;box-sizing:border-box;padding:.4rem;font:inherit}
fieldset{border:1px solid #d5d9df;background:#fff;margin:.8rem 0}
fieldset label{font-weight:400;margin:.2rem 0}
button{font:inherit;padding:.5rem 1rem;background:#14213d;color:#fff;border:0;border-radius:.3rem;cursor:pointer}
button.danger{background:#991b1b}
small,.muted{color:#52606d}
.overdue{color:#991b1b;font-weight:600}
td.red,td.out-refuse{background:#fbd5d5;color:#7f1d1d;font-weight:600}
td.amber,td.out-human{background:#fdf0c4;color:#713f12;font-weight:600}
td.green,td.out-route{background:#d9f2e3;color:#14532d;font-weight:600}
"""


def esc(value) -> str:
    return escape(str(value), quote=True)


def tier_badge(tier: str | None) -> str:
    return f'<span class="tier {esc(tier)}">{esc(tier)}</span>' if tier in risk.TIERS else "-"


def exchange_code(domain: str, form: dict) -> dict:
    """Swap a sign-in code for tokens at the Cognito token endpoint. The domain is checked in Config."""
    req = urllib.request.Request(domain + "/oauth2/token", data=urlencode(form).encode("ascii"), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "workbench"})
    with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 - https Cognito domain, checked in Config
        return json.loads(resp.read(100_000))


class Config:
    def __init__(self, mode: str, host: str, port: int, csrf_key: bytes, dev_user: str = "dev@example.test",
                 audience: str = "", keys: GoogleKeys | None = None, allowed=(), cognito: dict | None = None,
                 exchange=exchange_code):
        if mode not in ("easyauth", "googleiam", "cognito", "dev"):
            raise ValueError("WORKBENCH_AUTH must be easyauth, googleiam, cognito or dev")
        if mode == "dev" and host not in LOOPBACK:
            raise ValueError("dev sign-in is only allowed when bound to 127.0.0.1")
        if mode == "googleiam" and not [a for a in audience.split(",") if a.strip()]:
            raise ValueError("WORKBENCH_AUDIENCE is required in googleiam mode (the service URL)")
        # Who may sign in at all in googleiam mode, lower case. Empty means nobody, so it must be set.
        self.allowed = frozenset(a.strip().lower() for a in allowed if "@" in a)
        if mode in ("googleiam", "cognito") and not self.allowed:
            raise ValueError(f"WORKBENCH_ALLOWED_USERS is required in {mode} mode (who may sign in)")
        # cognito mode: domain (sign-in pages), issuer (user pool), client_id and public_url (this app's https URL).
        c = {k: (v or "").strip().rstrip("/") for k, v in (cognito or {}).items()}
        self.cognito = c
        if mode == "cognito":
            if not COGNITO_DOMAIN_RE.match(c.get("domain", "")):
                raise ValueError("WORKBENCH_COGNITO_DOMAIN must be https://PREFIX.auth.REGION.amazoncognito.com")
            if not COGNITO_ISSUER_RE.match(c.get("issuer", "")):
                raise ValueError("WORKBENCH_COGNITO_ISSUER must be https://cognito-idp.REGION.amazonaws.com/POOL_ID")
            if not re.fullmatch(r"[\w]{1,128}", c.get("client_id", "")):
                raise ValueError("WORKBENCH_COGNITO_CLIENT_ID is required in cognito mode")
            if not re.fullmatch(r"https://[\w.-]{1,253}", c.get("public_url", "")):
                raise ValueError("WORKBENCH_PUBLIC_URL must be the app's https address, with no path")
        self.exchange = exchange
        self.mode, self.host, self.port, self.csrf_key, self.dev_user = mode, host, port, csrf_key, dev_user.lower()
        # One or more accepted token audiences, comma separated.
        self.audience = tuple(a.strip() for a in audience.split(",") if a.strip())
        self.keys = keys or (cognito_keys(c["issuer"]) if mode == "cognito" else GoogleKeys())


def identity(cfg: Config, headers) -> tuple[str, str] | None:
    """Return (user, user id) or None. The platform sets these headers after sign-in."""
    if cfg.mode == "easyauth":
        name = headers.get("X-MS-CLIENT-PRINCIPAL-NAME", "")
        pid = headers.get("X-MS-CLIENT-PRINCIPAL-ID", "")
        if not name or not pid or not USER_RE.match(name):
            return None
        return name.lower(), pid
    if cfg.mode == "googleiam":
        auth = headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            print("sign-in refused: no bearer token on the request", file=sys.stderr, flush=True)
            return None
        try:
            email, sub = verify_id_token(auth[7:].strip(), cfg.audience, cfg.keys)
        except TokenError as err:
            # The reason is a short fixed phrase from gauth, never the token itself.
            print(f"sign-in refused: {err}", file=sys.stderr, flush=True)
            return None
        if not USER_RE.match(email) or email.lower() not in cfg.allowed:
            print("sign-in refused: valid Google sign-in, but not on the allowlist", file=sys.stderr, flush=True)
            return None
        return email, sub
    if cfg.mode == "cognito":
        token = read_cookie(headers, SESSION_COOKIE)
        if not token:
            return None
        try:
            email, sub = verify_cognito_token(token, cfg.cognito["issuer"], cfg.cognito["client_id"], cfg.keys)
        except TokenError as err:
            print(f"sign-in refused: {err}", file=sys.stderr, flush=True)
            return None
        if not USER_RE.match(email) or email not in cfg.allowed:
            print("sign-in refused: valid Cognito sign-in, but not on the allowlist", file=sys.stderr, flush=True)
            return None
        return email, sub
    name = headers.get("X-Dev-User") or cfg.dev_user
    if not USER_RE.match(name):
        return None
    return name.lower(), name.lower()


def read_cookie(headers, name: str) -> str:
    raw = headers.get("Cookie", "")
    if not raw or len(raw) > 8192:
        return ""
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except CookieError:
        return ""
    return jar[name].value if name in jar else ""


def cookie(name: str, value: str, path: str, max_age: int) -> str:
    # Value is a JWT or URL-safe base64 text, so it needs no quoting. Secure: https only. Lax: sent on the
    # top-level redirect back from the sign-in page, not on cross-site posts.
    return f"{name}={value}; Path={path}; Max-Age={max_age}; Secure; HttpOnly; SameSite=Lax"


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()


def csrf_token(cfg: Config, pid: str) -> str:
    return hmac.new(cfg.csrf_key, pid.encode("utf-8"), hashlib.sha256).hexdigest()


def layout(title: str, body: str, user: str, reviewer: bool) -> str:
    links = ['<a href="/">Requests</a>', '<a href="/new">New request</a>', '<a href="/inventory">Inventory</a>']
    if reviewer:
        links.append('<a href="/vendors">Vendors</a>')
        links.append('<a href="/exceptions">Risk acceptances</a>')
        links.append('<a href="/kri">Key risk indicators</a>')
        links.append('<a href="/cost">AI cost (sample)</a>')
        links.append('<a href="/router">Router (sample)</a>')
        links.append('<a href="/audit">Audit log</a>')
    role = "reviewer" if reviewer else "requester"
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{esc(title)} | AI governance workbench</title>"
        "<link rel=\"stylesheet\" href=\"/static/style.css\"></head><body>"
        f"<header><strong>AI governance workbench</strong>{''.join(links)}"
        f"<span class=\"who\">{esc(user)} ({role})</span></header>"
        f"<main><h1>{esc(title)}</h1>{body}</main></body></html>"
    )


def form_open(action: str, token: str) -> str:
    return f'<form method="post" action="{esc(action)}"><input type="hidden" name="csrf" value="{esc(token)}">'


class Handler(BaseHTTPRequestHandler):
    wb: Workbench
    cfg: Config
    server_version = "workbench"
    sys_version = ""

    # ---- plumbing -------------------------------------------------------
    def log_message(self, fmt, *args):  # method, path and status only; never bodies
        # repr() escapes control characters so a request cannot write fake lines into the log.
        sys.stderr.write("%s %s\n" % (repr(self.command)[1:-1], repr(self.path.split("?")[0])[1:-1]))

    def send(self, status: int, body: str, ctype: str = "text/html; charset=utf-8", extra=None):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        # extra is a dict, or a list of pairs when a header repeats (two Set-Cookie lines).
        for k, v in (extra.items() if isinstance(extra, dict) else extra or ()):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, location: str):
        self.send(303, "", extra={"Location": location})

    def page(self, status: int, title: str, body: str, user: str):
        self.send(status, layout(title, body, user, self.wb.is_reviewer(user)))

    def error_page(self, status: int, message: str, user: str = "unknown"):
        self.page(status, "Something went wrong" if status >= 500 else "Not allowed" if status in (401, 403) else "Problem",
                  f'<p class="err">{esc(message)}</p><p><a href="/">Back to requests</a></p>', user)

    def read_form(self) -> dict:
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
            raise PolicyError("Unsupported form type.", 415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise PolicyError("Bad request.") from None
        if length < 0 or length > MAX_BODY:
            raise PolicyError("The form is too large.", 413)
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        parsed = parse_qs(raw, keep_blank_values=True, max_num_fields=200)
        # Single values everywhere except the data type checkboxes.
        return {k: (v if k == "data_classes" else v[-1]) for k, v in parsed.items()}

    # ---- dispatch -------------------------------------------------------
    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def route(self, method: str):
        path = urlsplit(self.path).path
        if path == "/healthz" and method == "GET":
            return self.send(200, "ok", "text/plain; charset=utf-8")
        if path == "/static/style.css" and method == "GET":
            return self.send(200, CSS, "text/css; charset=utf-8")
        if self.cfg.mode == "cognito" and path.startswith("/auth/"):
            return self.cognito_route(method, path)
        who = identity(self.cfg, self.headers)
        if who is None:
            if self.cfg.mode == "cognito" and method == "GET":
                return self.redirect("/auth/login")
            return self.send(401, "Sign in required.", "text/plain; charset=utf-8")
        user, pid = who
        try:
            if method == "POST":
                self.check_post(pid)
            self.dispatch(method, path, user, pid)
        except PolicyError as e:
            self.error_page(e.status, str(e), user)
        except Exception as e:  # noqa: BLE001 - last resort, never leak details to the browser
            tb = e.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            sys.stderr.write(f"error: {type(e).__name__} at {tb.tb_frame.f_code.co_filename.rsplit('/', 1)[-1]}:{tb.tb_lineno}\n")
            self.error_page(500, "Something went wrong. Nothing was saved.", user)

    # ---- cognito sign-in (authorization code with PKCE, public client, no client secret) ----
    def cognito_route(self, method: str, path: str):
        c = self.cfg.cognito
        if method != "GET":
            return self.send(405, "Method not allowed.", "text/plain; charset=utf-8")
        if path == "/auth/login":
            state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
            query = urlencode({"response_type": "code", "client_id": c["client_id"], "scope": "openid email",
                               "redirect_uri": c["public_url"] + "/auth/callback", "state": state,
                               "code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256"})
            return self.send(303, "", extra=[("Location", f"{c['domain']}/oauth2/authorize?{query}"),
                                             ("Set-Cookie", cookie(LOGIN_COOKIE, f"{state}.{verifier}", "/auth", 600))])
        if path == "/auth/callback":
            params = parse_qs(urlsplit(self.path).query, max_num_fields=10)
            code, state = params.get("code", [""])[-1], params.get("state", [""])[-1]
            saved_state, _, verifier = read_cookie(self.headers, LOGIN_COOKIE).partition(".")
            if not code or not saved_state or not verifier or not hmac.compare_digest(state, saved_state):
                print("sign-in refused: callback state missing or wrong", file=sys.stderr, flush=True)
                return self.send(400, "Sign-in expired or was started elsewhere. Open the app again.",
                                 "text/plain; charset=utf-8")
            try:
                tokens = self.cfg.exchange(c["domain"], {
                    "grant_type": "authorization_code", "client_id": c["client_id"], "code": code,
                    "redirect_uri": c["public_url"] + "/auth/callback", "code_verifier": verifier})
                id_token = tokens.get("id_token", "") if isinstance(tokens, dict) else ""
                verify_cognito_token(id_token, c["issuer"], c["client_id"], self.cfg.keys)
            except Exception as e:  # noqa: BLE001 - log the type only, never the code or token
                print(f"sign-in refused: token exchange failed ({type(e).__name__})", file=sys.stderr, flush=True)
                return self.send(401, "Sign-in failed. Open the app again.", "text/plain; charset=utf-8")
            return self.send(303, "", extra=[("Location", "/"),
                                             ("Set-Cookie", cookie(SESSION_COOKIE, id_token, "/", 3600)),
                                             ("Set-Cookie", cookie(LOGIN_COOKIE, "", "/auth", 0))])
        if path == "/auth/logout":
            query = urlencode({"client_id": c["client_id"], "logout_uri": c["public_url"] + "/auth/signed-out"})
            return self.send(303, "", extra=[("Location", f"{c['domain']}/logout?{query}"),
                                             ("Set-Cookie", cookie(SESSION_COOKIE, "", "/", 0))])
        if path == "/auth/signed-out":
            return self.send(200, "You are signed out.", "text/plain; charset=utf-8")
        return self.send(404, "Not found.", "text/plain; charset=utf-8")

    def check_post(self, pid: str):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin and urlsplit(origin).netloc != host:
            raise PolicyError("Cross-site request refused.", 403)
        self._form = self.read_form()
        token = self._form.get("csrf", "")
        if not isinstance(token, str) or not hmac.compare_digest(token, csrf_token(self.cfg, pid)):
            raise PolicyError("The form expired. Go back, reload it and try again.", 403)

    def dispatch(self, method: str, path: str, user: str, pid: str):
        token = csrf_token(self.cfg, pid)
        if method == "GET":
            if path == "/":
                return self.home(user)
            if path == "/new":
                return self.new_form(user, token)
            if path == "/inventory":
                return self.inventory(user)
            if path == "/audit":
                return self.audit(user)
            if path == "/vendors":
                return self.vendors(user, token)
            if path == "/exceptions":
                return self.exceptions(user, token)
            if path == "/kri":
                return self.kri(user)
            if path == "/kri.csv":
                return self.kri_csv(user)
            if path == "/cost":
                return self.sample_page(user, "AI cost and return (synthetic sample)", costpages.cost_page)
            if path == "/router":
                return self.sample_page(user, "Risk-aware router (synthetic sample)", costpages.router_page)
            if path == "/whoami":
                return self.whoami(user)
            m = re.fullmatch(r"/requests/(\d{1,9})", path)
            if m:
                return self.detail(user, token, int(m.group(1)))
        else:
            if path == "/requests":
                rid = self.wb.submit(user, self._form)
                return self.redirect(f"/requests/{rid}")
            if path == "/vendors":
                self.wb.save_vendor_record(user, self._form.get("vendor", ""), self._form)
                return self.redirect("/vendors")
            if path == "/exceptions":
                self.wb.accept_risk(user, self._form)
                return self.redirect("/exceptions")
            m = re.fullmatch(r"/exceptions/(\d{1,9})/(renew|close)", path)
            if m:
                eid = int(m.group(1))
                if m.group(2) == "renew":
                    self.wb.renew_exception(user, eid, self._form)
                else:
                    self.wb.close_exception(user, eid, self._form)
                return self.redirect("/exceptions")
            m = re.fullmatch(r"/requests/(\d{1,9})/card", path)
            if m:
                self.wb.save_card(user, int(m.group(1)), self._form)
                return self.redirect(f"/requests/{m.group(1)}")
            m = re.fullmatch(r"/requests/(\d{1,9})/(assess|decide)", path)
            if m:
                rid = int(m.group(1))
                if m.group(2) == "assess":
                    self.wb.assess(user, rid, self._form)
                else:
                    self.wb.decide(user, rid, self._form.get("decision", ""), self._form.get("note", ""),
                                   self._form.get("risk_acceptance", ""))
                return self.redirect(f"/requests/{rid}")
        raise PolicyError("Page not found.", 404)

    # ---- pages ----------------------------------------------------------
    def home(self, user: str):
        reviewer = self.wb.is_reviewer(user)
        rows = self.wb.store.list_requests(None if reviewer else user)
        body = self.requests_table(rows, show_requester=reviewer)
        if reviewer:
            waiting = [r for r in rows if r["state"] in ("submitted", "assessed")]
            body = f"<p>{len(waiting)} waiting for a decision.</p>" + body
        self.page(200, "Requests" if not reviewer else "All requests", body, user)

    def requests_table(self, rows, show_requester: bool) -> str:
        if not rows:
            return '<p>No requests yet. <a href="/new">Start one</a>.</p>'
        head = "<tr><th>#</th><th>Tool</th>" + ("<th>Requester</th>" if show_requester else "") + "<th>Tier</th><th>Status</th></tr>"
        out = []
        for r in rows:
            demo = ' <span class="badge">demo</span>' if r["demo"] else ""
            who = f"<td>{esc(r['requester'])}</td>" if show_requester else ""
            out.append(f'<tr><td><a href="/requests/{r["id"]}">{r["id"]}</a></td>'
                       f'<td>{esc(r["tool_name"])}{demo}<br><small>{esc(r["vendor"])}</small></td>{who}'
                       f'<td>{tier_badge(r["final_tier"])}</td><td>{esc(STATE_LABELS[r["state"]])}</td></tr>')
        return f"<table>{head}{''.join(out)}</table>"

    def new_form(self, user: str, token: str):
        def options(group: str, kind: str, name: str) -> str:
            return "".join(
                f'<label><input type="{kind}" name="{name}" value="{esc(k)}"{" required" if kind == "radio" else ""}> {esc(v)}</label>'
                for k, v in risk.LABELS[group].items())
        body = (
            form_open("/requests", token)
            + '<label for="tool_name">Tool name</label><input type="text" id="tool_name" name="tool_name" maxlength="100" required>'
            + '<label for="vendor">Vendor</label><input type="text" id="vendor" name="vendor" maxlength="100" required>'
            + '<label for="use_case">What will it be used for?</label><textarea id="use_case" name="use_case" rows="4" maxlength="1000" required></textarea>'
            + f'<fieldset><legend>What data will it see? (choose all that apply)</legend>{options("data", "checkbox", "data_classes")}</fieldset>'
            + f'<fieldset><legend>What can it do?</legend>{options("autonomy", "radio", "autonomy")}</fieldset>'
            + f'<fieldset><legend>Who will use it?</legend>{options("scope", "radio", "scope")}</fieldset>'
            + '<button type="submit">Submit request</button></form>'
            + '<p class="muted">Don\'t put passwords, keys or personal data in this form.</p>')
        self.page(200, "New AI tool request", body, user)

    def detail(self, user: str, token: str, rid: int):
        req = self.wb.visible(user, rid)
        reviewer = self.wb.is_reviewer(user)
        classes = ", ".join(risk.LABELS["data"][c] for c in req["data_classes"])
        rows = [
            ("Vendor", esc(req["vendor"])), ("Requested by", esc(req["requester"])),
            ("Use case", esc(req["use_case"]).replace("\n", "<br>")),
            ("Data", esc(classes)), ("What it can do", esc(risk.LABELS["autonomy"][req["autonomy"]])),
            ("Who uses it", esc(risk.LABELS["scope"][req["scope"]])),
            ("Tier from the intake form", tier_badge(req["inherent_tier"])),
            ("Vendor tier", tier_badge(req["vendor_tier"]) + (f' ({req["vendor_risk_pct"]}% weighted risk)' if req["vendor_tier"] else "")),
            ("Final tier", tier_badge(req["final_tier"])), ("Status", esc(STATE_LABELS[req["state"]])),
        ]
        if req["hard_stops"]:
            rows.append(("Hard stops not fully met", esc(", ".join(req["hard_stops"]))))
        if req["decision_by"]:
            rows += [("Decided by", esc(req["decision_by"])), ("Reason", esc(req["decision_note"])),
                     ("Risk acceptance", esc(req["risk_acceptance"] or "none")),
                     ("Next review due", esc(req["review_due"] or "n/a"))]
        body = "<table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows) + "</table>"
        if req["demo"]:
            body = '<p class="note">Demo data. The vendor and answers are fictional.</p>' + body
        if req["answers"]:
            body += self.gaps(req)
        open_state = req["state"] in ("submitted", "assessed")
        if reviewer and open_state and req["requester"] != user:
            body += self.assess_form(req, token)
            if req["state"] == "assessed":
                body += self.decide_form(req, token)
        elif reviewer and open_state:
            body += '<p class="note">You submitted this request, so another reviewer has to assess it.</p>'
        if req["state"] in ("approved", "conditional"):
            body += self.card_section(req, token, user)
        self.page(200, f"Request {rid}: {req['tool_name']}", body, user)

    CARD_LABELS = (
        ("model_name", "Model name"), ("model_version", "Model version"), ("intended_use", "Intended use"),
        ("out_of_scope", "Out of scope uses"), ("known_limits", "Known limits"),
        ("human_oversight", "Human oversight"), ("monitoring", "Monitoring"),
        ("expected_benefit", "Expected benefit"),
    )

    def card_section(self, req, token: str, user: str) -> str:
        card = self.wb.store.get_card(req["id"])
        out = "<h2>Model card and use case record</h2>"
        if card is None:
            out += '<p class="muted">No model card recorded yet.</p>'
        else:
            cost = "not recorded" if card["annual_cost_usd"] is None else f"${card['annual_cost_usd']:,} a year"
            rows = [(label, esc(card[key]) or "none") for key, label in self.CARD_LABELS]
            rows += [("Annual cost", esc(cost)), ("Last evaluated", esc(card["evaluated_on"] or "not recorded")),
                     ("Recorded by", esc(f"{card['updated_by']} on {card['updated_at'][:10]}"))]
            out += "<table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows) + "</table>"
        if self.wb.is_reviewer(user) and req["requester"] != user:
            out += self.card_form(req, token, card)
        return out

    def card_form(self, req, token: str, card) -> str:
        c = card or {}

        def area(key: str, label: str, required: bool, rows: int = 2) -> str:
            req_attr = " required" if required else ""
            return (f'<label for="{key}">{label}</label><textarea id="{key}" name="{key}" rows="{rows}" '
                    f'maxlength="1000"{req_attr}>{esc(c.get(key) or "")}</textarea>')

        def line(key: str, label: str, required: bool, kind: str = "text", hint: str = "") -> str:
            req_attr = " required" if required else ""
            value = "" if c.get(key) is None else esc(c.get(key))
            return (f'<label for="{key}">{label}{hint}</label>'
                    f'<input id="{key}" type="{kind}" name="{key}" maxlength="100" value="{value}"{req_attr}>')

        return ("<h3>Record or update the model card</h3>"
                '<p class="muted">Write what the vendor told you and what you checked. Don\'t paste secrets or personal data.</p>'
                + form_open(f"/requests/{req['id']}/card", token)
                + line("model_name", "Model name", True) + line("model_version", "Model version", True)
                + area("intended_use", "Intended use", True) + area("out_of_scope", "Out of scope uses", False)
                + area("known_limits", "Known limits", True) + area("human_oversight", "Human oversight", True)
                + area("monitoring", "Monitoring", True) + area("expected_benefit", "Expected benefit", False)
                + line("annual_cost_usd", "Annual cost in US dollars", False, "text", " (optional, whole dollars)")
                + line("evaluated_on", "Last evaluated on", False, "text", " (optional, like 2026-12-15)")
                + '<p><button type="submit">Save model card</button></p></form>')

    def vendors(self, user: str, token: str):
        if not self.wb.is_reviewer(user):
            raise PolicyError("Only reviewers can see the vendor view.", 403)
        out = []
        for v in self.wb.vendors():
            flags = []
            if v["high_no_exit"]:
                flags.append('<span class="overdue">High tier tool, no exit plan</span>')
            if v["concentration"]:
                flags.append(f"{len(v['tools'])} approved tools (concentration)")
            if v["contract_stale"]:
                flags.append("contract review missing or older than 12 months")
            tools = ", ".join(f'<a href="/requests/{t["id"]}">{esc(t["name"])}</a> {tier_badge(t["tier"])}'
                              for t in v["tools"]) or "none approved"
            rec = v["record"]
            shown = ("" if rec is None else
                     "<table>" + "".join(f"<tr><th>{k}</th><td>{esc(val) or 'none'}</td></tr>" for k, val in (
                         ("Exit plan", rec["exit_plan"]), ("Fallback", rec["fallback"]),
                         ("Subprocessors and model providers", rec["subprocessors"]),
                         ("Contract reviewed", rec["contract_review"] or "not recorded"))) + "</table>")
            r = rec or {}
            form = (form_open("/vendors", token)
                    + f'<input type="hidden" name="vendor" value="{esc(v["name"])}">'
                    + '<label>Exit plan (how we would leave or replace this vendor)'
                      f'<textarea name="exit_plan" rows="2" maxlength="1000" required>{esc(r.get("exit_plan", ""))}</textarea></label>'
                    + '<label>Fallback (optional)'
                      f'<textarea name="fallback" rows="2" maxlength="500">{esc(r.get("fallback", ""))}</textarea></label>'
                    + '<label>Subprocessors and model providers behind it (optional)'
                      f'<textarea name="subprocessors" rows="2" maxlength="1000">{esc(r.get("subprocessors", ""))}</textarea></label>'
                    + '<label>Contract reviewed on (optional, like 2026-12-15)'
                      f'<input type="text" name="contract_review" maxlength="10" value="{esc(r.get("contract_review") or "")}"></label>'
                    + '<p><button type="submit">Save vendor record</button></p></form>')
            out.append(f"<h2>{esc(v['name'])}</h2><p>Tools: {tools}. Rejected: {v['rejected']}. "
                       f"Open: {v['open']}.</p>"
                       + (f"<p><strong>Flags:</strong> {'; '.join(flags)}.</p>" if flags else "")
                       + shown + form)
        body = ("<p>Each vendor behind the requests, with a written exit plan and where its tools depend on it. "
                "Vendors are matched by name ignoring case and spacing.</p>" + ("".join(out) or "<p>No requests yet.</p>"))
        self.page(200, "Vendors", body, user)

    def exceptions(self, user: str, token: str):
        if not self.wb.is_reviewer(user):
            raise PolicyError("Only reviewers can see the risk acceptances.", 403)
        rows = []
        for e in self.wb.exceptions():
            status = e["status"]
            cls = {"reopened": "red", "expiring": "amber", "in force": "green"}.get(status, "")
            tool = (f'<a href="/requests/{e["request_id"]}">{esc(e["tool_name"])}</a>'
                    if e["request_id"] else "no linked tool")
            if status == "closed":
                shown_date = f'closed {esc(e["closed_at"][:10])} by {esc(e["closed_by"])}: {esc(e["close_note"])}'
                actions = ""
            else:
                left = e["days_left"]
                shown_date = (f'{esc(e["expires_on"])} ({left} days left)' if left >= 0
                              else f'{esc(e["expires_on"])} (passed {-left} days ago)')
                actions = (
                    "<details><summary>Renew</summary>" + form_open(f"/exceptions/{e['id']}/renew", token)
                    + '<label>New expiry date (like 2027-03-01)<input type="text" name="expires_on" maxlength="10" required></label>'
                      '<label>Why it is still needed and what was checked<textarea name="reason" rows="2" maxlength="500" required></textarea></label>'
                      '<p><button type="submit">Renew</button></p></form></details>'
                    "<details><summary>Close</summary>" + form_open(f"/exceptions/{e['id']}/close", token)
                    + '<label>Why the risk is gone or no longer accepted'
                      '<textarea name="reason" rows="2" maxlength="500" required></textarea></label>'
                      '<p><button type="submit">Close</button></p></form></details>')
            rows.append(
                f'<tr><td class="{cls}">{esc(status.upper())}</td><td><strong>{esc(e["title"])}</strong><br>'
                f'<small>{esc(e["risk"])}</small></td><td>{tool}</td><td>{esc(e["owner"])}</td>'
                f'<td>{esc(e["approver"])}</td><td><small>{esc(e["compensating_control"])}</small></td>'
                f'<td>{shown_date}</td><td>{e["renewals"]}</td><td>{actions}</td></tr>')
        new = (form_open("/exceptions", token)
               + '<label>Title<input type="text" name="title" maxlength="100" required></label>'
                 '<label>The risk being accepted<textarea name="risk" rows="3" maxlength="1000" required></textarea></label>'
                 '<label>Owner (the business person who carries the risk)<input type="text" name="owner" maxlength="100" required></label>'
                 '<label>Compensating control (what limits or watches the risk meanwhile)'
                 '<textarea name="compensating_control" rows="3" maxlength="1000" required></textarea></label>'
                 f'<label>Expiry date (like 2027-03-01, at most {MAX_EXCEPTION_DAYS} days from today)'
                 '<input type="text" name="expires_on" maxlength="10" required></label>'
                 '<label>Linked request number (optional, an approved tool)<input type="text" name="request_id" maxlength="9"></label>'
                 "<p>You are recorded as the approver. The owner can't be you.</p>"
                 '<p><button type="submit">Record acceptance</button></p></form>')
        body = ("<p>A risk someone has accepted in writing, with an owner, an approver, a compensating control and a date it ends. "
                "After the date it shows as REOPENED until a reviewer renews or closes it. Nothing here sends a reminder.</p>"
                "<table><tr><th>Status</th><th>Risk</th><th>Tool</th><th>Owner</th><th>Accepted by</th>"
                "<th>Compensating control</th><th>Ends</th><th>Renewals</th><th></th></tr>"
                + "".join(rows) + "</table>" + ("" if rows else "<p>No risk acceptances yet.</p>")
                + "<h2>Record a risk acceptance</h2>" + new)
        self.page(200, "Risk acceptances", body, user)

    def gaps(self, req) -> str:
        qs = {q.id: q for q in self.wb.questions}
        out = []
        for qid, (answer, note) in req["answers"].items():
            if answer in ("partial", "no", "unknown"):
                q = qs[qid]
                stop = " (hard stop)" if q.hard_stop else ""
                out.append(f"<tr><td>{esc(qid)}{stop}</td><td>{esc(q.question)}</td><td>{esc(answer)}</td>"
                           f"<td>{esc(q.nist_ai_rmf)}<br>ISO 42001 {esc(q.iso_42001)}</td><td>{esc(note)}</td></tr>")
        if not out:
            return "<h2>Gaps</h2><p>None.</p>"
        return ("<h2>Gaps in the vendor's answers</h2><table><tr><th>ID</th><th>Question</th><th>Answer</th>"
                f"<th>Framework</th><th>Note</th></tr>{''.join(out)}</table>")

    def assess_form(self, req, token: str) -> str:
        rows = []
        for q in self.wb.questions:
            current, note = req["answers"].get(q.id, ("", ""))
            opts = "".join(f'<option value="{a}"{" selected" if a == current else ""}>{a}</option>' for a in ANSWERS)
            stop = " <small>(hard stop)</small>" if q.hard_stop else ""
            rows.append(
                f'<tr><td>{esc(q.id)}{stop}</td><td>{esc(q.question)}<br><small>Ask for: {esc(self.wb.evidence[q.id])}</small></td>'
                f'<td><select name="a_{esc(q.id)}" required><option value="">choose</option>{opts}</select></td>'
                f'<td><input type="text" name="n_{esc(q.id)}" maxlength="300" value="{esc(note)}"></td></tr>')
        return ("<h2>Vendor assessment</h2><p class=\"muted\">Answer from the vendor's evidence. yes is the lower-risk answer. "
                "unknown scores like no.</p>" + form_open(f"/requests/{req['id']}/assess", token)
                + "<table><tr><th>ID</th><th>Question</th><th>Answer</th><th>Note</th></tr>" + "".join(rows)
                + '</table><button type="submit">Save assessment</button></form>')

    def decide_form(self, req, token: str) -> str:
        needs = req["final_tier"] == "High" or bool(req["hard_stops"])
        accept = ('<label for="risk_acceptance">Risk acceptance (required to approve a High tier request or one with a hard stop)</label>'
                  '<textarea id="risk_acceptance" name="risk_acceptance" rows="3" maxlength="1000"></textarea>') if needs else ""
        return ("<h2>Decision</h2>" + form_open(f"/requests/{req['id']}/decide", token)
                + '<label for="decision">Decision</label><select id="decision" name="decision" required>'
                  '<option value="approve">Approve</option><option value="conditional">Approve with conditions</option>'
                  '<option value="reject">Reject</option></select>'
                + '<label for="note">Reason, and any conditions</label><textarea id="note" name="note" rows="3" maxlength="1000" required></textarea>'
                + accept + '<p><button type="submit">Record decision</button></p></form>')

    def inventory(self, user: str):
        today = self.wb.store.now()[:10]
        rows = self.wb.store.inventory()
        if not rows:
            return self.page(200, "Inventory", "<p>No approved tools yet.</p>", user)
        out = []
        for r in rows:
            overdue = r["review_due"] < today
            due = f'<span class="overdue">{esc(r["review_due"])} (overdue)</span>' if overdue else esc(r["review_due"])
            demo = ' <span class="badge">demo</span>' if r["demo"] else ""
            cond = " with conditions" if r["state"] == "conditional" else ""
            out.append(f'<tr><td><a href="/requests/{r["id"]}">{esc(r["tool_name"])}</a>{demo}<br><small>{esc(r["vendor"])}</small></td>'
                       f'<td>{tier_badge(r["final_tier"])}</td><td>Approved{cond}</td><td>{due}</td></tr>')
        body = "<p>Approved AI tools and when each must be reviewed again.</p><table><tr><th>Tool</th><th>Tier</th><th>Status</th><th>Next review</th></tr>" + "".join(out) + "</table>"
        self.page(200, "Inventory", body, user)

    def kri(self, user: str):
        if not self.wb.is_reviewer(user):
            raise PolicyError("Only reviewers can see the key risk indicators.", 403)
        rows = self.wb.kri_rows()
        counts = {s: sum(r["status"] == s for r in rows) for s in ("red", "amber", "green")}
        out = []
        for r in rows:
            label = (r["status"] or "").upper() or "n/a"
            cls = f' class="{esc(r["status"])}"' if r["status"] in ("red", "amber", "green") else ""
            if r["value"] is None:
                shown = "none"
            elif "(USD)" in r["label"]:
                shown = esc(f"${r['value']:,}")
            else:
                shown = esc(r["value"])
            out.append(f'<tr><td>{esc(r["label"])}</td><td>{shown}</td><td{cls}>{label}</td>'
                       f'<td><small>{esc(r["note"])}</small></td></tr>')
        body = (f"<p><strong>{counts['red']} red, {counts['amber']} amber, {counts['green']} green.</strong> "
                f"Counts from the requests and the audit log, as of now. Statuses and the thresholds "
                f"({STALE_OPEN_DAYS} days, {REVIEW_SOON_DAYS} days) are judgment calls, not tested against "
                f"real reviews. <a href=\"/kri.csv\">Download as CSV</a>.</p>"
                "<table><tr><th>Indicator</th><th>Now</th><th>Status</th><th>What it means</th></tr>"
                + "".join(out) + "</table>")
        self.page(200, "Key risk indicators", body, user)

    def sample_page(self, user: str, title: str, render):
        if not self.wb.is_reviewer(user):
            raise PolicyError("Only reviewers can see the cost and router pages.", 403)
        self.page(200, title, render(), user)

    def kri_csv(self, user: str):
        if not self.wb.is_reviewer(user):
            raise PolicyError("Only reviewers can see the key risk indicators.", 403)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["as_of_utc", "indicator", "value", "status"])
        now = self.wb.store.now()
        for r in self.wb.kri_rows():
            writer.writerow([now, r["label"], r["value"], r["status"] or ""])
        self.send(200, buf.getvalue(), "text/csv; charset=utf-8",
                  {"Content-Disposition": 'attachment; filename="key-risk-indicators.csv"'})

    def whoami(self, user: str):
        role = "a reviewer" if self.wb.is_reviewer(user) else "not a reviewer"
        body = (f"<p>The sign-in name this site received is <strong>{esc(user)}</strong>. You are {role}.</p>"
                "<p class=\"muted\">Reviewers are the names listed in the WORKBENCH_REVIEWERS setting. "
                "If you should be a reviewer and aren't, copy the name above into that setting exactly.</p>")
        self.page(200, "Who am I", body, user)

    def audit(self, user: str):
        if not self.wb.is_reviewer(user):
            raise PolicyError("Only reviewers can see the audit log.", 403)
        ok, bad = self.wb.store.verify_audit()
        status = ('<p class="note">Hash chain check: every row matches the one before it.</p>' if ok else
                  f'<p class="err">Hash chain check failed at entry {bad}. The log was changed after it was written.</p>')
        rows = "".join(
            f'<tr><td>{r["id"]}</td><td>{esc(r["ts"])}</td><td>{esc(r["actor"])}</td><td>{esc(r["action"])}</td>'
            f'<td>{esc(r["request_id"] if r["request_id"] is not None else "")}</td><td><small>{esc(r["detail"])}</small></td></tr>'
            for r in self.wb.store.audit_rows())
        self.page(200, "Audit log", status + "<table><tr><th>#</th><th>Time (UTC)</th><th>Who</th><th>Action</th><th>Request</th><th>Detail</th></tr>" + rows + "</table>", user)


STATE_LABELS = {
    "submitted": "Waiting for vendor assessment", "assessed": "Assessed, waiting for decision",
    "approved": "Approved", "conditional": "Approved with conditions", "rejected": "Rejected",
}
