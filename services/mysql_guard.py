"""Pure policy for the MySQL workspace: which tables/columns are protected. No DB access here."""

from __future__ import annotations

import re

# Never listed, never readable: pure credential / replay-protection stores.
BLOCKED_TABLES = {
    "refresh_tokens": "Contains hashed session credentials",
    "otp_challenges": "Contains login OTP hashes",
    "destructive_otps": "Contains operation OTP hashes",
    "password_reset_tokens": "Contains password reset credentials",
    "integrity_challenges": "Attestation replay-protection nonces",
    "operation_locks": "Cross-worker operation locks",
}

# Browsable (secret columns masked) but never editable through the workspace.
READONLY_TABLES = {
    "users": "Authentication table — manage through Administrators",
    "roles": "Authorization table — manage through Roles",
    "permissions": "Authorization table — managed by the seeder",
    "permission_role": "Authorization association table",
    "invitations": "Manage through Invitations",
    "audit_logs": "Append-only audit trail",
    "device_profiles": "Managed by device registration and the Devices page",
    "backup_runs": "Backup execution history",
    "fcm_deliveries": "Notification delivery history",
}

SENSITIVE_COLUMN = re.compile(
    r"(password|passwd|secret|token_hash|otp_hash|fcm_token|private_key|api_key|credential|"
    r"^token$|_token$|signature)", re.I)

OPERATORS = {"eq", "ne", "lt", "lte", "gt", "gte", "like", "null", "notnull"}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def protection(table: str, has_pk: bool = True) -> tuple[str, str | None]:
    """Returns (level, reason). level: none | readonly | masked | blocked"""
    if table in BLOCKED_TABLES:
        return "blocked", BLOCKED_TABLES[table]
    if table in READONLY_TABLES:
        return "readonly", READONLY_TABLES[table]
    if not has_pk:
        return "readonly", "Table has no primary key"
    return "none", None


def is_hidden_column(name: str) -> bool:
    return bool(SENSITIVE_COLUMN.search(name))


class FilterError(ValueError):
    pass


def parse_filters(raw: list[str], allowed: set[str]) -> list[tuple[str, str, str | None]]:
    """`col:op:value` -> validated tuples. Column must be one of the trusted schema columns."""
    out = []
    for item in raw or []:
        parts = item.split(":", 2)
        if len(parts) < 2:
            raise FilterError(f"Bad filter '{item[:40]}'")
        col, op = parts[0], parts[1]
        val = parts[2] if len(parts) == 3 else None
        if col not in allowed:
            raise FilterError(f"Unknown or hidden column '{col[:40]}'")
        if op not in OPERATORS:
            raise FilterError(f"Unsupported operator '{op[:12]}'")
        if op not in ("null", "notnull") and val is None:
            raise FilterError(f"Filter on '{col}' needs a value")
        out.append((col, op, val))
    if len(out) > 12:
        raise FilterError("Too many filters")
    return out


def csv_safe(v):
    """Neutralise spreadsheet formula injection in exports."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v
