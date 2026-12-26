from datetime import datetime, timezone

import pytest

from revenue_ops.outreach_tracking import NotFoundError, OutreachTracker, SuppressedError
from revenue_ops.send_gate import (
    ApproveSendGate,
    ConfirmationRequiredError,
    DuplicateSendError,
    MissingPrimaryDraftError,
    SendGateError,
    execute_approved_primary_send,
)


SYNTHETIC_LEAD = {
    "lead_id": "SYN-001",
    "business_name": "Example Clinic",
    "public_email": "billing@example.test",
    "preview_url": "https://example.test/previews/example-clinic",
}

SENT_AT = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
CONFIRMATION = "OWNER-CONFIRM-SYN-001"


@pytest.fixture
def tracker() -> OutreachTracker:
    store = OutreachTracker()
    store.record_lead(**SYNTHETIC_LEAD)
    store.attach_draft("SYN-001", "primary", "draft-primary-1")
    return store


def _send(tracker: OutreachTracker, **overrides):
    payload = {
        "tracker": tracker,
        "lead_id": "SYN-001",
        "sent_at": SENT_AT,
        "explicit_approval": True,
        "confirmation_token": CONFIRMATION,
    }
    payload.update(overrides)
    return execute_approved_primary_send(**payload)


def test_success_path_records_sent_at(tracker: OutreachTracker) -> None:
    calls: list[str] = []

    def executor(lead) -> None:
        calls.append(lead.primary_draft_id or "")

    recorded = _send(tracker, send_executor=executor)
    lead = tracker.get_lead("SYN-001")
    assert recorded.sent_at == SENT_AT
    assert recorded.send_approved is True
    assert lead.sent_at == SENT_AT
    assert lead.send_approved is True
    assert calls == ["draft-primary-1"]


def test_default_mode_stays_draft_only_without_approval(tracker: OutreachTracker) -> None:
    with pytest.raises(ConfirmationRequiredError):
        execute_approved_primary_send(
            tracker,
            "SYN-001",
            SENT_AT,
        )
    lead = tracker.get_lead("SYN-001")
    assert lead.sent_at is None
    assert lead.send_approved is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"explicit_approval": False, "confirmation_token": CONFIRMATION},
        {"explicit_approval": True, "confirmation_token": ""},
        {"explicit_approval": True, "confirmation_token": "   "},
        {"explicit_approval": False, "confirmation_token": ""},
        {"explicit_approval": 1, "confirmation_token": CONFIRMATION},
    ],
)
def test_missing_approval_or_token_rejected(
    tracker: OutreachTracker, overrides: dict
) -> None:
    calls: list[str] = []
    with pytest.raises(ConfirmationRequiredError):
        _send(tracker, send_executor=lambda lead: calls.append(lead.lead_id), **overrides)
    lead = tracker.get_lead("SYN-001")
    assert lead.sent_at is None
    assert lead.send_approved is False
    assert calls == []


@pytest.mark.parametrize(
    "suppress",
    ["record_reply", "record_opt_out", "record_verified_payment"],
)
def test_suppressed_lead_rejected(tracker: OutreachTracker, suppress: str) -> None:
    getattr(tracker, suppress)("SYN-001")
    calls: list[str] = []
    with pytest.raises(SuppressedError):
        _send(tracker, send_executor=lambda lead: calls.append(lead.lead_id))
    lead = tracker.get_lead("SYN-001")
    assert lead.sent_at is None
    assert lead.send_approved is False
    assert calls == []


def test_missing_primary_draft_rejected() -> None:
    tracker = OutreachTracker()
    tracker.record_lead(**SYNTHETIC_LEAD)
    calls: list[str] = []
    with pytest.raises(MissingPrimaryDraftError):
        _send(tracker, send_executor=lambda lead: calls.append(lead.lead_id))
    lead = tracker.get_lead("SYN-001")
    assert lead.sent_at is None
    assert lead.send_approved is False
    assert calls == []


def test_unknown_lead_rejected(tracker: OutreachTracker) -> None:
    with pytest.raises(NotFoundError):
        _send(tracker, lead_id="SYN-MISSING")
    assert tracker.get_lead("SYN-001").sent_at is None


def test_duplicate_send_prevention(tracker: OutreachTracker) -> None:
    calls: list[str] = []
    first = _send(tracker, send_executor=lambda lead: calls.append(lead.lead_id))
    again = _send(tracker, send_executor=lambda lead: calls.append(lead.lead_id))
    assert first.sent_at == SENT_AT
    assert again.sent_at == SENT_AT
    assert calls == ["SYN-001"]
    with pytest.raises(DuplicateSendError):
        _send(
            tracker,
            sent_at=datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc),
            send_executor=lambda lead: calls.append(lead.lead_id),
        )
    lead = tracker.get_lead("SYN-001")
    assert lead.sent_at == SENT_AT
    assert calls == ["SYN-001"]


def test_approve_send_gate_method_records_sent_at(tracker: OutreachTracker) -> None:
    gate = ApproveSendGate(tracker)
    recorded = gate.authorize_and_record_send(
        "SYN-001",
        SENT_AT,
        explicit_approval=True,
        confirmation_token=CONFIRMATION,
    )
    assert recorded.sent_at == SENT_AT
    assert tracker.get_lead("SYN-001").send_approved is True


def test_naive_sent_at_rejected(tracker: OutreachTracker) -> None:
    with pytest.raises(SendGateError):
        _send(tracker, sent_at=datetime(2026, 12, 26, 12, 0))
    assert tracker.get_lead("SYN-001").sent_at is None
