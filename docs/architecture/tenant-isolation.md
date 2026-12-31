# Tenant Isolation & Database Security Architecture

- **Document Status:** Wave 0B.2.1 Security Policy, Migrator & Outbox Worker Consistency Closure
- **Owner-Approved Constraint:** [ADR-003: Shared PostgreSQL Database with Strict Tenant Isolation](./adrs/ADR-003-shared-database-tenancy.md)
- **Related Documents:** [Security Review](./security-review.md), [Access Control](./access-control.md), [Database Design](./database-design.md), [Migration Plan](./migration-plan.md)

---

## 1. Defence-in-Depth Isolation Model

Pasal stores multiple restaurant tenants in a shared PostgreSQL 16+ cluster. Isolation enforces **seven interlocking defence layers**:

1. **Non-Owner, Non-Bypass Runtime Roles:** Runtime roles (`pasal_app_runtime`, `pasal_worker_relay`, `pasal_platform_runtime`, `pasal_readonly_bi`) do **not** own tables, do **not** hold `SUPERUSER`, do **not** hold `BYPASSRLS` (`NOBYPASSRLS`), and are created with `NOINHERIT` and zero runtime role-to-role membership.
2. **Owner Subject to `FORCE ROW LEVEL SECURITY`:** Even `pasal_migrator` (table owner, `NOSUPERUSER`, `NOBYPASSRLS`, `NOINHERIT`) is bound by `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` on DML. `FORCE ROW LEVEL SECURITY` never confers `BYPASSRLS`, and PostgreSQL `row_security = off` **never** disables or bypasses RLS (when a policy applies, `row_security = off` raises an error rather than returning unrestricted rows; see [Migration Plan](./migration-plan.md)).
3. **Table-Class-Accurate `PERMISSIVE` + `RESTRICTIVE` Composition:** In PostgreSQL, effective row access equals `(any matching PERMISSIVE policy for the role) AND (all matching RESTRICTIVE policies for the role)`. A table with *only* `RESTRICTIVE` policies denies 100% of queries; conversely, a role targeted by a `RESTRICTIVE` policy without an explicit `PERMISSIVE` policy is still denied. Every role authorized to query or mutate a Class A–D table receives explicit `PERMISSIVE` policy coverage alongside appropriate `RESTRICTIVE` guardrails.
4. **Transaction-Local Tenant Context:** Every tenant transaction binds context strictly via `SET LOCAL app.current_tenant_id = '<uuid>'` inside `BEGIN ... COMMIT/ROLLBACK`—never session-level `SET`.
5. **Fail-Closed Context Parsing:** `app_security.safe_current_tenant_uuid()` validates UUID format via regex before casting and returns `NULL` on unset or malformed values, evaluating `tenant_id = NULL` to `UNKNOWN` (denied).
6. **Composite Tenant-Aware Foreign Keys:** Class D child tables reference `(tenant_id, parent_id)` on `target(tenant_id, id)`, preventing cross-tenant UUID linking.
7. **Server-Side AuthZ Before DB Context:** `AccessOS` verifies identity, membership, tenant status, branch scope, permissions, and entitlements before establishing `SET LOCAL`.

---

## 2. Four-Class Table Classification & Effective RLS Policies

Not all tables in Pasal carry a `tenant_id` column. Policies are strictly separated into **four table classes** across all 82 logical tables and 10 child tables ([Database Design](./database-design.md)):

### 2.1 Class A — Global Tenant Directory (`tenant.tenants`)

- **Table Characteristics:** Global tenant registry keyed by `id UUID PK` (no `tenant_id` column). `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` enabled.
- **Guardrail Rule:** Never apply a `TO PUBLIC` `tenant_id = ...` policy to `tenant.tenants` (column does not exist, and platform onboarding/lifecycle must stay separate from tenant operational books).
- **Exact Role Permissions on `tenant.tenants`:**
  - `pasal_migrator`: Table owner (DDL allowed; `NOSUPERUSER`, `NOBYPASSRLS`). Subject to `FORCE RLS` on DML; Pattern D global migration policy (`TO pasal_migrator`) applies only during declarative bootstrap/seed migrations (`DELETE` disallowed).
  - `pasal_platform_runtime`: Grants `SELECT, INSERT, UPDATE` (`DELETE` revoked — offboarding transitions `lifecycle_status` cleanly). `PERMISSIVE FOR SELECT, INSERT, UPDATE TO pasal_platform_runtime USING (true) WITH CHECK (true)`.
  - `pasal_app_runtime`: Grant `SELECT (id, slug, legal_name, trade_name, pan_vat_no, country_code, default_currency, timezone, lifecycle_status)` only (`INSERT`/`UPDATE`/`DELETE` denied). `PERMISSIVE FOR SELECT TO pasal_app_runtime USING (id = app_security.safe_current_tenant_uuid())`.
  - `pasal_worker_relay`: Grant `SELECT (id, default_currency, timezone, lifecycle_status)` only (`INSERT`/`UPDATE`/`DELETE` denied). `PERMISSIVE FOR SELECT TO pasal_worker_relay USING (id = app_security.safe_current_tenant_uuid())`.
  - `pasal_readonly_bi`: **DENIED** (zero `USAGE` on `tenant`, zero table grants, zero permissive policy).

### 2.2 Class B — Global Platform, Identity & Reference Tables (Per-Table Audit)

Class B tables have **distinct data sensitivities and access patterns** and never share a single generic policy. All Class B tables enforce `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` and **never** carry a `TO PUBLIC` `tenant_id` policy:

| Class B Table | Category & Sensitivity | `ENABLE` & `FORCE RLS` | `pasal_app_runtime` | `pasal_platform_runtime` | `pasal_worker_relay` | `pasal_readonly_bi` | Immutability / Notes |
|---|---|---|---|---|---|---|---|
| `platform.plans` | Global catalog (non-PII) | Yes / Yes | `SELECT` only (`USING (true)`) | `SELECT, INSERT, UPDATE` (`USING (true)`) | `SELECT` only (`USING (true)`) | **DENIED** | Deactivate via `is_active = false`; `DELETE` denied |
| `platform.plan_entitlements` | Global catalog (non-PII) | Yes / Yes | `SELECT` only (`USING (true)`) | `SELECT, INSERT, UPDATE, DELETE` (`USING (true)`) | `SELECT` only (`USING (true)`) | **DENIED** | Step 6 entitlement catalog; `pasal_migrator` Pattern D seed |
| `platform.platform_users` | Platform-only operator directory (High PII/Auth) | Yes / Yes | **DENIED** (no grant, no policy) | `SELECT, INSERT, UPDATE` (`USING (true)`) | **DENIED** | **DENIED** | `DELETE` denied; platform MFA operators only |
| `platform.platform_audit_logs` | Platform-only governance audit (**Append-only**) | Yes / Yes | **DENIED** | `SELECT, INSERT` only (`USING (true)`) | **DENIED** | **DENIED** | `UPDATE`/`DELETE` revoked from all roles + immutability trigger |
| `platform.platform_ledger_entries` | Platform-only SaaS books header (**Immutable once `POSTED`**) | Yes / Yes | **DENIED** | `SELECT, INSERT`; `UPDATE` `DRAFT` only | **DENIED** | **DENIED** | `DELETE` revoked; trigger blocks changes once `POSTED` |
| `platform.platform_ledger_lines` | Platform-only SaaS books lines (**Immutable once `POSTED`**) | Yes / Yes | **DENIED** | `SELECT, INSERT`; `UPDATE` while header `DRAFT` | **DENIED** | **DENIED** | `DELETE` revoked; `SUM(debit) == SUM(credit)` deferred check |
| `access.permissions` | Global RBAC permission catalog (Reference) | Yes / Yes | `SELECT` only (`USING (true)`) | `SELECT` only (`USING (true)`) | `SELECT` only (`USING (true)`) | **DENIED** | Schema-release seeded by `pasal_migrator` (Pattern D) |
| `identity.users` | Global auth subjects (High PII) | Yes / Yes | `SELECT` (actor or active-tenant member); `UPDATE` own `id` only; `INSERT` via `IdentityOS` (`pasal_secdef_owner`) | `SELECT (id, primary_email, display_name, status)` for platform-user / onboarding link | `SELECT (id, preferred_locale, status)` for active-tenant members inside `withTenantContext` | **DENIED** | `DELETE` denied (pseudonymization workflow only) |
| `identity.auth_identities` | Global credential links (**Critical auth secret boundary**) | Yes / Yes | `SELECT (id, user_id, provider)` own `user_id` only; pre-tenant lookup strictly via `pasal_secdef_owner` `SECURITY DEFINER`; `INSERT`/`UPDATE` own `user_id` | **DENIED** direct table access (platform auth uses `pasal_secdef_owner` lookup primitive) | **DENIED** | **DENIED** | PIN hash columns isolated from general reads; `DELETE` denied |
| `identity.sessions` | Global/tenant-context active sessions | Yes / Yes | `SELECT, INSERT, UPDATE` scoped to `user_id = safe_current_actor_uuid() AND (active_tenant_id IS NULL OR active_tenant_id = safe_current_tenant_uuid())` | `SELECT, INSERT, UPDATE` scoped to own `user_id = safe_current_actor_uuid()` | **DENIED** | **DENIED** | `DELETE` denied; revoked via `revoked_at` |
| `intelligence.ai_evaluations` | Mixed AI eval scores (`tenant_id NULL` platform benchmarks + tenant evals) | Yes / Yes | `SELECT, INSERT` strictly `tenant_id = safe_current_tenant_uuid()` (`tenant_id IS NULL` hidden) | `SELECT, INSERT` (`USING (true)` on non-PII evals) | `INSERT` strictly `tenant_id = safe_current_tenant_uuid()` in async eval TX | **DENIED** | `UPDATE`/`DELETE` denied (`Append-only` quality trace) |

### 2.3 Class C — Mixed & Tenant-Scoped Platform Tables (Reconciled Worker Boundaries)

Every Class C table enforces `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` and targets **only** authorized roles on its `RESTRICTIVE` guardrails (never `TO PUBLIC` where global/platform governance or dispatch workers operate).

**Explicit Resolution of the `platform.subscriptions` Worker Policy Defect:**
- `platform.subscriptions`, `platform.usage_meters`, and `platform.saas_invoices` are governed synchronously by `PlatformOS`/`SubscriptionOS` (`pasal_platform_runtime`) and read/metered synchronously by tenant API handlers (`pasal_app_runtime`). **`pasal_worker_relay` does NOT need direct access to these three tables.**
- Accordingly, `pasal_worker_relay` receives **zero** grants, **no** `PERMISSIVE` policy, and is **removed** from the `RESTRICTIVE` policies on `platform.subscriptions`, `platform.usage_meters`, and `platform.saas_invoices`. Any worker read against those tables fails cleanly (`permission denied`).
- Conversely, `pasal_worker_relay` **IS** explicitly authorized on `messaging.outbox_events`, `messaging.inbox_messages`, and `messaging.notification_templates`, with a **crucial architectural distinction** between cross-tenant outbox polling and single-tenant consumer execution:
  - **`messaging.outbox_events` (Dispatch Envelope Polling Only — No Worker `RESTRICTIVE` Policy):** `pasal_worker_relay` receives `PERMISSIVE` `SELECT` and `UPDATE` policies **without** a worker-specific `RESTRICTIVE` tenant policy so it can poll minimal dispatch envelopes across tenants (`FOR UPDATE SKIP LOCKED`), while `pasal_app_runtime` remains guarded by its role-targeted `RESTRICTIVE` tenant policy (`outbox_app_tenant_restrictive`). Cross-tenant `SELECT` is column-restricted (omitting `payload JSONB`) and `UPDATE` is column-restricted to `(status, attempts, next_retry_at)`. The relay **must close** its polling/claim transaction before opening a fresh per-event `withTenantContext(event.tenantId, ...)` transaction for consumer execution.
  - **`messaging.inbox_messages` & `messaging.notification_templates` (Per-Event Tenant Execution — Paired `PERMISSIVE` + `RESTRICTIVE`):** Executed inside per-event single-tenant `withTenantContext(event.tenantId, ...)` transactions (or explicit `tenant_id IS NULL` global platform context) and bound by **both** `PERMISSIVE` and `RESTRICTIVE` policies on `pasal_worker_relay`.

| Class C Table | `pasal_app_runtime` Effective Policy | `pasal_platform_runtime` Effective Policy | `pasal_worker_relay` Effective Policy |
|---|---|---|---|
| `platform.subscriptions` | `SELECT` (`PERMISSIVE` + `RESTRICTIVE`: `tenant_id = safe_current_tenant_uuid()`) | `SELECT, INSERT, UPDATE` (`PERMISSIVE`: `true`; `DELETE` denied) | **DENIED** (no grant, no `PERMISSIVE`, not in `RESTRICTIVE`) |
| `platform.usage_meters` | `SELECT, INSERT, UPDATE` (`PERMISSIVE` + `RESTRICTIVE`: `tenant_id = safe_current_tenant_uuid()`) | `SELECT, INSERT, UPDATE` (`PERMISSIVE`: `true`; `DELETE` denied) | **DENIED** (no grant, no policy) |
| `platform.saas_invoices` | `SELECT` (`PERMISSIVE` + `RESTRICTIVE`: `tenant_id = safe_current_tenant_uuid()`) | `SELECT, INSERT`; `UPDATE` pre-`ISSUED` (`PERMISSIVE`: `true`) | **DENIED** (no grant, no policy) |
| `messaging.outbox_events` | `SELECT, INSERT` (`PERMISSIVE` + `RESTRICTIVE`: `tenant_id = safe_current_tenant_uuid()`) | `SELECT, INSERT` (`PERMISSIVE`: `tenant_id IS NULL` for platform events; `SELECT` envelope) | **AUTHORIZED (Dispatch only; no worker `RESTRICTIVE`):** column-restricted `SELECT` (`id`, `tenant_id`, `event_type`, `event_version`, `aggregate_type`, `aggregate_id`, `trace_id`, `status`, `attempts`, `next_retry_at`, `created_at` — `payload` excluded) and `UPDATE (status, attempts, next_retry_at)` via `PERMISSIVE` policies (`WITH CHECK (status IN ('PENDING','PUBLISHED','FAILED','DLQ'))`); `INSERT`/`DELETE` withheld |
| `messaging.inbox_messages` | `SELECT, INSERT` (`PERMISSIVE` + `RESTRICTIVE`: `tenant_id = safe_current_tenant_uuid()`) | `SELECT` (`PERMISSIVE`: `true`) | **AUTHORIZED (Paired `PERMISSIVE` + `RESTRICTIVE`):** `SELECT, INSERT` (`(tenant_id IS NULL AND safe_current_tenant_uuid() IS NULL) OR tenant_id = safe_current_tenant_uuid()`) |
| `messaging.notification_templates` | `SELECT` (`tenant_id IS NULL OR tenant_id = safe_current_tenant_uuid()`); `INSERT, UPDATE, DELETE` (`tenant_id = safe_current_tenant_uuid()`) via paired `PERMISSIVE` + `RESTRICTIVE` | `SELECT, INSERT, UPDATE, DELETE` (`PERMISSIVE` + `RESTRICTIVE`: `tenant_id IS NULL` global defaults only) | **AUTHORIZED (Paired `PERMISSIVE` + `RESTRICTIVE`):** `SELECT` only (`tenant_id IS NULL OR tenant_id = safe_current_tenant_uuid()`) |

> **Outbox Safeguard Boundary & Documented Limitation (Wave 0B.2.1):**
> 1. Column-level `REVOKE ALL` + `GRANT UPDATE (status, attempts, next_retry_at)` enforces immutability of `id`, `tenant_id`, `event_type`, `event_version`, `aggregate_type`, `aggregate_id`, `payload`, `trace_id`, and `created_at` at the PostgreSQL privilege layer (RLS `WITH CHECK` alone cannot block column rewrites under table-wide `UPDATE`).
> 2. Omitting `payload` from `pasal_worker_relay`'s cross-tenant `SELECT` grant prevents unrestricted cross-tenant payload inspection during polling; consumers running inside `withTenantContext(event.tenantId, ...)` re-read authorized Class D aggregates directly (`(aggregate_type, aggregate_id)`) or, if raw `payload` is required, use a narrow `pasal_secdef_owner` `SECURITY DEFINER` getter asserting `tenant_id = app_security.safe_current_tenant_uuid()` (never cross-tenant).
> 3. **Known PostgreSQL `WITH CHECK` Limitation:** `WITH CHECK (status IN ('PENDING', 'PUBLISHED', 'FAILED', 'DLQ'))` validates allowed state labels only—it does not enforce monotonic state-machine transitions or per-worker claim leases across closed transactions. Concurrent relay safety therefore relies on `FOR UPDATE SKIP LOCKED` claiming a short visibility lease via `next_retry_at` inside the poll TX before closing it, paired with `messaging.inbox_messages` `UNIQUE(consumer_name, message_id)` idempotency; Wave 0C DDL/tests must verify transition/lease triggers or application state guards.

### 2.4 Class D — Ordinary Tenant-Owned Business Tables

- **Scope:** All 62 remaining logical tables + 8 Class D child tables carrying `tenant_id UUID NOT NULL` (`identity.devices`, `tenant.branches/business_settings/tax_profiles`, `access.*` except `permissions`, `catalog.*`, `sales.*`, `service.*`, `kitchen.*`, `inventory.*`, `procurement.*`, `finance.*`, `people.*`, `intelligence` except `ai_evaluations`, `messaging.notifications/notification_preferences/integrations/webhook_deliveries`).
- **Standard Policy Pair:** `ENABLE` + `FORCE ROW LEVEL SECURITY`, `PERMISSIVE FOR ALL TO pasal_app_runtime, pasal_worker_relay` (`tenant_id = safe_current_tenant_uuid()`) paired with `RESTRICTIVE FOR ALL TO PUBLIC` (`tenant_id = safe_current_tenant_uuid()`).
- **`TO PUBLIC` Placement Invariant:** The `TO PUBLIC` tenant guardrail is valid **only** on Class D tables (all of which define `tenant_id UUID NOT NULL`) and **must never** be attached to Class A, Class B, or mixed Class C tables.
- **Immutability & BI Subgroups:**
  - `pasal_app_runtime` has `UPDATE, DELETE` revoked (backed by immutability triggers) on `access.audit_logs`, `inventory.movements`, `finance.journal_entries`, `finance.journal_lines`, and post-`ISSUED` `sales.invoices` / `sales.credit_notes`.
  - `pasal_platform_runtime` holds **zero** default grants and **zero** permissive policies on Class D tables.
  - `pasal_readonly_bi` holds **zero** write grants and **zero** direct PII table grants; reads only approved non-PII `WITH (security_invoker = true)` views in `reporting` under active `SET LOCAL app.current_tenant_id`.

### 2.5 Canonical SQL Policy Patterns (Wave 0C+ DDL Templates — Not Executed in Wave 0B.2)

```sql
-- Safe fail-closed UUID helpers (owned by pasal_migrator; SECURITY INVOKER; fixed search_path)
CREATE OR REPLACE FUNCTION app_security.safe_current_tenant_uuid()
RETURNS uuid LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog AS $$
  SELECT CASE
    WHEN NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    THEN NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    ELSE NULL
  END;
$$;

CREATE OR REPLACE FUNCTION app_security.safe_current_actor_uuid()
RETURNS uuid LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog AS $$
  SELECT CASE
    WHEN NULLIF(current_setting('app.current_actor_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    THEN NULLIF(current_setting('app.current_actor_id', true), '')::uuid
    ELSE NULL
  END;
$$;

-- CLASS A (tenant.tenants): Global directory; no TO PUBLIC tenant_id guardrail
ALTER TABLE tenant.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant.tenants FORCE ROW LEVEL SECURITY;

CREATE POLICY tenants_platform_governance ON tenant.tenants
  AS PERMISSIVE FOR ALL TO pasal_platform_runtime
  USING (true) WITH CHECK (true);

CREATE POLICY tenants_runtime_self_read ON tenant.tenants
  AS PERMISSIVE FOR SELECT TO pasal_app_runtime, pasal_worker_relay
  USING (id = app_security.safe_current_tenant_uuid());

-- CLASS B Example (access.permissions vs platform.platform_users vs identity.users)
ALTER TABLE access.permissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE access.permissions FORCE ROW LEVEL SECURITY;
CREATE POLICY permissions_ref_read ON access.permissions
  AS PERMISSIVE FOR SELECT TO pasal_app_runtime, pasal_platform_runtime, pasal_worker_relay
  USING (true);

ALTER TABLE platform.platform_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.platform_users FORCE ROW LEVEL SECURITY;
CREATE POLICY platform_users_platform_only ON platform.platform_users
  AS PERMISSIVE FOR ALL TO pasal_platform_runtime
  USING (true) WITH CHECK (true);

ALTER TABLE identity.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE identity.users FORCE ROW LEVEL SECURITY;
CREATE POLICY users_actor_or_tenant_member_read ON identity.users
  AS PERMISSIVE FOR SELECT TO pasal_app_runtime
  USING (
    id = app_security.safe_current_actor_uuid()
    OR EXISTS (
      SELECT 1 FROM access.memberships m
      WHERE m.user_id = identity.users.id
        AND m.tenant_id = app_security.safe_current_tenant_uuid()
    )
  );
CREATE POLICY users_self_update ON identity.users
  AS PERMISSIVE FOR UPDATE TO pasal_app_runtime
  USING (id = app_security.safe_current_actor_uuid())
  WITH CHECK (id = app_security.safe_current_actor_uuid());
CREATE POLICY users_worker_locale_read ON identity.users
  AS PERMISSIVE FOR SELECT TO pasal_worker_relay
  USING (
    EXISTS (
      SELECT 1 FROM access.memberships m
      WHERE m.user_id = identity.users.id
        AND m.tenant_id = app_security.safe_current_tenant_uuid()
    )
  );
CREATE POLICY users_platform_link_read ON identity.users
  AS PERMISSIVE FOR SELECT TO pasal_platform_runtime
  USING (true);

-- CLASS C Example (platform.subscriptions): Worker explicitly excluded from both PERMISSIVE & RESTRICTIVE
ALTER TABLE platform.subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.subscriptions FORCE ROW LEVEL SECURITY;

CREATE POLICY subscriptions_app_read_permissive ON platform.subscriptions
  AS PERMISSIVE FOR SELECT TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY subscriptions_app_restrictive ON platform.subscriptions
  AS RESTRICTIVE FOR ALL TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY subscriptions_platform_permissive ON platform.subscriptions
  AS PERMISSIVE FOR ALL TO pasal_platform_runtime
  USING (true) WITH CHECK (true);

-- CLASS C Example (messaging.outbox_events):
-- Deliberate separation:
--   * pasal_app_runtime has paired PERMISSIVE + RESTRICTIVE tenant isolation.
--   * pasal_worker_relay has PERMISSIVE dispatch-only policies + column-restricted GRANTs
--     (NO worker-specific RESTRICTIVE policy, preserving authorized cross-tenant envelope polling;
--      poll TX must commit/close before opening per-event withTenantContext(event.tenantId, ...)).
REVOKE ALL ON messaging.outbox_events FROM PUBLIC, pasal_app_runtime, pasal_platform_runtime, pasal_worker_relay, pasal_readonly_bi;
GRANT SELECT, INSERT ON messaging.outbox_events TO pasal_app_runtime;
GRANT SELECT, INSERT ON messaging.outbox_events TO pasal_platform_runtime;
GRANT SELECT (id, tenant_id, event_type, event_version, aggregate_type, aggregate_id, trace_id, status, attempts, next_retry_at, created_at)
  ON messaging.outbox_events TO pasal_worker_relay;
GRANT UPDATE (status, attempts, next_retry_at)
  ON messaging.outbox_events TO pasal_worker_relay;

ALTER TABLE messaging.outbox_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE messaging.outbox_events FORCE ROW LEVEL SECURITY;

CREATE POLICY outbox_app_tenant_permissive ON messaging.outbox_events
  AS PERMISSIVE FOR SELECT TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY outbox_app_tenant_insert_permissive ON messaging.outbox_events
  AS PERMISSIVE FOR INSERT TO pasal_app_runtime
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY outbox_app_tenant_restrictive ON messaging.outbox_events
  AS RESTRICTIVE FOR ALL TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY outbox_worker_relay_permissive ON messaging.outbox_events
  AS PERMISSIVE FOR SELECT TO pasal_worker_relay
  USING (true);
CREATE POLICY outbox_worker_relay_update_permissive ON messaging.outbox_events
  AS PERMISSIVE FOR UPDATE TO pasal_worker_relay
  USING (true) WITH CHECK (status IN ('PENDING', 'PUBLISHED', 'FAILED', 'DLQ'));

CREATE POLICY outbox_platform_events_permissive ON messaging.outbox_events
  AS PERMISSIVE FOR INSERT TO pasal_platform_runtime
  WITH CHECK (tenant_id IS NULL);
CREATE POLICY outbox_platform_select_permissive ON messaging.outbox_events
  AS PERMISSIVE FOR SELECT TO pasal_platform_runtime
  USING (tenant_id IS NULL);

-- CLASS C Example (messaging.inbox_messages): Paired PERMISSIVE + RESTRICTIVE for app & worker inside event TX
REVOKE ALL ON messaging.inbox_messages FROM PUBLIC, pasal_app_runtime, pasal_platform_runtime, pasal_worker_relay, pasal_readonly_bi;
GRANT SELECT, INSERT ON messaging.inbox_messages TO pasal_app_runtime, pasal_worker_relay;
GRANT SELECT ON messaging.inbox_messages TO pasal_platform_runtime;

ALTER TABLE messaging.inbox_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE messaging.inbox_messages FORCE ROW LEVEL SECURITY;

CREATE POLICY inbox_app_permissive ON messaging.inbox_messages
  AS PERMISSIVE FOR ALL TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY inbox_app_restrictive ON messaging.inbox_messages
  AS RESTRICTIVE FOR ALL TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY inbox_worker_permissive ON messaging.inbox_messages
  AS PERMISSIVE FOR ALL TO pasal_worker_relay
  USING (
    (tenant_id IS NULL AND app_security.safe_current_tenant_uuid() IS NULL)
    OR tenant_id = app_security.safe_current_tenant_uuid()
  )
  WITH CHECK (
    (tenant_id IS NULL AND app_security.safe_current_tenant_uuid() IS NULL)
    OR tenant_id = app_security.safe_current_tenant_uuid()
  );
CREATE POLICY inbox_worker_restrictive ON messaging.inbox_messages
  AS RESTRICTIVE FOR ALL TO pasal_worker_relay
  USING (
    (tenant_id IS NULL AND app_security.safe_current_tenant_uuid() IS NULL)
    OR tenant_id = app_security.safe_current_tenant_uuid()
  )
  WITH CHECK (
    (tenant_id IS NULL AND app_security.safe_current_tenant_uuid() IS NULL)
    OR tenant_id = app_security.safe_current_tenant_uuid()
  );

CREATE POLICY inbox_platform_select_permissive ON messaging.inbox_messages
  AS PERMISSIVE FOR SELECT TO pasal_platform_runtime
  USING (true);

-- CLASS C Example (messaging.notification_templates): Paired PERMISSIVE + RESTRICTIVE (global fallback + tenant overrides)
REVOKE ALL ON messaging.notification_templates FROM PUBLIC, pasal_app_runtime, pasal_platform_runtime, pasal_worker_relay, pasal_readonly_bi;
GRANT SELECT, INSERT, UPDATE, DELETE ON messaging.notification_templates TO pasal_app_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON messaging.notification_templates TO pasal_platform_runtime;
GRANT SELECT ON messaging.notification_templates TO pasal_worker_relay;

ALTER TABLE messaging.notification_templates ENABLE ROW LEVEL SECURITY;
ALTER TABLE messaging.notification_templates FORCE ROW LEVEL SECURITY;

CREATE POLICY notif_templates_app_select_permissive ON messaging.notification_templates
  AS PERMISSIVE FOR SELECT TO pasal_app_runtime
  USING (tenant_id IS NULL OR tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_insert_permissive ON messaging.notification_templates
  AS PERMISSIVE FOR INSERT TO pasal_app_runtime
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_update_permissive ON messaging.notification_templates
  AS PERMISSIVE FOR UPDATE TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_delete_permissive ON messaging.notification_templates
  AS PERMISSIVE FOR DELETE TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_select_restrictive ON messaging.notification_templates
  AS RESTRICTIVE FOR SELECT TO pasal_app_runtime
  USING (tenant_id IS NULL OR tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_insert_restrictive ON messaging.notification_templates
  AS RESTRICTIVE FOR INSERT TO pasal_app_runtime
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_update_restrictive ON messaging.notification_templates
  AS RESTRICTIVE FOR UPDATE TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_app_delete_restrictive ON messaging.notification_templates
  AS RESTRICTIVE FOR DELETE TO pasal_app_runtime
  USING (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY notif_templates_worker_select_permissive ON messaging.notification_templates
  AS PERMISSIVE FOR SELECT TO pasal_worker_relay
  USING (tenant_id IS NULL OR tenant_id = app_security.safe_current_tenant_uuid());
CREATE POLICY notif_templates_worker_restrictive ON messaging.notification_templates
  AS RESTRICTIVE FOR SELECT TO pasal_worker_relay
  USING (tenant_id IS NULL OR tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY notif_templates_platform_permissive ON messaging.notification_templates
  AS PERMISSIVE FOR ALL TO pasal_platform_runtime
  USING (tenant_id IS NULL) WITH CHECK (tenant_id IS NULL);
CREATE POLICY notif_templates_platform_restrictive ON messaging.notification_templates
  AS RESTRICTIVE FOR ALL TO pasal_platform_runtime
  USING (tenant_id IS NULL) WITH CHECK (tenant_id IS NULL);

-- CLASS D Example (sales.orders): Paired role PERMISSIVE + TO PUBLIC RESTRICTIVE guardrail
ALTER TABLE sales.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales.orders FORCE ROW LEVEL SECURITY;

CREATE POLICY orders_runtime_permissive ON sales.orders
  AS PERMISSIVE FOR ALL TO pasal_app_runtime, pasal_worker_relay
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());

CREATE POLICY orders_public_tenant_guardrail_restrictive ON sales.orders
  AS RESTRICTIVE FOR ALL TO PUBLIC
  USING (tenant_id = app_security.safe_current_tenant_uuid())
  WITH CHECK (tenant_id = app_security.safe_current_tenant_uuid());
```

---

## 3. Canonical Five-Role Effective-Access Matrix & Object Hardening

Every role uses `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, zero implicit `PUBLIC` access, and explicit schema `USAGE` + object grants.

### 3.1 Role Baseline, Schema `USAGE`, Sequence & Function Grants

| Role | Role Attributes | Schema `USAGE` Granted | Function & Sequence Privileges | `PUBLIC` / Inheritance Hardening |
|---|---|---|---|---|
| `pasal_migrator` | `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; object owner | All 14 schemas + `app_security` + `reporting` | Owner DDL (`CREATE`, `ALTER`, `DROP`, `GRANT`, `CREATE POLICY`); Pattern A/B/D DML strictly bound by `FORCE RLS` | Executes `ALTER DEFAULT PRIVILEGES FOR ROLE pasal_migrator REVOKE ALL ... FROM PUBLIC` |
| `pasal_app_runtime` | `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `identity`, `tenant`, `access`, `catalog`, `sales`, `service`, `kitchen`, `inventory`, `procurement`, `finance`, `people`, `intelligence`, `messaging`, `app_security`, `platform` (`USAGE` only for `plans`/`subscriptions`/`usage_meters`/`saas_invoices`) | `EXECUTE` on `app_security.safe_current_*` + explicit `pasal_secdef_owner` login/webhook primitives; `USAGE` on operational sequences only | Zero membership in/from any other role; zero `reporting` schema `USAGE` unless API needs it |
| `pasal_platform_runtime` | `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `platform`, `tenant` (`tenants` only), `access` (`permissions` only), `identity` (`users` col read), `intelligence` (`ai_evaluations`), `messaging` (platform events/templates), `app_security` | `EXECUTE` on `app_security.safe_current_*` + explicit platform auth lookup; `USAGE` on `platform` sequences | Zero `USAGE` on `sales`, `finance`, `inventory`, `kitchen`, `procurement`, `people`, `catalog`, `service` |
| `pasal_worker_relay` | `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `messaging`, `tenant` (`tenants` read), `access`, `identity` (`users` locale read), operational target schemas (`catalog`, `sales`, `service`, `kitchen`, `inventory`, `procurement`, `finance`, `people`, `intelligence`), `app_security` | `EXECUTE` on `app_security.safe_current_*`; zero sequence admin | Zero `USAGE` on `platform` (`SELECT` only via `platform.plans`/`plan_entitlements` if explicitly granted, or omit `platform` completely where unused; here `platform` `USAGE` granted strictly for `plans`/`plan_entitlements` read) |
| `pasal_readonly_bi` | `LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; non-owner | `reporting` (approved non-PII `security_invoker = true` views only) + `app_security` | `EXECUTE` on `app_security.safe_current_tenant_uuid()` only | Zero `USAGE` on `identity`, `access`, `platform`, or base operational schemas |

### 3.2 Complete Effective-Access Matrix (Table × Role)

| Class | Table / Subgroup | `pasal_migrator` (Owner, `FORCE RLS`) | `pasal_app_runtime` | `pasal_platform_runtime` | `pasal_worker_relay` | `pasal_readonly_bi` |
|---|---|---|---|---|---|---|
| **Class A** | `tenant.tenants` | DDL (`ALTER`/`POLICY`); Pattern D seed DML | `SELECT` non-secret cols (`id = ctx`) | `SELECT, INSERT, UPDATE` (`true`); `DELETE` denied | `SELECT` minimal ctx cols (`id = ctx`) | **DENIED** |
| **Class B** | `platform.plans` | DDL; Pattern D `INSERT`/`UPDATE` seed | `SELECT` (`true`) | `SELECT, INSERT, UPDATE` (`true`) | `SELECT` (`true`) | **DENIED** |
| **Class B** | `platform.plan_entitlements` | DDL; Pattern D seed DML | `SELECT` (`true`) | `SELECT, INSERT, UPDATE, DELETE` (`true`) | `SELECT` (`true`) | **DENIED** |
| **Class B** | `platform.platform_users` | DDL only | **DENIED** | `SELECT, INSERT, UPDATE` (`true`) | **DENIED** | **DENIED** |
| **Class B** | `platform.platform_audit_logs` | DDL only (`UPDATE`/`DELETE` locked) | **DENIED** | `SELECT, INSERT` only (**Append-only**) | **DENIED** | **DENIED** |
| **Class B** | `platform.platform_ledger_entries` | DDL only | **DENIED** | `SELECT, INSERT`; `UPDATE` `DRAFT` only | **DENIED** | **DENIED** |
| **Class B** | `platform.platform_ledger_lines` | DDL only | **DENIED** | `SELECT, INSERT`; `UPDATE` `DRAFT` only | **DENIED** | **DENIED** |
| **Class B** | `access.permissions` | DDL; Pattern D `INSERT`/`UPDATE` seed | `SELECT` (`true`) | `SELECT` (`true`) | `SELECT` (`true`) | **DENIED** |
| **Class B** | `identity.users` | DDL only | `SELECT` (actor or active-tenant member); `UPDATE` self `id` | `SELECT (id, primary_email, display_name, status)` | `SELECT (id, preferred_locale, status)` active-tenant members | **DENIED** |
| **Class B** | `identity.auth_identities` | DDL only | `SELECT (id, user_id, provider)` / `INSERT` / `UPDATE` own `user_id` (+ `pasal_secdef_owner` lookup) | **DENIED** direct table access | **DENIED** | **DENIED** |
| **Class B** | `identity.sessions` | DDL only | `SELECT, INSERT, UPDATE` own `user_id` + tenant/null ctx | `SELECT, INSERT, UPDATE` own `user_id` | **DENIED** | **DENIED** |
| **Class B** | `intelligence.ai_evaluations` | DDL only | `SELECT, INSERT` (`tenant_id = ctx`) | `SELECT, INSERT` (`true`) | `INSERT` (`tenant_id = ctx`) | **DENIED** |
| **Class C** | `platform.subscriptions` | DDL; Pattern A/B if ever backfilled | `SELECT` (`tenant_id = ctx`) | `SELECT, INSERT, UPDATE` (`true`) | **DENIED** (explicitly excluded) | **DENIED** |
| **Class C** | `platform.usage_meters` | DDL; Pattern A/B if ever backfilled | `SELECT, INSERT, UPDATE` (`tenant_id = ctx`) | `SELECT, INSERT, UPDATE` (`true`) | **DENIED** (explicitly excluded) | **DENIED** |
| **Class C** | `platform.saas_invoices` | DDL; Pattern A/B if ever backfilled | `SELECT` (`tenant_id = ctx`) | `SELECT, INSERT`; `UPDATE` pre-`ISSUED` (`true`) | **DENIED** (explicitly excluded) | **DENIED** |
| **Class C** | `messaging.outbox_events` | DDL only | `SELECT, INSERT` (`tenant_id = ctx`) | `SELECT, INSERT` (`tenant_id IS NULL`) | `SELECT` envelope cols (no `payload`), `UPDATE (status, attempts, next_retry_at)` (`PERMISSIVE` dispatch only; no worker `RESTRICTIVE`) | **DENIED** |
| **Class C** | `messaging.inbox_messages` | DDL only | `SELECT, INSERT` (`tenant_id = ctx`) | `SELECT` (`true`) | `SELECT, INSERT` (`tenant_id = ctx` or `NULL` in global TX) | **DENIED** |
| **Class C** | `messaging.notification_templates` | DDL; Pattern D `tenant_id IS NULL` defaults | `SELECT` (`NULL` or `ctx`); `INSERT, UPDATE, DELETE` (`tenant_id = ctx`) | `SELECT, INSERT, UPDATE, DELETE` (`tenant_id IS NULL`) | `SELECT` (`NULL` or `ctx`) | **DENIED** |
| **Class D** | Operational Mutable Tables (incl. `devices`, `catalog.*`, `sales.orders`, `service.*`, `kitchen.*`, `inventory.items/batches/reservations/stocktakes/wastage`, `procurement.*`, `people.*`, `intelligence.*`) | DDL; Pattern A/B DML only | `SELECT, INSERT, UPDATE` (`DELETE` only on non-financial drafts/allocations where specified; `tenant_id = ctx`) | **DENIED** (audited break-glass workflow only) | `SELECT, INSERT, UPDATE` strictly inside per-event `withTenantContext` (`tenant_id = ctx`) | **DENIED** direct tables (`SELECT` via approved `reporting` views only) |
| **Class D** | Immutable / Append-Only Business Tables (`access.audit_logs`, `inventory.movements`, `finance.journal_entries`, `finance.journal_lines`, `sales.invoices` & `sales.credit_notes` post-`ISSUED`) | DDL only (`UPDATE`/`DELETE` restricted by trigger) | `SELECT, INSERT` only (`UPDATE, DELETE` revoked + immutability triggers; controlled reversal/status fn only) | **DENIED** | `SELECT, INSERT` only where consumer contract invokes domain ledger/stock service (`tenant_id = ctx`) | `SELECT` on non-PII `reporting` financial/sales views only (`security_invoker = true`) |
| **Views** | `reporting.*` (`WITH (security_invoker = true)`) | Owner DDL | `SELECT` optional (`tenant_id = ctx`) | **DENIED** | **DENIED** | `SELECT` (`tenant_id = ctx` enforced on caller!) |

### 3.3 `PUBLIC`, Views & `SECURITY DEFINER` Hardening

- **Lock Down `PUBLIC`:** `REVOKE ALL ON SCHEMA public FROM PUBLIC;`, `REVOKE ALL ON ALL TABLES, SEQUENCES, FUNCTIONS IN SCHEMA ... FROM PUBLIC;`, and `ALTER DEFAULT PRIVILEGES FOR ROLE pasal_migrator REVOKE ALL ON TABLES, SEQUENCES, FUNCTIONS FROM PUBLIC;`.
- **Views (`security_invoker = true`):** All API/BI views must specify `WITH (security_invoker = true)` (PostgreSQL 15+) so RLS runs as the caller (`pasal_app_runtime` or `pasal_readonly_bi`), never as `pasal_migrator`. Shared cross-tenant materialized views are prohibited from runtime/BI role access.
- **`SECURITY DEFINER` Functions:** Prohibited for general queries. Narrow pre-tenant auth or webhook tenant-lookup primitives must:
  1. Be owned by dedicated non-superuser, non-bypass role `pasal_secdef_owner` (`NOLOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`) holding `SELECT` only on the specific lookup column(s),
  2. Pin `SET search_path = pg_catalog, pg_temp` with schema-qualified SQL,
  3. `REVOKE ALL ON FUNCTION ... FROM PUBLIC` and `GRANT EXECUTE` solely to the single authorized runtime role,
  4. Never execute dynamic SQL or return unconstrained rowsets.

---

## 4. Tenant Context Trust Boundary

`SET LOCAL app.current_tenant_id = '<uuid>'` is **NOT** authentication and **NOT** authorization.

> **GUC Security Reality:** Any session permitted to execute arbitrary SQL as `pasal_app_runtime` could issue `SET LOCAL app.current_tenant_id = '<another_tenant>'`. PostgreSQL GUCs are not cryptographic capability tokens.

Therefore, isolation holds **only** because all 7 invariants operate together:
1. **No Arbitrary Client SQL:** Users, Android/Web clients, BI tools, and LLMs can never run arbitrary SQL against `pasal_app_runtime`.
2. **Trusted 7-Step Flow Before `SET LOCAL`:** Authenticate (`IdentityOS`) → Verify membership (`AccessOS`) → Verify tenant `ACTIVE` (`TenantOS`) → Verify branch scope (`AccessOS`) → Verify RBAC/maker-checker (`AccessOS`) → Verify entitlements (`SubscriptionOS`) → Only then run `db.withTenantContext(tenantId, actorId, fn)` (`BEGIN; SET LOCAL ...; ... COMMIT;`).
3. **Transaction Pooling Safety:** `SET LOCAL` resets automatically on `COMMIT`/`ROLLBACK` under PgBouncer transaction pooling. Missing or malformed context evaluates `safe_current_tenant_uuid()` to `NULL`, failing closed.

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

- **Background Workers (`pasal_worker_relay`):** Executes strictly across separate short transactions:
  1. **Phase 1 (Cross-Tenant Envelope Poll/Claim TX):** Polls minimal dispatch envelope columns (`payload` excluded) from `messaging.outbox_events` (`FOR UPDATE SKIP LOCKED`), advances a short retry visibility lease on `next_retry_at`, and **closes the polling/claim transaction** before processing any event. Cross-tenant polling never touches tenant business tables or unrestricted payload data.
  2. **Phase 2 (Single-Tenant Consumer TX):** Opens a fresh per-event transaction via `withTenantContext(event.tenantId, ...)` (or explicit `tenant_id IS NULL` platform scope), executes tenant-scoped consumer writes (protected by Class D `PERMISSIVE` + `TO PUBLIC` `RESTRICTIVE` RLS), records deduplication in `messaging.inbox_messages`, and reads `messaging.notification_templates` (both protected by paired `PERMISSIVE` + `RESTRICTIVE` worker policies).
  3. **Phase 3 (Short Status Update TX):** Updates only `(status, attempts, next_retry_at)` (`PUBLISHED`, `FAILED`, or `DLQ`). A single database transaction never processes business logic across multiple tenants, and `pasal_worker_relay` never holds general cross-tenant access to Class D tenant business tables.
- **Platform Support Break-Glass:** `pasal_platform_runtime` has zero access to Class D tenant operational tables (`sales.*`, `finance.*`, `inventory.*`). Any exceptional support inspection requires a time-bounded, ticket-referenced break-glass workflow audited immutably to `platform.platform_audit_logs` and `access.audit_logs`.

See [Security Review](./security-review.md) for the complete 30-case positive and negative RLS and migration verification matrix.
