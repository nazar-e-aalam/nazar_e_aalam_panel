from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database import db
from database.models import Role, User
from dependencies.auth import require_permission
from security import guards
from security.permissions import PERMISSIONS
from services import audit
from services.errors import ApiError
from schemas.role import RoleCreate, RoleRead, RoleUpdate

router = APIRouter(prefix="/roles", tags=["roles"])


VALID_PERMISSIONS = set(PERMISSIONS)


def _serialize(role: Role, user_count: int) -> RoleRead:
    return RoleRead(
        id=role.id,
        name=role.name,
        description=role.description,
        is_admin=role.is_admin,
        is_default=role.is_default,
        permissions=list(role.permissions_json or []),
        user_count=user_count,
        created_at=role.created_at,
    )


def _validate_permissions(codes: list[str]) -> list[str]:
    bad = [c for c in codes if c not in VALID_PERMISSIONS]
    if bad:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unknown permission(s): {', '.join(bad)}",
        )

    return sorted(set(codes))


@router.get("", response_model=list[RoleRead])
def list_roles(
    session: Session = Depends(db.get_db),
    _: User = Depends(require_permission("roles:read")),
):
    counts = dict(
        session.execute(
            select(Role.id, func.count(User.id)).join(Role.users).group_by(Role.id)
        ).all()
    )
    rows = session.execute(select(Role).order_by(Role.id)).scalars().all()
    return [_serialize(r, counts.get(r.id, 0)) for r in rows]


@router.post("", response_model=RoleRead, status_code=status.HTTP_201_CREATED)
def create_role(
    body: RoleCreate,
    session: Session = Depends(db.get_db),
    actor: User = Depends(require_permission("roles:write")),
):
    dup = session.execute(
        select(Role).where(Role.name == body.name.strip())
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "Role name already in use")

    perms = _validate_permissions(body.permissions)
    guards.forbid_escalation(actor, set(perms))
    role = Role(
        name=body.name.strip(),
        description=(body.description or "").strip() or None,
        permissions_json=perms,
        is_admin=body.is_admin,
        is_default=body.is_default,
    )
    session.add(role)
    session.commit()
    session.refresh(role)
    audit.record("role.created", actor=actor, resource_type="role", resource_id=role.id,
                 context={"name": role.name, "permissions": perms})
    return _serialize(role, 0)


@router.patch("/{role_id}", response_model=RoleRead)
def update_role(
    role_id: int,
    body: RoleUpdate,
    session: Session = Depends(db.get_db),
    actor: User = Depends(require_permission("roles:write")),
):
    role = session.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")

    data = body.model_dump(exclude_unset=True)
    before = {"name": role.name, "permissions": sorted(role.permissions_json or []), "is_admin": role.is_admin}
    if "permissions" in data and data["permissions"] is not None:
        new_perms = set(_validate_permissions(data["permissions"]))
        old_perms = set(role.permissions_json or [])
        if not guards.is_super(actor):
            if role in actor.roles:
                raise ApiError(403, "privilege_escalation", "You cannot change a role assigned to yourself.")
            guards.forbid_escalation(actor, new_perms - old_perms)
        guards.ensure_super_admin_remains(session, override_role_perms={role.id: new_perms})

    if "name" in data and data["name"] is not None:
        new_name = data["name"].strip()
        dup = session.execute(
            select(Role).where(Role.name == new_name, Role.id != role.id)
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status.HTTP_409_CONFLICT, "Role name already in use")
        role.name = new_name

    if "description" in data:
        role.description = (data["description"] or "").strip() or None

    if "permissions" in data and data["permissions"] is not None:
        role.permissions_json = _validate_permissions(data["permissions"])

    if "is_admin" in data and data["is_admin"] is not None:
        role.is_admin = data["is_admin"]
    if "is_default" in data and data["is_default"] is not None:
        role.is_default = data["is_default"]

    session.commit()
    session.refresh(role)
    after = {"name": role.name, "permissions": sorted(role.permissions_json or []), "is_admin": role.is_admin}
    audit.record("role.updated", actor=actor, resource_type="role", resource_id=role.id, changes=audit.diff(before, after))
    return _serialize(role, len(role.users))


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(
    role_id: int,
    session: Session = Depends(db.get_db),
    actor: User = Depends(require_permission("roles:write")),
):
    role = session.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    if guards.role_is_super(role):
        guards.ensure_super_admin_remains(session, override_role_perms={role.id: set()})
    if role.is_default:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot delete default role")
    for u in list(role.users):
        u.roles.remove(role)
    name = role.name
    session.delete(role)
    session.commit()
    audit.record("role.deleted", actor=actor, resource_type="role", resource_id=role_id, severity="warning",
                 context={"name": name})


@router.get("/permissions/catalog")
def permission_catalog(_: User = Depends(require_permission("roles:read"))) -> dict:
    """Everything the panel can gate on. Grouped for the UI."""
    groups: dict[str, list[str]] = {}
    for code in sorted(VALID_PERMISSIONS):
        group = code.split(":", 1)[0]
        groups.setdefault(group, []).append(code)
    return {"groups": groups, "all": sorted(VALID_PERMISSIONS)}
