"""Invoice records and a fail-closed paid-state guard.

Aligned with invoices/payments in 0001_initial_schema.sql:
- invoice status values match the schema CHECK constraint
- payment rails match payments.provider
- paid requires verified provider evidence; a caller-supplied paid flag is ignored
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


INVOICE_STATUSES = (
    "draft",
    "issued",
    "partially_paid",
    "paid",
    "overdue",
    "void",
    "refunded",
)
PAYMENT_RAILS = ("wise", "skydo", "upi_neft", "stripe", "paypal", "other")
ALLOWED_TRANSITIONS = {
    "draft": frozenset({"issued", "void"}),
    "issued": frozenset({"paid", "overdue", "void", "partially_paid"}),
    "overdue": frozenset({"paid", "void", "partially_paid"}),
    "partially_paid": frozenset({"paid", "overdue", "void"}),
    "paid": frozenset({"refunded"}),
    "void": frozenset(),
    "refunded": frozenset(),
}


class InvoiceError(ValueError):
    """Base error for invoice-record operations."""


class UnverifiedPaymentError(InvoiceError):
    """Raised when a paid transition lacks verified payment evidence."""


class InvoiceConflictError(InvoiceError):
    """Raised when an invoice_number is reused with conflicting data."""


class InvoiceNotFoundError(InvoiceError):
    """Raised when an invoice_number is unknown."""


@dataclass(frozen=True)
class VerifiedPaymentEvidence:
    payment_rail: str
    reference_id: str
    verified_at: datetime
    verified_amount: Decimal
    currency: str

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any] | None) -> "VerifiedPaymentEvidence":
        if not isinstance(raw, Mapping):
            raise UnverifiedPaymentError(
                "paid transition requires verified payment evidence"
            )
        missing = [
            field
            for field in (
                "payment_rail",
                "reference_id",
                "verified_at",
                "verified_amount",
                "currency",
            )
            if field not in raw or raw[field] in (None, "")
        ]
        if missing:
            raise UnverifiedPaymentError(
                "verified payment evidence missing: " + ", ".join(missing)
            )
        rail = str(raw["payment_rail"]).strip()
        if rail not in PAYMENT_RAILS:
            raise UnverifiedPaymentError(f"unsupported payment rail: {rail}")
        reference_id = str(raw["reference_id"]).strip()
        if not reference_id:
            raise UnverifiedPaymentError("reference_id is required")
        verified_at = raw["verified_at"]
        if not isinstance(verified_at, datetime):
            raise UnverifiedPaymentError("verified_at must be a datetime")
        if verified_at.tzinfo is None:
            verified_at = verified_at.replace(tzinfo=timezone.utc)
        else:
            verified_at = verified_at.astimezone(timezone.utc)
        try:
            amount = Decimal(str(raw["verified_amount"]))
        except (InvalidOperation, ValueError) as exc:
            raise UnverifiedPaymentError("verified_amount must be a decimal amount") from exc
        if amount <= 0:
            raise UnverifiedPaymentError("verified_amount must be greater than zero")
        currency = str(raw["currency"]).strip().upper()
        if len(currency) != 3:
            raise UnverifiedPaymentError("currency must be a 3-letter code")
        return cls(
            payment_rail=rail,
            reference_id=reference_id,
            verified_at=verified_at,
            verified_amount=amount,
            currency=currency,
        )


@dataclass(frozen=True)
class InvoiceRecord:
    invoice_number: str
    lead_id: str | None
    business_name: str
    amount_due: Decimal
    currency: str
    status: str = "draft"
    pricing_tier: int | None = None
    pricing_rule_version: str | None = None
    issued_at: datetime | None = None
    due_at: datetime | None = None
    payment_evidence: VerifiedPaymentEvidence | None = None


def _require_text(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvoiceError(f"{field_name} is required")
    return value.strip()


def _as_amount(value: Decimal | int | str) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvoiceError("amount_due must be a decimal amount") from exc
    if amount < 0:
        raise InvoiceError("amount_due must be >= 0")
    return amount


class InvoiceLedger:
    """In-memory invoice records with explicit, evidence-gated transitions."""

    def __init__(self) -> None:
        self._invoices: dict[str, InvoiceRecord] = {}

    def create_invoice(
        self,
        invoice_number: str,
        business_name: str,
        amount_due: Decimal | int | str,
        currency: str,
        *,
        lead_id: str | None = None,
        pricing_tier: int | None = None,
        pricing_rule_version: str | None = None,
        due_at: datetime | None = None,
    ) -> InvoiceRecord:
        invoice_number = _require_text(invoice_number, "invoice_number")
        currency = _require_text(currency, "currency").upper()
        if len(currency) != 3:
            raise InvoiceError("currency must be a 3-letter code")
        incoming = InvoiceRecord(
            invoice_number=invoice_number,
            lead_id=lead_id.strip() if isinstance(lead_id, str) and lead_id.strip() else None,
            business_name=_require_text(business_name, "business_name"),
            amount_due=_as_amount(amount_due),
            currency=currency,
            pricing_tier=pricing_tier,
            pricing_rule_version=pricing_rule_version,
            due_at=due_at,
        )
        existing = self._invoices.get(invoice_number)
        if existing is None:
            self._invoices[invoice_number] = incoming
            return incoming
        if (
            existing.lead_id == incoming.lead_id
            and existing.business_name == incoming.business_name
            and existing.amount_due == incoming.amount_due
            and existing.currency == incoming.currency
            and existing.pricing_tier == incoming.pricing_tier
            and existing.pricing_rule_version == incoming.pricing_rule_version
        ):
            return existing
        raise InvoiceConflictError(
            f"invoice_number {invoice_number} already exists with different fields"
        )

    def transition(
        self,
        invoice_number: str,
        new_status: str,
        *,
        evidence: VerifiedPaymentEvidence | Mapping[str, Any] | None = None,
        paid: bool | None = None,
        issued_at: datetime | None = None,
    ) -> InvoiceRecord:
        invoice = self.get(invoice_number)
        new_status = _require_text(new_status, "new_status")
        if new_status not in INVOICE_STATUSES:
            raise InvoiceError(f"unknown invoice status: {new_status}")
        if paid is True and new_status != "paid":
            raise UnverifiedPaymentError(
                "paid flag cannot mark an invoice paid; use a verified paid transition"
            )
        if new_status == invoice.status:
            if new_status == "paid":
                self._require_paid_evidence(invoice, evidence)
            return invoice
        allowed = ALLOWED_TRANSITIONS[invoice.status]
        if new_status not in allowed:
            raise InvoiceError(
                f"cannot transition invoice {invoice.invoice_number} "
                f"from {invoice.status} to {new_status}"
            )
        if new_status == "paid":
            verified = self._require_paid_evidence(invoice, evidence)
            updated = replace(
                invoice,
                status="paid",
                payment_evidence=verified,
            )
            self._invoices[invoice.invoice_number] = updated
            return updated
        if new_status == "partially_paid":
            verified = self._require_partial_evidence(invoice, evidence)
            updated = replace(
                invoice,
                status="partially_paid",
                payment_evidence=verified,
            )
            self._invoices[invoice.invoice_number] = updated
            return updated
        updates: dict[str, Any] = {"status": new_status}
        if new_status == "issued":
            stamp = issued_at or datetime.now(timezone.utc)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            updates["issued_at"] = stamp
        updated = replace(invoice, **updates)
        self._invoices[invoice.invoice_number] = updated
        return updated

    def mark_paid(
        self,
        invoice_number: str,
        evidence: VerifiedPaymentEvidence | Mapping[str, Any] | None = None,
    ) -> InvoiceRecord:
        return self.transition(invoice_number, "paid", evidence=evidence)

    def get(self, invoice_number: str) -> InvoiceRecord:
        invoice_number = _require_text(invoice_number, "invoice_number")
        try:
            return self._invoices[invoice_number]
        except KeyError as exc:
            raise InvoiceNotFoundError(f"unknown invoice_number {invoice_number}") from exc

    def _coerce_evidence(
        self,
        evidence: VerifiedPaymentEvidence | Mapping[str, Any] | None,
    ) -> VerifiedPaymentEvidence:
        if isinstance(evidence, VerifiedPaymentEvidence):
            return VerifiedPaymentEvidence.from_mapping(
                {
                    "payment_rail": evidence.payment_rail,
                    "reference_id": evidence.reference_id,
                    "verified_at": evidence.verified_at,
                    "verified_amount": evidence.verified_amount,
                    "currency": evidence.currency,
                }
            )
        return VerifiedPaymentEvidence.from_mapping(evidence)

    def _require_paid_evidence(
        self,
        invoice: InvoiceRecord,
        evidence: VerifiedPaymentEvidence | Mapping[str, Any] | None,
    ) -> VerifiedPaymentEvidence:
        verified = self._coerce_evidence(evidence)
        if verified.currency != invoice.currency:
            raise UnverifiedPaymentError("verified currency does not match invoice currency")
        if verified.verified_amount < invoice.amount_due:
            raise UnverifiedPaymentError(
                "verified_amount is below amount_due; invoice cannot be marked paid"
            )
        return verified

    def _require_partial_evidence(
        self,
        invoice: InvoiceRecord,
        evidence: VerifiedPaymentEvidence | Mapping[str, Any] | None,
    ) -> VerifiedPaymentEvidence:
        verified = self._coerce_evidence(evidence)
        if verified.currency != invoice.currency:
            raise UnverifiedPaymentError("verified currency does not match invoice currency")
        if verified.verified_amount >= invoice.amount_due:
            raise InvoiceError(
                "verified_amount covers amount_due; transition to paid instead"
            )
        return verified
