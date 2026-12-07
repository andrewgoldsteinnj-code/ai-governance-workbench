"""AWS path: Cognito sign-in mode and the Lambda entry point, with a throwaway RSA key (nothing real)."""
import base64
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from tests.test_gauth import NOW, rsa, sign  # noqa: F401 - rsa is a fixture
from workbench import aws_lambda, gauth, web
from workbench.__main__ import build
from workbench.core import Workbench
from workbench.store import Store

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "deploy" / "aws-lambda.sh").read_text()
REGION = "us-east-1"
POOL = "us-east-1_AbCdEf123"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"
DOMAIN = f"https://ai-workbench-1a2b3c4d.auth.{REGION}.amazoncognito.com"
CLIENT = "4example5client6id7"
APP = "https://abc123xyz.lambda-url.us-east-1.on.aws"
HOST = urlsplit(APP).netloc
REV, USER, STRANGER = "rev@example.test", "user@example.test", "stranger@example.test"


def claims(**over):
    return {"iss": ISSUER, "aud": CLIENT, "token_use": "id", "sub": "s-" + over.get("email", REV),
            "email": REV, "email_verified": True, "iat": NOW - 10, "exp": NOW + 3000, **over}


@pytest.fixture
def keys(rsa):  # noqa: F811
    return gauth.GoogleKeys(fetch=lambda: {"k1": (rsa[0], rsa[1])})


@pytest.fixture
def app(tmp_path, keys, monkeypatch):
    """Wire the Lambda handler to a cognito-mode config. Token times are checked against NOW."""
    real = gauth.verify_cognito_token
    monkeypatch.setattr(web, "verify_cognito_token", lambda t, i, c, k: real(t, i, c, k, NOW))
    exchanged = []

    def exchange(domain, form):
        exchanged.append((domain, form))
        return {"id_token": exchange.token, "access_token": "x", "token_type": "Bearer"}

    cfg = web.Config("cognito", "0.0.0.0", 0, b"k" * 32, keys=keys, allowed={REV, USER},
                     cognito={"domain": DOMAIN, "issuer": ISSUER, "client_id": CLIENT, "public_url": APP},
                     exchange=exchange)
    monkeypatch.setattr(aws_lambda._LambdaHandler, "wb", Workbench(Store(str(tmp_path / "w.db")), {REV}), raising=False)
    monkeypatch.setattr(aws_lambda._LambdaHandler, "cfg", cfg, raising=False)
    monkeypatch.setattr(aws_lambda, "_ready", True)
    exchange.token, exchange.calls = "", exchanged
    return exchange


def event(method, path, cookies=(), body=None, headers=None, b64=False):
    raw = urlsplit(path)
    h = {"host": HOST, "user-agent": "test", **(headers or {})}
    ev = {"version": "2.0", "rawPath": raw.path, "rawQueryString": raw.query, "headers": h,
          "requestContext": {"http": {"method": method, "sourceIp": "203.0.113.9"}}, "isBase64Encoded": False}
    if cookies:
        ev["cookies"] = list(cookies)
    if body is not None:
        data = urlencode(body, doseq=True)
        h["content-type"] = "application/x-www-form-urlencoded"
        if b64:
            ev["body"], ev["isBase64Encoded"] = base64.b64encode(data.encode()).decode(), True
        else:
            ev["body"] = data
    return ev


def go(*a, **k):
    return aws_lambda.handler(event(*a, **k), None)


def session(rsa, **over):  # noqa: F811
    return f"{web.SESSION_COOKIE}={sign(rsa, claims(**over))}"


# ---- sign-in flow ------------------------------------------------------------
def test_pages_send_you_to_sign_in_and_posts_are_refused(app):
    for path in ("/", "/new", "/inventory", "/audit", "/whoami", "/requests/1"):
        r = go("GET", path)
        assert r["statusCode"] == 303 and r["headers"]["Location"] == "/auth/login", path
        assert "workbench" not in r["body"].lower()
    assert go("POST", "/requests", body={"tool_name": "x"})["statusCode"] == 401
    assert go("GET", "/healthz")["statusCode"] == 200


def test_login_redirects_to_cognito_with_pkce_and_a_locked_down_cookie(app):
    r = go("GET", "/auth/login")
    assert r["statusCode"] == 303
    loc = urlsplit(r["headers"]["Location"])
    assert f"{loc.scheme}://{loc.netloc}" == DOMAIN and loc.path == "/oauth2/authorize"
    q = {k: v[0] for k, v in parse_qs(loc.query).items()}
    assert q["client_id"] == CLIENT and q["response_type"] == "code" and q["scope"] == "openid email"
    assert q["redirect_uri"] == APP + "/auth/callback" and q["code_challenge_method"] == "S256"
    [c] = r["cookies"]
    assert c.startswith(web.LOGIN_COOKIE + "=")
    for flag in ("Path=/auth", "Max-Age=600", "Secure", "HttpOnly", "SameSite=Lax"):
        assert flag in c
    state, verifier = c.split(";")[0].split("=", 1)[1].split(".")
    assert q["state"] == state
    expect = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == expect


def start_login(app):
    r = go("GET", "/auth/login")
    cookie = r["cookies"][0].split(";")[0]
    state = parse_qs(urlsplit(r["headers"]["Location"]).query)["state"][0]
    return cookie, state, cookie.split(".", 1)[1]


def test_callback_swaps_the_code_and_sets_the_session(app, rsa):  # noqa: F811
    cookie, state, verifier = start_login(app)
    app.token = sign(rsa, claims())
    r = go("GET", f"/auth/callback?code=abc&state={state}", cookies=[cookie])
    assert r["statusCode"] == 303 and r["headers"]["Location"] == "/"
    domain, form = app.calls[-1]
    assert domain == DOMAIN and form["code"] == "abc" and form["code_verifier"] == verifier
    assert form["grant_type"] == "authorization_code" and form["redirect_uri"] == APP + "/auth/callback"
    assert "client_secret" not in form
    new, cleared = r["cookies"]
    assert new.startswith(f"{web.SESSION_COOKIE}={app.token};")
    for flag in ("Path=/;", "Max-Age=3600", "Secure", "HttpOnly", "SameSite=Lax"):
        assert flag in new
    assert cleared.startswith(f"{web.LOGIN_COOKIE}=;") and "Max-Age=0" in cleared
    home = go("GET", "/", cookies=[new.split(";")[0]])
    assert home["statusCode"] == 200 and REV in home["body"]


def test_callback_refuses_a_wrong_or_missing_state(app, rsa):  # noqa: F811
    cookie, state, _ = start_login(app)
    app.token = sign(rsa, claims())
    assert go("GET", "/auth/callback?code=abc&state=forged", cookies=[cookie])["statusCode"] == 400
    assert go("GET", f"/auth/callback?code=abc&state={state}")["statusCode"] == 400
    assert go("GET", f"/auth/callback?state={state}", cookies=[cookie])["statusCode"] == 400
    assert app.calls == []


def test_callback_refuses_a_bad_token_from_the_exchange(app, rsa):  # noqa: F811
    cookie, state, _ = start_login(app)
    for bad in (sign(rsa, claims(aud="other-client")), sign(rsa, claims(token_use="access")), "junk", ""):
        app.token = bad
        r = go("GET", f"/auth/callback?code=abc&state={state}", cookies=[cookie])
        assert r["statusCode"] == 401 and not r["cookies"]


def test_logout_clears_the_session_and_signs_out_of_cognito(app):
    r = go("GET", "/auth/logout")
    loc = urlsplit(r["headers"]["Location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == DOMAIN + "/logout"
    assert parse_qs(loc.query)["logout_uri"] == [APP + "/auth/signed-out"]
    assert r["cookies"][0].startswith(f"{web.SESSION_COOKIE}=;") and "Max-Age=0" in r["cookies"][0]
    assert go("GET", "/auth/signed-out")["statusCode"] == 200
    assert go("GET", "/auth/other")["statusCode"] == 404
    assert go("POST", "/auth/login", body={})["statusCode"] == 405


# ---- the session cookie ------------------------------------------------------
@pytest.mark.parametrize("over", [
    {"email": STRANGER},                 # valid sign-in, not on the allowlist
    {"token_use": "access"},             # access token, not an ID token
    {"iss": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Other"},
    {"aud": "another-client"},
    {"exp": NOW - 3600},
    {"email_verified": False},
])
def test_a_bad_session_is_sent_back_to_sign_in(app, rsa, over):  # noqa: F811
    r = go("GET", "/", cookies=[session(rsa, **over)])
    assert r["statusCode"] == 303 and r["headers"]["Location"] == "/auth/login"


def test_a_session_signed_with_another_key_or_malformed_cookie_is_refused(app, rsa):  # noqa: F811
    head, body, sig = sign(rsa, claims()).split(".")
    forged = base64.urlsafe_b64encode(json.dumps(claims(email=USER)).encode()).rstrip(b"=").decode()
    for c in (f"{web.SESSION_COOKIE}={head}.{forged}.{sig}", f"{web.SESSION_COOKIE}=", 'wb_id="unterminated', "x" * 9000):
        assert go("GET", "/", cookies=[c])["statusCode"] == 303


def test_signed_in_posts_still_need_csrf_and_same_origin(app, rsa):  # noqa: F811
    c = session(rsa)
    html = go("GET", "/new", cookies=[c])["body"]
    token = re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)
    form = {"tool_name": "Notes AI", "vendor": "Acme", "use_case": "Summarize meetings.",
            "data_classes": ["internal"], "autonomy": "read", "scope": "department"}
    ok = go("POST", "/requests", cookies=[c], body={**form, "csrf": token}, headers={"origin": APP}, b64=True)
    assert ok["statusCode"] == 303 and ok["headers"]["Location"].startswith("/requests/")
    assert go("POST", "/requests", cookies=[c], body={**form, "csrf": "0" * 64})["statusCode"] == 403
    cross = go("POST", "/requests", cookies=[c], body={**form, "csrf": token}, headers={"origin": "https://evil.example"})
    assert cross["statusCode"] == 403


# ---- the Lambda adapter ------------------------------------------------------
def test_responses_keep_the_security_headers_and_drop_server_details(app):
    r = go("GET", "/healthz")
    h = {k.lower(): v for k, v in r["headers"].items()}
    assert "default-src 'none'" in h["content-security-policy"] and h["x-frame-options"] == "DENY"
    assert "server" not in h and "date" not in h and r["isBase64Encoded"] is False


def test_other_methods_and_huge_bodies_are_refused(app):
    assert aws_lambda.handler(event("PUT", "/"), None)["statusCode"] == 405
    big = event("POST", "/requests", body={"x": "y" * (web.MAX_BODY + 10)})
    assert aws_lambda.handler(big, None)["statusCode"] == 413


def test_header_values_cannot_add_lines(app):
    r = go("GET", "/healthz", headers={"x-test": "a\r\nX-Injected: 1"})
    assert r["statusCode"] == 200


def test_missing_settings_fail_closed(monkeypatch):
    monkeypatch.setattr(aws_lambda, "_ready", False)
    monkeypatch.setenv("WORKBENCH_AUTH", "off")
    r = aws_lambda.handler(event("GET", "/"), None)
    assert r["statusCode"] == 500 and r["body"] == "The app is not configured."


# ---- settings ----------------------------------------------------------------
GOOD_ENV = {"WORKBENCH_AUTH": "cognito", "HOST": "0.0.0.0", "WORKBENCH_REVIEWERS": REV,
            "WORKBENCH_COGNITO_DOMAIN": DOMAIN, "WORKBENCH_COGNITO_ISSUER": ISSUER,
            "WORKBENCH_COGNITO_CLIENT_ID": CLIENT, "WORKBENCH_PUBLIC_URL": APP, "WORKBENCH_CSRF_KEY": "ab" * 32}


def test_cognito_settings_build(tmp_path):
    wb, cfg = build({**GOOD_ENV, "WORKBENCH_DB": str(tmp_path / "w.db")})
    assert cfg.mode == "cognito" and cfg.allowed == {REV} and cfg.csrf_key == bytes.fromhex("ab" * 32)


@pytest.mark.parametrize("change,match", [
    ({"WORKBENCH_CSRF_KEY": ""}, "CSRF_KEY is required"),
    ({"WORKBENCH_CSRF_KEY": "zz" * 32}, "hex"),
    ({"WORKBENCH_CSRF_KEY": "ab" * 8}, "64 hex"),
    ({"WORKBENCH_COGNITO_DOMAIN": "https://evil.example"}, "COGNITO_DOMAIN"),
    ({"WORKBENCH_COGNITO_ISSUER": "https://accounts.google.com"}, "COGNITO_ISSUER"),
    ({"WORKBENCH_COGNITO_CLIENT_ID": ""}, "CLIENT_ID"),
    ({"WORKBENCH_PUBLIC_URL": "http://abc.lambda-url.us-east-1.on.aws"}, "PUBLIC_URL"),
    ({"WORKBENCH_PUBLIC_URL": APP + "/path"}, "PUBLIC_URL"),
])
def test_bad_cognito_settings_are_refused(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        build({**GOOD_ENV, "WORKBENCH_DB": str(tmp_path / "w.db"), **change})


def test_cognito_token_checks_directly(rsa, keys):  # noqa: F811
    assert gauth.verify_cognito_token(sign(rsa, claims()), ISSUER, CLIENT, keys, NOW) == (REV, "s-" + REV)
    assert gauth.verify_cognito_token(sign(rsa, claims(email_verified="true")), ISSUER, CLIENT, keys, NOW)[0] == REV
    for bad in (claims(token_use=None), claims(iss=ISSUER + "x"), claims(aud=[CLIENT]), claims(email_verified=None),
                claims(email_verified="True"), claims(email_verified="false"), claims(email_verified=1)):
        with pytest.raises(gauth.TokenError):
            gauth.verify_cognito_token(sign(rsa, bad), ISSUER, CLIENT, keys, NOW)
    with pytest.raises(gauth.TokenError):
        gauth.verify_cognito_token(sign(rsa, claims()), "", CLIENT, keys, NOW)


# ---- the deploy script (read, not run) ---------------------------------------
def test_deploy_script_parses_and_keeps_the_gates():
    subprocess.run(["bash", "-n", str(ROOT / "deploy" / "aws-lambda.sh")], check=True)
    assert "set -euo pipefail" in SCRIPT
    assert "budget alert" in SCRIPT and '[ "$ok" = "yes" ]' in SCRIPT


def test_deploy_script_locks_down_sign_in_and_cost():
    assert "AllowAdminCreateUserOnly=true" in SCRIPT          # nobody can sign themselves up
    assert "--user-pool-tier LITE" in SCRIPT                   # the plan with a free tier and the classic page
    assert '"GenerateSecret": False' in SCRIPT                 # no client secret to store anywhere
    assert "--reserved-concurrent-executions 1" in SCRIPT      # one copy at most
    assert "--invoked-via-function-url" in SCRIPT              # InvokeFunction only through the URL
    assert "AWSLambdaBasicExecutionRole" in SCRIPT and "AdministratorAccess" not in SCRIPT
    assert "secrets.token_hex(32)" in SCRIPT                   # CSRF key made at deploy time
    assert "want 303" in SCRIPT and "STOP: a page answered without sign-in" in SCRIPT
    assert "Could not confirm the sign-in gate" in SCRIPT        # unexpected answers fail the run too
    for costly in ("elbv2", "create-nat-gateway", "rds ", "--user-pool-tier PLUS", "provisioned-concurrency"):
        assert costly not in SCRIPT


def test_deploy_script_holds_no_account_ids_or_keys():
    assert not re.search(r"\b\d{12}\b", SCRIPT)
    assert not re.search(r"AKIA[0-9A-Z]{16}", SCRIPT)
    assert "echo" not in [ln.strip().split()[0] for ln in SCRIPT.splitlines() if "CSRF_KEY" in ln and ln.strip()]
