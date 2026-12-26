# Toscanini Revenue Ops

Lean, auditable operating system for the Toscanini Spec-Site and SEO/AEO sales workflow.

## Scope

This repository stores application source, database migrations, synthetic fixtures, and operating documentation. It is **not** the live customer database. Never commit real lead/contact records, email contents, invoice PDFs, payment evidence, bank details, database dumps, API keys, access tokens, or passwords.

## Important repository status

GitHub currently reports this repository as **public**. Treat every committed byte as publicly visible. Consider changing visibility to private in GitHub settings, but customer records and secrets must remain outside Git regardless.

## Current implementation status

This initial commit is a schema and governance foundation only. It does not deploy an application or database, seed customer records, send outreach, issue invoices, collect payments, or deliver websites.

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
- `.env.example`: variable names only, no secrets.

Fail closed. Use least privilege, tenant isolation, append-only audit evidence, explicit state transitions, and retry-safe idempotency. Builder claims are not independent certification.