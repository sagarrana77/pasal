# Tenant Isolation & Database Security Architecture

**Document Status:** Wave 0A Architecture Foundation  
**Owner-Approved Constraint:** [ADR-003: Shared PostgreSQL Database with Strict Tenant Isolation](./adrs/ADR-003-shared-database-tenancy.md)  
**Related Documents:** [Access Control](./access-control.md), [Database Design](./database-design.md), [Threat Model](./threat-model.md)

---

## 1. Defence-in-Depth Isolation Model

Pasal stores multiple restaurant tenants in a shared PostgreSQL cluster. Isolation never relies on a single control (such as an application-layer `WHERE` clause). Instead, it enforces **seven interlocking defence layers**:

1. **Non-Owner, Non-Bypass Runtime Role:** Application and worker connections use a dedicated PostgreSQL role (`pasal_app_runtime`) that does **not** own tables, does **not** hold `SUPERUSER`, and does **not** hold `BYPASSRLS`.
2. **Mandatory `ENABLE` + `FORCE ROW LEVEL SECURITY`:** Every tenant-scoped table enables and forces RLS so even table-level mistakes fail closed (`0` rows returned, writes rejected).
3. **Transaction-Local Tenant Context:** Every connection pool checkout binds tenant scope strictly for the duration of a single transaction using `SET LOCAL` (never session-level `SET`, preventing connection-pool bleed).
4. **Fail-Closed Default Context:** If `app.current_tenant_id` is unset or empty, `NULLIF(current_setting('app.current_tenant_id', true), '')::uuid` evaluates to `NULL`, and `tenant_id = NULL` evaluates to `UNKNOWN` (denied).
5. **Composite Tenant-Aware Foreign Keys:** Child tables reference `(tenant_id, parent_id)` instead of `(parent_id)` alone, preventing cross-tenant object linking even if an attacker supplies a valid UUID from another tenant.
6. **Server-Side Membership & Branch Validation:** Request headers or JWTs never determine tenant access alone; `AccessOS` verifies active membership and branch scope before opening the tenant DB transaction.
7. **Separate Platform Administration Scope:** `PlatformOS` and `SubscriptionOS` operate through an explicit platform scope/role boundary, preventing accidental cross-contamination with tenant operational queries.

---

## 2. Database Role Separation & Grant Matrix

| PostgreSQL Role | Purpose | Privileges | `BYPASSRLS` | Owns Tables |
|---|---|---|---|---|
| `pasal_migrator` | CI/CD schema migrations only | DDL (`CREATE`, `ALTER`, `GRANT`, `CREATE POLICY`) | No (excluded from runtime) | Yes |
| `pasal_app_runtime` | API server (`pasal-core-api`) | `SELECT`, `INSERT`, `UPDATE`, `DELETE` (minus `UPDATE`/`DELETE` on immutable ledger/audit/movement tables) | **NO** | **NO** |
| `pasal_worker_relay` | Outbox/inbox & async tenant workers | `messaging.outbox_events` dispatch + per-tenant `withTenantContext` execution | **NO** | **NO** |
| `pasal_platform_runtime` | Web Platform Admin & SubscriptionOS API | `platform.*` read/write + restricted `tenant.tenants` directory/lifecycle scope | **NO** | **NO** |
| `pasal_readonly_bi` | Approved read-only reporting (future) | `SELECT` on approved non-PII `security_invoker` views only | **NO** | **NO** |

### 2.1 Critical Correction: Permissive + Restrictive RLS Policy Pattern

> **Wave 0B Security Fix:** Wave 0A previously illustrated only an `AS RESTRICTIVE` policy. In PostgreSQL, enabling RLS with *only* `RESTRICTIVE` policies and zero `PERMISSIVE` policies denies **every** query (including valid same-tenant access), because PostgreSQL requires at least one `PERMISSIVE` policy (`OR`-combined) to pass before applying `RESTRICTIVE` policies (`AND`-combined).

Every tenant-scoped table **must** define **both** an explicit `PERMISSIVE` role-access policy and a `RESTRICTIVE` fail-closed tenant-isolation guardrail:

```sql
-- Standard policy pattern for every tenant-scoped table (Wave 0C+ DDL template)
ALTER TABLE sales.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales.orders FORCE ROW LEVEL SECURITY;

-- 1. Intentional PERMISSIVE policy granting access to authorized runtime roles
--    ONLY when transaction-local tenant context matches the row's tenant_id.
CREATE POLICY orders_runtime_access_permissive ON sales.orders
  AS PERMISSIVE
  FOR ALL
  TO pasal_app_runtime, pasal_worker_relay
  USING (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  )
  WITH CHECK (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  );

-- 2. RESTRICTIVE guardrail ensuring no future permissive policy (e.g. branch or role filter)
--    can ever widen access across tenant boundaries.
CREATE POLICY orders_tenant_boundary_restrictive ON sales.orders
  AS RESTRICTIVE
  FOR ALL
  TO PUBLIC
  USING (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  )
  WITH CHECK (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  );
```

- **Why Both Policies Matter:** `PERMISSIVE` enables legitimate same-tenant reads/writes for `pasal_app_runtime` and `pasal_worker_relay` (and denies ungranted roles), while `RESTRICTIVE` guarantees no future feature-specific permissive policy can accidentally leak another tenant's rows.
- **No `UPDATE`/`DELETE` on Immutable Tables:** `REVOKE UPDATE, DELETE ON finance.journal_entries, finance.journal_lines, access.audit_logs, inventory.movements, platform.platform_audit_logs FROM pasal_app_runtime, pasal_worker_relay, pasal_platform_runtime;`

---

## 3. Indirect Access Paths, Views & `SECURITY DEFINER` Hardening

1. **Views (`security_invoker = true`):** All PostgreSQL views queried by runtime roles must be created with `WITH (security_invoker = true)` (PostgreSQL 15+) so RLS policies evaluate under the caller's role (`pasal_app_runtime`), never the view owner (`pasal_migrator`).
2. **`SECURITY DEFINER` Function Restrictions:** Avoid `SECURITY DEFINER` functions for routine queries. Where strictly required (e.g., narrow outbox relay dequeue or credential-lookup helper):
   - Always pin `SET search_path = pg_catalog, pg_temp`.
   - `REVOKE ALL ON FUNCTION ... FROM PUBLIC;` and `GRANT EXECUTE` solely to the single authorized runtime role.
   - Never accept arbitrary SQL or dynamic table identifiers.
3. **Materialized Views:** Never expose shared multi-tenant materialized views directly to `pasal_app_runtime`; either partition/filter behind RLS-enforced tables or scope reporting queries through `withTenantContext`.

---

## 4. Transaction-Local Context & Connection Pool Safety

```mermaid
sequenceDiagram
    participant Client
    participant AuthZ as API + AccessOS
    participant Pool as PG Connection Pool
    participant DB as PostgreSQL (RLS)

    Client->>AuthZ: Request + Auth Token + X-Tenant-Id + X-Branch-Id
    AuthZ->>AuthZ: Verify Identity + Membership + Branch + Permissions + Entitlements
    AuthZ->>Pool: Acquire connection and BEGIN
    AuthZ->>DB: SET LOCAL app.current_tenant_id = '<tenant_uuid>'
    AuthZ->>DB: SET LOCAL app.current_actor_id = '<user_uuid>'
    AuthZ->>DB: Execute domain queries (Permissive AND Restrictive RLS)
    AuthZ->>DB: COMMIT (SET LOCAL automatically cleared)
    Pool-->>AuthZ: Clean connection returned to pool
```

- **Pool Safety Rule:** Running any tenant query outside an explicit transaction block with `SET LOCAL` is blocked by the DB gateway (`db.withTenantContext(...)`). Because `SET LOCAL` is scoped strictly to the active transaction and automatically cleared on `COMMIT` or `ROLLBACK`, PgBouncer transaction pooling cannot suffer cross-tenant session bleed. Session-level `SET` is forbidden.

---

## 5. Background Workers & Platform Administration Scope

### 5.1 Background Workers (`pasal_worker_relay`)
- Workers never hold `BYPASSRLS`.
- `messaging.outbox_events` uses a dedicated scoped relay policy allowing `pasal_worker_relay` to `SELECT ... FOR UPDATE SKIP LOCKED` pending event envelopes (`id`, `tenant_id`, `event_type`, `status`) and update dispatch state.
- Before invoking any domain consumer, the worker closes the relay transaction and opens a **per-event tenant transaction** via `withTenantContext(event.tenantId, 'system:worker', ...)` setting `SET LOCAL app.current_tenant_id`.

### 5.2 Platform Administration (`pasal_platform_runtime`)
- `PlatformOS` and `SubscriptionOS` operate via `/api/v1/platform/*` using `pasal_platform_runtime`.
- `platform.plans`, `platform.plan_entitlements`, `platform.platform_users`, `platform.platform_ledger_entries`, and `platform.platform_audit_logs` are writable by `pasal_platform_runtime` (`PERMISSIVE` platform-role policy); `pasal_app_runtime` receives read-only entitlement checks on `platform.plans` / `platform.plan_entitlements` and tenant-RLS-scoped reads on `platform.subscriptions` / `platform.usage_meters`.
- `pasal_platform_runtime` has **no** default `SELECT` policy on `sales.*`, `finance.*`, `inventory.*`, `people.*`, or `kitchen.*`. Support access requires a time-bounded, ticket-referenced break-glass workflow audited in both `platform.platform_audit_logs` and `access.audit_logs`.

---

## 6. Verification Matrix (Wave 0C+ Execution Gate — Not Yet Executed in Wave 0B)

> **Wave 0B Boundary:** Because Wave 0B is documentation-only, no PostgreSQL instance was provisioned or executed. The following positive and negative RLS test cases are mandatory release gates in Wave 0C+:

| Test Case | Role & Context | Expected Outcome |
|---|---|---|
| **Positive: Same-tenant CRUD** | `pasal_app_runtime`, `app.current_tenant_id = T1` | Reads/writes `T1` rows cleanly (`PERMISSIVE` + `RESTRICTIVE` pass) |
| **Positive: Subscription entitlement check** | `pasal_app_runtime`, `app.current_tenant_id = T1` | Reads `T1` row in `platform.subscriptions`; denied `T2` row |
| **Positive: Platform governance** | `pasal_platform_runtime`, platform admin scope | Manages `platform.*` and `tenant.tenants.lifecycle_status`; denied `sales.orders` |
| **Negative: Unset context fail-closed** | `pasal_app_runtime`, `app.current_tenant_id` unset/empty | `SELECT` returns 0 rows; `INSERT`/`UPDATE` fails RLS `WITH CHECK` |
| **Negative: Cross-tenant read/write** | `pasal_app_runtime`, `app.current_tenant_id = T1`, targeting `T2` | Returns 0 rows / fails `WITH CHECK` |
| **Negative: Cross-tenant FK link** | `pasal_app_runtime`, `T1` child row referencing `T2` parent UUID | Fails composite `(tenant_id, parent_id)` FK constraint |
| **Negative: View privilege escalation** | `pasal_app_runtime` querying reporting view with `T1` context | `security_invoker = true` enforces `T1` RLS; 0 `T2` rows visible |
| **Negative: Immutable audit/journal edit** | `pasal_app_runtime` attempting `UPDATE`/`DELETE` on `access.audit_logs` | Rejected by `REVOKE` + immutability trigger |

Full threat & RLS review details are documented in [Security Review](./security-review.md).

