# Data Boundary and Deployment

## Git is not the customer database

This repository contains schemas and application source only. Use a separately provisioned, access-controlled database for operational customer data. Do not put customer records in Git, GitHub Issues, commit messages, Actions logs, or public artifacts.

## Initial deployment posture

- Repository visibility is currently public.
- No production database or application is provisioned by this commit.
- No real records are seeded.
- No email sending, invoice issuance, payment collection, or customer delivery is enabled.

## Recommended production layout

- Managed PostgreSQL for transactional records.
- Private object storage for preview snapshots, invoice PDFs, and delivery artifacts; use short-lived signed links.
- Secret manager for DB credentials, provider keys, and encryption keys.
- Authenticated API/UI with server-side tenant-scoped authorization.
- Queue/worker and transactional outbox for retryable side effects.
- Redacted centralized logs, metrics, automated backups, and tested restores.

Every business-owned record belongs to a tenant. Derive tenant identity from the authenticated server-side principal; do not trust browser-provided tenant IDs. PostgreSQL row-level security is defense in depth, not a substitute for application authorization.

Collect only necessary data for a defined purpose. Maintain accuracy, access restrictions, retention periods, and deletion procedures. Hashing an email is not a substitute for lawful basis or retention controls.

Before importing live records, implement security controls and independently audit them. Private repository visibility does not make Git a suitable store for production customer data.