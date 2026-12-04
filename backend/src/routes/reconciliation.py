from uuid import UUID

from fastapi import APIRouter, Depends

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.schemas.reconciliation import (
    ConfirmationInput,
    LateEdgesInput,
    ReconciliationInput,
)
from src.security import current_user, require
from src.services import reconciliation as service


router = APIRouter(prefix="/reconciliations", tags=["Card reconciliation"])


@router.post("", status_code=201)
def create_session(data: ReconciliationInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"reconcile:{user['id']}", 20):
        raise Problem(429, "reconciliation_limited", "Reconciliation quota reached.")
    return service.create(data, user["id"])


@router.get("/{session_id}")
def session_detail(session_id: UUID, _user=Depends(current_user)):
    return service.detail(session_id)


@router.post("/{session_id}/candidate-edges")
def add_late_edges(session_id: UUID, data: LateEdgesInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"reconcile:{user['id']}", 20):
        raise Problem(429, "reconciliation_limited", "Reconciliation quota reached.")
    return service.extend_scope(session_id, data, user["id"])


@router.post("/{session_id}/confirmations", status_code=201)
def confirm_pair(session_id: UUID, data: ConfirmationInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"confirm:{user['id']}", 40):
        raise Problem(429, "confirmation_limited", "Confirmation quota reached.")
    return service.confirm_pair(session_id, data, user["id"])


@router.post("/{session_id}/handoff")
def book_handoff(session_id: UUID, user=Depends(require(Role.REVIEWER))):
    return service.book_handoff(session_id, user["id"])


@router.get("/{session_id}/handoff")
def read_handoffs(session_id: UUID, _user=Depends(current_user)):
    return service.read_handoffs(session_id)
