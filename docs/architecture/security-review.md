# Wave 0B / 0B.1 / 0B.2 Security & RLS Closure Review

**Document Status:** Wave 0B.2 Security Policy & Migrator Consistency Closure  
**Scope:** Multi-tenant PostgreSQL RLS isolation (Classes A–D), per-table Class B/C policies, role inheritance & grants, migrator under `FORCE ROW LEVEL SECURITY`, `row_security = off` semantics, and 30-case verification matrix.  
**Related Documents:** [Tenant Isolation](./tenant-isolation.md), [Access Control](./access-control.md), [Migration Plan](./migration-plan.md), [Threat Model](./threat-model.md)

---

## 1. Executive Security Findings & Closure Log

| ID | Severity | Defect Identified | Closure Implemented (Wave 0B – 0B.2) | Status |
|---|---|---|---|---|
| **SEC-01** | **CRITICAL** | Wave 0A `tenant-isolation.md` defined only `AS RESTRICTIVE` with zero `PERMISSIVE` policies (denying 100% of queries). | Mandated paired `PERMISSIVE` role-access + `RESTRICTIVE` tenant-boundary policies for tenant-scoped tables. | **Closed in Docs** (Live DB gate Wave 0C) |
| **SEC-02** | **CRITICAL** | Global tables without `tenant_id` (`tenant.tenants`, `platform.*`, `access.permissions`, `identity.*`) lacked strict separation from Class C/D tenant-scoped tables. | Classified all tables into **Class A–D** and audited every Class B and Class C table individually with exact `PERMISSIVE` / `RESTRICTIVE` policies and grants. | **Closed in Docs** |
| **SEC-03** | **CRITICAL** | Wave 0B/0B.1 left ambiguity around `pasal_migrator` DML under `FORCE ROW LEVEL SECURITY` and mistakenly cited `pg_catalog.row_security` bypass in the Wave 0B.1 report. | Corrected PostgreSQL semantics (`row_security = off` is **not** an RLS bypass—it raises an error when RLS applies) and standardized **Patterns A–D** in `migration-plan.md` (with Pattern C marked **Deferred**). | **Closed in Docs** |
| **SEC-04** | **HIGH** | Role inheritance (`NOINHERIT`), `PUBLIC` revocations, sequences, column grants, `SECURITY DEFINER` owner privileges, and why `SET LOCAL` GUC is not AuthN/AuthZ needed closure. | Documented `NOINHERIT`, `PUBLIC` lockdown, `ALTER DEFAULT PRIVILEGES`, canonical 5-role effective-access matrix, `pasal_secdef_owner` isolation, and 7-step GUC trust boundary. | **Closed in Docs** |
| **SEC-05** | **HIGH** | Views, materialized views, and malformed-UUID GUC cast failure risked indirect leaks or errors. | Added regex-guarded `app_security.safe_current_tenant_uuid()` / `safe_current_actor_uuid()` + `WITH (security_invoker = true)` view mandate. | **Closed in Docs** |
| **SEC-06** | **MEDIUM** | Offline authorization TTL (`24 hours` example) risked becoming an unapproved rule. | Strictly bound to unresolved `OD-TEC-05` in `offline-sync.md`, `offline-operation-matrix.md`, and `open-decisions.md`. | **Closed in Docs** |
| **SEC-07** | **CRITICAL** | Wave 0B.1 `platform.subscriptions` example targeted `pasal_worker_relay` in `RESTRICTIVE` without consistent worker grants/matrix alignment across Class C tables. | Explicitly denied `pasal_worker_relay` access on `platform.subscriptions`, `usage_meters`, and `saas_invoices` (removing it from both `PERMISSIVE` and `RESTRICTIVE`), while authorizing `pasal_worker_relay` explicitly on `messaging.outbox_events`, `inbox_messages`, and `notification_templates`. | **Closed in Docs** |

---

## 2. Five-Role Effective-Access Summary (Mirrored with Tenant Isolation)

Every role carries `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, zero implicit `PUBLIC` grants, and explicit schema `USAGE` + object grants. Full per-table grants, column restrictions, and SQL policies live in [Tenant Isolation](./tenant-isolation.md).

| Role | Class A (`tenant.tenants`) | Class B (11 Tables Audited Individually) | Class C (6 Mixed/Platform Tables) | Class D (Operational & Immutable Tenant Tables) | Inherited / `PUBLIC` Hardening |
|---|---|---|---|---|---|
| `pasal_migrator` | Owner DDL; Pattern D seed DML (`DELETE` disallowed) | Owner DDL; Pattern D seed DML only on `plans`, `plan_entitlements`, `access.permissions` | Owner DDL; Pattern A/B DML only; Pattern D defaults on `notification_templates` | Owner DDL (**subject to `FORCE RLS` on DML**; Pattern A default or Pattern B narrow TX-scoped DML) | `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`; `ALTER DEFAULT PRIVILEGES ... REVOKE ALL FROM PUBLIC` |
| `pasal_app_runtime` | `SELECT` non-secret cols (`id = ctx`) | `SELECT` `plans`, `plan_entitlements`, `permissions`; scoped `IdentityOS` on `users`/`auth_identities`/`sessions` (+ `pasal_secdef_owner`); `SELECT`/`INSERT` own `tenant_id` on `ai_evaluations`; **DENIED** on `platform_users`, `platform_audit_logs`, `platform_ledger_*` | `SELECT` `subscriptions`/`saas_invoices` (`ctx`); `SELECT`/`INSERT`/`UPDATE` `usage_meters` (`ctx`); `SELECT`/`INSERT` `outbox_events`/`inbox_messages` (`ctx`); `SELECT` (`NULL`/`ctx`) + CRUD (`ctx`) `notification_templates` | Scoped CRUD via `PERMISSIVE` + `TO PUBLIC` `RESTRICTIVE` (`tenant_id = ctx`); `UPDATE`/`DELETE` revoked on `audit_logs`, `movements`, `journal_entries`, `journal_lines`, issued `invoices`/`credit_notes` | `NOINHERIT`; explicit schema `USAGE`, sequence `USAGE`, `safe_current_*` `EXECUTE` |
| `pasal_platform_runtime` | `SELECT, INSERT, UPDATE` (`true`); `DELETE` denied | `SELECT, INSERT, UPDATE` `platform_users`/`plans`; full `plan_entitlements`; `SELECT, INSERT` `platform_audit_logs`/`ai_evaluations`; `DRAFT`-only `UPDATE` on `platform_ledger_*`; `SELECT` `permissions`/`users`; own `sessions`; **DENIED** direct `auth_identities` | Full governance on `subscriptions`, `usage_meters`, `saas_invoices`; `tenant_id IS NULL` platform events on `outbox_events` & default `notification_templates`; `SELECT` `inbox_messages` | **DENIED** (zero default access; audited break-glass workflow only) | `NOINHERIT`; separate web origin & MFA |
| `pasal_worker_relay` | `SELECT` minimal ctx cols (`id = ctx`) | `SELECT` `plans`, `plan_entitlements`, `permissions`; `SELECT` active-tenant `users` locale; `INSERT` `ai_evaluations` (`ctx`); **DENIED** on all `platform_*` internal tables & `auth_identities`/`sessions` | **DENIED** on `subscriptions`, `usage_meters`, `saas_invoices` (no permissive policy, no grant); **AUTHORIZED** dispatch on `outbox_events`, consumer TX on `inbox_messages`, `SELECT` on `notification_templates` | Scoped CRUD strictly inside per-event `withTenantContext` TX (`tenant_id = ctx`) | `NOINHERIT`; single-tenant TX per event; zero cross-tenant batching |
| `pasal_readonly_bi` | **DENIED** | **DENIED** (all Class B tables denied) | **DENIED** (all Class C tables denied) | Direct base tables **DENIED**; `SELECT` **only** via approved non-PII `WITH (security_invoker = true)` views in `reporting` under active `SET LOCAL` | `NOINHERIT`; zero write grants (`INSERT`/`UPDATE`/`DELETE` denied) |

---

## 3. Comprehensive 30-Case Positive & Negative RLS & Migration Verification Matrix

> **Verification Honesty Boundary:** Wave 0B.2 is strictly documentation and static validation. Static checks confirm policy completeness and documentary consistency; **none of the 30 PostgreSQL runtime/migration cases below have been executed yet**, and all require a real PostgreSQL 16+ instance in Wave 0C+.

| # | Scenario | Role & Context | Expected Verified Result | Verification Type |
|---|---|---|---|---|
| **1** | **Same-tenant authorized read** | `pasal_app_runtime`, `app.current_tenant_id = T1` | Returns `T1` rows (`PERMISSIVE` + `RESTRICTIVE` pass) | Live PostgreSQL (Wave 0C) |
| **2** | **Same-tenant authorized write** | `pasal_app_runtime`, `app.current_tenant_id = T1` | Inserts/updates `T1` row; composite FK succeeds | Live PostgreSQL (Wave 0C) |
| **3** | **Cross-tenant read denial** | `pasal_app_runtime`, `app.current_tenant_id = T1`, query `T2` ID | Returns `0` rows | Live PostgreSQL (Wave 0C) |
| **4** | **Cross-tenant write denial** | `pasal_app_runtime`, `app.current_tenant_id = T1`, insert/update `tenant_id = T2` | Fails RLS `WITH CHECK` violation | Live PostgreSQL (Wave 0C) |
| **5** | **Missing tenant context** | `pasal_app_runtime`, GUC unset or `''` | `safe_current_tenant_uuid()` → `NULL`; reads `0` rows, writes fail | Live PostgreSQL (Wave 0C) |
| **6** | **Invalid tenant context** | `pasal_app_runtime`, `app.current_tenant_id = 'not-a-uuid'` | Fails closed (`NULL`, `0` rows, write denied) without cast error | Live PostgreSQL (Wave 0C) |
| **7** | **Suspended tenant** | `AccessOS` pipeline on `TENANT_SUSPENDED` | Rejected at Step 3 (`403 TENANT_SUSPENDED`) before opening write TX | API Integration (Wave 0C) |
| **8** | **Unauthorized branch access** | Valid `T1` user assigned only Branch A requesting Branch B | Rejected at Step 4 (`403 BRANCH_ACCESS_DENIED`) | API Integration (Wave 0C) |
| **9** | **Platform tenant-directory ops** | `pasal_platform_runtime` on `tenant.tenants` | Creates/reads/updates `tenant.tenants` lifecycle cleanly; `DELETE` denied | Live PostgreSQL (Wave 0C) |
| **10** | **Platform denied tenant business tables** | `pasal_platform_runtime` querying `sales.orders` or `finance.journal_lines` | `permission denied` (zero grants + no permissive policy) | Live PostgreSQL (Wave 0C) |
| **11** | **App access to global plans/entitlements** | `pasal_app_runtime` reading `platform.plans` / `plan_entitlements` | `SELECT` succeeds; `INSERT`/`UPDATE`/`DELETE` denied | Live PostgreSQL (Wave 0C) |
| **12** | **App access to tenant subscriptions** | `pasal_app_runtime`, `T1` context querying `platform.subscriptions` | Reads `T1` subscription; `T2` returns `0` rows; writes denied | Live PostgreSQL (Wave 0C) |
| **13** | **Worker event with correct context** | `pasal_worker_relay`, `withTenantContext(T1)` | Processes `T1` consumer + writes `messaging.inbox_messages` cleanly | Live PostgreSQL (Wave 0C) |
| **14** | **Worker event with missing/wrong context** | `pasal_worker_relay`, unset or mismatched `T2` context for `T1` payload | Fails RLS `WITH CHECK` / composite FK immediately | Live PostgreSQL (Wave 0C) |
| **15** | **BI access to approved views** | `pasal_readonly_bi`, `SET LOCAL` = `T1` | `security_invoker = true` returns only `T1` non-PII summary rows | Live PostgreSQL (Wave 0C) |
| **16** | **BI mutation & PII denial** | `pasal_readonly_bi` attempting `INSERT`/`UPDATE`/`DELETE` or `identity.users` read | Rejected (`permission denied`) | Live PostgreSQL (Wave 0C) |
| **17** | **Role-inheritance edge cases** | Inspect `pg_roles` + `pg_auth_members` for all 5 roles & `PUBLIC` | Zero `SUPERUSER`, zero `BYPASSRLS`, `NOINHERIT`, zero `PUBLIC` grants | Live PostgreSQL (Wave 0C) |
| **18** | **`SECURITY DEFINER` function misuse** | Non-authorized role calling `pasal_secdef_owner` primitive or tampering `search_path` | `EXECUTE` revoked from `PUBLIC`; `search_path` pinned; invalid input fails | Live PostgreSQL (Wave 0C) |
| **19** | **Class B global reference read** | `pasal_app_runtime` reading `platform.plans`, `platform.plan_entitlements`, `access.permissions` | `SELECT` succeeds; `INSERT`/`UPDATE`/`DELETE` denied | Live PostgreSQL (Wave 0C) |
| **20** | **Class B platform-only table denied to app** | `pasal_app_runtime` querying `platform.platform_users`, `platform_audit_logs`, `platform_ledger_*` | Rejected (`permission denied`, zero grants + no permissive policy) | Live PostgreSQL (Wave 0C) |
| **21** | **Class B identity access restricted to purpose** | `pasal_app_runtime` querying `identity.users` / `auth_identities` / `sessions` across actor/tenant | Cross-actor/non-member reads return `0` rows; credential hashes inaccessible directly | Live PostgreSQL (Wave 0C) |
| **22** | **Class C authorized worker access succeeds** | `pasal_worker_relay` on `messaging.outbox_events`, `inbox_messages`, `notification_templates` | Dispatch `SELECT`/`UPDATE`, `inbox_messages` `INSERT` (`T1`), template `SELECT` succeed | Live PostgreSQL (Wave 0C) |
| **23** | **Class C unauthorized worker access denied** | `pasal_worker_relay` querying `platform.subscriptions`, `usage_meters`, `saas_invoices` | Rejected (`permission denied` — zero grants, no permissive policy) | Live PostgreSQL (Wave 0C) |
| **24** | **Platform governance without business exposure** | `pasal_platform_runtime` updating `tenant.tenants` & `platform.subscriptions` + reading `sales.orders` | Platform ops succeed; `sales.*`/`finance.*`/`inventory.*` fail `permission denied` | Live PostgreSQL (Wave 0C) |
| **25** | **Valid permissive coverage on all Class C/D tables** | Catalog assertion over `pg_policies` & `information_schema.table_privileges` | Every Class C/D table has explicit `PERMISSIVE` policy for each granted runtime role | Live PostgreSQL (Wave 0C) |
| **26** | **Restrictive-only grants zero access** | Role targeted by `AS RESTRICTIVE` with zero `AS PERMISSIVE` policies (synthetic test) | Returns `0` rows on `SELECT` and rejects writes | Live PostgreSQL (Wave 0C) |
| **27** | **`row_security = off` is never a bypass** | `pasal_migrator` / `pasal_app_runtime` sets `SET LOCAL row_security = off` and queries RLS table | PostgreSQL raises `ERROR: query would be affected by row-level security policy` (no rows leaked) | Live PostgreSQL (Wave 0C) |
| **28** | **Temporary migration policy cleanup** | Postflight check after successful Pattern B migration on Class C/D table | `pg_policies` shows `0` `tmp_mig_*` policies and exact permanent guardrails active | Live PostgreSQL (Wave 0C) |
| **29** | **Failed migration rollback leaves zero trace** | Simulated error mid-backfill inside Pattern B transaction | TX rolls back: zero partial data updates, zero leftover `tmp_mig_*` policies, intact guardrails | Live PostgreSQL (Wave 0C) |
| **30** | **No unexpected role inheritance or `PUBLIC` grants** | Inspect `pg_auth_members` & `information_schema` ACLs across 14 schemas + `app_security`/`reporting` | Zero runtime role membership inheritance; zero `PUBLIC` table/sequence/function grants | Live PostgreSQL (Wave 0C) |

Static documentary completeness of all roles, table classes, policies, and verification cases is checked automatically by `scripts/validate-architecture-docs.py`.
