"""Google ID token checks, using a throwaway RSA key made in the test (nothing real, nothing committed)."""
import base64
import hashlib
import json
import random
import threading
from http.server import ThreadingHTTPServer

import pytest

from workbench import gauth, web
from workbench.core import Workbench
from workbench.store import Store

from tests.test_web import call

AUD = "https://workbench-1234.a.run.app"
NOW = 1_800_000_000


def is_prime(n, rng):
    if n < 4:
        return n in (2, 3)
    if n % 2 == 0:
        return False
    d, r = n - 1, 0
    while d % 2 == 0:
        d, r = d // 2, r + 1
    for _ in range(20):
        x = pow(rng.randrange(2, n - 1), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def make_prime(bits, rng):
    while True:
        c = rng.getrandbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if is_prime(c, rng):
            return c


@pytest.fixture(scope="module")
def rsa():
    rng = random.Random(7)  # fixed so the test is repeatable; this key protects nothing
    while True:
        p, q = make_prime(512, rng), make_prime(512, rng)
        e = 65537
        if p != q and (p - 1) % e and (q - 1) % e:
            n = p * q
            d = pow(e, -1, (p - 1) * (q - 1))
            if n.bit_length() == 1024:
                return n, e, d


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def sign(rsa, claims, header=None, tamper=False):
    n, e, d = rsa
    header = {"alg": "RS256", "kid": "k1", "typ": "JWT", **(header or {})}
    signing = f"{b64(json.dumps(header).encode())}.{b64(json.dumps(claims).encode())}"
    k = (n.bit_length() + 7) // 8
    t = gauth.SHA256_PREFIX + hashlib.sha256(signing.encode()).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    if tamper:
        sig = bytes([sig[0] ^ 1]) + sig[1:]
    return f"{signing}.{b64(sig)}"


def good(**over):
    return {"iss": "https://accounts.google.com", "aud": AUD, "sub": "1001", "email": "Rev@Example.test",
            "email_verified": True, "iat": NOW - 10, "exp": NOW + 3000, **over}


@pytest.fixture
def keys(rsa):
    return gauth.GoogleKeys(fetch=lambda: {"k1": (rsa[0], rsa[1])})


def test_a_good_token_gives_a_lowercase_email(rsa, keys):
    assert gauth.verify_id_token(sign(rsa, good()), AUD, keys, NOW) == ("rev@example.test", "1001")


@pytest.mark.parametrize("claims", [
    good(aud="https://other.a.run.app"),
    good(iss="https://evil.example"),
    good(exp=NOW - 3600),
    good(iat=NOW + 3600),
    good(email_verified=False),
    good(email_verified="true"),
    good(email=""),
    good(sub=""),
    {k: v for k, v in good().items() if k != "exp"},
    good(exp=True),
])
def test_bad_claims_are_refused(rsa, keys, claims):
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(sign(rsa, claims), AUD, keys, NOW)


def test_bad_signatures_and_headers_are_refused(rsa, keys):
    for token in (
        sign(rsa, good(), tamper=True),
        sign(rsa, good(), header={"alg": "none"}),
        sign(rsa, good(), header={"alg": "HS256"}),
        sign(rsa, good(), header={"kid": "unknown"}),
        sign(rsa, good(), header={"kid": None}),
        sign(rsa, good()).rsplit(".", 1)[0] + ".",
        "not.a.token",
        "a.b",
        "x" * 9000,
    ):
        with pytest.raises(gauth.TokenError):
            gauth.verify_id_token(token, AUD, keys, NOW)


def test_a_payload_swapped_after_signing_is_refused(rsa, keys):
    head, _, sig = sign(rsa, good()).split(".")
    forged = b64(json.dumps(good(email="boss@example.test")).encode())
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(f"{head}.{forged}.{sig}", AUD, keys, NOW)


def test_a_signature_made_with_another_key_is_refused(rsa, keys):
    rng = random.Random(99)
    while True:
        p, q = make_prime(512, rng), make_prime(512, rng)
        n = p * q
        if p != q and n.bit_length() == 1024 and (p - 1) % 65537 and (q - 1) % 65537:
            other = (n, 65537, pow(65537, -1, (p - 1) * (q - 1)))
            break
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(sign(other, good()), AUD, keys, NOW)


def test_a_loose_padding_block_is_refused(rsa):
    """A block with the right digest but not the exact padding must not pass."""
    n, e, d = rsa
    k = 128
    t = gauth.SHA256_PREFIX + hashlib.sha256(b"m").digest()
    em = b"\x00\x01" + b"\xff" * 8 + b"\x00" + t + b"\x00" * (k - len(t) - 11)  # junk after the digest
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    assert not gauth.rsa_pkcs1_sha256_ok(b"m", sig, n, e)


def test_several_audiences_are_accepted_but_only_listed_ones(rsa, keys):
    gcloud = "123-abc.apps.googleusercontent.com"
    ok = sign(rsa, good(aud=gcloud))
    assert gauth.verify_id_token(ok, (AUD, gcloud), keys, NOW)[0] == "rev@example.test"
    assert gauth.verify_id_token(sign(rsa, good()), (AUD, gcloud), keys, NOW)[0] == "rev@example.test"
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(sign(rsa, good(aud="other")), (AUD, gcloud), keys, NOW)
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(ok, ("", None), keys, NOW)


def test_config_splits_a_comma_separated_audience():
    cfg = web.Config("googleiam", "0.0.0.0", 8080, b"k" * 32, audience=" https://a.example , x.apps.googleusercontent.com,",
                     allowed=["a@example.test"])
    assert cfg.audience == ("https://a.example", "x.apps.googleusercontent.com")
    with pytest.raises(ValueError, match="WORKBENCH_AUDIENCE"):
        web.Config("googleiam", "0.0.0.0", 8080, b"k" * 32, audience=" , ", allowed=["a@example.test"])


def test_no_audience_means_nothing_passes(rsa, keys):
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(sign(rsa, good()), "", keys, NOW)


def test_key_fetch_failure_fails_closed_and_is_not_retried_every_call():
    calls = []
    clock = [1000.0]

    def boom():
        calls.append(1)
        raise OSError("down")

    k = gauth.GoogleKeys(fetch=boom, clock=lambda: clock[0])
    assert k.get("k1") is None and k.get("k1") is None
    assert len(calls) == 1
    clock[0] += 61
    assert k.get("k1") is None
    assert len(calls) == 2


def test_googleiam_needs_an_audience():
    with pytest.raises(ValueError, match="WORKBENCH_AUDIENCE"):
        web.Config("googleiam", "0.0.0.0", 8080, b"k" * 32, allowed=["a@example.test"])


def test_googleiam_needs_an_allowlist():
    for empty in ((), [""], [" ", ","]):
        with pytest.raises(ValueError, match="WORKBENCH_ALLOWED_USERS"):
            web.Config("googleiam", "0.0.0.0", 8080, b"k" * 32, audience=AUD, allowed=empty)


def test_googleiam_sign_in_through_the_server(rsa, keys, tmp_path):
    import time
    cfg = web.Config("googleiam", "127.0.0.1", 0, b"k" * 32, audience=AUD, keys=keys,
                     allowed=["Rev@Example.test"])
    wb = Workbench(Store(str(tmp_path / "w.db")), {"rev@example.test"}, False)
    handler = type("H", (web.Handler,), {"wb": wb, "cfg": cfg})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    now = int(time.time())
    try:
        tok = sign(rsa, good(iat=now - 5, exp=now + 600))
        assert call(server, "GET", "/")[0] == 401
        assert call(server, "GET", "/", headers={"Authorization": "Bearer junk"})[0] == 401
        assert call(server, "GET", "/", headers={"Authorization": "Basic " + tok})[0] == 401
        assert call(server, "GET", "/", headers={"X-Dev-User": "rev@example.test"})[0] == 401
        assert call(server, "GET", "/", headers={"X-Goog-Authenticated-User-Email": "rev@example.test"})[0] == 401
        status, html, _ = call(server, "GET", "/", headers={"Authorization": "Bearer " + tok})
        assert status == 200 and "rev@example.test (reviewer)" in html
        assert call(server, "GET", "/healthz")[0] == 200
        # A real, valid Google sign-in for someone who is not listed is still refused.
        stranger = sign(rsa, good(email="stranger@example.test", iat=now - 5, exp=now + 600))
        assert call(server, "GET", "/", headers={"Authorization": "Bearer " + stranger})[0] == 401
    finally:
        server.shutdown()
        server.server_close()


def test_odd_claim_types_are_refused_not_crashed(rsa, keys):
    for over in ({"aud": [AUD]}, {"iss": ["https://accounts.google.com"]}, {"aud": {"a": 1}}):
        with pytest.raises(gauth.TokenError):
            gauth.verify_id_token(sign(rsa, good(**over)), AUD, keys, NOW)


def test_nan_and_infinite_times_are_refused(rsa, keys):
    for over in ({"exp": float("nan")}, {"exp": float("inf")}, {"iat": float("nan")}):
        with pytest.raises(gauth.TokenError):
            gauth.verify_id_token(sign(rsa, good(**over)), AUD, keys, NOW)


def test_look_alike_unicode_email_is_refused(rsa, keys):
    kelvin = "\u212aim@x.com"  # the Kelvin sign lower-cases to a plain k
    with pytest.raises(gauth.TokenError):
        gauth.verify_id_token(sign(rsa, good(email=kelvin)), AUD, keys, NOW)


def test_request_log_escapes_control_characters(capsys):
    h = web.Handler.__new__(web.Handler)
    h.command, h.path = "GET", "/a\x1b[31m\tb?x=1"
    h.log_message("%s")
    err = capsys.readouterr().err
    assert "\x1b" not in err and "\t" not in err.replace("\\t", "") and err.count("\n") == 1
