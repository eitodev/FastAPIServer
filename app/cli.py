import argparse
from getpass import getpass

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import select

from app.audit import AuditContext
from app.config import settings
from app.database import SessionLocal
from app.demo import reset_demo_data, seed_demo_environment
from app.exceptions import ConflictError, NotFoundError
from app.models import AdminUser
from app.rbac import SHOWCASE_ROLE_NAME, VIEWER_ROLE_NAME
from app.security import hash_password
from app.services.audit_logs import append_business_log
from app.services.rbac import (
    bootstrap_super_admin,
    seed_demo_role,
    seed_rbac,
    seed_showcase_role,
    seed_viewer_role,
)


def _prompt_password() -> str:
    password = getpass("Password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Passwords do not match.")
    if not 12 <= len(password) <= 128:
        raise ValueError("Password must be between 12 and 128 characters.")
    return password


def create_admin() -> None:
    username = input("Username: ").strip()
    email = str(TypeAdapter(EmailStr).validate_python(input("Email: ").strip()))
    password = _prompt_password()
    if not username or len(username) > 100:
        raise ValueError("Username must contain 1 to 100 characters.")
    with SessionLocal.begin() as db:
        if db.scalar(select(AdminUser).where(AdminUser.username == username)):
            raise ValueError("Username already exists.")
        if db.scalar(select(AdminUser).where(AdminUser.email == email)):
            raise ValueError("Email already exists.")
        admin = AdminUser(username=username, email=email, hashed_password=hash_password(password))
        db.add(admin)
        db.flush()
        append_business_log(
            db,
            context=AuditContext(actor_type="system"),
            action="admin.create",
            resource_type="admin_user",
            resource_id=admin.id,
            old_values=None,
            new_values={"username": username, "email": email},
        )
    print(f"Admin user '{username}' created.")


def set_admin_password(username: str) -> None:
    password = _prompt_password()
    with SessionLocal.begin() as db:
        admin = db.scalar(select(AdminUser).where(AdminUser.username == username))
        if admin is None:
            raise ValueError(f"Admin user '{username}' does not exist.")
        admin.hashed_password = hash_password(password)
        append_business_log(
            db,
            context=AuditContext(actor_type="system"),
            action="admin.password.reset",
            resource_type="admin_user",
            resource_id=admin.id,
            old_values={"credential_changed": False},
            new_values={"credential_changed": True},
        )
    print(f"Password updated for admin user '{username}'.")


def seed_rbac_data() -> None:
    with SessionLocal.begin() as db:
        seed_rbac(db)
    print("RBAC permissions and default roles are ready.")


def _require_demo_mode() -> None:
    if settings.app_env.casefold() != "demo" or not settings.demo_mode:
        raise ValueError("This command is only permitted in the dedicated DEMO_MODE environment.")


def seed_demo_data() -> None:
    _require_demo_mode()
    with SessionLocal.begin() as db:
        seed_demo_environment(db)
    print("Demo permissions, roles, item catalog, and currency catalog are ready.")


def _create_protected_demo_account(
    *,
    account_label: str,
    configured_username: str | None,
    role_name: str,
    seed_role,
    audit_action: str,
) -> None:
    _require_demo_mode()
    default_hint = f" [{configured_username}]" if configured_username else ""
    username = input(f"{account_label} username{default_hint}: ").strip() or (
        configured_username or ""
    )
    email = str(TypeAdapter(EmailStr).validate_python(input(f"{account_label} email: ").strip()))
    password = _prompt_password()
    if not username or len(username) > 100:
        raise ValueError("Username must contain 1 to 100 characters.")
    if configured_username and username != configured_username:
        raise ValueError(
            f"Username must match the configured demo username '{configured_username}'."
        )

    with SessionLocal.begin() as db:
        role = seed_role(db)
        if db.scalar(select(AdminUser).where(AdminUser.username == username)):
            raise ValueError("Username already exists.")
        if db.scalar(select(AdminUser).where(AdminUser.email == email)):
            raise ValueError("Email already exists.")
        admin = AdminUser(
            username=username,
            email=email,
            hashed_password=hash_password(password),
            is_demo_seed=True,
        )
        admin.roles.append(role)
        db.add(admin)
        db.flush()
        append_business_log(
            db,
            context=AuditContext(actor_type="system"),
            action=audit_action,
            resource_type="admin_user",
            resource_id=admin.id,
            old_values=None,
            new_values={"username": username, "email": email, "roles": [role.name]},
        )
    print(f"{account_label} '{username}' created with the {role_name} role.")


def create_demo_admin() -> None:
    _create_protected_demo_account(
        account_label="Demo admin",
        configured_username=None,
        role_name="Demo Operator",
        seed_role=seed_demo_role,
        audit_action="admin.demo.create",
    )


def create_showcase_admin() -> None:
    _create_protected_demo_account(
        account_label="Showcase admin",
        configured_username=settings.demo_showcase_username,
        role_name=SHOWCASE_ROLE_NAME,
        seed_role=seed_showcase_role,
        audit_action="admin.demo_showcase.create",
    )


def create_viewer_admin() -> None:
    _create_protected_demo_account(
        account_label="Viewer admin",
        configured_username=settings.demo_viewer_username,
        role_name=VIEWER_ROLE_NAME,
        seed_role=seed_viewer_role,
        audit_action="admin.demo_viewer.create",
    )


def reset_demo() -> None:
    _require_demo_mode()
    with SessionLocal.begin() as db:
        reset_demo_data(db)
    print(
        "Demo visitor data was removed and player, asset, transaction, "
        "and audit data were reset."
    )


def bootstrap_super_admin_user(username: str) -> None:
    with SessionLocal.begin() as db:
        bootstrap_super_admin(db, username)
    print(f"'{username}' is the bootstrapped Super Admin.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage game platform admin credentials.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-admin", help="Create the first or a subsequent admin user")
    set_password = commands.add_parser(
        "set-admin-password", help="Set or reset an existing admin user's password"
    )
    set_password.add_argument("username")
    commands.add_parser(
        "seed-rbac", help="Create or safely refresh RBAC permissions and default roles"
    )
    commands.add_parser("seed-demo", help="Seed demo roles and synthetic catalogs")
    commands.add_parser("create-demo-admin", help="Create a password-protected Demo Operator")
    commands.add_parser(
        "create-showcase-admin", help="Create the protected one-click Demo Showcase account"
    )
    commands.add_parser(
        "create-viewer-admin", help="Create the protected one-click Viewer account"
    )
    reset_demo_parser = commands.add_parser(
        "reset-demo-data", help="Replace all player, asset, transaction, and audit demo data"
    )
    reset_demo_parser.add_argument(
        "--confirm-demo-reset",
        action="store_true",
        required=True,
        help="Confirm that the dedicated demo database should be reset.",
    )
    bootstrap = commands.add_parser(
        "bootstrap-super-admin", help="Grant the initial Super Admin role to one existing admin"
    )
    bootstrap.add_argument("username")
    args = parser.parse_args()
    try:
        if args.command == "create-admin":
            create_admin()
        elif args.command == "set-admin-password":
            set_admin_password(args.username)
        elif args.command == "seed-rbac":
            seed_rbac_data()
        elif args.command == "seed-demo":
            seed_demo_data()
        elif args.command == "create-demo-admin":
            create_demo_admin()
        elif args.command == "create-showcase-admin":
            create_showcase_admin()
        elif args.command == "create-viewer-admin":
            create_viewer_admin()
        elif args.command == "reset-demo-data":
            reset_demo()
        else:
            bootstrap_super_admin_user(args.username)
    except ValueError as exc:
        parser.error(str(exc))
    except (ConflictError, NotFoundError) as exc:
        parser.error(getattr(exc, "detail", None) or getattr(exc, "resource", str(exc)))


if __name__ == "__main__":
    main()
