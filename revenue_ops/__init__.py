"""Lean Toscanini revenue-ops application modules.

These modules track outreach, replies/opt-outs/bounces, MX qualification,
and invoice state in memory. They perform no email sends, payment
collection, or other external side effects. Primary outreach stays
draft-only unless an owner-approval send gate records a human-approved
timestamp. The reply monitor is on-demand and draft-only.
"""

from revenue_ops.invoice_records import (
    InvoiceLedger,
    InvoiceRecord,
    UnverifiedPaymentError,
    VerifiedPaymentEvidence,
)
from revenue_ops.mx_check import (
    MxCheckFailedError,
    MxCheckResult,
    check_email_mx,
    qualify_lead_email,
)
from revenue_ops.outreach_tracking import (
    DraftOnlyError,
    LeadRecord,
    OutreachTracker,
)
from revenue_ops.reply_monitor import (
    ReplyMonitor,
    ReplyMonitorError,
    ReplyMonitorResult,
    ThreadInspection,
    ThreadMessage,
    TrackedSentThread,
    monitor_replies,
)
from revenue_ops.send_gate import (
    ApproveSendGate,
    ConfirmationRequiredError,
    DuplicateSendError,
    MissingPrimaryDraftError,
    SendGateError,
    execute_approved_primary_send,
    lead_is_suppressed,
    qualify_and_attach_draft,
    qualify_lead_for_drafting,
)

__all__ = [
    "ApproveSendGate",
    "ConfirmationRequiredError",
    "DraftOnlyError",
    "DuplicateSendError",
    "InvoiceLedger",
    "InvoiceRecord",
    "LeadRecord",
    "MissingPrimaryDraftError",
    "MxCheckFailedError",
    "MxCheckResult",
    "OutreachTracker",
    "ReplyMonitor",
    "ReplyMonitorError",
    "ReplyMonitorResult",
    "SendGateError",
    "ThreadInspection",
    "ThreadMessage",
    "TrackedSentThread",
    "UnverifiedPaymentError",
    "VerifiedPaymentEvidence",
    "check_email_mx",
    "execute_approved_primary_send",
    "lead_is_suppressed",
    "monitor_replies",
    "qualify_and_attach_draft",
    "qualify_lead_email",
    "qualify_lead_for_drafting",
]
