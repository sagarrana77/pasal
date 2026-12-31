# Wave 0B / 0B.1 Security & RLS Closure Review

**Document Status:** Wave 0B.1 Architecture Closure Review  
**Scope:** Multi-tenant PostgreSQL RLS isolation (Classes A–D), role inheritance & grants, migrator under `FORCE RLS`, indirect access paths, GUC trust boundaries, and verification matrix.  
**Related Documents:** [Tenant Isolation](./tenant-isolation.md), [Access Control](./access-control.md), [Migration Plan](./migration-plan.md), [Threat Model](./threat-model.md)

---

## 1. Executive Security Findings & Closure Log

| ID | Severity | Original Defect (Wave 0A / Wave 0B) | Closure Implemented in Wave 0B / 0B.1 | Status |
|---|---|---|---|---|
| **SEC-01** | **CRITICAL** | Wave 0A `tenant-isolation.md` defined only `AS RESTRICTIVE` with zero `PERMISSIVE` policies (denying 100% of queries). | Mandated paired `PERMISSIVE` role-access + `RESTRICTIVE` tenant-boundary policies for tenant-scoped tables. | **Closed in Docs** (Live DB execution pending Wave 0C) |
| **SEC-02** | **CRITICAL** | Wave 0B did not distinguish global tables without `tenant_id` (`tenant.tenants`, `platform.plans`, `access.permissions`) from tenant-scoped platform tables (`platform.subscriptions`, `usage_meters`) and ordinary tenant tables (`sales.orders`), risking broken platform governance if a `TO PUBLIC` restrictive `tenant_id` policy were applied globally. | Classified all tables into **Class A (Global Directory)**, **Class B (Global Platform/Ref)**, **Class C (Tenant-Scoped Platform/Mixed)**, and **Class D (Ordinary Tenant Business)** with exact per-class policies. | **Closed in Docs** |
| **SEC-03** | **CRITICAL** | Wave 0B did not reconcile `pasal_migrator` table ownership with `FORCE ROW LEVEL SECURITY` (where table owners are still subject to RLS on DML backfills). | Defined least-privilege DDL vs. DML backfill strategy in `migration-plan.md` without granting `BYPASSRLS` or `SUPERUSER`. | **Closed in Docs** |
| **SEC-04** | **HIGH** | Role inheritance (`NOINHERIT`), `PUBLIC` schema/default-privilege revocations, sequences, column grants, `SECURITY DEFINER` owner privileges, and why `SET LOCAL` GUC is not AuthN/AuthZ were incomplete. | Added full role-inheritance, object-grant, `security_invoker = true` view, `pasal_secdef_owner`, and GUC trust-boundary sections to `tenant-isolation.md`. | **Closed in Docs** |
| **SEC-05** | **HIGH** | Views, materialized views, and malformed-UUID GUC cast failure (`::uuid` throwing instead of failing closed) risked indirect leaks or errors. | Added `app_security.safe_current_tenant_uuid()` regex-guarded cast returning `NULL` + `WITH (security_invoker = true)` view mandate. | **Closed in Docs** |
| **SEC-06** | **MEDIUM** | Offline authorization TTL (`24 hours` example) risked becoming an unapproved rule. | Strictly bound to unresolved `OD-TEC-05` in `offline-sync.md`, `offline-operation-matrix.md`, and `open-decisions.md`. | **Closed in Docs** |

---

## 2. Role, Table-Class & Object Privilege Summary

| Role | Class A (`tenant.tenants`) | Class B (`platform.plans`, `access.permissions`, `identity.users`) | Class C (`platform.subscriptions`, `usage_meters`, `messaging.outbox_events`) | Class D (Operational Tenant Tables) | Inherited / `PUBLIC` Rules |
|---|---|---|---|---|---|
| `pasal_migrator` | Owner / DDL | Owner / DDL | Owner / DDL | Owner / DDL (subject to `FORCE RLS` on DML!) | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; `ALTER DEFAULT PRIVILEGES ... REVOKE ALL FROM PUBLIC` |
| `pasal_app_runtime` | `SELECT` own `id = safe_current_tenant_uuid()` | `SELECT` on `plans`, `plan_entitlements`, `permissions`; scoped `IdentityOS` CRUD on `users`/`auth_identities`/`sessions` | `SELECT` own `tenant_id` on `subscriptions`/`saas_invoices`; `SELECT`/`UPDATE` own `usage_meters`; `INSERT` `outbox_events` (`tenant_id` = context) | Full CRUD scoped by `PERMISSIVE` + `RESTRICTIVE` RLS (`REVOKE UPDATE, DELETE` on immutable ledger/audit/movement tables) | `NOINHERIT`; explicit schema `USAGE`, sequence `USAGE`, function `EXECUTE` |
| `pasal_platform_runtime` | `SELECT`/`INSERT`/`UPDATE` lifecycle & directory metadata | Full CRUD on `platform.*` (`platform_audit_logs` `INSERT`/`SELECT` only) | Full CRUD on `subscriptions`, `usage_meters`, `saas_invoices`; `SELECT` non-PII `outbox_events` | **NONE** (zero default access; break-glass workflow only) | `NOINHERIT`; separate web origin & MFA |
| `pasal_worker_relay` | `SELECT` own `id` during event TX | `SELECT` `plans`/`plan_entitlements`/`permissions` | Narrow `SELECT`/`UPDATE` dispatch envelope on `outbox_events`; tenant-TX `inbox_messages` | Scoped CRUD strictly inside per-event `withTenantContext` TX | `NOINHERIT`; never spans two tenants in one TX |
| `pasal_readonly_bi` | None | None | None | `SELECT` **only** via approved non-PII `security_invoker` views under `withTenantContext` | `NOINHERIT`; zero write grants (`INSERT`/`UPDATE`/`DELETE` denied) |

---

## 3. Comprehensive 18-Case Positive & Negative RLS Verification Matrix

> **Verification Honesty Boundary:** Wave 0B.1 is documentation and static validation only. Static checks verify that these policies, roles, and tests are documented consistently; **actual SQL/RLS enforcement requires a live PostgreSQL 16+ instance in Wave 0C+**.

| # | Scenario | Role & Context | Expected Result | Verification Type |
|---|---|---|---|---|
| **1** | **Same-tenant authorized read** | `pasal_app_runtime`, `app.current_tenant_id = T1` | Returns `T1` rows (`PERMISSIVE` + `RESTRICTIVE` pass) | Live PostgreSQL (Wave 0C) |
| **2** | **Same-tenant authorized write** | `pasal_app_runtime`, `app.current_tenant_id = T1` | Inserts/updates `T1` row; composite FK succeeds | Live PostgreSQL (Wave 0C) |
| **3** | **Cross-tenant read denial** | `pasal_app_runtime`, `app.current_tenant_id = T1`, query `T2` ID | Returns `0` rows | Live PostgreSQL (Wave 0C) |
| **4** | **Cross-tenant write denial** | `pasal_app_runtime`, `app.current_tenant_id = T1`, insert/update `tenant_id = T2` | Fails RLS `WITH CHECK` violation | Live PostgreSQL (Wave 0C) |
| **5** | **Missing tenant context** | `pasal_app_runtime`, GUC unset or `''` | `safe_current_tenant_uuid()` → `NULL`; reads `0` rows, writes fail | Live PostgreSQL (Wave 0C) |
| **6** | **Invalid tenant context** | `pasal_app_runtime`, `app.current_tenant_id = 'not-a-uuid'` | Fails closed (`NULL`, `0` rows, write denied) without unhandled cast crash | Live PostgreSQL (Wave 0C) |
| **7** | **Suspended tenant** | `AccessOS` pipeline on `TENANT_SUSPENDED` | Rejected at Step 3 (`403 TENANT_SUSPENDED`) before opening write TX | API Integration (Wave 0C) |
| **8** | **Unauthorized branch access** | Valid `T1` user assigned only Branch A requesting Branch B | Rejected at Step 4 (`403 BRANCH_ACCESS_DENIED`) | API Integration (Wave 0C) |
| **9** | **Platform tenant-directory ops** | `pasal_platform_runtime` | Creates/reads/updates `tenant.tenants` lifecycle cleanly | Live PostgreSQL (Wave 0C) |
| **10** | **Platform denied tenant business tables** | `pasal_platform_runtime` querying `sales.orders` or `finance.journal_lines` | `permission denied` (zero grants + no permissive policy) | Live PostgreSQL (Wave 0C) |
| **11** | **App access to global plans/entitlements** | `pasal_app_runtime` reading `platform.plans` / `plan_entitlements` | `SELECT` succeeds; `INSERT`/`UPDATE`/`DELETE` denied | Live PostgreSQL (Wave 0C) |
| **12** | **App access to tenant subscriptions** | `pasal_app_runtime`, `T1` context querying `platform.subscriptions` | Reads `T1` subscription; `T2` returns `0` rows; writes denied | Live PostgreSQL (Wave 0C) |
| **13** | **Worker event with correct context** | `pasal_worker_relay`, `withTenantContext(T1)` | Processes `T1` consumer + writes `inbox_messages` cleanly | Live PostgreSQL (Wave 0C) |
| **14** | **Worker event with missing/wrong context** | `pasal_worker_relay`, unset or mismatched `T2` context for `T1` payload | Fails RLS `WITH CHECK` / composite FK immediately | Live PostgreSQL (Wave 0C) |
| **15** | **BI access to approved views** | `pasal_readonly_bi`, `SET LOCAL` = `T1` | `security_invoker = true` returns only `T1` non-PII summary rows | Live PostgreSQL (Wave 0C) |
| **16** | **BI mutation denial** | `pasal_readonly_bi` attempting `INSERT`/`UPDATE`/`DELETE` or base-table read | Rejected (`permission denied`) | Live PostgreSQL (Wave 0C) |
| **17** | **Role-inheritance edge cases** | Inspect `pg_roles` + `pg_auth_members` for runtime roles & `PUBLIC` | Zero `SUPERUSER`, zero `BYPASSRLS`, `NOINHERIT`, zero `PUBLIC` grants | Live PostgreSQL (Wave 0C) |
| **18** | **`SECURITY DEFINER` function misuse** | Non-authorized role calling definer helper or injecting `search_path` / invalid UUID | `EXECUTE` revoked from `PUBLIC`; `search_path` pinned; invalid input rejected | Live PostgreSQL (Wave 0C) |

Static documentary completeness of all roles, policies, and table classes is checked automatically by `scripts/validate-architecture-docs.py`.
