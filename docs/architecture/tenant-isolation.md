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

## 2. Database Role Separation

| PostgreSQL Role | Purpose | Privileges | `BYPASSRLS` | Owns Tables |
|---|---|---|---|---|
| `pasal_migrator` | CI/CD schema migrations only | DDL (`CREATE`, `ALTER`, `GRANT`) | No (explicitly excluded from app runtime) | Yes |
| `pasal_app_runtime` | API server & tenant workers | `SELECT`, `INSERT`, `UPDATE`, `DELETE` (minus `UPDATE`/`DELETE` on immutable audit/ledger tables) | **NO** | **NO** |
| `pasal_platform_runtime` | Web Platform Admin & Subscription billing API | Scoped to `platform.*` + read-only tenant directory metadata (`tenant.tenants` via explicit policy) | **NO** | **NO** |
| `pasal_readonly_bi` | Approved analytics/reporting (future, scoped) | `SELECT` on non-PII views | **NO** | **NO** |

### RLS Policy Pattern (Conceptual Standard for Wave 0B DDL)

```sql
-- Standard policy pattern for every tenant-scoped table
ALTER TABLE sales.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales.orders FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_policy ON sales.orders
  AS RESTRICTIVE
  FOR ALL
  TO pasal_app_runtime
  USING (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  )
  WITH CHECK (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  );
```

- **Why `RESTRICTIVE` + `FORCE`:** Guarantees the tenant check cannot be inadvertently widened by a permissive policy, and applies consistently within transactions.
- **No `UPDATE`/`DELETE` on Immutable Tables:** `REVOKE UPDATE, DELETE ON finance.journal_entries, finance.journal_lines, access.audit_logs, inventory.movements FROM pasal_app_runtime;`

---

## 3. Transaction-Local Context Lifecycle

```mermaid
sequenceDiagram
    participant Client
    participant AuthZ as API + AccessOS
    participant Pool as PG Connection Pool
    participant DB as PostgreSQL (RLS)

    Client->>AuthZ: Request + Auth Token + X-Tenant-Id + X-Branch-Id
    AuthZ->>AuthZ: Verify Identity + Membership + Branch + Permissions + Entitlements
    AuthZ->>Pool: Acquire connection & BEGIN
    AuthZ->>DB: SET LOCAL app.current_tenant_id = '<tenant_uuid>'
    AuthZ->>DB: SET LOCAL app.current_actor_id = '<user_uuid>'
    AuthZ->>DB: Execute domain queries (RLS filters & checks tenant_id)
    AuthZ->>DB: COMMIT (SET LOCAL automatically cleared!)
    Pool-->>AuthZ: Clean connection returned to pool
```

**Pool Safety Rule:** Running any tenant query outside an explicit transaction block with `SET LOCAL` is prohibited by the database wrapper (`db.withTenantContext(...)`). Connection poolers (e.g., PgBouncer in transaction pooling mode) work safely because `SET LOCAL` resets automatically at `COMMIT`/`ROLLBACK`.

---

## 4. Background Workers & Outbox Consumers

Background workers (outbox relay, AI async runner, notification dispatcher, stock expiry scanner) must **never** run with global `BYPASSRLS` privileges over tenant tables:

1. Outbox polling selects minimal dispatch envelopes (`event_id`, `tenant_id`, `event_type`, `status`) from `messaging.outbox_events` using a scoped relay policy or partitioned queue reader.
2. Before processing an event or executing any domain handler, the worker calls `withTenantContext(event.tenantId, 'system:worker', ...)` which opens a dedicated transaction and sets `SET LOCAL app.current_tenant_id = event.tenantId`.
3. A worker iterating across multiple tenants must commit and close Tenant A's transaction before starting Tenant B's transaction—never holding multi-tenant state in one DB transaction.

---

## 5. Platform Administration Boundary

- Platform admins (`PlatformOS`) operate on `platform.*` tables via a separate API surface (`/api/v1/platform/*`) and separate role (`pasal_platform_runtime`).
- Platform admins **cannot** silently browse restaurant sales, recipes, or accounting journals without an explicit, time-bounded, ticket-referenced break-glass support workflow that writes to both `platform.platform_audit_logs` and the tenant's `access.audit_logs`.
- Tenant onboarding or suspension updates `tenant.tenants.lifecycle_status` through explicit PlatformOS service contracts without enabling unrestricted cross-tenant SQL.

---

## 6. Verification Requirement

Every Wave 0B+ pull request touching `db/` or repositories must pass **negative cross-tenant isolation tests** (see [Testing Strategy](./testing-strategy.md)):
- Attempting to `SELECT`, `UPDATE`, or `DELETE` Tenant B's rows while `app.current_tenant_id = Tenant A` returns 0 rows / fails RLS `WITH CHECK`.
- Attempting to insert a child record in Tenant A referencing a parent UUID from Tenant B fails composite FK constraint.
- Attempting to query without `app.current_tenant_id` set fails closed (`0` rows).
