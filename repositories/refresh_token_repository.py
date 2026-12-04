from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update

from database.database import BaseRepository
from database.models import RefreshToken


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    model = RefreshToken

    @staticmethod
    def hash_token(raw: str) -> str:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def issue(
        self, *, user_id: int, raw_token: str, expires_at: datetime,
        user_agent: str | None = None, ip_address: str | None = None,
        family_id: str | None = None, device_id: int | None = None,
        auth_at: datetime | None = None,
    ) -> RefreshToken:
        return self.create(
            user_id=user_id, token_hash=self.hash_token(raw_token), expires_at=expires_at,
            user_agent=(user_agent or "")[:255] or None, ip_address=(ip_address or "")[:45] or None,
            family_id=family_id or str(uuid.uuid4()), device_id=device_id, auth_at=auth_at,
        )

    def get_for_update(self, raw_token: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == self.hash_token(raw_token))
        return self.session.execute(stmt.with_for_update()).scalar_one_or_none()

    def find_active(self, raw_token: str) -> RefreshToken | None:
        row = self.first(token_hash=self.hash_token(raw_token), revoked=False)
        if row is None or row.expires_at <= _utcnow_naive():
            return None
        return row

    def revoke(self, token: RefreshToken) -> None:
        token.revoked = True
        token.revoked_at = _utcnow_naive()
        self.session.flush()

    def revoke_family(self, family_id: str, *, reuse: bool = False) -> int:
        vals = {"revoked": True, "revoked_at": _utcnow_naive()}
        if reuse:
            vals["reuse_detected"] = True
        res = self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked.is_(False))
            .values(**vals)
        )
        return res.rowcount or 0

    def revoke_all_for_user(self, user_id: int) -> int:
        res = self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked.is_(False))
            .values(revoked=True, revoked_at=_utcnow_naive())
        )
        return res.rowcount or 0

    def revoke_all_for_device(self, device_id: int) -> int:
        res = self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.device_id == device_id, RefreshToken.revoked.is_(False))
            .values(revoked=True, revoked_at=_utcnow_naive())
        )
        return res.rowcount or 0
