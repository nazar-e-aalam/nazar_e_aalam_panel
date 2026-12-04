"""Request/response schemas for the mobile device API (see docs/FLUTTER_API_CONTRACT.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Platform = Literal["android", "ios"]
Channel = Literal["play_store", "github_apk", "dev", "app_store"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class ChallengeRequest(_Strict):
    platform: Platform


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


class RegisterRequest(_Strict):
    installation_uuid: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    platform: Platform
    release_channel: Channel
    challenge: str | None = Field(default=None, min_length=16, max_length=128)
    integrity_token: str | None = Field(default=None, min_length=20, max_length=20000)
    app_check_token: str | None = Field(default=None, min_length=20, max_length=4096)
    device: DeviceInfo = DeviceInfo()
    app: AppInfo
    locale: str | None = Field(default=None, max_length=35)
    timezone: str | None = Field(default=None, max_length=64)
    fcm_token: str | None = Field(default=None, min_length=20, max_length=4096)

    @field_validator("fcm_token")
    @classmethod
    def _no_ws(cls, v: str | None) -> str | None:
        if v is not None and any(c.isspace() for c in v):
            raise ValueError("fcm_token must not contain whitespace")
        return v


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
