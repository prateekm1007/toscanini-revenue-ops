from datetime import date, datetime, timezone

import pytest

from revenue_ops.outreach_tracking import (
    ConflictError,
    DraftOnlyError,
    OutreachTracker,
    SuppressedError,
)


SYNTHETIC_LEAD = {
    "lead_id": "SYN-001",
    "business_name": "Example Clinic",
    "public_email": "Billing@Example.test",
    "preview_url": "https://example.test/previews/example-clinic",
    "city": "Example City",
    "country": "USA",
    "pricing_tier": "Tier 1",
}


@pytest.fixture
def tracker() -> OutreachTracker:
    return OutreachTracker()


def test_record_lead_is_idempotent(tracker: OutreachTracker) -> None:
    first = tracker.record_lead(**SYNTHETIC_LEAD)
    second = tracker.record_lead(**SYNTHETIC_LEAD)
    assert first == second
    assert len(tracker.list_leads()) == 1
    assert first.public_email == "billing@example.test"
    assert first.sent_at is None
    assert first.send_approved is False


def test_record_lead_rejects_conflicting_duplicate(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    conflict = dict(SYNTHETIC_LEAD, preview_url="https://example.test/other")
    with pytest.raises(ConflictError):
        tracker.record_lead(**conflict)
    assert len(tracker.list_leads()) == 1


def test_attach_drafts_idempotently(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    primary = tracker.attach_draft("SYN-001", "primary", "draft-primary-1")
    again = tracker.attach_draft("SYN-001", "primary", "draft-primary-1")
    follow = tracker.attach_draft("SYN-001", "follow_up", "draft-follow-1")
    follow_again = tracker.attach_draft("SYN-001", "follow_up", "draft-follow-1")
    assert primary.primary_draft_id == "draft-primary-1"
    assert again.primary_draft_id == "draft-primary-1"
    assert follow.follow_up_draft_id == "draft-follow-1"
    assert follow_again.follow_up_draft_id == "draft-follow-1"
    assert tracker.get_lead("SYN-001").sent_at is None


def test_attach_draft_rejects_conflicting_or_reused_ids(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    tracker.record_lead(
        lead_id="SYN-002",
        business_name="Second Clinic",
        public_email="office@second.example.test",
        preview_url="https://example.test/previews/second-clinic",
    )
    tracker.attach_draft("SYN-001", "primary", "draft-primary-1")
    with pytest.raises(ConflictError):
        tracker.attach_draft("SYN-001", "primary", "draft-primary-other")
    with pytest.raises(ConflictError):
        tracker.attach_draft("SYN-002", "primary", "draft-primary-1")


def test_draft_only_default_rejects_unapproved_sent_at(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    tracker.attach_draft("SYN-001", "primary", "draft-primary-1")
    sent_at = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(DraftOnlyError):
        tracker.record_sent_at("SYN-001", sent_at)
    with pytest.raises(DraftOnlyError):
        tracker.record_sent_at("SYN-001", sent_at, explicit_approval=False)
    lead = tracker.get_lead("SYN-001")
    assert lead.sent_at is None
    assert lead.send_approved is False


def test_explicit_approval_records_sent_at_once(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    tracker.attach_draft("SYN-001", "primary", "draft-primary-1")
    sent_at = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    recorded = tracker.record_sent_at("SYN-001", sent_at, explicit_approval=True)
    again = tracker.record_sent_at("SYN-001", sent_at, explicit_approval=True)
    assert recorded.sent_at == sent_at
    assert recorded.send_approved is True
    assert again.sent_at == sent_at
    with pytest.raises(ConflictError):
        tracker.record_sent_at(
            "SYN-001",
            datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc),
            explicit_approval=True,
        )


def test_schedule_follow_up_without_duplicates(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    due = date(2026, 12, 31)
    first = tracker.schedule_follow_up("SYN-001", due)
    second = tracker.schedule_follow_up("SYN-001", due)
    assert first.follow_up_due_date == due
    assert second.follow_up_status == "scheduled"
    assert len(tracker.scheduled_follow_ups()) == 1
    updated = tracker.schedule_follow_up("SYN-001", date(2027, 1, 2))
    assert updated.follow_up_due_date == date(2027, 1, 2)
    assert len(tracker.scheduled_follow_ups()) == 1


@pytest.mark.parametrize(
    "suppress",
    ["record_reply", "record_opt_out", "record_verified_payment"],
)
def test_follow_up_suppressed_on_reply_opt_out_or_payment(
    tracker: OutreachTracker, suppress: str
) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    tracker.schedule_follow_up("SYN-001", date(2026, 12, 31))
    suppressed = getattr(tracker, suppress)("SYN-001")
    assert suppressed.follow_up_status == "suppressed"
    assert suppressed.suppression_reason in {"reply", "opt_out", "verified_payment"}
    assert tracker.scheduled_follow_ups() == ()
    with pytest.raises(SuppressedError):
        tracker.schedule_follow_up("SYN-001", date(2026, 12, 31))


def test_follow_up_suppressed_on_hard_bounce(tracker: OutreachTracker) -> None:
    tracker.record_lead(**SYNTHETIC_LEAD)
    tracker.schedule_follow_up("SYN-001", date(2026, 12, 31))
    suppressed = tracker.record_bounce("SYN-001")
    assert suppressed.follow_up_status == "suppressed"
    assert suppressed.suppression_reason == "hard_bounce"
    assert tracker.scheduled_follow_ups() == ()
    with pytest.raises(SuppressedError):
        tracker.schedule_follow_up("SYN-001", date(2026, 12, 31))
