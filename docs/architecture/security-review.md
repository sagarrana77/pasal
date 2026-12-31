# Wave 0B Release-Blocking Security & RLS Review

**Document Status:** Wave 0B Security Acceptance Review  
**Scope:** Multi-tenant PostgreSQL RLS isolation, role grants, indirect access paths, AuthZ pipeline, platform admin isolation, and secret hygiene.  
**Related Documents:** [Tenant Isolation](./tenant-isolation.md), [Access Control](./access-control.md), [Threat Model](./threat-model.md)

---

## 1. Executive Security Findings & Resolutions

During the Wave 0B security audit of Wave 0A documentation, **two release-blocking RLS defects** and **three hardening gaps** were identified and repaired:

| ID | Severity | Original Defect (Wave 0A) | Resolution Implemented in Wave 0B | Status |
|---|---|---|---|---|
| **SEC-01** | **CRITICAL** | `tenant-isolation.md` defined *only* `AS RESTRICTIVE` on tenant tables with zero `PERMISSIVE` policies. In PostgreSQL, RLS with no matching `PERMISSIVE` policy denies 100% of queries—including legitimate same-tenant operations. | Updated `tenant-isolation.md` to mandate **both** an explicit `PERMISSIVE` role-access policy (`TO pasal_app_runtime, pasal_worker_relay`) and a `RESTRICTIVE` tenant-boundary guardrail (`TO PUBLIC`). | **Repaired in Docs** (Runtime execution test pending Wave 0C) |
| **SEC-02** | **CRITICAL** | Ambiguous `pasal_platform_runtime` and `pasal_app_runtime` policies on `platform.*` vs `tenant.tenants` and background worker (`pasal_worker_relay`) access to `messaging.outbox_events`. | Defined explicit per-role grant matrix and policy scoping across all 5 DB roles (`pasal_migrator`, `pasal_app_runtime`, `pasal_worker_relay`, `pasal_platform_runtime`, `pasal_readonly_bi`). | **Repaired in Docs** |
| **SEC-03** | **HIGH** | Views, materialized views, and `SECURITY DEFINER` function escalation risks were undocumented. | Added strict `WITH (security_invoker = true)` view mandate, `SET search_path = pg_catalog, pg_temp` `SECURITY DEFINER` controls, and prohibition on shared multi-tenant materialized views. | **Repaired in Docs** |
| **SEC-04** | **HIGH** | `migration-plan.md` referenced `tenant_isolation_policy` (restrictive-only) and had out-of-order FKs (`M01` `platform_users` -> `identity.users`; `M09` -> `M11` `source_proposal_id`). | Fixed migration phase ordering and aligned M00/M03 with permissive+restrictive policy creation. | **Repaired in Docs** |
| **SEC-05** | **MEDIUM** | Offline authorization TTL in `offline-sync.md` included a `24 hours` example that risked premature standardization without owner sign-off. | Marked offline AuthZ TTL strictly unresolved under `OD-TEC-05` until owner approval. | **Repaired in Docs** |

---

## 2. PostgreSQL Role & Schema Grant Matrix

| Role | `platform` | `identity` | `tenant` | `access` | Operational Schemas (`catalog`..`intelligence`) | `messaging` | Special Rules |
|---|---|---|---|---|---|---|---|
| `pasal_migrator` | Owner / DDL | Owner / DDL | Owner / DDL | Owner / DDL | Owner / DDL | Owner / DDL | CI/CD only; never used by API/workers |
| `pasal_app_runtime` | `SELECT` on `plans`/`plan_entitlements`; RLS `SELECT`/`UPDATE` on `subscriptions`/`usage_meters` | `SELECT`/`INSERT`/`UPDATE` via `IdentityOS` | `SELECT`/`INSERT`/`UPDATE` (own `tenant_id` via RLS) | `SELECT`/`INSERT`/`UPDATE` (`audit_logs` `INSERT`-only) | Full tenant CRUD via RLS (except `REVOKE UPDATE, DELETE` on immutable ledger/movement tables) | `INSERT`/`SELECT` outbox & notifications via RLS | `NO BYPASSRLS`, non-owner, `withTenantContext` TX required |
| `pasal_worker_relay` | `SELECT` entitlements (read-only) | `SELECT` device status via tenant ctx | `SELECT` settings via tenant ctx | `INSERT` audit via tenant ctx | Scoped tenant CRUD via `withTenantContext` | `SELECT`/`UPDATE` `outbox_events`, `INSERT` `inbox_messages`, `notifications`, `webhook_deliveries` | Never spans two tenants in one DB transaction |
| `pasal_platform_runtime` | Full CRUD (`platform_audit_logs` `INSERT`-only) | `SELECT` minimal user ref for platform admin linking | `SELECT`/`INSERT`/`UPDATE` `tenants` lifecycle + onboarding metadata only | Audited break-glass grant only (never default) | **NONE** (blocked by default) | `SELECT` integration health summaries (non-PII) | Separate web origin + strict platform MFA |
| `pasal_readonly_bi` | None | None | None | None | `SELECT` on approved `security_invoker` non-PII views only | None | Requires `SET LOCAL app.current_tenant_id` |

---

## 3. Indirect Access Path & Function Security Checklist

1. **Views:** Every reporting view (e.g., Trial Balance view, Stock Valuation view) must specify `WITH (security_invoker = true)` (PostgreSQL 15+) so RLS checks run against `pasal_app_runtime`, not `pasal_migrator`.
2. **`SECURITY DEFINER` Functions:** Prohibited for tenant business queries. Only permitted for narrowly scoped system primitives (e.g., verifying inbound webhook routing or tenant-lookup during login before `tenant_id` is known), and must enforce:
   - `SECURITY DEFINER SET search_path = pg_catalog, pg_temp`
   - `REVOKE ALL FROM PUBLIC; GRANT EXECUTE TO <exact_role>;`
   - Zero dynamic SQL (`EXECUTE format(...)` forbidden).
3. **Connection Pooling:** PgBouncer in `transaction` pooling mode is safe **only** because `withTenantContext` uses `SET LOCAL` inside `BEGIN ... COMMIT/ROLLBACK`. Startup code must validate no session-level `SET app.current_tenant_id` calls exist anywhere in the codebase.

---

## 4. Mandatory Positive & Negative Security Test Matrix (Wave 0C+ Gate)

> **Verification Honesty:** Wave 0B is documentation-only; **zero** live PostgreSQL tests were executed. All cases below are mandatory automated CI gates in Wave 0C+ before any staging/production deployment:

| Role Under Test | Positive Test Cases (Must Succeed) | Negative Test Cases (Must Fail / Return 0 Rows) |
|---|---|---|
| `pasal_app_runtime` | Read/write own `T1` orders, invoices, journals, inventory within `BEGIN; SET LOCAL app.current_tenant_id = 'T1'`; read `T1` subscription | Read/update/delete `T2` row; query with unset `app.current_tenant_id`; link `T1` order line to `T2` product UUID; `UPDATE`/`DELETE` `POSTED` journal or `audit_logs`; query `security_invoker` view across tenants |
| `pasal_worker_relay` | Dequeue `PENDING` outbox event; process `T1` consumer inside `T1` TX; deduplicate via `inbox_messages` | Access `T2` tables while `SET LOCAL` is `T1`; process two tenants inside one transaction |
| `pasal_platform_runtime` | Create/update `platform.plans`; suspend `T1` in `tenant.tenants`; read `platform_audit_logs` | Read `sales.orders`, `finance.journal_lines`, or `inventory.batches` without explicit break-glass token; delete `platform.platform_audit_logs` |
| `pasal_readonly_bi` | `SELECT` non-PII `security_invoker` view with `SET LOCAL` = `T1` | Any `INSERT`/`UPDATE`/`DELETE`; reading raw `identity.users` PII; cross-tenant view read |
| `GuestSession (API)` | Read `Branch 1` active menu; submit order for `Table 5` | Read/order for `Table 6`; apply staff discount; call `/api/v1/business/*` or `/platform/*` |

---

## 5. Verdict on Wave 0B Security Readiness

With `SEC-01` through `SEC-05` repaired across `tenant-isolation.md`, `database-design.md`, `migration-plan.md`, and `offline-sync.md`, the **architectural security design is sound**, subject to actual PostgreSQL execution verification of all positive/negative RLS gates in Wave 0C.
