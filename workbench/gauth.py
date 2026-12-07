"""Check an RS256-signed ID token using only the standard library.

Google tokens are used by the googleiam sign-in mode (Cloud Run). Amazon
Cognito tokens are used by the cognito sign-in mode (AWS Lambda); see
verify_cognito_token. For Google: Cloud Run already refuses callers that lack
permission to invoke the service. This is the second check, so the app never
trusts a header on faith: it verifies the signature against Google's published
keys and checks issuer, audience, expiry and verified email.

Only the public-key side of RSA is here (verify, never sign), and the padding
check builds the expected block and compares it whole, so a malformed block
cannot slip through. Not independently audited. See DECISIONS.md D7.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import sys
import threading
import time
import urllib.request

CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
SKEW = 60  # seconds of clock difference tolerated
MAX_TOKEN = 8192
# DER prefix for a SHA-256 DigestInfo (RFC 8017, section 9.2).
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


class TokenError(Exception):
    """The token is missing, malformed, expired, for another audience or badly signed."""


def b64url(data: str) -> bytes:
    if not isinstance(data, str) or not data.isascii():
        raise TokenError("bad encoding")
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except ValueError:
        raise TokenError("bad encoding") from None


def rsa_pkcs1_sha256_ok(message: bytes, signature: bytes, n: int, e: int) -> bool:
    k = (n.bit_length() + 7) // 8
    if len(signature) != k or n < 1 << 1000 or e < 3 or e % 2 == 0:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = SHA256_PREFIX + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        return False
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def fetch_jwks(url: str) -> dict[str, tuple[int, int]]:
    if not url.startswith("https://"):
        raise ValueError("key URL must be https")
    req = urllib.request.Request(url, headers={"User-Agent": "workbench"})
    with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 - https only, URL from settings
        doc = json.loads(resp.read(200_000))
    keys = {}
    for jwk in doc.get("keys", []):
        if jwk.get("kty") == "RSA" and jwk.get("kid"):
            keys[jwk["kid"]] = (int.from_bytes(b64url(jwk["n"]), "big"), int.from_bytes(b64url(jwk["e"]), "big"))
    return keys


def fetch_google_keys() -> dict[str, tuple[int, int]]:
    return fetch_jwks(CERTS_URL)


class GoogleKeys:
    """Signing keys (Google's by default), cached. Asks Google again for an unknown key id, at most once a minute."""

    def __init__(self, fetch=fetch_google_keys, clock=time.time):
        self._fetch, self._clock = fetch, clock
        self._keys: dict[str, tuple[int, int]] = {}
        self._last = float("-inf")
        self._lock = threading.Lock()

    def get(self, kid: str):
        with self._lock:
            if kid not in self._keys and self._clock() - self._last >= 60:
                self._last = self._clock()
                try:
                    self._keys = self._fetch()
                except Exception as e:  # noqa: BLE001 - fail closed, log the type only
                    sys.stderr.write(f"key fetch failed: {type(e).__name__}\n")
            return self._keys.get(kid)


def cognito_keys(issuer: str) -> GoogleKeys:
    """Keys for one Cognito user pool, from the pool's published key set."""
    return GoogleKeys(fetch=lambda: fetch_jwks(issuer.rstrip("/") + "/.well-known/jwks.json"))


def _signed_claims(token: str, keys: GoogleKeys, now: float) -> dict:
    """Check format, algorithm, signature and times. Return the claims."""
    if not isinstance(token, str) or len(token) > MAX_TOKEN or token.count(".") != 2:
        raise TokenError("malformed")
    head_b64, body_b64, sig_b64 = token.split(".")
    try:
        header = json.loads(b64url(head_b64))
        claims = json.loads(b64url(body_b64))
    except (ValueError, UnicodeDecodeError):
        raise TokenError("malformed") from None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise TokenError("malformed")
    if header.get("alg") != "RS256":
        raise TokenError("algorithm")
    kid = header.get("kid")
    key = keys.get(kid) if isinstance(kid, str) else None
    if key is None:
        raise TokenError("unknown key")
    if not rsa_pkcs1_sha256_ok(f"{head_b64}.{body_b64}".encode("ascii"), b64url(sig_b64), *key):
        raise TokenError("signature")
    exp, iat = claims.get("exp"), claims.get("iat")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or not math.isfinite(exp) or exp < now - SKEW:
        raise TokenError("expired")
    if isinstance(iat, (int, float)) and not isinstance(iat, bool) and not math.isfinite(iat):
        raise TokenError("issued in the future")
    if isinstance(iat, (int, float)) and not isinstance(iat, bool) and iat > now + SKEW:
        raise TokenError("issued in the future")
    return claims


def _email_and_sub(claims: dict, verified=(True,)) -> tuple[str, str]:
    email, sub = claims.get("email"), claims.get("sub")
    flag = claims.get("email_verified")
    if not any(flag is v if isinstance(v, bool) else flag == v for v in verified) or not isinstance(email, str) or not email:
        raise TokenError("no verified email")
    if not email.isascii():
        # Unicode lower-casing can turn look-alike characters into ASCII ones, so only plain ASCII is accepted.
        raise TokenError("no verified email")
    if not isinstance(sub, str) or not sub:
        raise TokenError("no subject")
    return email.lower(), sub


def verify_id_token(token: str, audience, keys: GoogleKeys, now: float | None = None) -> tuple[str, str]:
    """Return (email, subject) for a valid Google token, or raise TokenError.

    audience is one string or a collection of accepted strings.
    """
    accepted = {audience} if isinstance(audience, str) else set(audience or ())
    accepted.discard("")
    if not accepted:
        raise TokenError("no audience configured")
    claims = _signed_claims(token, keys, time.time() if now is None else now)
    iss, aud = claims.get("iss"), claims.get("aud")
    if not isinstance(iss, str) or iss not in ISSUERS:
        raise TokenError("issuer")
    if not isinstance(aud, str) or aud not in accepted:
        raise TokenError("audience")
    return _email_and_sub(claims)


def verify_cognito_token(token: str, issuer: str, client_id: str, keys: GoogleKeys,
                         now: float | None = None) -> tuple[str, str]:
    """Return (email, subject) for a valid Cognito ID token, or raise TokenError.

    Checks the same things as for Google, plus token_use, which Cognito sets to
    "id" on ID tokens and "access" on access tokens. Only ID tokens are accepted.
    """
    if not issuer or not client_id:
        raise TokenError("no issuer or client configured")
    claims = _signed_claims(token, keys, time.time() if now is None else now)
    if claims.get("iss") != issuer:
        raise TokenError("issuer")
    if claims.get("aud") != client_id:
        raise TokenError("audience")
    if claims.get("token_use") != "id":
        raise TokenError("not an ID token")
    # AWS documents email_verified as true. Cognito stores user attributes as text, and some tools hand the
    # claim on as the string "true", so for Cognito tokens the exact string is accepted too. Anything else fails.
    return _email_and_sub(claims, verified=(True, "true"))
