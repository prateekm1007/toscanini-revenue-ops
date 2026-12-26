-- Toscanini Revenue Ops: initial PostgreSQL schema.
-- Schema only. Never seed real customer/payment data in migrations.
BEGIN;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE tenants (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 name TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','closed')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE users (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 email TEXT NOT NULL,
 display_name TEXT,
 role TEXT NOT NULL CHECK (role IN ('owner','admin','operator','reviewer','read_only')),
 status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE (tenant_id,email),
 UNIQUE (id,tenant_id)
);
CREATE TABLE businesses (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 legal_name TEXT,
 trading_name TEXT NOT NULL,
 website_url TEXT,
 business_type TEXT,
 country_code CHAR(2),
 region TEXT,
 locality TEXT,
 postal_code TEXT,
 address_encrypted BYTEA,
 status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','inactive','do_not_contact','archived')),
 source TEXT,
 source_reference TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE (id,tenant_id)
);
CREATE TABLE contacts (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 business_id UUID NOT NULL,
 full_name TEXT,
 role_title TEXT,
 email_encrypted BYTEA,
 email_lookup_hash BYTEA,
 phone_encrypted BYTEA,
 phone_lookup_hash BYTEA,
 preferred_channel TEXT CHECK (preferred_channel IN ('email','phone','sms','whatsapp','other')),
 source TEXT,
 source_checked_at TIMESTAMPTZ,
 permission_basis TEXT,
 permission_recorded_at TIMESTAMPTZ,
 status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','invalid','do_not_contact','archived')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (business_id,tenant_id) REFERENCES businesses(id,tenant_id),
 UNIQUE (id,tenant_id)
);
CREATE TABLE leads (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 business_id UUID NOT NULL,
 primary_contact_id UUID,
 source TEXT NOT NULL,
 source_reference TEXT,
 category TEXT,
 country_code CHAR(2),
 pricing_tier SMALLINT CHECK (pricing_tier BETWEEN 1 AND 4),
 quoted_amount NUMERIC(12,2) CHECK (quoted_amount >= 0),
 quoted_currency CHAR(3),
 pricing_rule_version TEXT,
 status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','researching','qualified','disqualified','previewing','preview_ready','outreach_eligible','contacted','replied','interested','proposal_sent','won','lost','do_not_contact','archived')),
 qualification_notes TEXT,
 next_action_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (business_id,tenant_id) REFERENCES businesses(id,tenant_id),
 FOREIGN KEY (primary_contact_id,tenant_id) REFERENCES contacts(id,tenant_id),
 UNIQUE (id,tenant_id)
);
CREATE TABLE previews (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 lead_id UUID NOT NULL,
 version INTEGER NOT NULL CHECK (version > 0),
 artifact_storage_key TEXT NOT NULL,
 public_url TEXT,
 content_sha256 CHAR(64) NOT NULL,
 build_status TEXT NOT NULL CHECK (build_status IN ('queued','building','built','failed','archived')),
 verification_status TEXT NOT NULL DEFAULT 'not_checked' CHECK (verification_status IN ('not_checked','verified','failed')),
 verified_at TIMESTAMPTZ,
 desktop_check JSONB NOT NULL DEFAULT '{}'::jsonb,
 mobile_check JSONB NOT NULL DEFAULT '{}'::jsonb,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (lead_id,tenant_id) REFERENCES leads(id,tenant_id),
 UNIQUE (lead_id,version),
 UNIQUE (id,tenant_id)
);
CREATE TABLE outreach_events (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 lead_id UUID NOT NULL,
 contact_id UUID NOT NULL,
 preview_id UUID,
 channel TEXT NOT NULL CHECK (channel IN ('email','phone','sms','whatsapp','other')),
 campaign_key TEXT NOT NULL,
 step_key TEXT NOT NULL,
 idempotency_key TEXT NOT NULL,
 provider_message_id TEXT,
 destination_lookup_hash BYTEA NOT NULL,
 subject TEXT,
 template_version TEXT,
 status TEXT NOT NULL CHECK (status IN ('planned','blocked','queued','submitted','delivered','bounced','complained','replied','failed','cancelled')),
 eligibility_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
 provider_response_code TEXT,
 occurred_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (lead_id,tenant_id) REFERENCES leads(id,tenant_id),
 FOREIGN KEY (contact_id,tenant_id) REFERENCES contacts(id,tenant_id),
 FOREIGN KEY (preview_id,tenant_id) REFERENCES previews(id,tenant_id),
 UNIQUE (tenant_id,idempotency_key),
 UNIQUE (id,tenant_id)
);
CREATE TABLE suppression_entries (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 channel TEXT NOT NULL CHECK (channel IN ('email','phone','sms','whatsapp','all')),
 destination_lookup_hash BYTEA NOT NULL,
 scope TEXT NOT NULL DEFAULT 'all_campaigns',
 reason TEXT NOT NULL CHECK (reason IN ('unsubscribe','complaint','hard_bounce','customer_request','legal_restriction','other')),
 source_event_id UUID,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 active BOOLEAN NOT NULL DEFAULT true,
 UNIQUE (tenant_id,channel,destination_lookup_hash,scope),
 FOREIGN KEY (source_event_id,tenant_id) REFERENCES outreach_events(id,tenant_id)
);
CREATE TABLE follow_up_tasks (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 lead_id UUID NOT NULL,
 contact_id UUID NOT NULL,
 prior_outreach_event_id UUID,
 channel TEXT NOT NULL CHECK (channel IN ('email','phone','sms','whatsapp','other')),
 due_at TIMESTAMPTZ NOT NULL,
 idempotency_key TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','ready','suppressed','running','completed','cancelled','failed')),
 suppression_reason TEXT,
 attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
 last_attempt_at TIMESTAMPTZ,
 completed_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (lead_id,tenant_id) REFERENCES leads(id,tenant_id),
 FOREIGN KEY (contact_id,tenant_id) REFERENCES contacts(id,tenant_id),
 FOREIGN KEY (prior_outreach_event_id,tenant_id) REFERENCES outreach_events(id,tenant_id),
 UNIQUE (tenant_id,idempotency_key)
);
CREATE TABLE invoices (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 lead_id UUID,
 business_id UUID NOT NULL,
 invoice_number TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','issued','partially_paid','paid','overdue','void','refunded')),
 amount_due NUMERIC(12,2) NOT NULL CHECK (amount_due >= 0),
 currency CHAR(3) NOT NULL,
 pricing_tier SMALLINT CHECK (pricing_tier BETWEEN 1 AND 4),
 pricing_rule_version TEXT,
 jurisdiction_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
 issued_at TIMESTAMPTZ,
 due_at TIMESTAMPTZ,
 document_storage_key TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (business_id,tenant_id) REFERENCES businesses(id,tenant_id),
 FOREIGN KEY (lead_id,tenant_id) REFERENCES leads(id,tenant_id),
 UNIQUE (tenant_id,invoice_number),
 UNIQUE (id,tenant_id)
);
CREATE TABLE payments (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 invoice_id UUID NOT NULL,
 provider TEXT NOT NULL CHECK (provider IN ('wise','skydo','upi_neft','stripe','paypal','other')),
 provider_transaction_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK (status IN ('pending','requires_action','succeeded','failed','refunded','partially_refunded','disputed','charged_back')),
 amount NUMERIC(12,2) NOT NULL CHECK (amount >= 0),
 currency CHAR(3) NOT NULL,
 provider_created_at TIMESTAMPTZ,
 verified_at TIMESTAMPTZ,
 reconciled_at TIMESTAMPTZ,
 evidence_storage_key TEXT,
 idempotency_key TEXT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (invoice_id,tenant_id) REFERENCES invoices(id,tenant_id),
 UNIQUE (tenant_id,provider,provider_transaction_id),
 UNIQUE (tenant_id,idempotency_key)
);
CREATE TABLE payment_adjustments (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 payment_id UUID NOT NULL,
 adjustment_type TEXT NOT NULL CHECK (adjustment_type IN ('refund','chargeback','reversal','fee')),
 amount NUMERIC(12,2) NOT NULL CHECK (amount >= 0),
 currency CHAR(3) NOT NULL,
 provider_adjustment_id TEXT,
 verified_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (payment_id,tenant_id) REFERENCES payments(id,tenant_id),
 UNIQUE (tenant_id,provider_adjustment_id)
);
CREATE TABLE delivery_projects (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 invoice_id UUID NOT NULL,
 business_id UUID NOT NULL,
 status TEXT NOT NULL DEFAULT 'not_started' CHECK (status IN ('not_started','ready','in_progress','review','accepted','delivered','blocked','cancelled')),
 scope_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
 acceptance_criteria JSONB NOT NULL DEFAULT '[]'::jsonb,
 delivery_url TEXT,
 artifact_sha256 CHAR(64),
 started_at TIMESTAMPTZ,
 accepted_at TIMESTAMPTZ,
 delivered_at TIMESTAMPTZ,
 handover_storage_key TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (invoice_id,tenant_id) REFERENCES invoices(id,tenant_id),
 FOREIGN KEY (business_id,tenant_id) REFERENCES businesses(id,tenant_id),
 UNIQUE (id,tenant_id)
);
CREATE TABLE retainers (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 business_id UUID NOT NULL,
 delivery_project_id UUID,
 status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','active','paused','cancelled','expired')),
 monthly_amount NUMERIC(12,2) NOT NULL CHECK (monthly_amount >= 0),
 currency CHAR(3) NOT NULL,
 service_start DATE,
 service_end DATE,
 billing_interval TEXT NOT NULL DEFAULT 'month' CHECK (billing_interval IN ('month','quarter','year')),
 external_subscription_ref TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY (business_id,tenant_id) REFERENCES businesses(id,tenant_id),
 FOREIGN KEY (delivery_project_id,tenant_id) REFERENCES delivery_projects(id,tenant_id),
 UNIQUE (id,tenant_id)
);
CREATE TABLE audit_events (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 tenant_id UUID NOT NULL REFERENCES tenants(id),
 actor_user_id UUID,
 actor_type TEXT NOT NULL CHECK (actor_type IN ('user','system','provider','migration')),
 action TEXT NOT NULL,
 entity_type TEXT NOT NULL,
 entity_id UUID,
 correlation_id UUID,
 occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 safe_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
 FOREIGN KEY (actor_user_id,tenant_id) REFERENCES users(id,tenant_id)
);
CREATE INDEX businesses_tenant_status_idx ON businesses(tenant_id,status);
CREATE INDEX contacts_business_idx ON contacts(tenant_id,business_id);
CREATE INDEX leads_status_next_action_idx ON leads(tenant_id,status,next_action_at);
CREATE INDEX previews_lead_version_idx ON previews(tenant_id,lead_id,version DESC);
CREATE INDEX followups_due_idx ON follow_up_tasks(tenant_id,status,due_at);
CREATE INDEX outreach_lead_created_idx ON outreach_events(tenant_id,lead_id,created_at DESC);
CREATE INDEX invoices_status_due_idx ON invoices(tenant_id,status,due_at);
CREATE INDEX payments_invoice_status_idx ON payments(tenant_id,invoice_id,status);
CREATE INDEX retainers_status_period_idx ON retainers(tenant_id,status,service_start,service_end);
CREATE INDEX audit_entity_idx ON audit_events(tenant_id,entity_type,entity_id,occurred_at DESC);
COMMIT;