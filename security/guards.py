"""Authorization invariants for role/administrator management."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Role, User
from security.permissions import SUPER_ADMIN_PERMISSIONS
from services.errors import ApiError

_SUPER = frozenset(SUPER_ADMIN_PERMISSIONS)


def perms_of_roles(roles) -> set[str]:
    out: set[str] = set()
    for r in roles:
        out.update(r.permissions_json or [])
    return out


def is_super_perms(perms: set[str]) -> bool:
    return _SUPER <= perms


def is_super(user: User) -> bool:
    return bool(user.is_admin) and is_super_perms(perms_of_roles(user.roles))


def forbid_escalation(actor: User, requested: set[str]) -> None:
    """An administrator can only hand out permissions they hold themselves."""
    if is_super(actor):
        return
    extra = requested - perms_of_roles(actor.roles)
    if extra:
        raise ApiError(403, "privilege_escalation", "You cannot grant permissions you do not hold.",
                       details={"permissions": sorted(extra)[:10]})


def ensure_super_admin_remains(session: Session, *, exclude_user_id: int | None = None,
                               override_role_perms: dict[int, set[str]] | None = None) -> None:
    """After the pending change at least one active administrator must still hold every permission."""
    override_role_perms = override_role_perms or {}
    for u in session.scalars(select(User).where(User.is_admin.is_(True))):
        if u.id == exclude_user_id:
            continue
        perms: set[str] = set()
        for r in u.roles:
            perms |= override_role_perms.get(r.id, set(r.permissions_json or []))
        if is_super_perms(perms):
            return
    raise ApiError(409, "last_super_admin", "This would leave no active super administrator.")


def role_is_super(role: Role) -> bool:
    return is_super_perms(set(role.permissions_json or []))
