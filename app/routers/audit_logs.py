from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.config import settings
from app.database import DbSession
from app.dependencies import require_permission
from app.exceptions import BadRequestError
from app.schemas import AuditLogResponse, AwareDatetime, ErrorResponse, PageResponse
from app.services import audit_logs

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])


def _audit_response(log) -> AuditLogResponse:
    response = AuditLogResponse.model_validate(log)
    if settings.demo_mode:
        return response.model_copy(update={"ip_address": None, "user_agent": None})
    return response


@router.get(
    "",
    response_model=PageResponse[AuditLogResponse],
    dependencies=[Depends(require_permission("audit_log:read"))],
)
def list_audit_logs(
    db: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    actor_id: UUID | None = None,
    action: str | None = Query(default=None, min_length=1, max_length=120),
    resource_type: str | None = Query(default=None, min_length=1, max_length=80),
    resource_id: UUID | None = None,
    status: Literal["success", "failure"] | None = None,
    created_after: AwareDatetime | None = None,
    created_before: AwareDatetime | None = None,
):
    if created_after and created_before and created_after > created_before:
        raise BadRequestError("created_after must not be later than created_before.")
    rows, total = audit_logs.list_audit_logs(
        db,
        page=page,
        page_size=page_size,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        created_after=created_after,
        created_before=created_before,
    )
    return PageResponse[AuditLogResponse](
        items=[_audit_response(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
        pages=(total + page_size - 1) // page_size,
    )


@router.get(
    "/{log_id}",
    response_model=AuditLogResponse,
    responses={404: {"model": ErrorResponse}},
    dependencies=[Depends(require_permission("audit_log:read"))],
)
def get_audit_log(log_id: UUID, db: DbSession):
    return _audit_response(audit_logs.get_audit_log(db, log_id))
