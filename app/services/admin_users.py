from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import AuditContext
from app.config import settings
from app.demo_guard import ensure_demo_creation_capacity, ensure_not_demo_seed
from app.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models import AdminUser
from app.schemas import AdminUserCreate, AdminUserUpdate
from app.security import hash_password
from app.services.audit_logs import append_business_log


def create_admin_user(db: Session, payload: AdminUserCreate, audit: AuditContext) -> AdminUser:
    ensure_demo_creation_capacity(
        db, audit, AdminUser, limit=settings.demo_max_created_admins, label="administrators"
    )
    user = AdminUser(
        id=uuid4(),
        username=payload.username,
        email=str(payload.email),
        hashed_password=hash_password(payload.password.get_secret_value()),
    )
    db.add(user)
    append_business_log(
        db,
        context=audit,
        action="admin.create",
        resource_type="admin_user",
        resource_id=user.id,
        old_values=None,
        new_values={"username": user.username, "email": user.email},
    )
    db.flush()
    db.refresh(user)
    return user


def list_admin_users(db: Session, page: int, page_size: int) -> tuple[list[AdminUser], int]:
    total = db.scalar(select(func.count()).select_from(AdminUser)) or 0
    users = db.scalars(
        select(AdminUser)
        .order_by(AdminUser.created_at.desc(), AdminUser.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(users), total


def get_admin_user(db: Session, user_id: UUID) -> AdminUser:
    user = db.get(AdminUser, user_id)
    if user is None:
        raise NotFoundError("Admin user")
    return user


def update_admin_user(
    db: Session, user_id: UUID, payload: AdminUserUpdate, audit: AuditContext
) -> AdminUser:
    user = get_admin_user(db, user_id)
    ensure_not_demo_seed(db, audit, user, "administrator")
    if any(role.is_system and role.name == "Super Admin" for role in user.roles) and (
        audit.actor_id != user.id
    ):
        raise ForbiddenError(
            "The Super Admin account can only be updated by the Super Admin themselves."
        )
    old_values = {"username": user.username, "email": user.email}
    changes = payload.model_dump(exclude_unset=True)
    credential_changed = "password" in changes
    if "password" in changes:
        changes["hashed_password"] = hash_password(changes.pop("password").get_secret_value())
    if not changes:
        raise BadRequestError("At least one field must be provided.")
    for field, value in changes.items():
        setattr(user, field, value)
    new_values = {"username": user.username, "email": user.email}
    if credential_changed:
        new_values["credential_changed"] = True
    append_business_log(
        db,
        context=audit,
        action="admin.update",
        resource_type="admin_user",
        resource_id=user.id,
        old_values=old_values,
        new_values=new_values,
    )
    db.flush()
    db.refresh(user)
    return user


def delete_admin_user(db: Session, user_id: UUID, audit: AuditContext) -> None:
    user = get_admin_user(db, user_id)
    if audit.actor_id == user.id:
        raise ForbiddenError("Administrators cannot delete themselves.")
    ensure_not_demo_seed(db, audit, user, "administrator")
    if any(role.is_system and role.name == "Super Admin" for role in user.roles):
        raise ForbiddenError("The Super Admin account cannot be deleted through the API.")
    old_values = {"username": user.username, "email": user.email}
    db.delete(user)
    append_business_log(
        db,
        context=audit,
        action="admin.delete",
        resource_type="admin_user",
        resource_id=user.id,
        old_values=old_values,
        new_values=None,
    )
