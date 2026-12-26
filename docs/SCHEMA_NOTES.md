# Schema Notes and Implementation Gates

Migration `0001_initial_schema.sql` establishes tenant-scoped relational records and unique idempotency constraints. It creates no seed records and contains no operational credentials.

Before production:

- Enforce tenant authorization for every read/write and add PostgreSQL RLS policies as defense in depth.
- Use distinct migration and runtime roles; runtime must not own tables or perform DDL.
- Make audit-event writing append-only and prevent runtime updates/deletes.
- Implement contact encryption and keyed lookup hashes with keys managed separately. Never use unkeyed hashes for guessable email/phone values.
- Make outreach eligibility atomic: suppression, permission basis, idempotency, campaign policy, and send limits.
- Recheck suppression immediately before each send.
- Verify provider webhook signatures; reject replay; deduplicate provider event IDs; reconcile out-of-order events.
- Derive invoice balances from invoice totals, verified payments, and verified adjustments. Never trust a caller-supplied paid flag.
- Restrict state transitions to audited application services.
- Implement retention/deletion workflows and concurrency tests for idempotency.

This is not a production application: no authentication, RLS policies, encryption implementation, API, UI, queue, provider integration, webhook handler, email sender, CI, or deployment is included yet.