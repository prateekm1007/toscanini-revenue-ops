"""Draft-only, on-demand reply, opt-out, and bounce monitor.

Inspects tracked sent threads using caller-supplied message payloads or a
pluggable fetcher. Bounce notices filed outside the original thread (for
example in Spam) can be matched by recipient address or referenced message
ID. Never sends email and never modifies Gmail, Sheets, or invoices. Safe
to run on demand or inside a paused routine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Protocol, Sequence

from revenue_ops.outreach_tracking import (
    LeadRecord,
    OutreachError,
    OutreachTracker,
)
from revenue_ops.send_gate import lead_is_suppressed


DEFAULT_OWNER_EMAIL = "prateekm1@gmail.com"

OPT_OUT_PHRASES = (
    "remove",
    "unsubscribe",
    "opt out",
    "opt-out",
    "optout",
    "stop emailing",
    "do not contact",
    "don't contact",
    "do not email",
    "don't email",
    "delete the preview",
)

CLASSIFICATION_NONE = "none"
CLASSIFICATION_REPLY = "reply"
CLASSIFICATION_OPT_OUT = "opt_out"
CLASSIFICATION_BOUNCE = "bounce"

BOUNCE_SENDER_MARKERS = (
    "mailer-daemon",
    "mailerdaemon",
    "mail-daemon",
    "postmaster",
)

BOUNCE_NOTICE_PHRASES = (
    "delivery status notification",
    "undelivered mail returned to sender",
    "mail delivery failed",
    "delivery failure",
    "returned mail",
    "failure notice",
    "address not found",
    "domain not found",
    "relay access denied",
    "recipient address rejected",
    "user unknown",
    "mailbox unavailable",
    "recipient domain does not exist",
)

HARD_BOUNCE_STATUS_CODES = ("5.1.1", "5.1.2", "5.7.1")

_EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.IGNORECASE)
_QUOTE_HEADER_RE = re.compile(
    r"^(on .+ wrote:|-+ ?original message ?-+|from:\s.+)$",
    re.IGNORECASE,
)
_ENHANCED_STATUS_RE = re.compile(r"\b([245]\.\d{1,3}\.\d{1,3})\b")
_MESSAGE_ID_RE = re.compile(r"<[^>]+>|[A-Z0-9._%+\-]+@[A-Z0-9.\-]+", re.IGNORECASE)
_FAILED_RECIPIENT_HEADER_RE = re.compile(
    r"(?:final-recipient|original-recipient|x-failed-recipients)\s*:\s*(?:rfc822\s*;\s*)?([^\s;]+)",
    re.IGNORECASE,
)


class ReplyMonitorError(OutreachError):
    """Base error for reply-monitor operations."""


class ThreadMessageFetcher(Protocol):
    """Pluggable, side-effect-free source of thread message payloads."""

    def fetch_thread_messages(self, thread_id: str) -> Sequence[Mapping[str, object] | "ThreadMessage"]:
        """Return message payloads for one tracked thread."""


ThreadFetcher = (
    ThreadMessageFetcher
    | Callable[[str], Sequence[Mapping[str, object] | "ThreadMessage"]]
)


@dataclass(frozen=True)
class TrackedSentThread:
    lead_id: str
    thread_id: str


@dataclass(frozen=True)
class ThreadMessage:
    from_address: str
    body: str
    subject: str = ""
    message_id: str | None = None
    thread_id: str | None = None
    to_addresses: tuple[str, ...] = ()
    in_reply_to: str | None = None
    references: tuple[str, ...] = ()
    failed_recipients: tuple[str, ...] = ()


@dataclass(frozen=True)
class ThreadInspection:
    lead_id: str
    thread_id: str
    inbound_reply_detected: bool
    opt_out_detected: bool
    classification: str
    suppression_applied: bool
    suppression_reason: str | None
    inbound_message_count: int
    ignored_owner_message_count: int
    matched_opt_out_phrase: str | None = None
    bounce_detected: bool = False
    matched_bounce_signal: str | None = None


@dataclass(frozen=True)
class ReplyMonitorResult:
    apply_suppression: bool
    dry_run: bool
    owner_email: str
    threads: tuple[ThreadInspection, ...]
    replies_detected: int
    opt_outs_detected: int
    suppressions_applied: int
    mutations: int
    bounces_detected: int = 0

    @property
    def inspection_only(self) -> bool:
        return self.dry_run


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReplyMonitorError(f"{field_name} is required")
    return value.strip()


def normalize_email(value: object) -> str:
    """Extract and lowercase an email address from a raw From header or address."""
    text = _require_text(value, "from_address")
    match = _EMAIL_RE.search(text)
    if match is None:
        raise ReplyMonitorError(f"from_address is not a valid email: {text}")
    return match.group(0).lower()


def _optional_text(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        return str(value)
    return value


def _optional_id(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _split_ids(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        items = [_optional_id(item) for item in value]
        return tuple(item for item in items if item)
    text = _optional_text(value).strip()
    if not text:
        return ()
    found = [match.group(0).strip("<>") for match in _MESSAGE_ID_RE.finditer(text)]
    if found:
        return tuple(found)
    return (text.strip("<>"),)


def _extract_emails(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        found: list[str] = []
        for item in value:
            found.extend(_extract_emails(item))
        return tuple(dict.fromkeys(found))
    text = _optional_text(value)
    return tuple(dict.fromkeys(match.group(0).lower() for match in _EMAIL_RE.finditer(text)))


def parse_thread_message(raw: Mapping[str, object] | ThreadMessage) -> ThreadMessage:
    if isinstance(raw, ThreadMessage):
        return ThreadMessage(
            from_address=normalize_email(raw.from_address),
            body=_optional_text(raw.body),
            subject=_optional_text(raw.subject),
            message_id=_optional_id(raw.message_id),
            thread_id=_optional_id(raw.thread_id),
            to_addresses=tuple(normalize_email(item) for item in raw.to_addresses),
            in_reply_to=_optional_id(raw.in_reply_to),
            references=tuple(item.strip("<>") for item in raw.references if item),
            failed_recipients=tuple(normalize_email(item) for item in raw.failed_recipients),
        )
    if not isinstance(raw, Mapping):
        raise ReplyMonitorError("thread message must be a mapping or ThreadMessage")

    sender = (
        raw.get("from_address")
        or raw.get("from")
        or raw.get("sender")
        or raw.get("from_email")
    )
    body = raw.get("body")
    if body in (None, ""):
        body = raw.get("text") or raw.get("snippet") or raw.get("plain_text") or ""
    subject = raw.get("subject") or ""
    message_id = raw.get("message_id") or raw.get("id")
    thread_id = raw.get("thread_id")
    to_addresses = _extract_emails(
        raw.get("to_addresses")
        or raw.get("to")
        or raw.get("recipient")
        or raw.get("recipients")
        or raw.get("to_email")
    )
    failed_recipients = _extract_emails(
        raw.get("failed_recipients")
        or raw.get("failed_recipient")
        or raw.get("x_failed_recipients")
        or raw.get("final_recipient")
    )
    body_text = _optional_text(body)
    if not failed_recipients:
        failed_recipients = tuple(
            dict.fromkeys(
                match.group(1).strip("<>").lower()
                for match in _FAILED_RECIPIENT_HEADER_RE.finditer(body_text)
                if "@" in match.group(1)
            )
        )
    in_reply_to = _optional_id(raw.get("in_reply_to") or raw.get("in-reply-to"))
    references = _split_ids(raw.get("references") or raw.get("referenced_message_ids"))
    original_id = _optional_id(
        raw.get("original_message_id") or raw.get("referenced_message_id")
    )
    if original_id and original_id not in references:
        references = references + (original_id.strip("<>"),)
    return ThreadMessage(
        from_address=normalize_email(sender),
        body=body_text,
        subject=_optional_text(subject),
        message_id=message_id.strip() if isinstance(message_id, str) and message_id.strip() else None,
        thread_id=thread_id.strip() if isinstance(thread_id, str) and thread_id.strip() else None,
        to_addresses=to_addresses,
        in_reply_to=in_reply_to.strip("<>") if in_reply_to else None,
        references=tuple(item.strip("<>") for item in references),
        failed_recipients=failed_recipients,
    )


def parse_tracked_thread(raw: Mapping[str, object] | TrackedSentThread) -> TrackedSentThread:
    if isinstance(raw, TrackedSentThread):
        return TrackedSentThread(
            lead_id=_require_text(raw.lead_id, "lead_id"),
            thread_id=_require_text(raw.thread_id, "thread_id"),
        )
    if not isinstance(raw, Mapping):
        raise ReplyMonitorError("tracked sent thread must be a mapping or TrackedSentThread")
    thread_id = raw.get("thread_id") or raw.get("gmail_thread_id")
    return TrackedSentThread(
        lead_id=_require_text(raw.get("lead_id"), "lead_id"),
        thread_id=_require_text(thread_id, "thread_id"),
    )


def visible_reply_text(body: str, subject: str = "") -> str:
    """Return inbound text with quoted original-message lines removed."""
    kept: list[str] = []
    for line in (body or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if _QUOTE_HEADER_RE.match(stripped):
            break
        kept.append(line)
    visible_body = "\n".join(kept).strip()
    subject_text = (subject or "").strip()
    if subject_text and visible_body:
        return f"{subject_text}\n{visible_body}"
    return subject_text or visible_body


def match_opt_out_phrase(text: str) -> str | None:
    """Return the first matching opt-out phrase, case-insensitive, else None."""
    haystack = (text or "").lower()
    if not haystack:
        return None
    for phrase in OPT_OUT_PHRASES:
        if phrase in {"remove", "unsubscribe", "optout"}:
            if re.search(rf"\b{re.escape(phrase)}\b", haystack):
                return phrase
            continue
        if phrase in haystack:
            return phrase
    return None


def is_opt_out_text(text: str) -> bool:
    return match_opt_out_phrase(text) is not None


def _sender_local_part(address: str) -> str:
    return (address or "").split("@", 1)[0].lower()


def match_bounce_signal(message: ThreadMessage) -> str | None:
    """Return the first bounce/DSN signal, or None when the message is not a bounce."""
    local = _sender_local_part(message.from_address)
    for marker in BOUNCE_SENDER_MARKERS:
        if marker in local:
            return marker

    haystack = visible_reply_text(message.body, message.subject).lower()
    if not haystack:
        haystack = f"{message.subject}\n{message.body}".lower()

    for phrase in BOUNCE_NOTICE_PHRASES:
        if phrase in haystack:
            return phrase

    statuses = tuple(_ENHANCED_STATUS_RE.findall(haystack))
    for code in HARD_BOUNCE_STATUS_CODES:
        if code in statuses or code in haystack:
            if any(
                token in haystack
                for token in (
                    "smtp",
                    "dsn",
                    "delivery",
                    "undeliver",
                    "bounce",
                    "failed",
                    "rejected",
                    "blocked",
                )
            ):
                return code
    return None


def is_bounce_message(message: ThreadMessage) -> bool:
    return match_bounce_signal(message) is not None


def is_owner_message(message: ThreadMessage, owner_email: str) -> bool:
    return message.from_address == normalize_email(owner_email)


def _normalize_message_id(value: str | None) -> str | None:
    if not value:
        return None
    return value.strip().strip("<>").lower()


def bounce_matches_lead(
    message: ThreadMessage,
    lead: LeadRecord,
    tracked_thread_id: str,
    tracked_message_ids: Sequence[str],
) -> bool:
    """Match a bounce notice to a tracked lead, including separate Spam threads."""
    if not is_bounce_message(message):
        return False
    lead_email = lead.public_email.lower()
    candidate_emails = set(message.failed_recipients) | set(message.to_addresses)
    candidate_emails.update(_extract_emails(message.body))
    candidate_emails.update(_extract_emails(message.subject))
    if lead_email in candidate_emails:
        return True

    referenced = {
        item
        for item in (
            _normalize_message_id(message.in_reply_to),
            *(_normalize_message_id(ref) for ref in message.references),
        )
        if item
    }
    tracked_ids = {
        item
        for item in (_normalize_message_id(value) for value in tracked_message_ids)
        if item
    }
    if referenced & tracked_ids:
        return True
    if message.thread_id and message.thread_id == tracked_thread_id:
        return True
    return False


def _load_messages(
    thread_id: str,
    messages_by_thread: Mapping[str, Sequence[Mapping[str, object] | ThreadMessage]] | None,
    fetcher: ThreadFetcher | None,
) -> tuple[ThreadMessage, ...]:
    raw_messages: Sequence[Mapping[str, object] | ThreadMessage] | None = None
    if messages_by_thread is not None and thread_id in messages_by_thread:
        raw_messages = messages_by_thread[thread_id]
    elif fetcher is not None:
        if hasattr(fetcher, "fetch_thread_messages"):
            raw_messages = fetcher.fetch_thread_messages(thread_id)  # type: ignore[union-attr]
        elif callable(fetcher):
            raw_messages = fetcher(thread_id)
        else:
            raise ReplyMonitorError("fetcher must be callable or implement fetch_thread_messages")
    if raw_messages is None:
        raise ReplyMonitorError(f"no message payloads supplied for thread_id {thread_id}")
    return tuple(parse_thread_message(item) for item in raw_messages)


def _parse_additional_messages(
    additional_messages: Sequence[Mapping[str, object] | ThreadMessage] | None,
) -> tuple[ThreadMessage, ...]:
    if not additional_messages:
        return ()
    return tuple(parse_thread_message(item) for item in additional_messages)


def _classify_thread(
    messages: Sequence[ThreadMessage],
    owner_email: str,
) -> tuple[str, int, int, str | None, str | None]:
    inbound_count = 0
    ignored_owner = 0
    matched_phrase: str | None = None
    matched_bounce: str | None = None
    human_inbound = 0
    for message in messages:
        if is_owner_message(message, owner_email):
            ignored_owner += 1
            continue
        inbound_count += 1
        bounce_signal = match_bounce_signal(message)
        if bounce_signal is not None:
            if matched_bounce is None:
                matched_bounce = bounce_signal
            continue
        human_inbound += 1
        phrase = match_opt_out_phrase(visible_reply_text(message.body, message.subject))
        if phrase is not None and matched_phrase is None:
            matched_phrase = phrase
    if inbound_count == 0:
        return CLASSIFICATION_NONE, inbound_count, ignored_owner, None, None
    if matched_bounce is not None and human_inbound == 0:
        return CLASSIFICATION_BOUNCE, inbound_count, ignored_owner, None, matched_bounce
    if matched_phrase is not None:
        return CLASSIFICATION_OPT_OUT, inbound_count, ignored_owner, matched_phrase, matched_bounce
    if human_inbound > 0:
        return CLASSIFICATION_REPLY, inbound_count, ignored_owner, None, matched_bounce
    if matched_bounce is not None:
        return CLASSIFICATION_BOUNCE, inbound_count, ignored_owner, None, matched_bounce
    return CLASSIFICATION_NONE, inbound_count, ignored_owner, None, None


def _already_recorded(lead: LeadRecord, classification: str) -> bool:
    if classification == CLASSIFICATION_OPT_OUT:
        return lead.opted_out and lead.suppression_reason == "opt_out"
    if classification == CLASSIFICATION_BOUNCE:
        return lead.suppression_reason in {"bounce", "hard_bounce"} or (
            lead.follow_up_status == "suppressed" and lead.opted_out
        )
    if classification == CLASSIFICATION_REPLY:
        if lead.opted_out or lead.payment_verified:
            return True
        if lead.suppression_reason in {"bounce", "hard_bounce"}:
            return True
        return lead.replied and lead.suppression_reason == "reply"
    return True


def _apply_classification(
    tracker: OutreachTracker,
    lead_id: str,
    classification: str,
    bounce_signal: str | None = None,
) -> tuple[LeadRecord, bool]:
    lead = tracker.get_lead(lead_id)
    if classification == CLASSIFICATION_NONE:
        return lead, False
    if _already_recorded(lead, classification):
        return lead, False
    if classification == CLASSIFICATION_OPT_OUT:
        return tracker.record_opt_out(lead_id), True
    if classification == CLASSIFICATION_BOUNCE:
        hard = True
        if bounce_signal and bounce_signal.startswith("4."):
            hard = False
        return tracker.record_bounce(lead_id, hard=hard), True
    if classification == CLASSIFICATION_REPLY:
        return tracker.record_reply(lead_id), True
    return lead, False


def monitor_replies(
    tracker: OutreachTracker,
    sent_threads: Iterable[Mapping[str, object] | TrackedSentThread],
    messages_by_thread: Mapping[str, Sequence[Mapping[str, object] | ThreadMessage]] | None = None,
    *,
    fetcher: ThreadFetcher | None = None,
    owner_email: str = DEFAULT_OWNER_EMAIL,
    apply_suppression: bool = True,
    additional_messages: Sequence[Mapping[str, object] | ThreadMessage] | None = None,
) -> ReplyMonitorResult:
    """Inspect tracked sent threads and optionally suppress replied/opted-out/bounced leads.

    ``apply_suppression=False`` is dry-run / inspection mode: the tracker is
    left untouched. ``additional_messages`` may include bounce notices filed
    outside the original thread. This function never sends email or contacts
    Gmail, Sheets, or invoice systems.
    """
    if messages_by_thread is None and fetcher is None:
        raise ReplyMonitorError(
            "messages_by_thread or a pluggable fetcher is required; "
            "the monitor performs no live network fetches"
        )
    owner = normalize_email(owner_email)
    inspections: list[ThreadInspection] = []
    suppressions_applied = 0
    extra_messages = _parse_additional_messages(additional_messages)

    for raw_thread in sent_threads:
        tracked = parse_tracked_thread(raw_thread)
        lead = tracker.get_lead(tracked.lead_id)
        messages = list(_load_messages(tracked.thread_id, messages_by_thread, fetcher))
        tracked_ids = tuple(
            message.message_id for message in messages if message.message_id
        )
        for extra in extra_messages:
            if bounce_matches_lead(extra, lead, tracked.thread_id, tracked_ids):
                messages.append(extra)
        classification, inbound_count, ignored_owner, matched_phrase, matched_bounce = (
            _classify_thread(messages, owner)
        )
        applied = False
        lead = tracker.get_lead(tracked.lead_id)
        if apply_suppression and classification != CLASSIFICATION_NONE:
            lead, applied = _apply_classification(
                tracker,
                tracked.lead_id,
                classification,
                bounce_signal=matched_bounce,
            )
            if applied:
                suppressions_applied += 1
        human_inbound = classification in {CLASSIFICATION_REPLY, CLASSIFICATION_OPT_OUT}
        inspections.append(
            ThreadInspection(
                lead_id=tracked.lead_id,
                thread_id=tracked.thread_id,
                inbound_reply_detected=human_inbound,
                opt_out_detected=classification == CLASSIFICATION_OPT_OUT,
                classification=classification,
                suppression_applied=applied,
                suppression_reason=lead.suppression_reason if lead_is_suppressed(lead) else None,
                inbound_message_count=inbound_count,
                ignored_owner_message_count=ignored_owner,
                matched_opt_out_phrase=matched_phrase,
                bounce_detected=classification == CLASSIFICATION_BOUNCE,
                matched_bounce_signal=matched_bounce,
            )
        )

    replies_detected = sum(1 for item in inspections if item.inbound_reply_detected)
    opt_outs_detected = sum(1 for item in inspections if item.opt_out_detected)
    bounces_detected = sum(1 for item in inspections if item.bounce_detected)
    return ReplyMonitorResult(
        apply_suppression=apply_suppression,
        dry_run=not apply_suppression,
        owner_email=owner,
        threads=tuple(inspections),
        replies_detected=replies_detected,
        opt_outs_detected=opt_outs_detected,
        suppressions_applied=suppressions_applied,
        mutations=suppressions_applied,
        bounces_detected=bounces_detected,
    )


class ReplyMonitor:
    """On-demand monitor bound to one tracker. Draft-only; never sends mail."""

    def __init__(
        self,
        tracker: OutreachTracker,
        *,
        owner_email: str = DEFAULT_OWNER_EMAIL,
        fetcher: ThreadFetcher | None = None,
    ) -> None:
        self.tracker = tracker
        self.owner_email = normalize_email(owner_email)
        self.fetcher = fetcher

    def inspect(
        self,
        sent_threads: Iterable[Mapping[str, object] | TrackedSentThread],
        messages_by_thread: Mapping[str, Sequence[Mapping[str, object] | ThreadMessage]] | None = None,
        *,
        apply_suppression: bool = True,
        fetcher: ThreadFetcher | None = None,
        additional_messages: Sequence[Mapping[str, object] | ThreadMessage] | None = None,
    ) -> ReplyMonitorResult:
        return monitor_replies(
            self.tracker,
            sent_threads,
            messages_by_thread,
            fetcher=self.fetcher if fetcher is None else fetcher,
            owner_email=self.owner_email,
            apply_suppression=apply_suppression,
            additional_messages=additional_messages,
        )
