"""Idempotent outreach tracking aligned with 0001_initial_schema.sql.

Schema mapping:
- pipeline lead_id -> leads.source_reference
- draft_id -> outreach_events.provider_message_id while status stays planned
- sent_at -> outreach_events.occurred_at only after explicit approval
- follow_up_due_date -> follow_up_tasks.due_at
- reply / opt-out / verified payment -> follow_up_tasks.status = suppressed

Default mode is draft-only. This module never sends email.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Iterable


DRAFT_TYPES = ("primary", "follow_up")
SUPPRESSION_REASONS = ("reply", "opt_out", "verified_payment", "bounce", "hard_bounce")


class OutreachError(ValueError):
    """Base error for outreach-tracking operations."""


class DraftOnlyError(OutreachError):
    """Raised when a send timestamp is recorded without explicit approval."""


class ConflictError(OutreachError):
    """Raised when an idempotent key is reused with conflicting data."""


class NotFoundError(OutreachError):
    """Raised when a lead_id is unknown."""


class SuppressedError(OutreachError):
    """Raised when a follow-up is requested after suppression."""


@dataclass(frozen=True)
class LeadRecord:
    lead_id: str
    business_name: str
    public_email: str
    preview_url: str
    city: str | None = None
    country: str | None = None
    pricing_tier: str | None = None
    primary_draft_id: str | None = None
    follow_up_draft_id: str | None = None
    sent_at: datetime | None = None
    send_approved: bool = False
    follow_up_due_date: date | None = None
    follow_up_status: str = "unscheduled"
    suppression_reason: str | None = None
    replied: bool = False
    opted_out: bool = False
    payment_verified: bool = False


def _require_text(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OutreachError(f"{field_name} is required")
    return value.strip()


def _normalize_email(email: str) -> str:
    return _require_text(email, "public_email").lower()


def _utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


class OutreachTracker:
    """In-memory, retry-safe outreach tracker. Draft-only by default."""

    def __init__(self) -> None:
        self._leads: dict[str, LeadRecord] = {}
        self._draft_index: dict[str, tuple[str, str]] = {}

    def record_lead(
        self,
        lead_id: str,
        business_name: str,
        public_email: str,
        preview_url: str,
        *,
        city: str | None = None,
        country: str | None = None,
        pricing_tier: str | None = None,
    ) -> LeadRecord:
        lead_id = _require_text(lead_id, "lead_id")
        incoming = LeadRecord(
            lead_id=lead_id,
            business_name=_require_text(business_name, "business_name"),
            public_email=_normalize_email(public_email),
            preview_url=_require_text(preview_url, "preview_url"),
            city=city.strip() if isinstance(city, str) and city.strip() else None,
            country=country.strip() if isinstance(country, str) and country.strip() else None,
            pricing_tier=(
                pricing_tier.strip()
                if isinstance(pricing_tier, str) and pricing_tier.strip()
                else None
            ),
        )
        existing = self._leads.get(lead_id)
        if existing is None:
            self._leads[lead_id] = incoming
            return incoming
        if (
            existing.business_name == incoming.business_name
            and existing.public_email == incoming.public_email
            and existing.preview_url == incoming.preview_url
            and existing.city == incoming.city
            and existing.country == incoming.country
            and existing.pricing_tier == incoming.pricing_tier
        ):
            return existing
        raise ConflictError(f"lead_id {lead_id} already recorded with different fields")

    def attach_draft(self, lead_id: str, draft_type: str, draft_id: str) -> LeadRecord:
        lead = self._get(lead_id)
        draft_type = _require_text(draft_type, "draft_type")
        draft_id = _require_text(draft_id, "draft_id")
        if draft_type not in DRAFT_TYPES:
            raise OutreachError("draft_type must be 'primary' or 'follow_up'")

        indexed = self._draft_index.get(draft_id)
        if indexed is not None and indexed != (lead.lead_id, draft_type):
            raise ConflictError(f"draft_id {draft_id} is already attached to another record")

        current = lead.primary_draft_id if draft_type == "primary" else lead.follow_up_draft_id
        if current == draft_id:
            return lead
        if current is not None:
            raise ConflictError(
                f"{draft_type} draft already attached for lead_id {lead.lead_id}"
            )

        updates = (
            {"primary_draft_id": draft_id}
            if draft_type == "primary"
            else {"follow_up_draft_id": draft_id}
        )
        updated = replace(lead, **updates)
        self._leads[lead.lead_id] = updated
        self._draft_index[draft_id] = (lead.lead_id, draft_type)
        return updated

    def record_sent_at(
        self,
        lead_id: str,
        sent_at: datetime,
        *,
        explicit_approval: bool = False,
    ) -> LeadRecord:
        """Record sent_at only after a later explicit approval. Never sends mail."""
        if not explicit_approval:
            raise DraftOnlyError(
                "sent_at requires explicit approval; outreach remains draft-only"
            )
        if not isinstance(sent_at, datetime):
            raise OutreachError("sent_at must be a datetime")
        lead = self._get(lead_id)
        if lead.primary_draft_id is None:
            raise OutreachError("cannot record sent_at before a primary draft_id is attached")
        approved_at = _utc(sent_at)
        if lead.sent_at is not None:
            if lead.sent_at == approved_at and lead.send_approved:
                return lead
            raise ConflictError(f"sent_at already recorded for lead_id {lead.lead_id}")
        updated = replace(lead, sent_at=approved_at, send_approved=True)
        self._leads[lead.lead_id] = updated
        return updated

    def schedule_follow_up(self, lead_id: str, follow_up_due_date: date) -> LeadRecord:
        lead = self._get(lead_id)
        if not isinstance(follow_up_due_date, date) or isinstance(follow_up_due_date, datetime):
            raise OutreachError("follow_up_due_date must be a date")
        if lead.follow_up_status == "suppressed":
            raise SuppressedError(
                f"follow-up suppressed for lead_id {lead.lead_id}: {lead.suppression_reason}"
            )
        if lead.follow_up_due_date == follow_up_due_date and lead.follow_up_status == "scheduled":
            return lead
        updated = replace(
            lead,
            follow_up_due_date=follow_up_due_date,
            follow_up_status="scheduled",
        )
        self._leads[lead.lead_id] = updated
        return updated

    def record_reply(self, lead_id: str) -> LeadRecord:
        return self._suppress(lead_id, "reply", replied=True)

    def record_opt_out(self, lead_id: str) -> LeadRecord:
        return self._suppress(lead_id, "opt_out", opted_out=True)

    def record_bounce(self, lead_id: str, *, hard: bool = True) -> LeadRecord:
        """Suppress follow-ups after a delivery-failure / bounce notice."""
        reason = "hard_bounce" if hard else "bounce"
        return self._suppress(lead_id, reason)

    def record_verified_payment(self, lead_id: str) -> LeadRecord:
        return self._suppress(lead_id, "verified_payment", payment_verified=True)

    def get_lead(self, lead_id: str) -> LeadRecord:
        return self._get(lead_id)

    def list_leads(self) -> tuple[LeadRecord, ...]:
        return tuple(self._leads[key] for key in sorted(self._leads))

    def scheduled_follow_ups(self) -> tuple[LeadRecord, ...]:
        return tuple(
            lead
            for lead in self.list_leads()
            if lead.follow_up_status == "scheduled"
        )

    def _suppress(self, lead_id: str, reason: str, **flags: bool) -> LeadRecord:
        if reason not in SUPPRESSION_REASONS:
            raise OutreachError(f"unknown suppression reason: {reason}")
        lead = self._get(lead_id)
        updated = replace(
            lead,
            follow_up_status="suppressed",
            suppression_reason=reason,
            **flags,
        )
        self._leads[lead.lead_id] = updated
        return updated

    def _get(self, lead_id: str) -> LeadRecord:
        lead_id = _require_text(lead_id, "lead_id")
        try:
            return self._leads[lead_id]
        except KeyError as exc:
            raise NotFoundError(f"unknown lead_id {lead_id}") from exc


def load_synthetic_leads(tracker: OutreachTracker, rows: Iterable[dict]) -> None:
    """Test helper: record synthetic leads without contacting anyone."""
    for row in rows:
        tracker.record_lead(**row)
