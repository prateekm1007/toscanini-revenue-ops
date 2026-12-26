# Security Policy

## Classification

This repository is public. Commit source code, schema, synthetic fixtures, and non-sensitive documentation only.

Never commit customer names, personal/business email addresses, phone numbers, postal addresses, prospect lists, email bodies, message threads, private preview URLs, invoices, payment receipts, bank details, credentials, access tokens, private keys, database URLs containing credentials, production dumps, or logs containing personal data.

## Production prerequisites

1. Managed PostgreSQL with encryption at rest and TLS in transit.
2. Application-layer encryption for high-risk contact data where appropriate; keys held separately from the database.
3. Tenant-scoped server-side authorization and least-privilege database roles.
4. Strong authentication, secure sessions, rate limiting, and safe audit logging.
5. Backups, tested restore procedures, retention limits, and restricted access.
6. Secret scanning and dependency vulnerability checks in CI.
7. Data retention/deletion and incident response procedures.

## Incident response

Do not publish incident details containing personal data or secrets in Git issues. Contain exposure, preserve evidence, and follow authorized credential-rotation and applicable notification processes.

Report suspected vulnerabilities privately to the repository owner. Do not include live customer information in a report.