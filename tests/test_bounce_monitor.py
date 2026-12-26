from datetime import date, datetime, timezone

import pytest

from revenue_ops.outreach_tracking import OutreachTracker, SuppressedError
from revenue_ops.reply_monitor import (
    CLASSIFICATION_BOUNCE,
    CLASSIFICATION_NONE,
    CLASSIFICATION_OPT_OUT,
    CLASSIFICATION_REPLY,
    DEFAULT_OWNER_EMAIL,
    ReplyMonitor,
    TrackedSentThread,
    match_bounce_signal,
    monitor_replies,
    parse_thread_message,
)


OWNER = DEFAULT_OWNER_EMAIL
SENT_AT = datetime(2026, 12, 26, 12, 32, tzinfo=timezone.utc)
FOLLOW_UP_DUE = date(2026, 12, 31)
THREAD_ID = "thread-syn-bounce-001"
SPAM_THREAD_ID = "thread-syn-spam-bounce-001"
LEAD_EMAIL = "office@example.test"

SYNTHETIC_LEAD = {
    "lead_id": "SYN-B001",
    "business_name": "Example Clinic",
    "public_email": LEAD_EMAIL,
    "preview_url": "https://example.test/previews/example-clinic",
}

TRACKED = (TrackedSentThread(lead_id="SYN-B001", thread_id=THREAD_ID),)

OUTBOUND = {
    "from": f"Owner <{OWNER}>",
    "subject": "Quick website preview for Example Clinic",
    "body": "Hello,\n\nI made a preview.",
    "thread_id": THREAD_ID,
    "message_id": "msg-out-bounce-1",
    "to": LEAD_EMAIL,
}


@pytest.fixture
def tracker() -> OutreachTracker:
    store = OutreachTracker()
    store.record_lead(**SYNTHETIC_LEAD)
    store.attach_draft("SYN-B001", "primary", "draft-primary-syn-b001")
    store.record_sent_at("SYN-B001", SENT_AT, explicit_approval=True)
    store.schedule_follow_up("SYN-B001", FOLLOW_UP_DUE)
    return store


def _bounce_notice(**overrides):
    payload = {
        "from": "Mail Delivery Subsystem <mailer-daemon@example.test>",
        "subject": "Delivery Status Notification (Failure)",
        "body": (
            "Address not found\n"
            "Domain not found\n"
            "Final-Recipient: rfc822; office@example.test\n"
            "SMTP 5.1.2\n"
            "The original message was not delivered."
        ),
        "thread_id": SPAM_THREAD_ID,
        "message_id": "msg-bounce-1",
        "to": OWNER,
    }
    payload.update(overrides)
    return payload


def test_in_thread_mailer_daemon_is_bounce_not_reply(tracker: OutreachTracker) -> None:
    inbound = _bounce_notice(thread_id=THREAD_ID)
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=True,
    )
    inspection = result.threads[0]
    lead = tracker.get_lead("SYN-B001")

    assert inspection.classification == CLASSIFICATION_BOUNCE
    assert inspection.bounce_detected is True
    assert inspection.inbound_reply_detected is False
    assert inspection.opt_out_detected is False
    assert inspection.matched_bounce_signal == "mailer-daemon"
    assert result.bounces_detected == 1
    assert result.replies_detected == 0
    assert result.opt_outs_detected == 0
    assert lead.replied is False
    assert lead.opted_out is False
    assert lead.follow_up_status == "suppressed"
    assert lead.suppression_reason == "hard_bounce"
    assert tracker.scheduled_follow_ups() == ()
    with pytest.raises(SuppressedError):
        tracker.schedule_follow_up("SYN-B001", FOLLOW_UP_DUE)


@pytest.mark.parametrize(
    "sender,subject,body,signal",
    [
        (
            "postmaster@example.test",
            "Undelivered Mail Returned to Sender",
            "This is the mail system at host mx.example.test.",
            "postmaster",
        ),
        (
            "notices@example.test",
            "Delivery Status Notification (Failure)",
            "Address not found. Your message could not be delivered.",
            "delivery status notification",
        ),
        (
            "daemon@example.test",
            "Returned mail",
            "Domain not found. SMTP 5.1.2 recipient domain does not exist.",
            "returned mail",
        ),
        (
            "notices@example.test",
            "Mail delivery failed",
            "Relay access denied. SMTP 5.7.1 blocked by the remote server.",
            "mail delivery failed",
        ),
        (
            "notices@example.test",
            "Delivery failure",
            "The following address failed: office@example.test status 5.1.1",
            "delivery failure",
        ),
    ],
)
def test_standard_dsn_signals_are_classified_as_bounce(
    tracker: OutreachTracker, sender: str, subject: str, body: str, signal: str
) -> None:
    inbound = {
        "from": sender,
        "subject": subject,
        "body": body,
        "thread_id": THREAD_ID,
    }
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, inbound]},
        apply_suppression=True,
    )
    lead = tracker.get_lead("SYN-B001")
    assert result.threads[0].classification == CLASSIFICATION_BOUNCE
    assert result.threads[0].matched_bounce_signal == signal
    assert lead.suppression_reason == "hard_bounce"
    assert lead.replied is False


def test_spam_bounce_matches_failed_recipient_outside_sent_thread(
    tracker: OutreachTracker,
) -> None:
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND]},
        additional_messages=[_bounce_notice()],
        apply_suppression=True,
    )
    inspection = result.threads[0]
    lead = tracker.get_lead("SYN-B001")
    assert inspection.classification == CLASSIFICATION_BOUNCE
    assert inspection.bounce_detected is True
    assert result.replies_detected == 0
    assert lead.suppression_reason == "hard_bounce"
    assert tracker.scheduled_follow_ups() == ()


def test_spam_bounce_matches_referenced_message_id(tracker: OutreachTracker) -> None:
    bounce = _bounce_notice(
        body="Undelivered Mail Returned to Sender. Relay access denied.",
        in_reply_to="<msg-out-bounce-1>",
    )
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND]},
        additional_messages=[bounce],
        apply_suppression=True,
    )
    assert result.threads[0].classification == CLASSIFICATION_BOUNCE
    assert tracker.get_lead("SYN-B001").suppression_reason == "hard_bounce"


def test_unrelated_spam_bounce_does_not_suppress_other_lead(
    tracker: OutreachTracker,
) -> None:
    tracker.record_lead(
        lead_id="SYN-B002",
        business_name="Second Clinic",
        public_email="desk@second.example.test",
        preview_url="https://example.test/previews/second-clinic",
    )
    tracker.attach_draft("SYN-B002", "primary", "draft-primary-syn-b002")
    tracker.record_sent_at("SYN-B002", SENT_AT, explicit_approval=True)
    tracker.schedule_follow_up("SYN-B002", FOLLOW_UP_DUE)
    tracked = (
        TrackedSentThread(lead_id="SYN-B001", thread_id=THREAD_ID),
        TrackedSentThread(lead_id="SYN-B002", thread_id="thread-syn-bounce-002"),
    )
    outbound_two = dict(OUTBOUND, thread_id="thread-syn-bounce-002", message_id="msg-out-bounce-2")
    result = monitor_replies(
        tracker,
        tracked,
        {
            THREAD_ID: [OUTBOUND],
            "thread-syn-bounce-002": [outbound_two],
        },
        additional_messages=[_bounce_notice()],
        apply_suppression=True,
    )
    by_lead = {item.lead_id: item for item in result.threads}
    assert by_lead["SYN-B001"].classification == CLASSIFICATION_BOUNCE
    assert by_lead["SYN-B002"].classification == CLASSIFICATION_NONE
    assert tracker.get_lead("SYN-B001").suppression_reason == "hard_bounce"
    assert tracker.get_lead("SYN-B002").suppression_reason is None
    assert tracker.get_lead("SYN-B002").follow_up_status == "scheduled"


def test_dry_run_detects_bounce_without_mutating_tracker(tracker: OutreachTracker) -> None:
    before = tracker.get_lead("SYN-B001")
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND]},
        additional_messages=[_bounce_notice()],
        apply_suppression=False,
    )
    lead = tracker.get_lead("SYN-B001")
    inspection = result.threads[0]
    assert result.dry_run is True
    assert result.mutations == 0
    assert result.suppressions_applied == 0
    assert result.bounces_detected == 1
    assert inspection.classification == CLASSIFICATION_BOUNCE
    assert inspection.suppression_applied is False
    assert inspection.suppression_reason is None
    assert lead.follow_up_status == before.follow_up_status == "scheduled"
    assert lead.suppression_reason is None
    assert lead.replied is False


def test_bounce_suppression_is_idempotent(tracker: OutreachTracker) -> None:
    payloads = {THREAD_ID: [OUTBOUND]}
    extras = [_bounce_notice()]
    first = monitor_replies(
        tracker, TRACKED, payloads, additional_messages=extras, apply_suppression=True
    )
    second = monitor_replies(
        tracker, TRACKED, payloads, additional_messages=extras, apply_suppression=True
    )
    assert first.suppressions_applied == 1
    assert second.suppressions_applied == 0
    assert second.mutations == 0
    assert tracker.get_lead("SYN-B001").suppression_reason == "hard_bounce"


def test_human_reply_and_opt_out_remain_distinct_from_bounce(
    tracker: OutreachTracker,
) -> None:
    reply = {
        "from": LEAD_EMAIL,
        "subject": "Re: Quick website preview for Example Clinic",
        "body": "Thanks, we will review this week.",
    }
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, reply]},
        apply_suppression=True,
    )
    assert result.threads[0].classification == CLASSIFICATION_REPLY
    assert result.threads[0].bounce_detected is False
    assert tracker.get_lead("SYN-B001").suppression_reason == "reply"

    tracker.record_lead(
        lead_id="SYN-B003",
        business_name="Third Clinic",
        public_email="hello@third.example.test",
        preview_url="https://example.test/previews/third-clinic",
    )
    tracker.attach_draft("SYN-B003", "primary", "draft-primary-syn-b003")
    tracker.record_sent_at("SYN-B003", SENT_AT, explicit_approval=True)
    opt_out = {
        "from": "hello@third.example.test",
        "body": "Please unsubscribe.",
    }
    outbound = dict(OUTBOUND, thread_id="thread-syn-bounce-003")
    opt_result = monitor_replies(
        tracker,
        (TrackedSentThread(lead_id="SYN-B003", thread_id="thread-syn-bounce-003"),),
        {"thread-syn-bounce-003": [outbound, opt_out]},
        apply_suppression=True,
    )
    assert opt_result.threads[0].classification == CLASSIFICATION_OPT_OUT
    assert tracker.get_lead("SYN-B003").suppression_reason == "opt_out"


def test_out_of_office_is_not_classified_as_bounce(tracker: OutreachTracker) -> None:
    ooo = {
        "from": LEAD_EMAIL,
        "subject": "Out of office",
        "body": "I am away until Monday and will reply then.",
    }
    result = monitor_replies(
        tracker,
        TRACKED,
        {THREAD_ID: [OUTBOUND, ooo]},
        apply_suppression=False,
    )
    assert result.threads[0].classification == CLASSIFICATION_REPLY
    assert result.threads[0].bounce_detected is False
    assert tracker.get_lead("SYN-B001").follow_up_status == "scheduled"


def test_reply_monitor_inspect_accepts_additional_bounce_messages(
    tracker: OutreachTracker,
) -> None:
    monitor = ReplyMonitor(tracker, owner_email=OWNER)
    result = monitor.inspect(
        TRACKED,
        {THREAD_ID: [OUTBOUND]},
        additional_messages=[_bounce_notice()],
        apply_suppression=True,
    )
    assert result.threads[0].classification == CLASSIFICATION_BOUNCE
    assert tracker.get_lead("SYN-B001").suppression_reason == "hard_bounce"


def test_match_bounce_signal_detects_enhanced_status_codes() -> None:
    message = parse_thread_message(
        {
            "from": "notices@example.test",
            "subject": "SMTP delivery failed",
            "body": "Remote server said 5.7.1 relay access denied.",
        }
    )
    assert match_bounce_signal(message) in {"relay access denied", "5.7.1"}
