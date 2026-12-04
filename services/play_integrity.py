"""
Server-side application attestation.

Android  -> Google Play Integrity API, *standard* flow, verified by Google:
            POST playintegrity.googleapis.com/v1/{package}:decodeIntegrityToken
            (the supported server-side verification; the token is encrypted+signed for Google,
            we never decode it ourselves).
iOS      -> Firebase App Check token (App Attest / DeviceCheck providers), RS256 signature
            verified against Firebase's JWKS.

Policy is chosen from SERVER configuration per release channel. The client-declared channel
only selects *which pinned policy* the evidence must satisfy; every channel requires full
verification, so claiming a laxer channel cannot skip anything:

  play_store  Play-recognised + licensed + MEETS_DEVICE_INTEGRITY + Play signing cert pin
  github_apk  package + pinned release-signing cert + MEETS_DEVICE_INTEGRITY
              (UNRECOGNIZED_VERSION is expected for sideloaded APKs and is accepted here only)
  dev         same as github_apk with a dev cert pin; refused when APP_ENV=production
  app_store   Firebase App Check (iOS)

Replay protection: Android -> server nonce (IntegrityChallenge) bound as `requestHash`,
consumed atomically once. iOS -> SHA-256 of the App Check token recorded once.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import jwt
import requests

from config import ENV
from services.errors import ApiError, Code

log = logging.getLogger(__name__)

PLAY_INTEGRITY_SCOPE = "https://www.googleapis.com/auth/playintegrity"
APP_CHECK_JWKS_URL = "https://firebaseappcheck.googleapis.com/v1/jwks"

CHANNEL_PLAY = "play_store"
CHANNEL_GITHUB = "github_apk"
CHANNEL_DEV = "dev"
CHANNEL_APP_STORE = "app_store"


# --------------------------------------------------------------------------- helpers
def normalize_digest(value: str) -> str:
    """Accept hex (with/without colons) or base64/base64url SHA-256 and return lowercase hex."""
    v = value.strip()
    hexed = v.replace(":", "").replace(" ", "")
    if re.fullmatch(r"[0-9A-Fa-f]{64}", hexed):
        return hexed.lower()
    pad = "=" * (-len(v) % 4)
    try:
        raw = base64.urlsafe_b64decode(v + pad)
    except (ValueError, TypeError):
        return v.lower()
    return raw.hex() if len(raw) == 32 else v.lower()


def new_challenge() -> str:
    import secrets

    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


def hash_challenge(challenge: str) -> str:
    return hashlib.sha256(challenge.encode()).hexdigest()


@dataclass
class Policy:
    channel: str
    platform: str
    cert_sha256: set[str] = field(default_factory=set)
    require_play_recognized: bool = False
    require_licensed: bool = False
    require_device_integrity: bool = True
    allowed: bool = True
    why_disabled: str = ""


def policy_for(channel: str, platform: str) -> Policy:
    """Build the policy from server configuration only."""
    def certs(raw: str) -> set[str]:
        return {normalize_digest(x) for x in raw.split(",") if x.strip()}

    if channel not in ENV.ALLOWED_RELEASE_CHANNELS:
        return Policy(channel, platform, allowed=False, why_disabled="channel not enabled on this server")
    if channel == CHANNEL_PLAY and platform == "android":
        return Policy(channel, platform, certs(ENV.PLAY_STORE_CERT_SHA256),
                      require_play_recognized=True, require_licensed=True)
    if channel == CHANNEL_GITHUB and platform == "android":
        c = certs(ENV.GITHUB_APK_CERT_SHA256)
        if not c:
            return Policy(channel, platform, allowed=False,
                          why_disabled="GITHUB_APK_CERT_SHA256 is not configured")
        return Policy(channel, platform, c)
    if channel == CHANNEL_DEV and platform == "android":
        if ENV.is_production():
            return Policy(channel, platform, allowed=False, why_disabled="dev channel disabled in production")
        return Policy(channel, platform, certs(ENV.DEV_CERT_SHA256))
    if channel == CHANNEL_APP_STORE and platform == "ios":
        return Policy(channel, platform, require_device_integrity=False)
    return Policy(channel, platform, allowed=False, why_disabled="channel/platform combination unsupported")


@dataclass
class Verdict:
    ok: bool
    provider: str
    reasons: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- Android
def evaluate_play_payload(
    payload: dict[str, Any], policy: Policy, *, expected_challenge: str,
    package_name: str, now_ms: int | None = None,
) -> Verdict:
    """Pure policy evaluation of a decoded `tokenPayloadExternal`."""
    now_ms = now_ms or int(time.time() * 1000)
    reasons: list[str] = []
    req = payload.get("requestDetails") or {}
    app = payload.get("appIntegrity") or {}
    dev = payload.get("deviceIntegrity") or {}
    acct = payload.get("accountDetails") or {}

    bound = req.get("requestHash") or req.get("nonce")
    if bound != expected_challenge:
        reasons.append("request_binding_mismatch")
    if req.get("requestPackageName") != package_name:
        reasons.append("request_package_mismatch")
    try:
        age = abs(now_ms - int(req.get("timestampMillis", 0))) / 1000
    except (TypeError, ValueError):
        age = 1e9
    if age > ENV.INTEGRITY_CHALLENGE_TTL_SECONDS + 30:
        reasons.append("token_stale")

    if app.get("packageName") != package_name:
        reasons.append("package_mismatch")
    recog = app.get("appRecognitionVerdict")
    if policy.require_play_recognized and recog != "PLAY_RECOGNIZED":
        reasons.append(f"app_not_play_recognized:{recog}")
    if not policy.require_play_recognized and recog not in ("PLAY_RECOGNIZED", "UNRECOGNIZED_VERSION"):
        # a sideloaded build of OUR app is UNRECOGNIZED_VERSION; UNEVALUATED means no cert info
        reasons.append(f"app_recognition:{recog}")
    digests = {normalize_digest(d) for d in app.get("certificateSha256Digest", [])}
    if not policy.cert_sha256:
        reasons.append("cert_pin_not_configured")
    elif not digests & policy.cert_sha256:
        reasons.append("signing_certificate_mismatch")

    verdicts = set(dev.get("deviceRecognitionVerdict", []))
    if policy.require_device_integrity and "MEETS_DEVICE_INTEGRITY" not in verdicts:
        reasons.append("device_integrity_failed")
    lic = acct.get("appLicensingVerdict")
    if policy.require_licensed and lic != "LICENSED":
        reasons.append(f"not_licensed:{lic}")

    details = {
        "app_recognition": recog,
        "device_verdicts": sorted(verdicts),
        "licensing": lic,
        "version_code": app.get("versionCode"),
        "token_age_s": round(age, 1),
    }
    return Verdict(not reasons, "play_integrity", reasons, details)


_oauth_lock = threading.Lock()
_oauth: dict[str, Any] = {"token": None, "exp": 0.0}


def _service_account_token() -> str:
    path = ENV.PLAY_INTEGRITY_SERVICE_ACCOUNT_FILE
    if not path:
        raise ApiError(503, Code.INTEGRITY_UNAVAILABLE,
                       "Play Integrity credentials are not configured on the server.")
    with _oauth_lock:
        if _oauth["token"] and _oauth["exp"] - 60 > time.time():
            return _oauth["token"]
        try:
            sa = json.loads(open(path, encoding="utf-8").read())
            now = int(time.time())
            assertion = jwt.encode(
                {"iss": sa["client_email"], "scope": PLAY_INTEGRITY_SCOPE,
                 "aud": sa.get("token_uri", "https://oauth2.googleapis.com/token"),
                 "iat": now, "exp": now + 3600},
                sa["private_key"], algorithm="RS256",
            )
            r = requests.post(
                sa.get("token_uri", "https://oauth2.googleapis.com/token"),
                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
                timeout=10,
            )
            r.raise_for_status()
            body = r.json()
        except (OSError, KeyError, ValueError, requests.RequestException) as exc:
            log.error("play integrity OAuth failed: %s", type(exc).__name__)
            raise ApiError(503, Code.INTEGRITY_UNAVAILABLE,
                           "Could not authenticate to the Play Integrity API.", retryable=True) from exc
        _oauth["token"] = body["access_token"]
        _oauth["exp"] = time.time() + int(body.get("expires_in", 3000))
        return _oauth["token"]


def decode_with_google(integrity_token: str, package_name: str) -> dict[str, Any]:
    """Ask Google to decrypt + verify the token. Returns tokenPayloadExternal."""
    bearer = _service_account_token()
    try:
        r = requests.post(
            f"https://playintegrity.googleapis.com/v1/{package_name}:decodeIntegrityToken",
            json={"integrity_token": integrity_token},
            headers={"Authorization": f"Bearer {bearer}"},
            timeout=12,
        )
    except requests.RequestException as exc:
        raise ApiError(503, Code.INTEGRITY_UNAVAILABLE, "Play Integrity API unreachable.",
                       retryable=True) from exc
    if r.status_code in (400, 404):
        raise ApiError(400, Code.INTEGRITY_INVALID, "Integrity token was rejected by Google.")
    if r.status_code >= 500 or r.status_code == 429:
        raise ApiError(503, Code.INTEGRITY_UNAVAILABLE, "Play Integrity API temporarily unavailable.",
                       retryable=True)
    if r.status_code != 200:
        log.error("decodeIntegrityToken HTTP %s", r.status_code)
        raise ApiError(503, Code.INTEGRITY_UNAVAILABLE, "Play Integrity API error.", retryable=True)
    return r.json().get("tokenPayloadExternal") or {}


# --------------------------------------------------------------------------- iOS / App Check
_jwks_lock = threading.Lock()
_jwks: dict[str, Any] = {"set": None, "exp": 0.0}
_app_check_key_provider = None  # test seam


def _app_check_key(kid: str):
    if _app_check_key_provider is not None:
        return _app_check_key_provider(kid)
    with _jwks_lock:
        now = time.time()
        if _jwks["set"] is None or now >= _jwks["exp"]:
            try:
                r = requests.get(APP_CHECK_JWKS_URL, timeout=8)
                r.raise_for_status()
                _jwks["set"] = jwt.PyJWKSet.from_dict(r.json())
                _jwks["exp"] = now + 3600
            except (requests.RequestException, ValueError) as exc:
                raise ApiError(503, Code.INTEGRITY_UNAVAILABLE, "App Check keys unreachable.",
                               retryable=True) from exc
        for k in _jwks["set"].keys:
            if k.key_id == kid:
                return k.key
    raise ApiError(401, Code.INTEGRITY_INVALID, "Unknown App Check signing key.")


def verify_app_check_token(token: str) -> Verdict:
    number, app_id = ENV.FIREBASE_PROJECT_NUMBER, ENV.FIREBASE_IOS_APP_ID
    if not number or not app_id:
        raise ApiError(503, Code.INTEGRITY_UNAVAILABLE, "App Check is not configured on the server.")
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise jwt.InvalidTokenError("bad header")
        claims = jwt.decode(
            token, _app_check_key(header["kid"]), algorithms=["RS256"],
            audience=f"projects/{number}", issuer=f"https://firebaseappcheck.googleapis.com/{number}",
            leeway=10, options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ApiError(400, Code.INTEGRITY_INVALID, "App Check token expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise ApiError(400, Code.INTEGRITY_INVALID, "Invalid App Check token.") from exc
    reasons = [] if claims.get("sub") == app_id else ["app_id_mismatch"]
    return Verdict(not reasons, "app_check", reasons, {"app_id": claims.get("sub")})
