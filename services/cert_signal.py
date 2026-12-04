"""Advisory app-signing-certificate signal.

The app reports the SHA-256 fingerprint(s) of the certificate it was signed with. That value is
CLIENT-REPORTED: a modified or emulated client can send anything, so it is NEVER used to grant or deny
access, issue or refuse tokens, or relax any other check. It is stored and shown to administrators as a
hint (e.g. "this install claims the Play Store build but reports a different signing key").
"""

from __future__ import annotations

import base64
import re
from typing import Any

from config import ENV

MAX_REPORTED = 5

# stored in device_profiles.integrity_status (VARCHAR(12)); keep values <= 12 chars
MATCH = "match"
MISMATCH = "mismatch"
NOT_REPORTED = "not_reported"
UNCONFIGURED = "unconfigured"
NOT_APPLICABLE = "na"
STATUSES = (MATCH, MISMATCH, NOT_REPORTED, UNCONFIGURED, NOT_APPLICABLE)

_HEX64 = re.compile(r"[0-9a-f]{64}")


def normalize_digest(value: Any) -> str | None:
    """Accept hex (optionally colon/space separated) or base64/base64url SHA-256; return lowercase hex or None."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v or len(v) > 200:
        return None
    hexed = v.replace(":", "").replace(" ", "").lower()
    if _HEX64.fullmatch(hexed):
        return hexed
    try:
        raw = base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))
    except (ValueError, TypeError):
        return None
    return raw.hex() if len(raw) == 32 else None


def normalize_many(values: Any) -> list[str]:
    """Tolerant: drops anything that is not a SHA-256 digest, de-duplicates, bounds the count."""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return []
    out: list[str] = []
    for item in values:
        d = normalize_digest(item)
        if d and d not in out:
            out.append(d)
        if len(out) >= MAX_REPORTED:
            break
    return out


def _known(raw: str) -> set[str]:
    return {d for d in (normalize_digest(x) for x in (raw or "").split(",")) if d}


def known_by_channel() -> dict[str, set[str]]:
    return {
        "play_store": _known(ENV.PLAY_STORE_CERT_SHA256),
        "github_apk": _known(ENV.GITHUB_APK_CERT_SHA256),
        "dev": _known(ENV.DEV_CERT_SHA256),
    }


def evaluate(platform: str, channel: str, reported: list[str]) -> dict[str, Any]:
    """Returns {"status", "reported", "matched_channel"}; purely informational."""
    out: dict[str, Any] = {"status": NOT_REPORTED, "reported": reported, "matched_channel": None}
    if platform != "android" or channel == "app_store":
        out["status"] = NOT_APPLICABLE  # iOS builds carry no comparable certificate fingerprint
        return out
    if not reported:
        return out
    known = known_by_channel()
    for ch, digests in known.items():
        if digests & set(reported):
            out["matched_channel"] = ch
            break
    expected = known.get(channel, set())
    if not expected:
        out["status"] = UNCONFIGURED
    elif set(reported) & expected:
        out["status"] = MATCH
    else:
        out["status"] = MISMATCH
    return out
