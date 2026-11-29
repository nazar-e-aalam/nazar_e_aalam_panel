from typing import Literal

from pydantic import BaseModel, Field


class Diagnostics(BaseModel):
    platform: Literal["android", "ios"] | None = None
    release_channel: Literal[
        "production", "development", "github", "playstore", "appstore", "unknown"
    ] = "unknown"
    app_version: str | None = Field(None, max_length=50, pattern=r"^[A-Za-z0-9.+-]+$")
    build_number: int | None = Field(None, ge=0, le=2147483647)
    manufacturer: str | None = Field(None, max_length=80)
    device_model: str | None = Field(None, max_length=100)
    os_version: str | None = Field(None, max_length=50)
    architecture: str | None = Field(None, max_length=40)
    locale: str | None = Field(None, max_length=32)
    theme: Literal["classic", "modern"] | None = None
    screen_width: int | None = Field(None, ge=1, le=20000)
    screen_height: int | None = Field(None, ge=1, le=20000)
    memory_mb: int | None = Field(None, ge=1, le=1048576)
    connectivity: Literal["wifi", "mobile", "ethernet", "none", "other"] | None = None
    module: str | None = Field(None, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    flutter_version: str | None = Field(None, max_length=50)
    dart_version: str | None = Field(None, max_length=50)


class StackFrame(BaseModel):
    symbol: str = Field(max_length=240, pattern=r"^[A-Za-z0-9_.$<>:/-]+$")
    file: str = Field(max_length=240, pattern=r"^package:[A-Za-z0-9_./-]+\.dart$")
    line: int | None = Field(None, ge=1, le=1000000)
    column: int | None = Field(None, ge=1, le=1000000)
