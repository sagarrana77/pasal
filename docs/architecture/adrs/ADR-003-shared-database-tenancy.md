# ADR-003: Shared PostgreSQL Database with Strict Tenant Isolation

- **Status:** **Approved (Owner-Fixed)**
- **Decision Authority:** Product Owner (Fixed Mandate)
- **Date:** Wave 0A Baseline

---

## Context

Pasal serves many independent restaurants across Nepal, ranging from single-branch cafes to multi-branch groups. Provisioning a separate physical database or schema per tenant creates severe operational, migration, and connection-pooling overhead at SaaS scale.

## Decision

Use a **shared PostgreSQL database** across tenants, enforced by defence-in-depth database and application security:
1. Every tenant-scoped table carries `tenant_id UUID NOT NULL` and composite tenant-aware foreign keys `(tenant_id, target_id)`.
2. Every tenant-scoped table enforces `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`.
3. Runtime connections use a non-owner role (`pasal_app_runtime`) without `BYPASSRLS`.
4. Every transaction sets `SET LOCAL app.current_tenant_id = '<uuid>'` only after `AccessOS` verifies membership and branch scope.

## Consequences

- **Positive:** Single migration pipeline, shared connection pool efficiency, low per-tenant marginal cost, and cryptographic/DB-enforced isolation even if application `WHERE` clauses are omitted.
- **Trade-off:** Demands zero-exception adherence to RLS policies, `SET LOCAL` transaction wrappers, and automated negative cross-tenant CI tests.
