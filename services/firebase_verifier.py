"""
Firebase Authentication ID-token verification (cryptographic).

We verify the RS256 signature against Google's published securetoken x509 certificates
(the same keys the Firebase Admin SDK uses), then check exp / iat / auth_time / iss / aud /
sub and the sign-in provider. Nothing is read from the token before the signature is valid.

Optional: when the Firebase Admin SDK is installed and FIREBASE_CREDENTIALS_FILE is set,
`check_revoked_and_enabled()` additionally asks Firebase whether the user was disabled or
had their refresh tokens revoked. Without credentials that step is skipped and documented.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import jwt
import requests
from cryptography import x509

from config import ENV
from services.errors import ApiError, Code

log = logging.getLogger(__name__)

CERTS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
)
EXPECTED_PROVIDER = "anonymous"
_LEEWAY = 10  # seconds of clock skew tolerated

_lock = threading.Lock()
_keys: dict[str, Any] = {}
_keys_expire_at = 0.0
_last_forced_refresh = 0.0

# Test seam: tests inject a callable(kid) -> public key. Never set in production code.
_key_provider: Callable[[str], Any] | None = None


def set_key_provider(fn: Callable[[str], Any] | None) -> None:
    global _key_provider
    _key_provider = fn


def _fetch_certs() -> tuple[dict[str, Any], float]:
    try:
        r = requests.get(CERTS_URL, timeout=8)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise ApiError(
            503, Code.FIREBASE_UNAVAILABLE,
            "Unable to reach Google to verify the Firebase token. Try again shortly.",
            retryable=True,
        ) from exc
    keys = {
        kid: x509.load_pem_x509_certificate(pem.encode()).public_key()
        for kid, pem in r.json().items()
    }
    m = re.search(r"max-age=(\d+)", r.headers.get("Cache-Control", ""))
    ttl = int(m.group(1)) if m else 3600
    return keys, time.time() + max(60, min(ttl, 86400))


def _public_key(kid: str):
    global _keys, _keys_expire_at, _last_forced_refresh
    if _key_provider is not None:
        key = _key_provider(kid)
        if key is None:
            raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Unknown Firebase signing key.")
        return key
    with _lock:
        now = time.time()
        stale = now >= _keys_expire_at
        unknown = kid not in _keys
        if stale or (unknown and now - _last_forced_refresh > 60):
            _keys, _keys_expire_at = _fetch_certs()
            _last_forced_refresh = now
        key = _keys.get(kid)
    if key is None:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Unknown Firebase signing key.")
    return key


def verify_firebase_id_token(id_token: str, *, project_id: str | None = None) -> dict[str, Any]:
    """Blocking (network on cold cache). Call from sync routes or via run_in_threadpool."""
    project = project_id or ENV.FIREBASE_PROJECT_ID
    if not project:
        raise ApiError(
            503, Code.FIREBASE_UNAVAILABLE, "Firebase project is not configured on the server."
        )
    if not id_token or not isinstance(id_token, str) or id_token.count(".") != 2:
        raise ApiError(401, Code.FIREBASE_TOKEN_MISSING, "Firebase ID token is required.")
    id_token = id_token.strip()

    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.InvalidTokenError as exc:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Malformed Firebase ID token.") from exc
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Unsupported Firebase token header.")

    key = _public_key(header["kid"])
    try:
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=project,
            issuer=f"https://securetoken.google.com/{project}",
            leeway=_LEEWAY,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ApiError(401, Code.FIREBASE_TOKEN_EXPIRED, "Firebase ID token expired.") from exc
    except (jwt.InvalidAudienceError, jwt.InvalidIssuerError) as exc:
        raise ApiError(
            401, Code.FIREBASE_WRONG_PROJECT, "Token was not issued for this Firebase project."
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Invalid Firebase ID token.") from exc

    uid = claims.get("sub")
    if not isinstance(uid, str) or not uid or len(uid) > 128:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Invalid Firebase UID.")
    auth_time = claims.get("auth_time")
    if not isinstance(auth_time, int) or auth_time > time.time() + _LEEWAY:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Invalid auth_time claim.")
    provider = (claims.get("firebase") or {}).get("sign_in_provider")
    if provider != EXPECTED_PROVIDER:
        raise ApiError(
            401, Code.FIREBASE_WRONG_PROVIDER, "Only Firebase Anonymous Authentication is accepted."
        )
    return claims


def check_revoked_and_enabled(uid: str, token_iat: int) -> None:
    """Best-effort revocation check via the Admin SDK (only when credentials are configured)."""
    if not ENV.FIREBASE_CREDENTIALS_FILE:
        return
    try:
        from firebase_admin import auth as fb_auth

        from services.fcm_service import ensure_firebase_app

        app = ensure_firebase_app()
        user = fb_auth.get_user(uid, app=app)
    except ImportError:
        return
    except Exception as exc:  # noqa: BLE001
        name = type(exc).__name__
        if name == "UserNotFoundError":
            raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Firebase user no longer exists.") from exc
        log.warning("firebase revocation check failed: %s", name)
        raise ApiError(
            503, Code.FIREBASE_UNAVAILABLE, "Could not confirm Firebase session state.", retryable=True
        ) from exc
    if user.disabled:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Firebase user is disabled.")
    valid_after = getattr(user, "tokens_valid_after_timestamp", None)
    if valid_after and token_iat < valid_after // 1000:
        raise ApiError(401, Code.FIREBASE_TOKEN_INVALID, "Firebase session was revoked.")
