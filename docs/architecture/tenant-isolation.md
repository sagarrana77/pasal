# Tenant Isolation & Database Security Architecture

**Document Status:** Wave 0B.1 Architecture Closure  
**Owner-Approved Constraint:** [ADR-003: Shared PostgreSQL Database with Strict Tenant Isolation](./adrs/ADR-003-shared-database-tenancy.md)  
**Related Documents:** [Security Review](./security-review.md), [Access Control](./access-control.md), [Database Design](./database-design.md), [Migration Plan](./migration-plan.md)

---

## 1. Defence-in-Depth Isolation Model

Pasal stores multiple restaurant tenants in a shared PostgreSQL cluster. Isolation enforces **seven interlocking defence layers**:

1. **Non-Owner, Non-Bypass Runtime Roles:** Runtime roles (`pasal_app_runtime`, `pasal_worker_relay`, `pasal_platform_runtime`, `pasal_readonly_bi`) do **not** own tables, do **not** hold `SUPERUSER`, do **not** hold `BYPASSRLS`, and are created with `NOINHERIT` (or zero unintended group memberships).
2. **Table-Class-Accurate RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`):** Policies match the actual table scope (Class A–D below). Global tables without `tenant_id` never receive blind `tenant_id = ...` policies, and ordinary tenant tables never weaken isolation for global access.
3. **Permissive + Restrictive Policy Composition:** In PostgreSQL, RLS with *only* `RESTRICTIVE` policies and zero `PERMISSIVE` policies denies every row (including valid same-tenant access). Every RLS-protected table therefore pairs explicit `PERMISSIVE` role-scoped policies (`OR`-combined) with `RESTRICTIVE` guardrails (`AND`-combined) where applicable.
4. **Transaction-Local Tenant Context:** Every tenant transaction binds context strictly via `SET LOCAL` inside `BEGIN ... COMMIT/ROLLBACK`—never session-level `SET`.
5. **Fail-Closed Context Parsing:** `NULLIF(current_setting('app.current_tenant_id', true), '')` paired with a safe UUID cast returns `NULL` on unset or malformed values, evaluating `tenant_id = NULL` to `UNKNOWN` (denied).
6. **Composite Tenant-Aware Foreign Keys:** Child tenant tables reference `(tenant_id, parent_id)` on `target(tenant_id, id)`, preventing cross-tenant UUID linking.
7. **Server-Side AuthZ Before DB Context:** `AccessOS` verifies identity, membership, tenant status, branch scope, permissions, and entitlements before establishing `SET LOCAL app.current_tenant_id`.

---

## 2. Four-Class Table Classification & Effective RLS Policies

Not all tables in Pasal carry a `tenant_id` column. Policies are strictly classified into four categories:

| Class | Scope & Identifier | Representative Tables | RLS & `FORCE RLS` | Permissive Policy | Restrictive Guardrail |
|---|---|---|---|---|---|
| **Class A: Global Tenant Directory** | Global registry keyed by `id` (no `tenant_id` column) | `tenant.tenants` | `ENABLE` + `FORCE` | 1) `pasal_platform_runtime`: `FOR ALL` (governance/lifecycle)<br>2) `pasal_app_runtime`, `pasal_worker_relay`: `FOR SELECT` where `id = safe_current_tenant_uuid()` | None `TO PUBLIC` with `tenant_id` (would fail/block platform governance); role separation enforced via explicit `PERMISSIVE` policies + column/DML grants |
| **Class B: Global Platform & Reference Tables** | Global shared or platform-only (no `tenant_id` column, or `tenant_id NULL` global rows) | `platform.plans`, `platform.plan_entitlements`, `platform.platform_users`, `platform.platform_audit_logs`, `platform.platform_ledger_entries`, `platform.platform_ledger_lines`, `access.permissions`, `identity.users`, `identity.auth_identities`, `identity.sessions`, `intelligence.ai_evaluations` | `ENABLE` + `FORCE` on `platform.*` & `identity.*`; read-only `access.permissions` | `pasal_platform_runtime` owns `platform.*` CRUD (`platform_audit_logs` `INSERT`-only); `pasal_app_runtime` gets narrow `SELECT` on `plans`, `plan_entitlements`, `permissions`, and `IdentityOS`-scoped `users`/`auth_identities`/`sessions` | Never apply a `TO PUBLIC` `tenant_id` restrictive policy to Class B tables |
| **Class C: Tenant-Scoped Platform & Mixed Queue Tables** | Platform-managed per tenant (`tenant_id NOT NULL`) or mixed queue (`tenant_id NULL` for platform events) | `platform.subscriptions`, `platform.usage_meters`, `platform.saas_invoices`, `messaging.outbox_events`, `messaging.inbox_messages`, `messaging.notification_templates` | `ENABLE` + `FORCE` | 1) `pasal_app_runtime`: `tenant_id = safe_current_tenant_uuid()` (plus global-fallback `tenant_id IS NULL` read-only on `notification_templates`)<br>2) `pasal_platform_runtime`: `FOR ALL` on `platform.subscriptions`, `usage_meters`, `saas_invoices` (governance/billing)<br>3) `pasal_worker_relay`: narrow dispatch `SELECT`/`UPDATE` on `messaging.outbox_events` | **Role-targeted** `RESTRICTIVE` policy `TO pasal_app_runtime` enforcing `tenant_id = safe_current_tenant_uuid()` on `subscriptions`/`usage_meters`/`saas_invoices` (never `TO PUBLIC`, so `pasal_platform_runtime` is not blocked) |
| **Class D: Ordinary Tenant-Scoped Business Tables** | Strictly tenant-owned (`tenant_id UUID NOT NULL`) | All operational tables in `tenant` (`branches`, `business_settings`, `tax_profiles`), `identity.devices`, `access` (except `permissions`), `catalog.*`, `sales.*`, `service.*`, `kitchen.*`, `inventory.*`, `procurement.*`, `finance.*`, `people.*`, `intelligence` (`ai_tasks`, `ai_generations`, `ai_proposals`, `ai_usage_ledger`), `messaging` (`notification_preferences`, `notifications`, `integrations`, `webhook_deliveries`) | `ENABLE` + `FORCE` | `PERMISSIVE` `FOR ALL` `TO pasal_app_runtime, pasal_worker_relay` where `tenant_id = safe_current_tenant_uuid()` (and `pasal_readonly_bi` `FOR SELECT` on approved non-PII tables/views) | `RESTRICTIVE` `FOR ALL` `TO PUBLIC` where `tenant_id = safe_current_tenant_uuid()` — guarantees zero cross-tenant access even if a future branch/role permissive policy is added |

### 2.1 Canonical SQL Policy Patterns (Wave 0C+ DDL Templates — Not Executed in Wave 0B.1)

```sql
-- Safe fail-closed UUID helper (returns NULL on unset or malformed input, never leaks via error)
-- Owned by pasal_migrator; SECURITY INVOKER; fixed search_path.
CREATE OR REPLACE FUNCTION app_security.safe_current_tenant_uuid()
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog
AS $$
  SELECT CASE
    WHEN NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    THEN NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    ELSE NULL
  END;
$$;

-- CLASS D Example (sales.orders): Permissive Role Access + Restrictive Tenant Guardrail
ALTER TABLE sales.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales.orders FORCE ROW LEVEL SECURITY;

CREATE POLICY orders_app_worker_permissive ON sales.orders
  AS PERMISSIVE FOR ALL
  TO pasal_app_runtime, pasal_worker_relay
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY orders_tenant_guardrail_restrictive ON sales.orders
  AS RESTRICTIVE FOR ALL
  TO PUBLIC
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

-- CLASS A Example (tenant.tenants): Global Directory without tenant_id column
ALTER TABLE tenant.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant.tenants FORCE ROW LEVEL SECURITY;

CREATE POLICY tenants_platform_governance_permissive ON tenant.tenants
  AS PERMISSIVE FOR ALL
  TO pasal_platform_runtime
  USING (true)
  WITH CHECK (true);

CREATE POLICY tenants_app_own_read_permissive ON tenant.tenants
  AS PERMISSIVE FOR SELECT
  TO pasal_app_runtime, pasal_worker_relay
  USING (id = app_security.safe_current_tenant_uuid());

-- CLASS C Example (platform.subscriptions): Tenant Runtime Scoped + Platform Governance Allowed
ALTER TABLE platform.subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.subscriptions FORCE ROW LEVEL SECURITY;

CREATE POLICY subscriptions_app_read_permissive ON platform.subscriptions
  AS PERMISSIVE FOR SELECT
  TO pasal_app_runtime, pasal_worker_relay
  USING (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY subscriptions_app_restrictive ON platform.subscriptions
  AS RESTRICTIVE FOR ALL
  TO pasal_app_runtime, pasal_worker_relay
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY subscriptions_platform_permissive ON platform.subscriptions
  AS PERMISSIVE FOR ALL
  TO pasal_platform_runtime
  USING (true)
  WITH CHECK (true);
```

---

## 3. Explicit Database Roles, Inheritance & Object Grants

| PostgreSQL Role | Attributes & Inheritance | Schema `USAGE` | Table / Column / Sequence / Function Privileges | Explicitly Denied |
|---|---|---|---|---|
| `pasal_migrator` | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; table owner | All 14 schemas + `app_security` | DDL (`CREATE`, `ALTER`, `DROP`, `GRANT`, `CREATE POLICY`); subject to `FORCE ROW LEVEL SECURITY` on DML (see [Migration Plan](./migration-plan.md)) | Cannot act as API runtime; never granted `SUPERUSER` or `BYPASSRLS` |
| `pasal_app_runtime` | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `identity`, `tenant`, `access`, `catalog`, `sales`, `service`, `kitchen`, `inventory`, `procurement`, `finance`, `people`, `intelligence`, `messaging`, `app_security`, `platform` (`USAGE` only) | CRUD on Class D via RLS; `SELECT` on `tenant.tenants` (own `id`), `platform.plans`, `plan_entitlements`, `access.permissions`, `platform.subscriptions` (own `tenant_id`); `SELECT`/`UPDATE` `usage_meters` (own `tenant_id`); `USAGE` on operational sequences; `EXECUTE` on `app_security.safe_current_tenant_uuid()` | `UPDATE`/`DELETE` revoked on `finance.journal_entries`, `finance.journal_lines`, `access.audit_logs`, `inventory.movements`; zero write access to `platform.plans`, `platform_users`, `platform_ledger_*` |
| `pasal_platform_runtime` | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `platform`, `tenant` (directory only), `identity` (minimal link lookup), `messaging` (integration health), `app_security` | Full CRUD on `platform.*` (`platform_audit_logs` `INSERT`/`SELECT` only); `SELECT`/`INSERT`/`UPDATE` on `tenant.tenants` (lifecycle & onboarding metadata); audited break-glass support procedure only | **Zero default access** to `sales.*`, `finance.*`, `inventory.*`, `kitchen.*`, `people.*`, `catalog.*`, `service.*`, `procurement.*`; cannot delete `platform_audit_logs` |
| `pasal_worker_relay` | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `messaging`, `app_security` + operational schemas needed by consumers | Narrow `SELECT`/`UPDATE` on `messaging.outbox_events` dispatch envelope; per-event `withTenantContext` execution inside single-tenant TX for `inbox_messages`, `notifications`, and async consumers | Cannot span multiple tenants in one TX; cannot modify `platform.plans` or `finance.journal_entries` directly outside `FinanceOS` contract |
| `pasal_readonly_bi` | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | Reporting view schema (`reporting` / approved views) + `app_security` | `SELECT` **only** on explicitly approved non-PII `WITH (security_invoker = true)` views under active `SET LOCAL app.current_tenant_id` | Zero `INSERT`/`UPDATE`/`DELETE`; zero direct base-table access to `identity.users`, `access.*`, or raw PII |

### 3.1 `PUBLIC`, Default Privileges & `SECURITY DEFINER` Hardening

- **Lock Down `PUBLIC`:** `REVOKE ALL ON SCHEMA public FROM PUBLIC;` and `REVOKE ALL ON ALL TABLES, SEQUENCES, FUNCTIONS IN SCHEMA ... FROM PUBLIC;`.
- **Default Privileges:** Under `pasal_migrator`, execute `ALTER DEFAULT PRIVILEGES FOR ROLE pasal_migrator REVOKE ALL ON TABLES/SEQUENCES/FUNCTIONS FROM PUBLIC;` so newly migrated objects never leak implicit access.
- **Views (`security_invoker = true`):** Every view created for API or BI use must specify `WITH (security_invoker = true)` (PostgreSQL 15+) so RLS checks run with the caller's role (`pasal_app_runtime` or `pasal_readonly_bi`), never bypassing RLS as `pasal_migrator`. Materialized views shared across tenants must not be exposed directly to runtime roles.
- **`SECURITY DEFINER` Functions:** Prohibited for general queries. Any strictly justified security-definer primitive (e.g., pre-tenant login subject lookup or inbound webhook tenant routing) must:
  1. Be owned by a narrowly privileged non-superuser role (`pasal_secdef_owner`, **no** `BYPASSRLS`),
  2. Set `SET search_path = pg_catalog, pg_temp` and schema-qualify all table references,
  3. `REVOKE ALL ON FUNCTION ... FROM PUBLIC` and `GRANT EXECUTE` solely to the single authorized runtime role,
  4. Validate all inputs strictly and enforce tenant context where applicable without dynamic SQL.

---

## 4. Tenant Context Trust Boundary

`SET LOCAL app.current_tenant_id = '<uuid>'` is **NOT** authentication and **NOT** authorization.

> **GUC Security Reality:** Any database session that can execute arbitrary SQL as `pasal_app_runtime` could issue `SET LOCAL app.current_tenant_id = '<another_tenant>'`. A custom PostgreSQL GUC is not cryptographically protected against an arbitrary-SQL client.

Therefore, the trust boundary holds **only** because all 7 invariants operate together:
1. **No Arbitrary Client SQL:** Neither users, web/Android clients, BI tools, nor `IntelligenceOS`/LLMs can execute free-form SQL against `pasal_app_runtime`. All queries are static parameterized queries inside backend domain modules.
2. **Trusted 7-Step Flow Before `SET LOCAL`:**
   - Authenticate user/device (`IdentityOS`) → Verify active membership (`AccessOS`) → Verify tenant `ACTIVE` (`TenantOS`) → Verify branch scope (`AccessOS`) → Verify RBAC permissions & maker/checker (`AccessOS`) → Verify plan entitlements (`SubscriptionOS`) → Only then call `db.withTenantContext(tenantId, actorId, fn)` which runs `BEGIN; SET LOCAL app.current_tenant_id = ...; ... COMMIT;`.
3. **Connection Pool Safety:** Because `SET LOCAL` binds exclusively to the active transaction and resets automatically on `COMMIT` or `ROLLBACK`, PgBouncer transaction pooling cannot leak tenant context across requests. Any query attempted without an active `withTenantContext` transaction fails closed (`safe_current_tenant_uuid()` returns `NULL` → 0 rows / RLS write rejection).

```mermaid
sequenceDiagram
    participant Client
    participant AuthZ as API + AccessOS
    participant Pool as PG Connection Pool
    participant DB as PostgreSQL (RLS)

    Client->>AuthZ: Request + Auth Token + X-Tenant-Id + X-Branch-Id
    AuthZ->>AuthZ: 1.Identity 2.Membership 3.Tenant 4.Branch 5.Permissions 6.Entitlements
    AuthZ->>Pool: Acquire connection and BEGIN
    AuthZ->>DB: SET LOCAL app.current_tenant_id = '<tenant_uuid>'
    AuthZ->>DB: SET LOCAL app.current_actor_id = '<user_uuid>'
    AuthZ->>DB: Parameterized domain SQL (Permissive AND Restrictive RLS)
    DB-->>AuthZ: Tenant-isolated result
    AuthZ->>DB: COMMIT or ROLLBACK (SET LOCAL cleared)
    Pool-->>AuthZ: Clean connection returned to pool
```

---

## 5. Background Workers & Platform Support Access

- **Background Workers (`pasal_worker_relay`):** Polls minimal dispatch envelopes from `messaging.outbox_events` (`FOR UPDATE SKIP LOCKED`), closes the relay transaction, and opens a fresh per-event transaction via `withTenantContext(event.tenantId, 'system:worker', ...)` before invoking any tenant domain handler. A single DB transaction never spans two tenants.
- **Platform Support Break-Glass:** `pasal_platform_runtime` cannot browse tenant sales, finance, or inventory tables. Exceptional customer-support inspection requires an explicit, time-bounded, ticket-referenced break-glass workflow logged immutably to both `platform.platform_audit_logs` and `access.audit_logs`.

See [Security Review](./security-review.md) for the complete 18-case positive and negative RLS verification matrix.
