from __future__ import annotations

import enum
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.database import Base

LongText = Text().with_variant(LONGTEXT(), "mysql")


class TimestampMixin:
    """Laravel's `$table->timestamps()`."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Gender(str, enum.Enum):
    MALE = "male"
    FEMALE = "female"
    OTHER = "other"


class RevealedPlace(str, enum.Enum):
    MAKKA = "Makka"
    MADINA = "Madina"


class BulkImportStatus(str, enum.Enum):
    """Reference values for bulk_sura_imports.status (column stays String)."""

    QUEUED = "queued"
    EXTRACTING = "extracting"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


role_user = Table(
    "role_user",
    Base.metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "role_id",
        BigInteger,
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Index("user_role_index", "user_id", "role_id"),
)

permission_role = Table(
    "permission_role",
    Base.metadata,
    Column(
        "role_id",
        BigInteger,
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "permission_id",
        BigInteger,
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Index("role_permission_index", "role_id", "permission_id"),
)


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    first_name: Mapped[str | None] = mapped_column(String(255))
    last_name: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime)
    password: Mapped[str | None] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    devices: Mapped[list[DeviceProfile]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    profile: Mapped[Profile | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    roles: Mapped[list[Role]] = relationship(
        secondary=role_user, back_populates="users"
    )
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User(id={self.id}, email={self.email!r})>"


class RefreshToken(Base):
    """
    Long-lived refresh token. The raw token is never stored — only its SHA-256
    hash. One row per device / session; revoke individually on logout.
    """

    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    user_agent: Mapped[str | None] = mapped_column(String(255))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    # Rotation chain: every refresh creates a new row in the same family. Presenting a
    # row that was already rotated means the token leaked -> the whole family is revoked.
    family_id: Mapped[str | None] = mapped_column(String(36), index=True)
    device_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("device_profiles.id", ondelete="CASCADE"), index=True
    )
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime)
    reuse_detected: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)
    auth_at: Mapped[datetime | None] = mapped_column(DateTime)  # when the human last fully authenticated

    user: Mapped[User] = relationship(back_populates="refresh_tokens")

    def __repr__(self) -> str:
        return f"<RefreshToken(user_id={self.user_id}, revoked={self.revoked})>"


class DeviceProfile(TimestampMixin, Base):
    """
    One row per verified app installation.

    Identity = (firebase_uid, installation_uuid), both UNIQUE. A re-registration of the
    same installation updates this row; FCM token rotation, app updates and restarts never
    create a new row. After app-data deletion / uninstall / factory reset a new Firebase
    anonymous identity is issued, so a new row is created: the backend cannot (and does
    not try to) link that to the old physical device.
    """

    __tablename__ = "device_profiles"
    __table_args__ = (
        Index("device_profiles_user_idx", "user_id", "revoked"),
        Index("device_profiles_last_seen_idx", "last_seen_at"),
        Index("device_profiles_platform_idx", "platform", "revoked"),
        Index("device_profiles_fcm_hash_idx", "fcm_token_hash"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    firebase_uid: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    installation_uuid: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False
    )

    platform: Mapped[str | None] = mapped_column(String(10))
    manufacturer: Mapped[str | None] = mapped_column(String(100))
    brand: Mapped[str | None] = mapped_column(String(100))
    device_model: Mapped[str | None] = mapped_column(String(100))
    device_name: Mapped[str | None] = mapped_column(String(150))
    os_name: Mapped[str | None] = mapped_column(String(50))
    os_version: Mapped[str | None] = mapped_column(String(50))
    sdk_int: Mapped[int | None] = mapped_column(Integer)
    cpu_arch: Mapped[str | None] = mapped_column(String(50))
    app_version: Mapped[str | None] = mapped_column(String(50))
    build_number: Mapped[str | None] = mapped_column(String(30))
    release_channel: Mapped[str | None] = mapped_column(String(20))
    locale: Mapped[str | None] = mapped_column(String(35))
    timezone: Mapped[str | None] = mapped_column(String(64))
    screen_width: Mapped[int | None] = mapped_column(Integer)
    screen_height: Mapped[int | None] = mapped_column(Integer)
    screen_density: Mapped[float | None] = mapped_column(Float)

    fcm_token_encrypted: Mapped[str | None] = mapped_column(Text)
    fcm_token_hash: Mapped[str | None] = mapped_column(String(64))
    fcm_token_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    fcm_status: Mapped[str] = mapped_column(
        String(12), default="none", server_default="none"
    )  # none | valid | invalid
    fcm_last_error: Mapped[str | None] = mapped_column(String(100))
    fcm_failure_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )

    registration_ip: Mapped[str | None] = mapped_column(String(45))
    last_ip: Mapped[str | None] = mapped_column(String(45))
    geo_country: Mapped[str | None] = mapped_column(String(80))
    geo_region: Mapped[str | None] = mapped_column(String(120))
    geo_city: Mapped[str | None] = mapped_column(String(120))

    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    integrity_status: Mapped[str] = mapped_column(
        String(12), default="unverified", server_default="unverified"
    )  # verified | unverified | failed
    integrity_verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    integrity_provider: Mapped[str | None] = mapped_column(String(24))
    integrity_details: Mapped[dict | None] = mapped_column(JSON)

    revoked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_reason: Mapped[str | None] = mapped_column(String(255))
    revoked_by_id: Mapped[int | None] = mapped_column(BigInteger)

    user: Mapped[User] = relationship(back_populates="devices")

    def __repr__(self) -> str:
        return f"<DeviceProfile(id={self.id}, public_id={self.public_id}, revoked={self.revoked})>"


class IntegrityChallenge(Base):
    """Single-use server nonce. Binds an attestation token to one registration attempt."""

    __tablename__ = "integrity_challenges"
    nonce_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    firebase_uid: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    platform: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime)


class FcmDelivery(Base):
    __tablename__ = "fcm_deliveries"
    __table_args__ = (Index("fcm_deliveries_device_idx", "device_id", "created_at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("device_profiles.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    ref_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    message_id: Mapped[str | None] = mapped_column(String(200))
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AuditLog(Base):
    """
    Append-only administrative audit trail. On MySQL, database triggers (see
    services/audit.install_append_only_triggers) reject UPDATE and DELETE. This is
    tamper-RESISTANT for application users, not cryptographically tamper-proof: a DBA
    with TRIGGER privilege can still alter it.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("audit_created_idx", "created_at"),
        Index("audit_actor_idx", "actor_id", "created_at"),
        Index("audit_action_idx", "action", "created_at"),
        Index("audit_resource_idx", "resource_type", "resource_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    actor_id: Mapped[int | None] = mapped_column(BigInteger)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_label: Mapped[str | None] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(60))
    resource_id: Mapped[str | None] = mapped_column(String(120))
    request_id: Mapped[str | None] = mapped_column(String(40))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    result: Mapped[str] = mapped_column(String(10), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    context: Mapped[dict | None] = mapped_column(JSON)
    changes: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(String(255))


class DestructiveOtp(Base):
    """Email OTP bound to one administrator, one session and one requested operation."""

    __tablename__ = "destructive_otps"
    __table_args__ = (Index("destructive_otps_lookup", "admin_id", "operation"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    admin_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_key: Mapped[str] = mapped_column(String(64), nullable=False)
    operation: Mapped[str] = mapped_column(String(60), nullable=False)
    scope_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    otp_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime)


class BackupRun(Base):
    __tablename__ = "backup_runs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    filename: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    storage: Mapped[str | None] = mapped_column(String(10))
    schema_version: Mapped[str | None] = mapped_column(String(20))
    triggered_by: Mapped[str | None] = mapped_column(String(255))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[str | None] = mapped_column(String(500))
    progress: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    message: Mapped[str | None] = mapped_column(String(200))


class OperationLock(Base):
    """Cross-worker mutex: INSERT succeeds for exactly one holder."""

    __tablename__ = "operation_locks"
    name: Mapped[str] = mapped_column(String(60), primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Profile(TimestampMixin, Base):
    __tablename__ = "profiles"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    gender: Mapped[Gender] = mapped_column(
        SAEnum(Gender, values_callable=lambda x: [e.value for e in x]), nullable=False
    )
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    profile_picture: Mapped[str | None] = mapped_column(String(255))
    phone_number: Mapped[str | None] = mapped_column(String(255))

    user: Mapped[User] = relationship(back_populates="profile")


class Role(TimestampMixin, Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    alias: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(255))
    permissions_json: Mapped[list[str] | None] = mapped_column(JSON)

    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    users: Mapped[list[User]] = relationship(
        secondary=role_user, back_populates="roles"
    )
    permissions: Mapped[list[Permission]] = relationship(
        secondary=permission_role, back_populates="roles"
    )

    @property
    def permission_codes(self) -> list[str]:
        return list(self.permissions_json or [])


class Permission(TimestampMixin, Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    group_name: Mapped[str] = mapped_column(String(255), nullable=False)

    roles: Mapped[list[Role]] = relationship(
        secondary=permission_role, back_populates="permissions"
    )


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    email: Mapped[str] = mapped_column(String(255), primary_key=True)
    token: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


class Chapter(TimestampMixin, Base):
    __tablename__ = "chapters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    arabic_name: Mapped[str] = mapped_column(String(255), nullable=False)
    verses_count: Mapped[int] = mapped_column(Integer, nullable=False)
    revelation_place: Mapped[str] = mapped_column(String(255), nullable=False)
    revelation_order: Mapped[str] = mapped_column(String(255), nullable=False)
    bismillah_pre: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1"
    )

    details: Mapped[list[ChapterDetail]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Chapter(id={self.id}, arabic_name={self.arabic_name!r})>"


class ChapterDetail(TimestampMixin, Base):
    __tablename__ = "chapter_details"
    __table_args__ = (
        Index(
            "chapter_detail_index",
            "chapter_id",
            "verse_number",
            "page_number",
            "juz_number",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False
    )
    arabic_name: Mapped[str] = mapped_column(Text, nullable=False)
    english_transliteration: Mapped[str | None] = mapped_column(Text)
    verse_number: Mapped[int] = mapped_column(Integer, nullable=False)
    verse_key: Mapped[str] = mapped_column(String(10), nullable=False)
    hizb_number: Mapped[int] = mapped_column(Integer, nullable=False)
    rub_el_hizb_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ruku_number: Mapped[int] = mapped_column(Integer, nullable=False)
    manzil_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sajdah_number: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    juz_number: Mapped[int] = mapped_column(Integer, nullable=False)

    chapter: Mapped[Chapter] = relationship(back_populates="details")


class Dua(TimestampMixin, Base):
    __tablename__ = "duas"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    position: Mapped[int | None] = mapped_column(Integer)
    en_short_name: Mapped[str | None] = mapped_column(String(255))
    en_full_name: Mapped[str | None] = mapped_column(LongText)
    en_fazilat: Mapped[str | None] = mapped_column(LongText)
    guj_short_name: Mapped[str | None] = mapped_column(String(255))
    guj_full_name: Mapped[str | None] = mapped_column(LongText)
    guj_fazilat: Mapped[str | None] = mapped_column(LongText)
    hin_short_name: Mapped[str | None] = mapped_column(String(255))
    hin_full_name: Mapped[str | None] = mapped_column(LongText)
    hin_fazilat: Mapped[str | None] = mapped_column(LongText)
    ur_short_name: Mapped[str | None] = mapped_column(String(255))
    ur_full_name: Mapped[str | None] = mapped_column(LongText)
    ur_fazilat: Mapped[str | None] = mapped_column(LongText)
    ar_short_name: Mapped[str | None] = mapped_column(String(255))
    ar_full_name: Mapped[str | None] = mapped_column(LongText)
    ar_fazilat: Mapped[str | None] = mapped_column(LongText)
    sw_short_name: Mapped[str | None] = mapped_column(String(255))
    sw_full_name: Mapped[str | None] = mapped_column(LongText)
    sw_fazilat: Mapped[str | None] = mapped_column(LongText)


class Dhikr(TimestampMixin, Base):
    __tablename__ = "dhikrs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    position: Mapped[int | None] = mapped_column(Integer)
    en_short_name: Mapped[str | None] = mapped_column(String(255))
    en_full_name: Mapped[str | None] = mapped_column(LongText)
    en_fazilat: Mapped[str | None] = mapped_column(LongText)
    guj_short_name: Mapped[str | None] = mapped_column(String(255))
    guj_full_name: Mapped[str | None] = mapped_column(LongText)
    guj_fazilat: Mapped[str | None] = mapped_column(LongText)
    hin_short_name: Mapped[str | None] = mapped_column(String(255))
    hin_full_name: Mapped[str | None] = mapped_column(LongText)
    hin_fazilat: Mapped[str | None] = mapped_column(LongText)
    ur_short_name: Mapped[str | None] = mapped_column(String(255))
    ur_full_name: Mapped[str | None] = mapped_column(LongText)
    ur_fazilat: Mapped[str | None] = mapped_column(LongText)
    ar_short_name: Mapped[str | None] = mapped_column(String(255))
    ar_full_name: Mapped[str | None] = mapped_column(LongText)
    ar_fazilat: Mapped[str | None] = mapped_column(LongText)
    sw_short_name: Mapped[str | None] = mapped_column(String(255))
    sw_full_name: Mapped[str | None] = mapped_column(LongText)
    sw_fazilat: Mapped[str | None] = mapped_column(LongText)


class SifatName(TimestampMixin, Base):
    __tablename__ = "sifat_names"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    position: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(String(255))
    ar_name: Mapped[str | None] = mapped_column(String(255))
    translated_name: Mapped[str | None] = mapped_column(Text)
    meaning: Mapped[str | None] = mapped_column(Text)
    name_benefits: Mapped[str | None] = mapped_column(Text)


class Setting(TimestampMixin, Base):
    __tablename__ = "settings"
    __table_args__ = (Index("settingable_index", "settingable_type", "settingable_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    value: Mapped[str | None] = mapped_column(LongText)
    settingable_type: Mapped[str | None] = mapped_column(String(160))
    settingable_id: Mapped[int | None] = mapped_column(BigInteger)
    context: Mapped[str | None] = mapped_column(LongText)


class PrayerTime(TimestampMixin, Base):
    __tablename__ = "prayer_times"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    city: Mapped[str | None] = mapped_column(String(255))
    imsak: Mapped[str | None] = mapped_column(String(255))
    sunrise: Mapped[str | None] = mapped_column(String(255))
    sunset: Mapped[str | None] = mapped_column(String(255))
    fajr_start: Mapped[str | None] = mapped_column(String(255))
    zuhr_start: Mapped[str | None] = mapped_column(String(255))
    asr_start: Mapped[str | None] = mapped_column(String(255))
    maghrib_start: Mapped[str | None] = mapped_column(String(255))
    isha_start: Mapped[str | None] = mapped_column(String(255))
    sehri: Mapped[str | None] = mapped_column(String(255))
    iftar: Mapped[str | None] = mapped_column(String(255))
    iftar_notification: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    sehri_notification: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )
    second: Mapped[str | None] = mapped_column(String(255))
    se_notify: Mapped[str | None] = mapped_column(String(255))
    is_friday: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class Reciter(TimestampMixin, Base):
    __tablename__ = "reciters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    position: Mapped[int | None] = mapped_column(Integer)
    profile_picture: Mapped[str | None] = mapped_column(String(255))

    bitrate: Mapped[str | None] = mapped_column(String(20))
    total_ayahs: Mapped[int] = mapped_column(
        Integer, default=6236, server_default="6236"
    )
    base_ayah_url: Mapped[str | None] = mapped_column(String(500))

    suras: Mapped[list[ReciterSura]] = relationship(
        back_populates="reciter", cascade="all, delete-orphan"
    )
    bulk_imports: Mapped[list[BulkSuraImport]] = relationship(
        back_populates="reciter", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Reciter(id={self.id}, slug={self.slug!r}, name={self.name!r})>"


class ReciterSura(TimestampMixin, Base):
    __tablename__ = "reciter_suras"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reciter_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("reciters.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    duration: Mapped[int | None] = mapped_column(Integer)
    revealed_place: Mapped[RevealedPlace] = mapped_column(
        SAEnum(RevealedPlace, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    path: Mapped[str] = mapped_column(String(255), nullable=False)

    reciter: Mapped[Reciter] = relationship(back_populates="suras")


class BulkSuraImport(TimestampMixin, Base):
    __tablename__ = "bulk_sura_imports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reciter_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("reciters.id", ondelete="CASCADE"), nullable=False
    )
    zip_path: Mapped[str | None] = mapped_column(String(255))
    original_name: Mapped[str | None] = mapped_column(String(255))
    replace_existing: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    current_file: Mapped[str | None] = mapped_column(String(255))

    total_files: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    processed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    success_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    message: Mapped[str | None] = mapped_column(Text)
    error_log: Mapped[Any | None] = mapped_column(JSON)

    reciter: Mapped[Reciter] = relationship(back_populates="bulk_imports")


class Wallpaper(TimestampMixin, Base):
    __tablename__ = "wall_papers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    image: Mapped[str] = mapped_column(String(255), nullable=False)

    def __repr__(self) -> str:
        return f"<Wallpaper(id={self.id}, name={self.name!r})>"


class SyncJob(TimestampMixin, Base):
    """
    A long-running background operation driven from the admin panel.

    Designed to survive worker restarts and page refreshes:
      - `status` + progress counters live in the DB, so any Gunicorn worker
        can answer /status and /logs.
      - `stop_requested` is set by /stop and polled by the runner between
        ayahs — that's the "safe kill" mechanism.
      - `log_path` is a byte-offset-tailable file on disk.
    """

    __tablename__ = "sync_jobs"
    __table_args__ = (Index("sync_jobs_status_idx", "status", "started_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", server_default="queued"
    )

    reciters: Mapped[Any | None] = mapped_column(JSON)

    total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    processed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    uploaded: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    skipped: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bytes_done: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")

    current_file: Mapped[str | None] = mapped_column(String(64))
    message: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)

    log_path: Mapped[str | None] = mapped_column(String(500))
    stop_requested: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0"
    )

    started_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    def __repr__(self) -> str:
        return f"<SyncJob(id={self.id}, kind={self.kind!r}, status={self.status!r})>"


class MosqueCache(Base):
    __tablename__ = "mosque_cache"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    lat_grid: Mapped[float] = mapped_column(Float, index=True)
    lon_grid: Mapped[float] = mapped_column(Float, index=True)
    radius: Mapped[int] = mapped_column(Integer)

    data: Mapped[str] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DhikrCampaign(TimestampMixin, Base):
    """
    A submission window opened by an admin for a specific Islamic occasion
    (e.g. "19th Chand", "Shab-e-Barat"). Multiple campaigns can coexist;
    at most one is typically open at a time, but the schema doesn't enforce
    that — overlapping is allowed and useful for testing.
    """

    __tablename__ = "dhikr_campaigns"
    __table_args__ = (
        Index("dhikr_campaigns_dates_idx", "starts_on", "ends_on"),
        Index("dhikr_campaigns_open_idx", "is_active"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    slug: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )

    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    created_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )

    submissions: Mapped[list[DhikrSubmission]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<DhikrCampaign(id={self.id}, slug={self.slug!r}, active={self.is_active})>"


class DhikrSubmission(TimestampMixin, Base):
    """A single user's Dhikr submission, tied to a campaign."""

    __tablename__ = "dhikr_submissions"
    __table_args__ = (
        Index("dhikr_submissions_campaign_idx", "campaign_id", "status"),
        Index("dhikr_submissions_user_idx", "user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("dhikr_campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_uuid: Mapped[str | None] = mapped_column(String(64))

    full_name: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(20))
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    admin_note: Mapped[str | None] = mapped_column(Text)
    handled_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime)

    campaign: Mapped[DhikrCampaign] = relationship(back_populates="submissions")
    user: Mapped[User] = relationship(foreign_keys=[user_id])

    def __repr__(self) -> str:
        return f"<DhikrSubmission(id={self.id}, campaign_id={self.campaign_id}, count={self.count})>"


class LocationCache(TimestampMixin, Base):
    """
    Cache of reverse-geocoded locations.
    Rounded coordinates form the lookup key — nearby requests share a row.
    """

    __tablename__ = "location_cache"
    __table_args__ = (Index("location_cache_grid_idx", "lat_grid", "lon_grid"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lat_grid: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    lon_grid: Mapped[float] = mapped_column(Float(precision=53), nullable=False)

    city: Mapped[str | None] = mapped_column(String(255))
    state: Mapped[str | None] = mapped_column(String(255))
    country: Mapped[str | None] = mapped_column(String(255))
    country_code: Mapped[str | None] = mapped_column(String(10))
    postcode: Mapped[str | None] = mapped_column(String(20))
    timezone: Mapped[str | None] = mapped_column(String(100))
    formatted_address: Mapped[str | None] = mapped_column(Text)

    source: Mapped[str | None] = mapped_column(String(50))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)

    def __repr__(self) -> str:
        return f"<LocationCache(city={self.city!r}, country={self.country!r})>"


class PrayerTimeCache(TimestampMixin, Base):
    """
    Cached prayer times for arbitrary coordinates that aren't in the curated
    city catalogue. Keyed by grid-rounded lat/lon + date.

    Values are produced by `tools.prayer_calc.calculate()` — no external API.
    """

    __tablename__ = "prayer_time_cache"
    __table_args__ = (
        Index("prayer_time_cache_grid_idx", "lat_grid", "lon_grid", "date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lat_grid: Mapped[float] = mapped_column(Float, nullable=False)
    lon_grid: Mapped[float] = mapped_column(Float, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    nearest_city: Mapped[str | None] = mapped_column(String(50))
    timezone: Mapped[str | None] = mapped_column(String(100))

    imsak: Mapped[str | None] = mapped_column(String(10))
    fajr_start: Mapped[str | None] = mapped_column(String(10))
    sunrise: Mapped[str | None] = mapped_column(String(10))
    zuhr_start: Mapped[str | None] = mapped_column(String(10))
    asr_start: Mapped[str | None] = mapped_column(String(10))
    sunset: Mapped[str | None] = mapped_column(String(10))
    maghrib_start: Mapped[str | None] = mapped_column(String(10))
    isha_start: Mapped[str | None] = mapped_column(String(10))
    is_friday: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    def __repr__(self) -> str:
        return (
            f"<PrayerTimeCache({self.lat_grid:.3f},{self.lon_grid:.3f} on {self.date})>"
        )


class Invitation(TimestampMixin, Base):
    """
    A pending invite from an admin to a new administrator.

    Lifecycle:
        pending  → accepted (user created)   | revoked (admin)   | expired (48h)
    Status is derived from used_at / revoked_at / expires_at — not stored.
    """

    __tablename__ = "invitations"
    __table_args__ = (
        Index("invitations_email_idx", "email"),
        Index("invitations_status_idx", "used_at", "revoked_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    role_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("roles.id", ondelete="SET NULL")
    )
    invited_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    accepted_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )

    role: Mapped[Role | None] = relationship(foreign_keys=[role_id])
    invited_by: Mapped[User | None] = relationship(foreign_keys=[invited_by_id])
    accepted_by: Mapped[User | None] = relationship(foreign_keys=[accepted_by_id])

    @property
    def status(self) -> str:
        if self.used_at is not None:
            return "accepted"
        if self.revoked_at is not None:
            return "revoked"
        if self.expires_at <= datetime.utcnow():
            return "expired"
        return "pending"

    @property
    def is_valid(self) -> bool:
        return self.status == "pending"

    def __repr__(self) -> str:
        return (
            f"<Invitation(id={self.id}, email={self.email!r}, status={self.status!r})>"
        )


class OtpChallenge(TimestampMixin, Base):
    """
    A pending email-OTP challenge created after a successful password check.
    The raw OTP is never stored — only its SHA-256 hash. The challenge_token
    returned to the client is a short-lived JWT whose `purpose` claim is
    "otp_challenge", so it can never be used as an access token.
    """

    __tablename__ = "otp_challenges"
    __table_args__ = (
        Index("otp_challenges_user_idx", "user_id", "created_at"),
        Index("otp_challenges_active_idx", "user_id", "used_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    otp_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    resend_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_resend_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User] = relationship(foreign_keys=[user_id])

    @property
    def is_valid(self) -> bool:
        return (
            self.used_at is None
            and self.attempts < self.max_attempts
            and self.expires_at > datetime.utcnow()
        )

    def __repr__(self) -> str:
        return f"<OtpChallenge(id={self.id}, user_id={self.user_id}, attempts={self.attempts})>"


class DuaCategory(TimestampMixin, Base):
    __tablename__ = "dua_categories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(150), unique=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[dict] = mapped_column(JSON, nullable=False)
    description: Mapped[dict | None] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    seed_hash: Mapped[str | None] = mapped_column(String(64))


class MasnoonDua(TimestampMixin, Base):
    __tablename__ = "masnoon_duas"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seed_key: Mapped[str] = mapped_column(String(190), unique=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("dua_categories.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[dict] = mapped_column(JSON, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    seed_hash: Mapped[str | None] = mapped_column(String(64))
