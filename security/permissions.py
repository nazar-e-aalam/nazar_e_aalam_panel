"""Single source of truth for panel permissions and default role mappings."""

from __future__ import annotations

SUPER_ADMIN_ALIAS = "super-admin"

# code -> human description (used by the Roles UI and access-denied screens)
PERMISSIONS: dict[str, str] = {
    # content (existing)
    "duas:read": "View duas",
    "duas:write": "Create and edit duas",
    "dhikrs:read": "View dhikrs",
    "dhikrs:write": "Create and edit dhikrs",
    "sifat:read": "View sifat names",
    "sifat:write": "Edit sifat names",
    "wallpapers:read": "View wallpapers",
    "wallpapers:write": "Manage wallpapers",
    "reciters:read": "View reciters",
    "reciters:write": "Manage reciters",
    "chapters:read": "View chapters",
    "chapters:write": "Edit chapters",
    "prayer-times:read": "View prayer times",
    "prayer-times:write": "Edit prayer times",
    "hijri:read": "View Hijri calendar",
    "hijri:write": "Edit Hijri calendar",
    "dhikr-campaigns:read": "View dhikr campaigns",
    "dhikr-campaigns:write": "Manage dhikr campaigns",
    "uploads:read": "View uploads",
    "uploads:write": "Upload files",
    "sync:read": "View Quran sync",
    "sync:write": "Run Quran sync",
    # administration
    "administrators:read": "View administrators",
    "administrators:write": "Manage administrators",
    "invitations:read": "View invitations",
    "invitations:write": "Send invitations",
    "roles:read": "View roles",
    "roles:write": "Manage roles and permissions",
    "settings:read": "View settings",
    "settings:write": "Change settings and feature flags",
    # support / reliability
    "support:read": "View support tickets and crash reports",
    "support:write": "Reply to tickets",
    "support:integration": "Manage GitHub integration",
    "support:close": "Change ticket status",
    "support:labels": "Manage labels",
    "support:moderate": "Moderate issues",
    "support:delete": "Delete support tickets",
    "crashes:delete": "Delete crash reports",
    # mobile devices
    "devices:read": "View mobile devices",
    "devices:write": "Revoke and restore devices and sessions",
    "devices:delete": "Delete registered devices",
    "devices:fcm-test": "Send test push notifications",
    "devices:sensitive": "Reveal FCM tokens and IP details",
    # MySQL workspace
    "mysql:read": "Browse database tables",
    "mysql:write": "Insert, edit and delete database records",
    "mysql:export": "Export database tables",
    "mysql:maintenance": "Run routine cleanup",
    "mysql:reset": "Reset application data / full development reset",
    "mysql:seed": "Run seeders",
    # backups
    "backup:read": "View backups",
    "backup:write": "Create backups and change schedule",
    "backup:download": "Download backups",
    "backup:delete": "Delete backups",
    "backup:restore": "Restore and import backups",
    # audit
    "audit:read": "View audit logs",
    "audit:export": "Export audit logs",
}

VALID_PERMISSIONS: set[str] = set(PERMISSIONS)
SUPER_ADMIN_PERMISSIONS: list[str] = sorted(VALID_PERMISSIONS)

ADMIN_PERMISSIONS: list[str] = sorted(
    {
        "duas:read", "duas:write", "dhikrs:read", "dhikrs:write",
        "sifat:read", "sifat:write", "wallpapers:read", "wallpapers:write",
        "reciters:read", "reciters:write", "chapters:read", "chapters:write",
        "prayer-times:read", "dhikr-campaigns:read", "dhikr-campaigns:write",
        "uploads:read", "uploads:write",
        "support:read", "support:write", "support:close",
        "devices:read",
    }
)

EDITOR_PERMISSIONS: list[str] = sorted(
    {
        "duas:read", "dhikrs:read", "sifat:read", "wallpapers:read",
        "reciters:read", "chapters:read", "prayer-times:read",
        "dhikr-campaigns:read", "settings:read",
    }
)

DEFAULT_ROLES = [
    {
        "name": "Super Admin", "alias": SUPER_ADMIN_ALIAS,
        "description": "Full access, can do everything",
        "permissions_json": SUPER_ADMIN_PERMISSIONS,
        "is_admin": True, "is_default": False,
    },
    {
        "name": "Admin", "alias": "admin",
        "description": "Can read and write content and handle support; cannot manage admins or the database",
        "permissions_json": ADMIN_PERMISSIONS,
        "is_admin": True, "is_default": True,
    },
    {
        "name": "Editor", "alias": "editor",
        "description": "Read-only access to content",
        "permissions_json": EDITOR_PERMISSIONS,
        "is_admin": True, "is_default": False,
    },
]

# Tables that must never be editable/readable (raw) through the MySQL workspace.
