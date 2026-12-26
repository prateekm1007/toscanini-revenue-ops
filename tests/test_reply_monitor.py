from datetime import date, datetime, timezone

import pytest

from revenue_ops.outreach_tracking import OutreachTracker
from revenue_ops.reply_monitor import (
    CLASSIFICATION_NONE,
    CLASSIFICATION_OPT_OUT,
    CLASSIFICATION_REPLY,
    DEFAULT_OWNER_EMAIL,
    ReplyMonitor,
    ReplyMonitorError,
    TrackedSentThread,
    match_opt_out_phrase,
    monitor_replies,
)


OWNER = DEFAULT_OWNER_EMAIL
SENT_AT = datetime(2026, 12, 26, 12, 32, tzinfo=timezone.utc)
FOLLOW_UP_DUE = date(2026, 12, 31)

SYNTHETIC_LEAD = {
    "lead_id": "SYN-001",
    "business_name": "Example Clinic",
    "public_email": "office@example.test",
    "preview_url": "https://example.test/previews/example-clinic",
}

THREAD_ID = "thread-syn-001"
TRACKED = (TrackedSentThread(lead_id="SYN-001", thread_id=THREAD_ID),)

OUTBOUND = {
    "from": f"Owner <{OWNER}>",
    "subject": "Quick website preview for Example Clinic",
    "body": (
        "Hello,\n\nI made a preview.\n\n"
        "Reply 'remove' and I'll delete the preview and won't follow up."
    ),
    "thread_id": THREAD_ID,
    "message_id": "msg-out-1",
}


@pytest.fixture
def tracker() -> OutreachTracker:
    store = OutreachTracker()
    store.record_lead(**SYNTHETIC_LEAD)
    store.attach_draft("SYN-001", "primary", "draft-primary-syn-001")
    store.record_sent_at("SYN-001", SENT_AT, explicit_approval=True)
    store.schedule_follow_up("SYN-001", FOLLOW_UP_DUE)
    return store


def _lead_snapshot(tracker: OutreachTracker) -> tuple:
    lead = tracker.get_lead("SYN-001")
    return (
        lead.follow_up_status,
        lead.suppression_reason,
        lead.replied,
        lead.opted_out,
        lead.payment_verified,
        lead.sent_at,
        lead.follow_up_due_date,
    )


def test_outbound_only_thread_is_not_a_reply(tracker: OutreachTracker) -> None:
    before = _lead_snapshot(tracker)
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND]},
        owner_email=OWNER,
        apply_suppression=True,
    )
    inspection = result.threads[0]
    lead = tracker.get_lead("SYN-001")

    assert result.replies_detected == 0
    assert result.opt_outs_detected == 0
    assert result.suppressions_applied == 0
    assert result.mutations == 0
    assert inspection.classification == CLASSIFICATION_NONE
    assert inspection.inbound_reply_detected is False
    assert inspection.opt_out_detected is False
    assert inspection.ignored_owner_message_count == 1
    assert inspection.inbound_message_count == 0
    assert lead.replied is False
    assert lead.opted_out is False
    assert lead.follow_up_status == "scheduled"
    assert lead.suppression_reason is None
    assert _lead_snapshot(tracker) == before
    assert tracker.scheduled_follow_ups()[0].lead_id == "SYN-001"


def test_inbound_general_reply_suppresses_via_record_reply(
    tracker: OutreachTracker,
) -> None:
    inbound = {
        "from_address": "office@example.test",
        "subject": "Re: Quick website preview for Example Clinic",
        "body": "Thanks for sending this. We will take a look this week.",
        "thread_id": THREAD_ID,
    }
    result = monitor_replies(
        tracker,
        [{"lead_id": "SYN-001", "gmail_thread_id": THREAD_ID}],
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=True,
    )
    inspection = result.threads[0]
    lead = tracker.get_lead("SYN-001")

    assert inspection.inbound_reply_detected is True
    assert inspection.opt_out_detected is False
    assert inspection.classification == CLASSIFICATION_REPLY
    assert inspection.suppression_applied is True
    assert inspection.matched_opt_out_phrase is None
    assert result.replies_detected == 1
    assert result.opt_outs_detected == 0
    assert result.suppressions_applied == 1
    assert lead.replied is True
    assert lead.opted_out is False
    assert lead.follow_up_status == "suppressed"
    assert lead.suppression_reason == "reply"
    assert tracker.scheduled_follow_ups() == ()


def test_inbound_remove_opt_out_suppresses_via_record_opt_out(
    tracker: OutreachTracker,
) -> None:
    inbound = {
        "from": "Office Manager <office@example.test>",
        "subject": "Re: Quick website preview for Example Clinic",
        "body": "Please REMOVE us and delete the preview.",
        "thread_id": THREAD_ID,
    }
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=True,
    )
    inspection = result.threads[0]
    lead = tracker.get_lead("SYN-001")

    assert inspection.inbound_reply_detected is True
    assert inspection.opt_out_detected is True
    assert inspection.classification == CLASSIFICATION_OPT_OUT
    assert inspection.matched_opt_out_phrase == "remove"
    assert inspection.suppression_applied is True
    assert result.opt_outs_detected == 1
    assert lead.opted_out is True
    assert lead.follow_up_status == "suppressed"
    assert lead.suppression_reason == "opt_out"
    assert tracker.scheduled_follow_ups() == ()


@pytest.mark.parametrize(
    "body,phrase",
    [
        ("UNSUBSCRIBE", "unsubscribe"),
        ("Please opt out of these emails.", "opt out"),
        ("This is an opt-out request.", "opt-out"),
        ("Stop emailing this office.", "stop emailing"),
        ("Do not contact us again.", "do not contact"),
        ("Please delete the preview.", "delete the preview"),
    ],
)
def test_opt_out_phrases_are_classified_separately(
    tracker: OutreachTracker, body: str, phrase: str
) -> None:
    inbound = {"from": "office@example.test", "body": body}
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=True,
    )
    lead = tracker.get_lead("SYN-001")
    assert result.threads[0].classification == CLASSIFICATION_OPT_OUT
    assert result.threads[0].matched_opt_out_phrase == phrase
    assert lead.opted_out is True
    assert lead.suppression_reason == "opt_out"
    assert lead.replied is False


def test_quoted_owner_opt_out_line_does_not_reclassify_general_reply(
    tracker: OutreachTracker,
) -> None:
    inbound = {
        "from": "office@example.test",
        "body": (
            "Looks interesting, thanks.\n\n"
            "On Sat, Dec 26, 2026 at 12:32 PM Owner wrote:\n"
            "> Reply 'remove' and I'll delete the preview and won't follow up."
        ),
    }
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=True,
    )
    lead = tracker.get_lead("SYN-001")
    assert result.threads[0].classification == CLASSIFICATION_REPLY
    assert result.threads[0].opt_out_detected is False
    assert lead.replied is True
    assert lead.opted_out is False
    assert lead.suppression_reason == "reply"


def test_dry_run_detects_without_mutating_tracker(tracker: OutreachTracker) -> None:
    inbound = {
        "from": "office@example.test",
        "body": "Please remove me from this list.",
    }
    before = _lead_snapshot(tracker)
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=False,
    )
    inspection = result.threads[0]

    assert result.dry_run is True
    assert result.apply_suppression is False
    assert result.mutations == 0
    assert result.suppressions_applied == 0
    assert result.replies_detected == 1
    assert result.opt_outs_detected == 1
    assert inspection.inbound_reply_detected is True
    assert inspection.opt_out_detected is True
    assert inspection.classification == CLASSIFICATION_OPT_OUT
    assert inspection.suppression_applied is False
    assert inspection.suppression_reason is None
    assert _lead_snapshot(tracker) == before
    lead = tracker.get_lead("SYN-001")
    assert lead.follow_up_status == "scheduled"
    assert lead.replied is False
    assert lead.opted_out is False


def test_monitor_is_idempotent_on_repeat_runs(tracker: OutreachTracker) -> None:
    inbound = {
        "from": "office@example.test",
        "body": "Please unsubscribe and do not contact us.",
    }
    payloads = {THREAD_ID: [OUTBOUND, inbound]}
    first = monitor_replies(tracker, TRACKED, payloads, apply_suppression=True)
    after_first = _lead_snapshot(tracker)
    second = monitor_replies(tracker, TRACKED, payloads, apply_suppression=True)
    after_second = _lead_snapshot(tracker)
    lead = tracker.get_lead("SYN-001")

    assert first.suppressions_applied == 1
    assert second.suppressions_applied == 0
    assert second.mutations == 0
    assert second.opt_outs_detected == 1
    assert second.threads[0].classification == CLASSIFICATION_OPT_OUT
    assert second.threads[0].suppression_applied is False
    assert after_first == after_second
    assert lead.opted_out is True
    assert lead.suppression_reason == "opt_out"
    assert len(tracker.list_leads()) == 1
    assert tracker.scheduled_follow_ups() == ()


def test_pluggable_fetcher_and_reply_monitor_class(tracker: OutreachTracker) -> None:
    class FixtureFetcher:
        def fetch_thread_messages(self, thread_id: str):
            assert thread_id == THREAD_ID
            return [
                OUTBOUND,
                {
                    "sender": "office@example.test",
                    "snippet": "Interested in seeing more.",
                },
            ]

    monitor = ReplyMonitor(tracker, owner_email=OWNER, fetcher=FixtureFetcher())
    result = monitor.inspect(TRACKED, apply_suppression=True)
    lead = tracker.get_lead("SYN-001")
    assert result.threads[0].classification == CLASSIFICATION_REPLY
    assert lead.replied is True
    assert lead.suppression_reason == "reply"


def test_missing_payloads_fail_closed_without_network(tracker: OutreachTracker) -> None:
    with pytest.raises(ReplyMonitorError):
        monitor_replies(tracker, TRACKED)
    lead = tracker.get_lead("SYN-001")
    assert lead.replied is False
    assert lead.follow_up_status == "scheduled"


def test_match_opt_out_phrase_is_case_insensitive() -> None:
    assert match_opt_out_phrase("Please ReMoVe this") == "remove"
    assert match_opt_out_phrase("Thanks, we will review") is None
    assert match_opt_out_phrase("removed from the calendar") is None
