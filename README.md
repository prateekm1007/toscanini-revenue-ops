# Toscanini Revenue Ops

Lean, auditable operating system for the Toscanini Spec-Site and SEO/AEO sales workflow.

## Scope

This repository stores application source, database migrations, synthetic fixtures, and operating documentation. It is **not** the live customer database. Never commit real lead/contact records, email contents, invoice PDFs, payment evidence, bank details, database dumps, API keys, access tokens, or passwords.

## Important repository status

GitHub currently reports this repository as **public**. Treat every committed byte as publicly visible. Consider changing visibility to private in GitHub settings, but customer records and secrets must remain outside Git regardless.

## Current implementation status

Audit Round 01 is **12/12 PASS**. Five live public preview URLs return HTTP 200. The sanitized Audit Round 01 evidence report is at `evidence/audit-round-01-evidence.json`.

Primary sends executed under explicit gate; follow-ups scheduled; auto-pipeline still paused. The 5 primary emails (`L-001`–`L-005`) were sent under the owner-approval gate in `revenue_ops/send_gate.py`. Follow-ups are scheduled for `2026-12-31` and unsent. The auto-pipeline remains paused. Unauthorized sends: 0. Spend: $0.00. The sanitized Audit Round 02 send evidence report is at `evidence/audit-round-02-send-evidence.json`.

Audit Round 03 (Worldwide Batch 01, operational leads) is complete. The 14 operational primary emails (`W-001`–`W-014`) were sent from the owner's explicit send cards under confirmation token `AUDITOR-BATCH-01-OPERATIONAL`, bringing total sent primaries to 19 (5 US `L-001`–`L-005` + 14 Worldwide). Duplicate sends: 0. `W-001` and `W-002` were sent in USD 149 before the localization directive; `W-003`–`W-014` were sent with localized pricing in the lead's local business currency (INR, AED, SGD, MYR, THB, QAR) plus a local payment-rail note, all within the USD 100–499 equivalent band. Tier logic and verified-payment rules are unchanged. Delivery check: 4 of the 14 bounced (`W-005`, `W-007`, `W-014` recipient domain not found; `W-013` blocked by the remote server), and Gmail filed those bounce notices in Spam outside the sent threads. A `reply_monitor` dry-run on the 14 threads found zero unexpected suppressions, zero human replies, and zero opt-outs; with the bounce notices included it flags those 4 leads, which should not receive the scheduled follow-up unless a working address is verified. Follow-ups for all 14 are scheduled for `2026-12-31` and remain unsent. The 17 holiday-hold leads (`W-015`–`W-031`) are untouched. Routines: `toscanini-spec-site-auto-pipeline` paused, `toscanini-daily-reply-opt-out-check` paused, `toscanini-reply-opt-out-watcher` enabled draft-only. Invoices issued: 0. Paid marks: 0. Spend: $0.00. The sanitized Audit Round 03 evidence report is at `evidence/audit-round-03-worldwide-batch-01.json`.

The outreach-tracking, owner-approval send gate, reply/opt-out monitor, and invoice-record slice is implemented and tested:

- `revenue_ops/outreach_tracking.py` records leads, primary/follow-up draft IDs, and follow-up due dates idempotently. `sent_at` is stored only after explicit approval. Follow-ups are suppressed on reply, opt-out, or verified payment. The module never sends email.
- `revenue_ops/send_gate.py` is the explicit owner-approval send gate. It requires `explicit_approval is True` and a non-empty confirmation token, rechecks that the lead exists, has a primary draft, and is not suppressed, then records `sent_at` through the tracker. Default mode stays draft-only; the gate never auto-sends.
- `revenue_ops/reply_monitor.py` is a draft-only, on-demand reply and opt-out monitor for tracked sent threads such as `L-001`–`L-005`. It inspects caller-supplied thread payloads (or a pluggable fetcher), ignores outbound owner messages, classifies inbound replies separately from opt-out language, and can call `OutreachTracker.record_reply` / `record_opt_out`. Dry-run mode (`apply_suppression=False`) returns an inspection result with zero tracker mutations. The module never sends email and never modifies Gmail, Sheets, or invoices.
- `revenue_ops/invoice_records.py` stores invoice records and rejects any transition to `paid` unless verified payment evidence is present: payment rail, reference/receipt ID, verified timestamp, and verified amount.

This slice does not deploy a database, issue live invoices, collect payments, send follow-ups, or deliver websites. Follow-ups remain scheduled for `2026-12-31` and unsent. The auto-pipeline remains paused.

## Tests

```bash
python3 -m pip install pytest
python3 -m pytest
```

## Deliverability Notes

Cold outreach stays Gmail-compatible only with strict list hygiene, short plain-text copy, low daily volume, and immediate suppression. Full operating notes are in [`docs/deliverability-notes.md`](docs/deliverability-notes.md).

- Before drafting, run a DNS MX pre-check, use public B2B role emails only, and permanently suppress hard bounces (`5.1.1` / `5.1.2` / `5.7.1`). Keep bounce rate under 2%.
- Keep copy plain-text, under 110 words, with one clean HTTPS preview link. No attachments, hidden open pixels, URL shorteners, or spam-trigger wording.
- On personal Gmail, send about 15–25 vetted emails per day, spaced rather than burst-sent, and only through the fail-closed owner-approval send gate.
- Use a human tone and a plain `Reply 'remove'...` opt-out. Run `reply_monitor` for replies, opt-outs, and bounce notices, and suppress immediately so follow-ups stop.
- A custom secondary domain with SPF, 2048-bit DKIM, DMARC alignment, and a gradual 2–3 week ramp is future setup for volume above about 25/day.
- Keep the preview host on clean HTTPS. CAN-SPAM and CASL need a physical postal address and opt-out. UK/EU GDPR and ePrivacy need public B2B role emails, opt-out, and no covert tracking pixels.
- Prohibited: automated inbox warm-up networks or bots, purchased or scraped personal lists, hidden EU/UK open-tracking pixels without consent, and omitting opt-out instructions.

This section is documentation only. It does not authorize sends.

## Next 3 implementation steps

1. Keep the auto-pipeline paused and follow-ups unsent. Run the draft-only reply/opt-out monitor on demand against the tracked sent threads (`L-001`–`L-005`) before any follow-up, using dry-run inspection first and applying tracker suppression only from classified inbound replies or opt-outs.
2. Persist outreach-tracking, send-gate, reply-monitor, and invoice records in managed PostgreSQL using `db/migrations/0001_initial_schema.sql` unique idempotency keys, without importing live customer rows into Git. Any future provider send must still go through the owner-approval send gate.
3. Ingest verified payment evidence from approved rails (Wise, Skydo, UPI/NEFT) and allow invoice `paid` only from that evidence; run the unit tests in CI on every pull request.

## Start-up path

1. Provision managed PostgreSQL in an approved account and region.
2. Apply `db/migrations/0001_initial_schema.sql` using a migration role.
3. Configure credentials only in a hosting secret manager.
4. Implement authentication, tenant authorization, encryption, suppression checks, idempotent jobs, provider webhooks, and audit controls.
5. Add isolated integration/concurrency tests and CI.
6. Independently audit all controls before importing live customer records or enabling external side effects.

## Revenue definitions

A lead, reply, proposal, invoice, payment link, or payment intent is not collected revenue. Count gross collections only from verified successful provider/bank transactions. Track refunds, chargebacks, and reversals separately; net collections must deduct verified adjustments. Delivery and recurring revenue have their own evidence-based states.

## Commercial configuration

Current operating guidance: Tier 1 USD 499; Tier 2 USD 299–349; Tier 3 USD 199–249; Tier 4 USD 100–149; absolute floor USD 100; SEO/AEO retainers USD 300–500/month. Keep the country-tier matrix and eligible payment rails as versioned application configuration. Snapshot price, currency, jurisdiction, and rule version on each quote/invoice; do not rewrite historical invoices when pricing changes.

## Layout

- `db/migrations/`: PostgreSQL DDL.
- `docs/`: operating model, data boundaries, security, implementation gates, and deliverability notes.
- `evidence/`: sanitized audit evidence reports.
- `revenue_ops/`: outreach-tracking, owner-approval send gate, reply/opt-out monitor, and invoice-record modules.
- `tests/`: unit tests with synthetic fixtures only.
- `.env.example`: variable names only, no secrets.

Fail closed. Use least privilege, tenant isolation, append-only audit evidence, explicit state transitions, and retry-safe idempotency. Builder claims are not independent certification.
