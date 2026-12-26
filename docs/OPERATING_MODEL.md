# Operating Model

## Lifecycle

`prospect → qualified lead → preview → outreach eligible → contacted → replied → interested → proposal → invoice issued → payment pending → paid → delivery → delivered → retainer active`

This is a conceptual lifecycle, not permission to automate every transition. Each transition requires explicit business rules and evidence. Failed, disputed, refunded, opted-out, and disqualified states must be represented.

## Core records

- Business and its public/commercial profile.
- Contact, with protected destinations, source, and permission basis.
- Lead, qualification, jurisdiction, tier, quote, and next action.
- Preview, immutable version/hash, and verified public URL.
- Outreach event, provider message ID, template version, idempotency, and eligibility evidence.
- Follow-up task, due time, channel, idempotency key, and suppression-aware state.
- Invoice, immutable financial snapshot and document reference.
- Payment and adjustments, linked to authoritative provider transaction references.
- Delivery project, scope, acceptance criteria, artifact hash, and handover evidence.
- Retainer, service period, amount, currency, and renewal/cancellation state.
- Suppression entry and append-only audit event.

## Non-negotiable accounting rules

- An invoice is not a collection.
- A payment link/intent is not a collection.
- Only a verified successful transaction from an authoritative provider or reconciled bank source counts as collected.
- Refunds, reversals, and chargebacks are separate events and reduce net collections.
- Delivery requires recorded deliverable URL, version/hash, acceptance checks, and handover evidence.
- Retainer value counts as recurring only for supported active service periods.
- Delivery, reply, and revenue metrics must remain distinct.

## Outreach eligibility gate

Before outreach, verify documented contact source and permitted use; jurisdiction-specific requirements; sender identity; active suppression status; accurate message and working opt-out route where required; per-lead/campaign idempotency; and safe sending/deliverability limits. No purchased lists, fabricated relationships, deceptive identity, spam-control evasion, or contact with suppressed destinations. If legal basis or permission is uncertain, fail closed.

Recheck suppression immediately before every follow-up send. Suppress on opt-out, complaint, hard bounce, disqualification, or customer request.

## Pricing and payments

Apply the approved country-tier matrix at quote time and record country, tier, amount, currency, and pricing-rule version. Absolute floor: USD 100 equivalent. Eligible rails may include Wise Business, Skydo, and India UPI/NEFT, subject to approved beneficiary configuration. Never store card/bank credentials. Beneficiary or payout-account changes require explicit owner authorization.

## Automation

Use an outbox/job pattern for external side effects. Persist attempt state, use idempotency keys, reconcile ambiguous results before retry, and expose failures for recovery. Never blindly retry email sends, invoice issuance, payment operations, or publishing.

## Dashboard metrics

Report separately: qualified leads; verified previews; outreach attempted/accepted/delivered/bounced/complained; replies/interested replies; proposals; invoices issued; payment links/intents; gross verified collections; refunds/chargebacks; net verified collections; delivered projects; active retainers and contracted recurring value. Never mix pipeline value with cash collected.