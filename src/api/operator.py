"""Opt-in localhost operator routes with a server-provisioned tenant/actor binding."""

from collections.abc import Mapping
from dataclasses import dataclass
from secrets import compare_digest

from fastapi import APIRouter, Depends, HTTPException, Request

from src.control_plane.escalation import (
    Approval,
    ApprovalError,
    ApprovalEvent,
    Decision,
    Escalations,
)
from src.control_plane.models import StrictModel
from src.control_plane.policy_db import identifier


@dataclass(frozen=True)
class OperatorIdentity:
    tenant: str
    actor: str

    def __post_init__(self) -> None:
        identifier(self.tenant)
        identifier(self.actor)


class OperatorDecision(StrictModel):
    decision: Decision


def validate_tokens(configured: Mapping[str, OperatorIdentity]) -> None:
    if not configured or any(
        len(token) < 32 or not token.isascii() or not all(33 <= ord(c) <= 126 for c in token)
        for token in configured
    ):
        raise ValueError("invalid_operator_credentials")


def operator_routes(
    approvals: Escalations, configured: Mapping[str, OperatorIdentity]
) -> APIRouter:
    validate_tokens(configured)
    provisioned = tuple((token.encode("ascii"), identity) for token, identity in configured.items())
    routes = APIRouter(prefix="/operator")

    def authorize(request: Request) -> OperatorIdentity:
        # Credentials are server-provisioned and never derived from tenant or actor headers.
        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(403, "loopback_required")
        header = request.headers.get("Authorization", "")
        # The local delegation protocol intentionally requires canonical Bearer spelling.
        value = header.removeprefix("Bearer ")
        if value == header:
            raise HTTPException(401, "operator_auth_required")
        found = None
        for token, identity in provisioned:
            if compare_digest(token, value.encode()):
                found = identity
        if found is None:
            raise HTTPException(401, "operator_auth_required")
        return found

    @routes.get("/identity")
    def own_identity(identity: OperatorIdentity = Depends(authorize)) -> OperatorIdentity:  # noqa: B008
        return identity

    @routes.get("/approvals")
    def pending(identity: OperatorIdentity = Depends(authorize)) -> list[Approval]:  # noqa: B008
        return approvals.list_pending(tenant=identity.tenant)

    @routes.post("/approvals/{key}/decision")
    def decide(
        key: str,
        body: OperatorDecision,
        identity: OperatorIdentity = Depends(authorize),  # noqa: B008
    ) -> Approval:
        try:
            approvals.decide(
                key, tenant=identity.tenant, actor=identity.actor, decision=body.decision
            )
            return approvals.get(key, tenant=identity.tenant)
        except ApprovalError as error:
            if str(error) == "approval_not_found":
                raise HTTPException(404, "approval_not_found") from None
            if str(error) == "requester_cannot_approve":
                raise HTTPException(403, "requester_cannot_approve") from None
            state = approvals.get(key, tenant=identity.tenant).state
            detail = {"expired": "expired", "cancelled": "attempt_inactive"}.get(
                state, "already_decided"
            )
            raise HTTPException(409, detail) from None

    @routes.get("/approvals/{key}/history")
    def history(
        key: str,
        identity: OperatorIdentity = Depends(authorize),  # noqa: B008
    ) -> list[ApprovalEvent]:
        try:
            return approvals.history(key, tenant=identity.tenant)
        except ApprovalError:
            raise HTTPException(404, "approval_not_found") from None

    return routes
