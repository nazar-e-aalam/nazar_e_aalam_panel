"""Request/response schemas for the mobile device API (see docs/FLUTTER_API_CONTRACT.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from services.cert_signal import normalize_many

Platform = Literal["android", "ios"]
Channel = Literal["play_store", "github_apk", "dev", "app_store", 'github', 'play_store_apk']


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class ScreenInfo(_Strict):
    width: int | None = Field(default=None, ge=0, le=20000)
    height: int | None = Field(default=None, ge=0, le=20000)
    density: float | None = Field(default=None, ge=0, le=20)


class DeviceInfo(_Strict):
    manufacturer: str | None = Field(default=None, max_length=100)
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=150)
    os_name: str | None = Field(default=None, max_length=50)
    os_version: str | None = Field(default=None, max_length=50)
    sdk_int: int | None = Field(default=None, ge=0, le=1000)
    cpu_arch: str | None = Field(default=None, max_length=50)
    screen: ScreenInfo | None = None


class AppInfo(_Strict):
    version: str = Field(min_length=1, max_length=50)
    build_number: str | None = Field(default=None, max_length=30)
    # ADVISORY, client-reported. Hex (colons ok) or base64; a string or a list. Never trusted as proof.
    signing_cert_sha256: list[str] | None = None
    build_mode: Literal["debug", "profile", "release"] | None = None

    @field_validator("signing_cert_sha256", mode="before")
    @classmethod
    def _certs(cls, v: Any) -> list[str] | None:
        return normalize_many(v) or None

    @field_validator("build_mode", mode="before")
    @classmethod
    def _mode(cls, v: Any) -> Any:
        v = v.strip().lower() if isinstance(v, str) else None
        return v if v in ("debug", "profile", "release") else None


class RegisterRequest(_Strict):
    installation_uuid: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    platform: Platform
    release_channel: Channel
    device: DeviceInfo = DeviceInfo()
    app: AppInfo
    locale: str | None = Field(default=None, max_length=35)
    timezone: str | None = Field(default=None, max_length=64)
    # Optional and independent of auth: a malformed/blank value is dropped (never a 422) and reported
    # back as fcm.status="ignored".
    fcm_token: str | None = None
    fcm_token_rejected: bool = Field(default=False, exclude=True)

    @model_validator(mode="after")
    def _fcm(self) -> "RegisterRequest":
        t = self.fcm_token
        if t is not None:
            t = t.strip()
            if not (20 <= len(t) <= 4096) or any(c.isspace() for c in t):
                self.fcm_token_rejected = bool(t)
                t = None
        self.fcm_token = t or None
        return self


class RefreshBody(_Strict):
    refresh_token: str = Field(min_length=20, max_length=4096)


class FcmTokenBody(_Strict):
    fcm_token: str = Field(min_length=20, max_length=4096)

    @field_validator("fcm_token")
    @classmethod
    def _no_ws(cls, v: str) -> str:
        if any(c.isspace() for c in v):
            raise ValueError("fcm_token must not contain whitespace")
        return v
