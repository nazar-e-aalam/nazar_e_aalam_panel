"""Administrator authentication (password + email OTP) and invitation acceptance.

Mobile device authentication lives in routes/device_auth.py (Firebase + attestation).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from cache import rate_limiter
from config import ENV
from database import db
from database.models import Invitation, OtpChallenge, Role, Setting, User
from dependencies.auth import get_current_user
from repositories.refresh_token_repository import RefreshTokenRepository
from repositories.user_repository import UserRepository
from schemas.auth import (
    LoginRequest,
    LoginResponse,
    OtpChallengeResponse,
    RefreshRequest,
    ResendOtpRequest,
    TokenPair,
    UserOut,
    VerifyOtpRequest,
)
from schemas.invitation import InvitationAccept, InvitationPublic
from security._jwt import (
    TokenError,
    create_otp_challenge_token,
    decode_otp_challenge_token,
)
from security.passwords import hash_password, verify_password
from services import audit
from services.email_service import render_template, send_email
from services.netutil import client_ip
from services.sessions import issue_pair, rotate

router = APIRouter(prefix="/auth", tags=["auth"])

LOCKOUT_ATTEMPTS = 5
LOCKOUT_WINDOW = 15 * 60


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _read_setting(session: Session, name: str, default: str = "") -> str:
    row = session.execute(
        select(Setting).where(Setting.name == name, Setting.context == "app")
    ).scalar_one_or_none()
    return row.value if row and row.value is not None else default


def _two_factor_enabled(session: Session) -> bool:
    """2FA setting. Production hard-locks to True."""
    if ENV.is_production():
        return True
    return _read_setting(session, "2fa_enabled", "true").strip().lower() in ("1", "true", "yes", "on")


def _mask_email(email: str) -> str:
    try:
        local, domain = email.split("@", 1)
        name, _, tld = domain.rpartition(".")
        if not local or not name:
            return "***"
        return f"{local[0]}***@{name[0]}***.{tld}" if tld else f"{local[0]}***@{name[0]}***"
    except Exception:  # noqa: BLE001
        return "***"


def _hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.encode("utf-8")).hexdigest()


def _hash_invite_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _issue_tokens(session: Session, user: User, request: Request, *, auth_at: datetime | None = None) -> TokenPair:
    pair = issue_pair(
        session, user=user, device=None, ip=client_ip(request),
        user_agent=request.headers.get("user-agent"), auth_at=auth_at,
    )
    return TokenPair(
        access_token=pair["access_token"], refresh_token=pair["refresh_token"],
        token_type="bearer", expires_in=pair["expires_in"],
    )


def _send_otp_email(user: User, otp: str) -> None:
    html = render_template("otp.html", first_name=user.first_name or "there", otp=otp, expires_minutes=5)
    send_email(to=user.email, subject="Your Nazar-e-Aalam verification code", html_body=html)


def _issue_otp(session: Session, user: User) -> OtpChallenge:
    """Create a fresh single-use login OTP (older pending ones are invalidated) and email it."""
    now = _utcnow_naive()
    for old in session.execute(
        select(OtpChallenge).where(OtpChallenge.user_id == user.id, OtpChallenge.used_at.is_(None))
    ).scalars():
        old.used_at = now
    otp = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OtpChallenge(
        user_id=user.id, otp_hash=_hash_otp(otp), attempts=0, max_attempts=ENV.OTP_MAX_ATTEMPTS,
        expires_at=now + timedelta(seconds=ENV.OTP_TTL_SECONDS), resend_count=0,
    )
    session.add(challenge)
    session.flush()
    audit.record("otp.generated", actor=user, resource_type="login", resource_id=user.id)
    audit.record("otp.email_attempted", actor=user, resource_type="login", resource_id=user.id)
    try:
        _send_otp_email(user, otp)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        audit.record("otp.email_failed", actor=user, result="failure", severity="warning",
                     resource_type="login", resource_id=user.id, error_code=type(exc).__name__)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                            "Could not send the verification email. Check the SMTP settings.") from exc
    audit.record("otp.email_sent", actor=user, resource_type="login", resource_id=user.id)
    return challenge


def _active_challenge(session: Session, user_id: int) -> OtpChallenge | None:
    return session.execute(
        select(OtpChallenge)
        .where(OtpChallenge.user_id == user_id, OtpChallenge.used_at.is_(None))
        .order_by(OtpChallenge.id.desc()).limit(1).with_for_update()
    ).scalar_one_or_none()


def _expired() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Verification expired. Please sign in again.")


def _challenge_user(session: Session, token: str) -> User:
    try:
        claims = decode_otp_challenge_token(token)
    except TokenError as exc:
        raise _expired() from exc
    user = session.get(User, int(claims["sub"]))
    if user is None or not user.is_admin:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    return user


@router.post("/login", response_model=None)
def login(body: LoginRequest, request: Request, session: Session = Depends(db.get_db)):
    ip = client_ip(request)
    email = body.email.lower().strip()
    audit.record("auth.login_attempt", actor_type="admin", actor_label=email, resource_type="admin_session")
    if ENV.RATE_LIMIT_ENABLED:
        ok, _ = rate_limiter.hit(f"login:ip:{ip}", limit=10, window=60)
        locked, _ = rate_limiter.hit(f"login:acct:{email}", limit=LOCKOUT_ATTEMPTS * 2, window=LOCKOUT_WINDOW)
        if not ok or not locked:
            audit.record("auth.account_locked", actor_type="admin", actor_label=email,
                         result="denied", severity="warning", context={"reason": "rate_limit"})
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                "Too many sign-in attempts. Try again later.")

    user = UserRepository(session).get_by_email(email)
    # Always run one bcrypt comparison to keep timing uniform for unknown users.
    valid = verify_password(body.password, user.password if user and user.password else "$2b$12$" + "x" * 53)
    if user is None or not user.is_admin or not valid:
        audit.record("auth.login_failed", actor=user if user else None, actor_type="admin",
                     actor_label=email, result="failure", severity="warning",
                     error_code="invalid_credentials")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    if _two_factor_enabled(session):
        challenge = _issue_otp(session, user)
        session.commit()
        return OtpChallengeResponse(
            challenge_token=create_otp_challenge_token(user.id, ttl_minutes=5),
            email_hint=_mask_email(user.email), expires_in=ENV.OTP_TTL_SECONDS,
            attempts_left=challenge.max_attempts,
        )

    pair = _issue_tokens(session, user, request)
    session.commit()
    audit.record("auth.login_success", actor=user, resource_type="admin_session", context={"two_factor": False})
    return LoginResponse(**pair.model_dump(), user=UserOut.model_validate(user))


@router.post("/verify-otp", response_model=LoginResponse)
def verify_otp(body: VerifyOtpRequest, request: Request, session: Session = Depends(db.get_db)):
    user = _challenge_user(session, body.challenge_token)
    challenge = _active_challenge(session, user.id)
    audit.record("otp.verification_attempted", actor=user, resource_type="login", resource_id=user.id)

    if challenge is None or challenge.expires_at <= _utcnow_naive():
        audit.record("otp.expired", actor=user, result="denied", resource_type="login", resource_id=user.id)
        raise _expired()
    if challenge.attempts >= challenge.max_attempts:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Too many incorrect attempts. Please sign in again.")

    if not hmac.compare_digest(_hash_otp(body.otp.strip()), challenge.otp_hash):
        challenge.attempts += 1
        remaining = max(0, challenge.max_attempts - challenge.attempts)
        session.commit()
        audit.record("otp.incorrect", actor=user, result="denied", severity="warning",
                     resource_type="login", resource_id=user.id, context={"attempts_left": remaining})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Incorrect code. {remaining} attempt(s) left.")

    challenge.used_at = _utcnow_naive()
    pair = _issue_tokens(session, user, request, auth_at=_utcnow_naive())
    session.commit()
    audit.record("otp.verified", actor=user, resource_type="login", resource_id=user.id)
    audit.record("otp.consumed", actor=user, resource_type="login", resource_id=user.id)
    audit.record("auth.login_success", actor=user, resource_type="admin_session", context={"two_factor": True})
    return LoginResponse(**pair.model_dump(), user=UserOut.model_validate(user))


@router.post("/resend-otp", response_model=OtpChallengeResponse)
def resend_otp(body: ResendOtpRequest, session: Session = Depends(db.get_db)):
    user = _challenge_user(session, body.challenge_token)
    challenge = _active_challenge(session, user.id)
    now = _utcnow_naive()
    if challenge is None or challenge.expires_at <= now:
        raise _expired()
    cooldown = ENV.OTP_RESEND_COOLDOWN_SECONDS
    last = challenge.last_resend_at or challenge.created_at
    if last and (now - last).total_seconds() < cooldown:
        wait = int(cooldown - (now - last).total_seconds()) + 1
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Please wait {wait}s before requesting a new code.")
    if challenge.resend_count >= 5:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Resend limit reached. Please sign in again.")

    otp = f"{secrets.randbelow(1_000_000):06d}"
    challenge.otp_hash = _hash_otp(otp)
    challenge.expires_at = now + timedelta(seconds=ENV.OTP_TTL_SECONDS)
    challenge.attempts = 0
    challenge.resend_count += 1
    challenge.last_resend_at = now
    audit.record("otp.resend", actor=user, resource_type="login", resource_id=user.id)
    try:
        _send_otp_email(user, otp)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        audit.record("otp.email_failed", actor=user, result="failure", severity="warning",
                     resource_type="login", resource_id=user.id, error_code=type(exc).__name__)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not send the verification email.") from exc
    session.commit()
    audit.record("otp.email_sent", actor=user, resource_type="login", resource_id=user.id)
    return OtpChallengeResponse(
        challenge_token=create_otp_challenge_token(user.id, ttl_minutes=5),
        email_hint=_mask_email(user.email), expires_in=ENV.OTP_TTL_SECONDS,
        attempts_left=challenge.max_attempts,
    )


@router.post("/refresh", response_model=TokenPair)
def refresh(body: RefreshRequest, request: Request, session: Session = Depends(db.get_db)) -> TokenPair:
    """Admin panel refresh (rotating). Mobile uses POST /device/refresh."""
    from services.errors import ApiError

    try:
        pair, user, _ = rotate(session, body.refresh_token, ip=client_ip(request),
                               user_agent=request.headers.get("user-agent"), expect_device=False)
    except ApiError:
        raise
    session.commit()
    audit.record("auth.session_refreshed", actor=user, resource_type="admin_session")
    return TokenPair(access_token=pair["access_token"], refresh_token=pair["refresh_token"],
                     token_type="bearer", expires_in=pair["expires_in"])


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshRequest, session: Session = Depends(db.get_db)) -> None:
    repo = RefreshTokenRepository(session)
    row = repo.find_active(body.refresh_token)
    if row is not None:
        repo.revoke_family(row.family_id)
        session.commit()
        audit.record("auth.logout", actor=row.user_id, actor_type="admin", resource_type="admin_session",
                     resource_id=row.family_id)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)


# ---------------------------------------------------------------- invitations
@router.get("/accept-invite/{token}", response_model=InvitationPublic)
def get_invitation(token: str, session: Session = Depends(db.get_db)) -> InvitationPublic:
    inv = session.execute(
        select(Invitation).where(Invitation.token_hash == _hash_invite_token(token))
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid invitation link")
    if not inv.is_valid:
        raise HTTPException(status.HTTP_410_GONE, f"This invitation is {inv.status}. Ask an admin to send a new one.")
    return InvitationPublic(
        email=inv.email,
        role_name=inv.role.name if inv.role else None,
        inviter_name=(
            f"{(inv.invited_by.first_name or '')} {(inv.invited_by.last_name or '')}".strip()
            or (inv.invited_by.email if inv.invited_by else None)
        ),
        expires_at=inv.expires_at,
    )


@router.post("/accept-invite", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def accept_invitation(body: InvitationAccept, request: Request, session: Session = Depends(db.get_db)) -> LoginResponse:
    inv = session.execute(
        select(Invitation).where(Invitation.token_hash == _hash_invite_token(body.token)).with_for_update()
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid invitation link")
    if not inv.is_valid:
        raise HTTPException(status.HTTP_410_GONE, f"This invitation is {inv.status}. Ask an admin to send a new one.")
    if session.execute(select(User).where(User.email == inv.email)).scalar_one_or_none() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists.")

    user = User(
        email=inv.email, password=hash_password(body.password), first_name=body.first_name,
        last_name=body.last_name, is_admin=True, email_verified_at=_utcnow_naive(),
    )
    if inv.role_id is not None:
        role = session.get(Role, inv.role_id)
        if role is not None:
            user.roles = [role]
    session.add(user)
    session.flush()
    inv.used_at = _utcnow_naive()
    inv.accepted_by_id = user.id

    try:
        html = render_template(
            "welcome.html", first_name=body.first_name or "there",
            role_name=(user.roles[0].name if user.roles else "Administrator"),
            login_url=f"{ENV.APP_URL.rstrip('/')}/panel/pages/login.html",
        )
        send_email(to=user.email, subject="Welcome to the Nazar-e-Aalam admin panel", html_body=html)
    except Exception:  # noqa: BLE001 - welcome mail is best-effort, account creation stands
        import logging

        logging.getLogger(__name__).warning("welcome email failed for invitation %s", inv.id, exc_info=True)

    pair = _issue_tokens(session, user, request, auth_at=_utcnow_naive())
    session.commit()
    session.refresh(user)
    audit.record("admin.created", actor=user, resource_type="administrator", resource_id=user.id,
                 context={"via": "invitation", "invitation_id": inv.id})
    return LoginResponse(**pair.model_dump(), user=UserOut.model_validate(user))
