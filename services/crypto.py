"""Small helpers for encrypting secrets at rest (FCM tokens) and hashing."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config import ENV


def _fernet(context: str) -> Fernet:
    key = hashlib.sha256(f"{context}|{ENV.JWT_SIGNING_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_str(value: str, context: str = "fcm") -> str:
    return _fernet(context).encrypt(value.encode()).decode()


def decrypt_str(value: str, context: str = "fcm") -> str | None:
    try:
        return _fernet(context).decrypt(value.encode()).decode()
    except InvalidToken:
        return None


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def mask_token(token: str | None) -> str | None:
    if not token:
        return None
    return f"{token[:6]}…{token[-4:]}" if len(token) > 14 else "…"
