"""Explicit owner-approval send gate for primary outreach.

Default mode remains draft-only and fail-closed. This module never sends
email on its own. A caller-supplied executor hook may run only after every
pre-send check passes, and ``sent_at`` is recorded only through
``OutreachTracker.record_sent_at(..., explicit_approval=True)``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from revenue_ops.outreach_tracking import (
    ConflictError,
    DraftOnlyError,
    LeadRecord,
    OutreachError,
    OutreachTracker,
    SUPPRESSION_REASONS,
    SuppressedError,
)


SendExecutor = Callable[[LeadRecord], None]


class SendGateError(OutreachError):
    """Base error for owner-approval send-gate operations."""


class ConfirmationRequiredError(SendGateError, DraftOnlyError):
    """Raised when explicit approval or a confirmation token is missing."""


class MissingPrimaryDraftError(SendGateError):
    """Raised when a primary send is requested without a recorded draft_id."""


class DuplicateSendError(SendGateError, ConflictError):
    """Raised when a primary send is already recorded with a different timestamp."""


def lead_is_suppressed(lead: LeadRecord) -> bool:
    """Return True when reply, opt-out, verified payment, or suppressed status applies."""
    return bool(
        lead.replied
        or lead.opted_out
        or lead.payment_verified
        or lead.follow_up_status == "suppressed"
        or lead.suppression_reason in SUPPRESSION_REASONS
    )


def _require_utc_timestamp(sent_at: datetime) -> datetime:
    if not isinstance(sent_at, datetime):
        raise SendGateError("sent_at must be a datetime")
    if sent_at.tzinfo is None:
        raise SendGateError("sent_at must be a timezone-aware UTC timestamp")
    return sent_at.astimezone(timezone.utc)


def _require_confirmation_token(confirmation_token: str | None) -> str:
    if not isinstance(confirmation_token, str) or not confirmation_token.strip():
        raise ConfirmationRequiredError(
            "confirmation_token is required; outreach remains draft-only"
        )
    return confirmation_token.strip()


def execute_approved_primary_send(
    tracker: OutreachTracker,
    lead_id: str,
    sent_at: datetime,
    *,
    explicit_approval: bool = False,
    confirmation_token: str = "",
    send_executor: SendExecutor | None = None,
) -> LeadRecord:
    """Authorize a primary send and record sent_at after fail-closed checks.

    Checks run in order:
    1. ``explicit_approval is True`` and a non-empty confirmation token
    2. the lead exists
    3. a primary ``draft_id`` is recorded
    4. the lead is not suppressed
    5. the primary send is not a duplicate

    The optional ``send_executor`` is invoked only after those checks pass.
    When omitted, the gate records the approved timestamp and performs no send.
    """
    if explicit_approval is not True:
        raise ConfirmationRequiredError(
            "explicit_approval must be True; outreach remains draft-only"
        )
    _require_confirmation_token(confirmation_token)
    approved_at = _require_utc_timestamp(sent_at)

    lead = tracker.get_lead(lead_id)

    if lead.primary_draft_id is None:
        raise MissingPrimaryDraftError(
            f"primary draft_id is required before send for lead_id {lead.lead_id}"
        )

    if lead_is_suppressed(lead):
        reason = lead.suppression_reason or "suppressed"
        raise SuppressedError(
            f"send rejected for suppressed lead_id {lead.lead_id}: {reason}"
        )

    if lead.sent_at is not None:
        if lead.sent_at == approved_at and lead.send_approved:
            return lead
        raise DuplicateSendError(
            f"primary send already recorded for lead_id {lead.lead_id}"
        )

    lead = tracker.get_lead(lead.lead_id)
    if lead_is_suppressed(lead):
        reason = lead.suppression_reason or "suppressed"
        raise SuppressedError(
            f"send rejected for suppressed lead_id {lead.lead_id}: {reason}"
        )

    if send_executor is not None:
        send_executor(lead)

    lead = tracker.get_lead(lead.lead_id)
    if lead_is_suppressed(lead):
        reason = lead.suppression_reason or "suppressed"
        raise SuppressedError(
            f"send rejected for suppressed lead_id {lead.lead_id}: {reason}"
        )

    return tracker.record_sent_at(
        lead.lead_id,
        approved_at,
        explicit_approval=True,
    )


class ApproveSendGate:
    """Owner-approval gate bound to one tracker. Never auto-sends."""

    def __init__(
        self,
        tracker: OutreachTracker,
        *,
        send_executor: SendExecutor | None = None,
    ) -> None:
        self.tracker = tracker
        self.send_executor = send_executor

    def authorize_and_record_send(
        self,
        lead_id: str,
        sent_at: datetime,
        *,
        explicit_approval: bool = False,
        confirmation_token: str = "",
        send_executor: SendExecutor | None = None,
    ) -> LeadRecord:
        executor = self.send_executor if send_executor is None else send_executor
        return execute_approved_primary_send(
            self.tracker,
            lead_id,
            sent_at,
            explicit_approval=explicit_approval,
            confirmation_token=confirmation_token,
            send_executor=executor,
        )
