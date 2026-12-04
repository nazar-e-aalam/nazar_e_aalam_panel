from __future__ import annotations

import os
from typing import Any

from dotenv import load_dotenv

load_dotenv(override=False)


def get_env(key: str, default: Any = None) -> Any:
    """Return the raw string value of `key`, or `default` if empty/missing."""
    val = os.getenv(key)
    if val is None or val == "":
        return default
    return val


def get_env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None or val == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on", "y", "t"}


def get_env_int(key: str, default: int = 0) -> int:
    val = os.getenv(key)
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def get_env_float(key: str, default: float = 0.0) -> float:
    val = os.getenv(key)
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def get_env_list(
    key: str,
    default: list[str] | None = None,
    sep: str = ",",
) -> list[str]:
    val = os.getenv(key)
    if not val:
        return list(default) if default is not None else []
    return [item.strip() for item in val.split(sep) if item.strip()]


def set_env(key: str, value: Any, *, reload_env: bool = True) -> None:
    """
    Set an environment variable. By default, refreshes the ENV class so
    subsequent reads see the new value. Mostly useful in tests.
    """
    os.environ[key] = str(value)
    if reload_env and "ENV" in globals():
        ENV.reload()  # type: ignore[name-defined]


class ENV:
    """
    Typed configuration container.

    Values are class attributes — read them directly:
        ENV.DATABASE_URL
        ENV.JWT_SIGNING_KEY
        ENV.CORS_ORIGINS

    `reload()` re-reads every value from the environment. Called once at
    module import, and again automatically by `set_env()`.
    """

    APP_NAME: str
    APP_ENV: str
    APP_DEBUG: bool
    APP_VERSION: str
    APP_URL: str
    APP_PORT: int

    DATABASE_URL: str
    SQL_ECHO: bool

    JWT_SIGNING_KEY: str
    JWT_ALGORITHM: str
    JWT_ACCESS_TTL_MINUTES: int
    JWT_REFRESH_TTL_DAYS: int
    JWT_ISSUER: str

    INITIAL_ADMIN_EMAIL: str
    INITIAL_ADMIN_PASSWORD: str
    INITIAL_ADMIN_FIRST_NAME: str
    INITIAL_ADMIN_LAST_NAME: str

    BCRYPT_ROUNDS: int

    CORS_ORIGINS: list[str]
    CORS_ALLOW_CREDENTIALS: bool

    COOKIE_SECURE: bool
    COOKIE_DOMAIN: str
    COOKIE_SAMESITE: str

    CACHE_BACKEND: str
    CACHE_DEFAULT_TTL: int

    RATE_LIMIT_ENABLED: bool
    RATE_LIMIT_PER_MINUTE: int

    UPLOAD_DIR: str
    MEDIA_URL: str
    MAX_UPLOAD_SIZE_MB: int

    LOG_LEVEL: str

    R2_ACCOUNT_ID: str
    R2_ACCESS_KEY_ID: str
    R2_SECRET_ACCESS_KEY: str
    R2_BUCKET: str
    R2_PUBLIC_BASE_URL: str
    QURAN_MAX_GB: float
    QURAN_MAX_PER_RECITER_GB: float
    SYNC_QURAN_ON_STARTUP: bool
    AUTO_SEED_CONTENT_ON_STARTUP: bool
    CHAND_SCHEDULER_ENABLED: bool

    R2_BACKUP_BUCKET: str
    R2_BACKUP_ACCESS_KEY_ID: str
    R2_BACKUP_ACCESS_KEY: str

    BACKUP_AUTO_ENABLED: bool
    BACKUP_AUTO_HOUR: int
    BACKUP_AUTO_MINUTE: int

    LOG_RETENTION_DAYS: int

    MAINTENANCE_MODE: bool
    MAINTENANCE_MESSAGE: str

    SYNC_LOG_DIR: str

    GOOGLE_MAPS_API_KEY: str

    DEVICE_TOKEN_TTL_DAYS: int
    DEVICE_REGISTER_RATE_LIMIT: int

    SMTP_HOST: str
    SMTP_PORT: int
    SMTP_USER: str
    SMTP_PASSWORD: str
    SMTP_FROM: str
    SMTP_FROM_NAME: str
    SMTP_TLS: bool

    # --- Firebase / attestation / FCM -------------------------------------
    FIREBASE_PROJECT_ID: str
    FIREBASE_PROJECT_NUMBER: str
    FIREBASE_CREDENTIALS_FILE: str
    ANDROID_PACKAGE_NAME: str
    IOS_BUNDLE_ID: str
    FIREBASE_IOS_APP_ID: str
    PLAY_INTEGRITY_SERVICE_ACCOUNT_FILE: str
    PLAY_INTEGRITY_ENFORCE: bool
    PLAY_STORE_CERT_SHA256: str
    GITHUB_APK_CERT_SHA256: str
    DEV_CERT_SHA256: str
    ALLOWED_RELEASE_CHANNELS: list[str]
    IOS_APP_CHECK_ENFORCE: bool
    INTEGRITY_CHALLENGE_TTL_SECONDS: int
    INTEGRITY_REFRESH_DAYS: int
    DEVICE_REFRESH_TTL_DAYS: int
    DEVICE_ACCESS_TTL_MINUTES: int
    TRUSTED_PROXIES: list[str]
    DEVICE_REGISTER_RATE_LIMIT: int
    GEOIP_DB_PATH: str

    # --- Destructive operations / audit / backup ---------------------------
    ENABLE_DEV_FULL_RESET: bool
    DESTRUCTIVE_REAUTH_MINUTES: int
    OTP_TTL_SECONDS: int
    OTP_MAX_ATTEMPTS: int
    OTP_RESEND_COOLDOWN_SECONDS: int
    BACKUP_PREFIX: str
    BACKUP_ENCRYPTION_KEY: str
    BACKUP_RETENTION_COUNT: int
    BACKUP_TIMEZONE: str
    BACKUP_MAX_UPLOAD_MB: int
    BACKUP_MAX_UNCOMPRESSED_MB: int
    BACKUP_LOCAL_DIR: str
    AUDIT_RETENTION_DAYS: int

    @classmethod
    def reload(cls) -> None:
        """Re-read every value from the environment."""
        values: dict[str, Any] = {
            "APP_NAME": get_env("APP_NAME", "Nazar-e-Aalam Admin"),
            "APP_ENV": get_env("APP_ENV", "development"),
            "APP_DEBUG": get_env_bool("APP_DEBUG", True),
            "APP_VERSION": get_env("APP_VERSION", "0.1.0"),
            "APP_URL": get_env("APP_URL", "http://localhost:8000"),
            "APP_PORT": get_env_int("APP_PORT", 8000),
            "DATABASE_URL": get_env(
                "DATABASE_URL",
                "mysql+pymysql://root@localhost:3306/nazar_e_alam",
            ),
            "SQL_ECHO": get_env_bool("SQL_ECHO", False),
            "JWT_SIGNING_KEY": get_env("JWT_SIGNING_KEY", "change-me-in-production"),
            "JWT_ALGORITHM": get_env("JWT_ALGORITHM", "HS256"),
            "JWT_ACCESS_TTL_MINUTES": get_env_int("JWT_ACCESS_TTL_MINUTES", 15),
            "JWT_REFRESH_TTL_DAYS": get_env_int("JWT_REFRESH_TTL_DAYS", 30),
            "JWT_ISSUER": get_env("JWT_ISSUER", "nazar-e-aalam"),
            "INITIAL_ADMIN_EMAIL": get_env("INITIAL_ADMIN_EMAIL", "admin@example.com"),
            "INITIAL_ADMIN_PASSWORD": get_env("INITIAL_ADMIN_PASSWORD", "admin123"),
            "INITIAL_ADMIN_FIRST_NAME": get_env("INITIAL_ADMIN_FIRST_NAME", "Admin"),
            "INITIAL_ADMIN_LAST_NAME": get_env("INITIAL_ADMIN_LAST_NAME", ""),
            "BCRYPT_ROUNDS": get_env_int("BCRYPT_ROUNDS", 12),
            "CORS_ORIGINS": get_env_list(
                "CORS_ORIGINS",
                ["http://localhost:8000", "http://localhost:5173"],
            ),
            "CORS_ALLOW_CREDENTIALS": get_env_bool("CORS_ALLOW_CREDENTIALS", True),
            "COOKIE_SECURE": get_env_bool("COOKIE_SECURE", False),
            "COOKIE_DOMAIN": get_env("COOKIE_DOMAIN", ""),
            "COOKIE_SAMESITE": get_env("COOKIE_SAMESITE", "lax"),
            "CACHE_BACKEND": get_env("CACHE_BACKEND", "memory"),
            "CACHE_DEFAULT_TTL": get_env_int("CACHE_DEFAULT_TTL", 300),
            "RATE_LIMIT_ENABLED": get_env_bool("RATE_LIMIT_ENABLED", True),
            "RATE_LIMIT_PER_MINUTE": get_env_int("RATE_LIMIT_PER_MINUTE", 60),
            "UPLOAD_DIR": get_env("UPLOAD_DIR", "./uploads"),
            "MEDIA_URL": get_env("MEDIA_URL", "/media"),
            "MAX_UPLOAD_SIZE_MB": get_env_int("MAX_UPLOAD_SIZE_MB", 10),
            "LOG_LEVEL": get_env("LOG_LEVEL", "INFO"),
            "R2_ACCOUNT_ID": get_env("R2_ACCOUNT_ID", ""),
            "R2_ACCESS_KEY_ID": get_env("R2_ACCESS_KEY_ID", ""),
            "R2_SECRET_ACCESS_KEY": get_env("R2_SECRET_ACCESS_KEY", ""),
            "R2_BUCKET": get_env("R2_BUCKET", ""),
            "R2_PUBLIC_BASE_URL": get_env("R2_PUBLIC_BASE_URL", "").rstrip("/"),
            "QURAN_MAX_GB": get_env_float("QURAN_MAX_GB", 9.0),
            "QURAN_MAX_PER_RECITER_GB": get_env_float("QURAN_MAX_PER_RECITER_GB", 2.0),
            "SYNC_QURAN_ON_STARTUP": get_env_bool("SYNC_QURAN_ON_STARTUP", False),
            "AUTO_SEED_CONTENT_ON_STARTUP": get_env_bool("AUTO_SEED_CONTENT_ON_STARTUP", True),
            "CHAND_SCHEDULER_ENABLED": get_env_bool("CHAND_SCHEDULER_ENABLED", False),
            "R2_BACKUP_BUCKET": get_env("R2_BACKUP_BUCKET", ""),
            "R2_BACKUP_ACCESS_KEY_ID": get_env("R2_BACKUP_ACCESS_KEY_ID", ""),
            "R2_BACKUP_ACCESS_KEY": get_env("R2_BACKUP_ACCESS_KEY", ""),
            "BACKUP_AUTO_ENABLED": get_env_bool("BACKUP_AUTO_ENABLED", True),
            "BACKUP_AUTO_HOUR": get_env_int("BACKUP_AUTO_HOUR", 3),
            "BACKUP_AUTO_MINUTE": get_env_int("BACKUP_AUTO_MINUTE", 0),
            "LOG_RETENTION_DAYS": get_env_int("LOG_RETENTION_DAYS", 30),
            "MAINTENANCE_MODE": get_env_bool("MAINTENANCE_MODE", False),
            "MAINTENANCE_MESSAGE": get_env("MAINTENANCE_MESSAGE", ""),
            "SYNC_LOG_DIR": get_env("SYNC_LOG_DIR", "logs/sync"),
            "GOOGLE_MAPS_API_KEY": get_env("GOOGLE_MAPS_API_KEY", ""),
            "DEVICE_TOKEN_TTL_DAYS": get_env_int("DEVICE_TOKEN_TTL_DAYS", 3650),
            "DEVICE_REGISTER_RATE_LIMIT": get_env_int("DEVICE_REGISTER_RATE_LIMIT", 10),
            "SMTP_HOST": get_env("SMTP_HOST", "smtp.gmail.com"),
            "SMTP_PORT": get_env_int("SMTP_PORT", 587),
            "SMTP_USER": get_env("SMTP_USER", ""),
            "SMTP_PASSWORD": get_env("SMTP_PASSWORD", ""),
            "SMTP_FROM": get_env("SMTP_FROM", ""),
            "SMTP_FROM_NAME": get_env("SMTP_FROM_NAME", "Nazar-e-Aalam"),
            "SMTP_TLS": get_env_bool("SMTP_TLS", True),
            "FIREBASE_PROJECT_ID": get_env("FIREBASE_PROJECT_ID", ""),
            "FIREBASE_PROJECT_NUMBER": get_env("FIREBASE_PROJECT_NUMBER", ""),
            "FIREBASE_CREDENTIALS_FILE": get_env("FIREBASE_CREDENTIALS_FILE", ""),
            "ANDROID_PACKAGE_NAME": get_env("ANDROID_PACKAGE_NAME", "com.fazilshah.nazareaalam"),
            "IOS_BUNDLE_ID": get_env("IOS_BUNDLE_ID", "com.fazilshah.nazareaalam"),
            "FIREBASE_IOS_APP_ID": get_env("FIREBASE_IOS_APP_ID", ""),
            "PLAY_INTEGRITY_SERVICE_ACCOUNT_FILE": get_env("PLAY_INTEGRITY_SERVICE_ACCOUNT_FILE", ""),
            "PLAY_INTEGRITY_ENFORCE": get_env_bool("PLAY_INTEGRITY_ENFORCE", True),
            "PLAY_STORE_CERT_SHA256": get_env("PLAY_STORE_CERT_SHA256", ""),
            "GITHUB_APK_CERT_SHA256": get_env("GITHUB_APK_CERT_SHA256", ""),
            "DEV_CERT_SHA256": get_env("DEV_CERT_SHA256", ""),
            "ALLOWED_RELEASE_CHANNELS": get_env_list(
                "ALLOWED_RELEASE_CHANNELS", ["play_store", "github_apk", "app_store"]
            ),
            "IOS_APP_CHECK_ENFORCE": get_env_bool("IOS_APP_CHECK_ENFORCE", True),
            "INTEGRITY_CHALLENGE_TTL_SECONDS": get_env_int("INTEGRITY_CHALLENGE_TTL_SECONDS", 300),
            "INTEGRITY_REFRESH_DAYS": get_env_int("INTEGRITY_REFRESH_DAYS", 30),
            "DEVICE_REFRESH_TTL_DAYS": get_env_int("DEVICE_REFRESH_TTL_DAYS", 1825),
            "DEVICE_ACCESS_TTL_MINUTES": get_env_int("DEVICE_ACCESS_TTL_MINUTES", 15),
            "TRUSTED_PROXIES": get_env_list("TRUSTED_PROXIES", ["127.0.0.1", "::1"]),
            "GEOIP_DB_PATH": get_env("GEOIP_DB_PATH", ""),
            "ENABLE_DEV_FULL_RESET": get_env_bool("ENABLE_DEV_FULL_RESET", False),
            "DESTRUCTIVE_REAUTH_MINUTES": get_env_int("DESTRUCTIVE_REAUTH_MINUTES", 10),
            "OTP_TTL_SECONDS": get_env_int("OTP_TTL_SECONDS", 300),
            "OTP_MAX_ATTEMPTS": get_env_int("OTP_MAX_ATTEMPTS", 3),
            "OTP_RESEND_COOLDOWN_SECONDS": get_env_int("OTP_RESEND_COOLDOWN_SECONDS", 30),
            "BACKUP_PREFIX": get_env("BACKUP_PREFIX", "backups/db/"),
            "BACKUP_ENCRYPTION_KEY": get_env("BACKUP_ENCRYPTION_KEY", ""),
            "BACKUP_RETENTION_COUNT": get_env_int("BACKUP_RETENTION_COUNT", 8),
            "BACKUP_TIMEZONE": get_env("BACKUP_TIMEZONE", "Asia/Kolkata"),
            "BACKUP_MAX_UPLOAD_MB": get_env_int("BACKUP_MAX_UPLOAD_MB", 512),
            "BACKUP_MAX_UNCOMPRESSED_MB": get_env_int("BACKUP_MAX_UNCOMPRESSED_MB", 4096),
            "BACKUP_LOCAL_DIR": get_env("BACKUP_LOCAL_DIR", "backups"),
            "AUDIT_RETENTION_DAYS": get_env_int("AUDIT_RETENTION_DAYS", 730),
        }
        for name, value in values.items():
            setattr(cls, name, value)

    @classmethod
    def validate(cls) -> list[str]:
        """Return a list of fatal configuration problems (empty when OK)."""
        problems: list[str] = []
        if cls.is_production():
            if cls.JWT_SIGNING_KEY in ("", "change-me-in-production") or len(cls.JWT_SIGNING_KEY) < 32:
                problems.append("JWT_SIGNING_KEY must be a random string of 32+ characters")
            if cls.INITIAL_ADMIN_PASSWORD in ("", "admin123"):
                problems.append("INITIAL_ADMIN_PASSWORD must not be the default")
            if not cls.FIREBASE_PROJECT_ID:
                problems.append("FIREBASE_PROJECT_ID is required")
            if cls.ENABLE_DEV_FULL_RESET:
                problems.append("ENABLE_DEV_FULL_RESET must be false")
            if cls.PLAY_INTEGRITY_ENFORCE and not cls.PLAY_INTEGRITY_SERVICE_ACCOUNT_FILE:
                problems.append("PLAY_INTEGRITY_SERVICE_ACCOUNT_FILE is required while PLAY_INTEGRITY_ENFORCE=true")
            if not cls.PLAY_INTEGRITY_ENFORCE:
                problems.append("PLAY_INTEGRITY_ENFORCE must be true in production")
            if not cls.IOS_APP_CHECK_ENFORCE:
                problems.append("IOS_APP_CHECK_ENFORCE must be true in production")
            if "app_store" in cls.ALLOWED_RELEASE_CHANNELS and not (
                cls.FIREBASE_PROJECT_NUMBER and cls.FIREBASE_IOS_APP_ID
            ):
                problems.append("FIREBASE_PROJECT_NUMBER and FIREBASE_IOS_APP_ID are required for the app_store channel")
            if "dev" in cls.ALLOWED_RELEASE_CHANNELS:
                problems.append("the 'dev' release channel must not be allowed in production")
            if "*" in cls.CORS_ORIGINS:
                problems.append("CORS_ORIGINS must not contain '*'")
        return problems

    @classmethod
    def is_production(cls) -> bool:
        return cls.APP_ENV.lower() == "production"

    @classmethod
    def is_development(cls) -> bool:
        return cls.APP_ENV.lower() == "development"

    @classmethod
    def is_staging(cls) -> bool:
        return cls.APP_ENV.lower() == "staging"

    @classmethod
    def is_testing(cls) -> bool:
        return cls.APP_ENV.lower() == "testing"

    @classmethod
    def is_debug(cls) -> bool:
        """True when verbose/debug behavior should be enabled."""
        return cls.APP_DEBUG and not cls.is_production()

    @classmethod
    def show_docs(cls) -> bool:
        """Docs are shown everywhere except production."""
        return not cls.is_production()

    @classmethod
    def dump(cls, *, safe: bool = True) -> dict[str, Any]:
        """
        Return all values as a dict. When `safe=True`, secrets are masked —
        use this for logging / health endpoints, not for actual work.
        """
        secret_keys = {
            "DATABASE_URL",
            "JWT_SIGNING_KEY",
            "INITIAL_ADMIN_PASSWORD",
            "SMTP_PASSWORD",
            "BACKUP_ENCRYPTION_KEY",
            "R2_SECRET_ACCESS_KEY",
            "R2_BACKUP_ACCESS_KEY",
        }
        out: dict[str, Any] = {}
        for name in cls.__annotations__:
            value = getattr(cls, name, None)
            if safe and name in secret_keys and value:
                out[name] = "***"
            else:
                out[name] = value
        return out


ENV.reload()


__all__ = [
    "ENV",
    "get_env",
    "get_env_bool",
    "get_env_float",
    "get_env_int",
    "get_env_list",
    "set_env",
]
