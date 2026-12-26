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

The outreach-tracking, owner-approval send gate, MX pre-check, reply/opt-out/bounce monitor, and invoice-record slice is implemented and tested:

- `revenue_ops/outreach_tracking.py` records leads, primary/follow-up draft IDs, and follow-up due dates idempotently. `sent_at` is stored only after explicit approval. Follow-ups are suppressed on reply, opt-out, bounce, or verified payment. The module never sends email.
- `revenue_ops/mx_check.py` is a fail-closed MX-record pre-check used before a lead may be drafted or sent. It validates that the recipient domain publishes live mail-receiving DNS records and returns a structured result with `ok`, `domain`, `mx_hosts`, and `reason`. Malformed addresses, NXDOMAIN, missing MX records, null MX (`0 .` per RFC 7505), and DNS lookup errors all fail closed. Lookups go through a pluggable resolver so unit tests stay offline; the default resolver uses standard Python sockets and system DNS.
- `revenue_ops/send_gate.py` is the explicit owner-approval send gate. It requires `explicit_approval is True` and a non-empty confirmation token, rechecks that the lead exists, has a primary draft, is not suppressed, and passes the MX pre-check, then records `sent_at` through the tracker. `qualify_lead_for_drafting` / `qualify_and_attach_draft` apply the same MX check before a draft is attached. Default mode stays draft-only; the gate never auto-sends.
- `revenue_ops/reply_monitor.py` is a draft-only, on-demand reply, opt-out, and bounce monitor for tracked sent threads such as `L-001`–`L-005` and `W-001`–`W-014`. It inspects caller-supplied thread payloads (or a pluggable fetcher), ignores outbound owner messages, and classifies inbound human replies, opt-out language, and delivery-failure / bounce notices as separate categories. Bounce detection covers `mailer-daemon` / `postmaster` senders, DSN subjects such as `Delivery Status Notification` and `Undelivered Mail Returned to Sender`, SMTP enhanced status codes (`5.1.1`, `5.1.2`, `5.7.1`), and phrases such as `Address not found`, `Domain not found`, and `Relay access denied`. Notices filed outside the original thread (for example Gmail Spam) can be supplied as `additional_messages` and matched by bounced recipient address or referenced message ID. Classified bounces suppress the lead with reason `hard_bounce` so follow-ups are not sent to dead addresses. Dry-run mode (`apply_suppression=False`) returns an inspection result with zero tracker mutations. The module never sends email and never modifies Gmail, Sheets, or invoices.
- `revenue_ops/invoice_records.py` stores invoice records and rejects any transition to `paid` unless verified payment evidence is present: payment rail, reference/receipt ID, verified timestamp, and verified amount.

This slice does not deploy a database, issue live invoices, collect payments, send follow-ups, or deliver websites. Follow-ups remain scheduled for `2026-12-31` and unsent. The auto-pipeline remains paused.

## Tests

```bash
python3 -m pip install pytest
python3 -m pytest
```

## Next 3 implementation steps

1. Keep the auto-pipeline paused and follow-ups unsent. Run the MX pre-check before any future draft or send, and run the draft-only reply/opt-out/bounce monitor on demand against the tracked sent threads before any follow-up, using dry-run inspection first and applying tracker suppression only from classified inbound replies, opt-outs, or bounce notices.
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
- `docs/`: operating model, data boundaries, security, and implementation gates.
- `evidence/`: sanitized audit evidence reports.
- `revenue_ops/`: outreach-tracking, MX pre-check, owner-approval send gate, reply/opt-out/bounce monitor, and invoice-record modules.
- `tests/`: unit tests with synthetic fixtures only.
- `.env.example`: variable names only, no secrets.

Fail closed. Use least privilege, tenant isolation, append-only audit evidence, explicit state transitions, and retry-safe idempotency. Builder claims are not independent certification.
