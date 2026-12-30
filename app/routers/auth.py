from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select

from app.audit import make_audit_context
from app.client_ip import get_client_ip
from app.config import settings
from app.database import DbSession
from app.demo import is_demo_login_environment
from app.dependencies import get_current_admin
from app.models import AdminUser, Permission, Role, admin_user_roles, role_permissions
from app.rate_limit import demo_login_rate_limiter, login_rate_limiter
from app.rbac import SHOWCASE_ROLE_NAME, VIEWER_ROLE_NAME
from app.schemas import AccessTokenResponse, CurrentAdminResponse, DemoLoginRequest, LoginRequest
from app.security import DUMMY_PASSWORD_HASH, create_access_token, verify_password
from app.services.audit_logs import record_security_event

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get(
    "/me",
    response_model=CurrentAdminResponse,
    responses={401: {"description": "Missing, invalid, or expired access token."}},
    summary="Get Current Admin",
)
def get_me(db: DbSession, admin: AdminUser = Depends(get_current_admin)) -> CurrentAdminResponse:
    permission_codes = db.scalars(
        select(Permission.code)
        .distinct()
        .select_from(admin_user_roles)
        .join(Role, Role.id == admin_user_roles.c.role_id)
        .join(role_permissions, role_permissions.c.role_id == Role.id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(admin_user_roles.c.admin_user_id == admin.id)
        .order_by(Permission.code)
    ).all()
    return CurrentAdminResponse(
        id=admin.id,
        username=admin.username,
        email=admin.email,
        is_demo_seed=admin.is_demo_seed,
        roles=sorted(role.name for role in admin.roles),
        permission_codes=permission_codes,
    )


@router.post(
    "/login",
    response_model=AccessTokenResponse,
    responses={429: {"description": "Too many login attempts."}},
)
def login(payload: LoginRequest, request: Request, db: DbSession) -> AccessTokenResponse:
    request.state.audit_bind = db.get_bind()
    request.state.audit_context = make_audit_context(request, actor_type="admin")
    # Count attempts before password verification so the limiter also caps
    # Argon2 CPU cost. Keyed by client IP + username: one targeted account
    # cannot be brute-forced, and one abusive IP cannot lock out other users
    # of a different account from a different address.
    if not login_rate_limiter.allow(
        f"{get_client_ip(request)}:{payload.username.strip().casefold()}",
        limit=settings.login_rate_limit,
        window_seconds=settings.login_rate_window_seconds,
    ):
        request.state.audit_action = "auth.login"
        request.state.audit_reason = "rate_limited"
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(settings.login_rate_window_seconds)},
        )
    admin = db.scalar(select(AdminUser).where(AdminUser.username == payload.username))
    candidate_hash = admin.hashed_password if admin else DUMMY_PASSWORD_HASH
    valid = verify_password(payload.password.get_secret_value(), candidate_hash)
    if admin is None or not valid:
        request.state.audit_action = "auth.login"
        request.state.audit_reason = "invalid_credentials"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    context = make_audit_context(request, admin)
    request.state.audit_context = context
    record_security_event(
        db.get_bind(),
        context=context,
        action="auth.login",
        reason="login_succeeded",
        status="success",
    )
    return AccessTokenResponse(access_token=create_access_token(admin.id))


@router.post(
    "/demo-login",
    response_model=AccessTokenResponse,
    responses={
        404: {"description": "Demo login is not available in this environment."},
        429: {"description": "Too many demo login attempts."},
    },
    summary="One-click login for the dedicated public demo",
)
def demo_login(
    payload: DemoLoginRequest, request: Request, db: DbSession
) -> AccessTokenResponse:
    request.state.audit_bind = db.get_bind()
    request.state.audit_context = make_audit_context(request, actor_type="admin")
    if not is_demo_login_environment():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    client_ip = get_client_ip(request)
    if not demo_login_rate_limiter.allow(
        f"{client_ip}:{payload.account}",
        limit=settings.demo_login_rate_limit,
        window_seconds=settings.demo_login_rate_window_seconds,
    ):
        request.state.audit_action = "auth.demo_login"
        request.state.audit_reason = "rate_limited"
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many demo login attempts. Please try again later.",
        )

    if payload.account == "showcase":
        username = settings.demo_showcase_username
        role_name = SHOWCASE_ROLE_NAME
    else:
        username = settings.demo_viewer_username
        role_name = VIEWER_ROLE_NAME

    admin = None
    if username:
        admin = db.scalar(
            select(AdminUser)
            .join(AdminUser.roles)
            .where(
                AdminUser.username == username,
                AdminUser.is_demo_seed.is_(True),
                Role.name == role_name,
                Role.is_system.is_(True),
            )
        )
    if admin is None:
        request.state.audit_action = "auth.demo_login"
        request.state.audit_reason = "demo_account_not_configured"
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    context = make_audit_context(request, admin)
    request.state.audit_context = context
    record_security_event(
        db.get_bind(),
        context=context,
        action="auth.demo_login",
        reason=f"{payload.account}_login_succeeded",
        status="success",
    )
    return AccessTokenResponse(access_token=create_access_token(admin.id))
