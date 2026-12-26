from datetime import datetime, timezone
from decimal import Decimal

import pytest

from revenue_ops.invoice_records import (
    InvoiceError,
    InvoiceLedger,
    UnverifiedPaymentError,
    VerifiedPaymentEvidence,
)


VERIFIED_AT = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)


@pytest.fixture
def ledger() -> InvoiceLedger:
    store = InvoiceLedger()
    store.create_invoice(
        invoice_number="INV-SYN-001",
        business_name="Example Clinic",
        amount_due=Decimal("499.00"),
        currency="USD",
        lead_id="SYN-001",
        pricing_tier=1,
        pricing_rule_version="2026-12-tier-matrix",
    )
    store.transition("INV-SYN-001", "issued", issued_at=VERIFIED_AT)
    return store


def _evidence(**overrides):
    payload = {
        "payment_rail": "wise",
        "reference_id": "WISE-SYN-REF-001",
        "verified_at": VERIFIED_AT,
        "verified_amount": Decimal("499.00"),
        "currency": "USD",
    }
    payload.update(overrides)
    return payload


def test_create_invoice_is_idempotent(ledger: InvoiceLedger) -> None:
    again = ledger.create_invoice(
        invoice_number="INV-SYN-001",
        business_name="Example Clinic",
        amount_due="499.00",
        currency="usd",
        lead_id="SYN-001",
        pricing_tier=1,
        pricing_rule_version="2026-12-tier-matrix",
    )
    assert again.status == "issued"
    assert again.amount_due == Decimal("499.00")


def test_paid_transition_rejected_without_evidence(ledger: InvoiceLedger) -> None:
    with pytest.raises(UnverifiedPaymentError):
        ledger.mark_paid("INV-SYN-001")
    with pytest.raises(UnverifiedPaymentError):
        ledger.transition("INV-SYN-001", "paid")
    with pytest.raises(UnverifiedPaymentError):
        ledger.transition("INV-SYN-001", "issued", paid=True)
    assert ledger.get("INV-SYN-001").status == "issued"
    assert ledger.get("INV-SYN-001").payment_evidence is None


@pytest.mark.parametrize(
    "bad_evidence",
    [
        {},
        {"payment_rail": "wise"},
        _evidence(reference_id=""),
        _evidence(verified_amount=Decimal("0")),
        _evidence(payment_rail="cash"),
        _evidence(currency="EUR"),
        _evidence(verified_amount=Decimal("100.00")),
        {"paid": True, "status": "paid"},
    ],
)
def test_paid_transition_rejected_for_unverified_or_incomplete_evidence(
    ledger: InvoiceLedger, bad_evidence: dict
) -> None:
    with pytest.raises(UnverifiedPaymentError):
        ledger.mark_paid("INV-SYN-001", bad_evidence)
    assert ledger.get("INV-SYN-001").status == "issued"


def test_paid_transition_accepts_verified_evidence(ledger: InvoiceLedger) -> None:
    evidence = VerifiedPaymentEvidence.from_mapping(_evidence())
    paid = ledger.mark_paid("INV-SYN-001", evidence)
    assert paid.status == "paid"
    assert paid.payment_evidence is not None
    assert paid.payment_evidence.payment_rail == "wise"
    assert paid.payment_evidence.reference_id == "WISE-SYN-REF-001"
    assert paid.payment_evidence.verified_amount == Decimal("499.00")
    again = ledger.mark_paid("INV-SYN-001", evidence)
    assert again.status == "paid"


def test_cannot_skip_to_paid_from_draft() -> None:
    store = InvoiceLedger()
    store.create_invoice(
        invoice_number="INV-SYN-002",
        business_name="Example Clinic",
        amount_due="499.00",
        currency="USD",
    )
    with pytest.raises(InvoiceError):
        store.mark_paid("INV-SYN-002", _evidence())
    assert store.get("INV-SYN-002").status == "draft"
