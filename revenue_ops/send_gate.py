"""Explicit owner-approval send gate for primary outreach.

Default mode remains draft-only and fail-closed. This module never sends
email on its own. A caller-supplied executor hook may run only after every
pre-send check passes, and ``sent_at`` is recorded only through
``OutreachTracker.record_sent_at(..., explicit_approval=True)``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from revenue_ops.mx_check import MxResolverLike, qualify_lead_email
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
    """Return True when reply, opt-out, bounce, verified payment, or suppressed status applies."""
    return bool(
        lead.replied
        or lead.opted_out
        or lead.payment_verified
        or lead.follow_up_status == "suppressed"
        or lead.suppression_reason in SUPPRESSION_REASONS
    )


def qualify_lead_for_drafting(
    tracker: OutreachTracker,
    lead_id: str,
    *,
    mx_resolver: MxResolverLike | None = None,
) -> LeadRecord:
    """Fail-closed MX pre-check that must pass before a lead may be drafted."""
    lead = tracker.get_lead(lead_id)
    qualify_lead_email(lead.public_email, resolver=mx_resolver)
    return lead


def qualify_and_attach_draft(
    tracker: OutreachTracker,
    lead_id: str,
    draft_type: str,
    draft_id: str,
    *,
    mx_resolver: MxResolverLike | None = None,
) -> LeadRecord:
    """Attach a draft only after the lead's domain passes the MX pre-check."""
    qualify_lead_for_drafting(tracker, lead_id, mx_resolver=mx_resolver)
    return tracker.attach_draft(lead_id, draft_type, draft_id)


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
    mx_resolver: MxResolverLike | None = None,
) -> LeadRecord:
    """Authorize a primary send and record sent_at after fail-closed checks.

    Checks run in order:
    1. ``explicit_approval is True`` and a non-empty confirmation token
    2. the lead exists
    3. a primary ``draft_id`` is recorded
    4. the lead is not suppressed
    5. the lead email domain has live MX records
    6. the primary send is not a duplicate

    The optional ``send_executor`` is invoked only after those checks pass.
    When omitted, the gate records the approved timestamp and performs no send.
    ``mx_resolver`` is pluggable so tests can stay offline; production uses
    the default system DNS resolver.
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

    qualify_lead_email(lead.public_email, resolver=mx_resolver)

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
        mx_resolver: MxResolverLike | None = None,
    ) -> None:
        self.tracker = tracker
        self.send_executor = send_executor
        self.mx_resolver = mx_resolver

    def authorize_and_record_send(
        self,
        lead_id: str,
        sent_at: datetime,
        *,
        explicit_approval: bool = False,
        confirmation_token: str = "",
        send_executor: SendExecutor | None = None,
        mx_resolver: MxResolverLike | None = None,
    ) -> LeadRecord:
        executor = self.send_executor if send_executor is None else send_executor
        resolver = self.mx_resolver if mx_resolver is None else mx_resolver
        return execute_approved_primary_send(
            self.tracker,
            lead_id,
            sent_at,
            explicit_approval=explicit_approval,
            confirmation_token=confirmation_token,
            send_executor=executor,
            mx_resolver=resolver,
        )
