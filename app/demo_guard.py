from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import AuditContext
from app.config import settings
from app.exceptions import ConflictError, ForbiddenError
from app.models import Role, admin_user_roles


def demo_mode_enabled() -> bool:
    return settings.app_env.casefold() == "demo" and settings.demo_mode


def actor_is_super_admin(db: Session, audit: AuditContext) -> bool:
    if audit.actor_id is None:
        return False
    role_id = db.scalar(
        select(Role.id)
        .join(admin_user_roles, admin_user_roles.c.role_id == Role.id)
        .where(
            admin_user_roles.c.admin_user_id == audit.actor_id,
            Role.name == "Super Admin",
            Role.is_system.is_(True),
        )
        .limit(1)
    )
    return role_id is not None


def demo_guard_applies(db: Session, audit: AuditContext) -> bool:
    """Guard shared demo data for every admin actor except the bootstrapped Super Admin."""
    return (
        demo_mode_enabled()
        and audit.actor_type == "admin"
        and audit.actor_id is not None
        and not actor_is_super_admin(db, audit)
    )


def ensure_not_demo_seed(
    db: Session, audit: AuditContext, resource: Any, label: str
) -> None:
    if demo_guard_applies(db, audit) and bool(getattr(resource, "is_demo_seed", False)):
        raise ForbiddenError(f"Demo seed {label} is protected and cannot be changed or deleted.")


def ensure_demo_creation_capacity(
    db: Session,
    audit: AuditContext,
    model: Any,
    *,
    limit: int,
    label: str,
) -> None:
    if not demo_guard_applies(db, audit):
        return
    count = (
        db.scalar(
            select(func.count()).select_from(model).where(model.is_demo_seed.is_(False))
        )
        or 0
    )
    if count >= limit:
        raise ConflictError(
            f"Demo limit reached for visitor-created {label} ({limit}). "
            "Delete an existing item or wait for the next demo reset."
        )


def ensure_demo_role_creation_capacity(db: Session, audit: AuditContext) -> None:
    if not demo_guard_applies(db, audit):
        return
    count = (
        db.scalar(
            select(func.count()).select_from(Role).where(Role.is_system.is_(False))
        )
        or 0
    )
    if count >= settings.demo_max_created_roles:
        raise ConflictError(
            "Demo limit reached for visitor-created roles "
            f"({settings.demo_max_created_roles}). "
            "Delete an existing role or wait for the next demo reset."
        )
