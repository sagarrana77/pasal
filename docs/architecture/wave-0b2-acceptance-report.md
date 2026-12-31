# Pasal — Wave 0B.2 Acceptance Report
## Security Policy and Migrator Consistency Closure

**Date:** 2026-12-31  
**Target Repository:** `sagarrana77/pasal` (local sandbox repository; no remote configured)  
**Branch:** `wave-0b/architecture-acceptance`  
**Observed External Baseline (Not Present Locally):** `7d65845581ea98ca8769f82e700942c158b1f1cd` (`main`)  
**Verified Local Parent Commit:** `cabd21ad8b3791d0aa07dc5cd7572e43ddff1700` (Wave 0B.1 closure)  
**Wave Scope:** Documentation & Architecture Validator Corrections Only (**Wave 0C Not Authorized**)  
**Acceptance Outcome:** **Accepted** *(All documentation inconsistencies resolved and static checks pass; live PostgreSQL execution, external CLI checks, and Owner/Nepal CA decision gates remain prerequisites before authorizing Wave 0C.)*

---

## 1. Repository, Branch, Ancestry & Working-Tree Status

Inspection of the container workspace prior to Wave 0B.2 edits verified:
- **Local Branches & Ancestry:**
  - `main` → `ea545cb0773f03870c1445eb7f8ad83acf5e277c` (`chore(baseline): preserve starter template and Wave 0A architecture foundation`)
  - `wave-0b/architecture-acceptance` → `99281c17b184f55d6053dee067dbb8cbf30ab56e` (Wave 0B) → `ce769c12ce2e6f7763b224d3b16f6ecbcdf92d8c` (Wave 0B governance/report) → `cabd21ad8b3791d0aa07dc5cd7572e43ddff1700` (Wave 0B.1 closure)
- **Remote & External Baseline Status:** `git remote -v` is empty (no `.git/refs/remotes`), `gh` is not installed, and object `7d65845581ea98ca8769f82e700942c158b1f1cd` does not exist in the sandbox's local `.git` object store (`git cat-file` returned `fatal: could not get object info`). Consequently, remote `main` (`sagarrana77/pasal`) and remote publication status of `wave-0b/architecture-acceptance` could not be verified or pushed from inside this sandbox.
- **Safety Action Taken:** Zero history was rewritten, reset, rebased, or force-pushed; all Wave 0B.2 changes were committed as a clean continuation commit on local branch `wave-0b/architecture-acceptance` (exact new HEAD SHA reported in the Wave 0B.2 completion output; **Not pushed to GitHub**). Zero starter or application files outside `docs/architecture/` and `scripts/` were touched.

---

## 2. Critical Correction: PostgreSQL `row_security` Semantics

Wave 0B.2 eliminates the erroneous earlier reference in `wave-0b1-acceptance-report.md` to `pg_catalog.row_security` as an RLS bypass and codifies exact PostgreSQL 16+ behavior across [Migration Plan](./migration-plan.md), [Tenant Isolation](./tenant-isolation.md), [Security Review](./security-review.md), and [Wave 0B.1 Acceptance Report](./wave-0b1-acceptance-report.md):

1. `SET LOCAL row_security = off` does **not** disable or bypass PostgreSQL RLS.
2. It does **not** exempt a table owner (`pasal_migrator`) from `FORCE ROW LEVEL SECURITY`.
3. It must **never** be described or used as a cross-tenant backfill mechanism.
4. When a query would be filtered by an RLS policy for a non-`SUPERUSER`, non-`BYPASSRLS` role (including `pasal_migrator` under `FORCE RLS`), `row_security = off` causes PostgreSQL to raise an **error** (`ERROR: query would be affected by row-level security policy`) rather than returning unrestricted rows.
5. Neither `SUPERUSER` nor `BYPASSRLS` may ever be introduced as a shortcut.

---

## 3. Final Class A–D Effective RLS Policy Model

Full SQL patterns and policy bindings are defined in [Tenant Isolation](./tenant-isolation.md):
- **Class A (`tenant.tenants`):** Global tenant directory keyed by `id` (no `tenant_id` column). `ENABLE` + `FORCE ROW LEVEL SECURITY` active; **zero** `TO PUBLIC` `tenant_id` guardrail. `pasal_platform_runtime` manages lifecycle (`SELECT, INSERT, UPDATE`; `DELETE` denied); `pasal_app_runtime` and `pasal_worker_relay` receive narrow column `SELECT` scoped to `id = app_security.safe_current_tenant_uuid()`; `pasal_readonly_bi` is denied.
- **Class B (11 Global Platform, Identity & Reference Tables Audited Individually):** All 11 tables enforce `ENABLE` + `FORCE ROW LEVEL SECURITY` without `TO PUBLIC` `tenant_id` guardrails and with distinct sensitivity-driven policies (Section 5 below).
- **Class C (6 Mixed & Tenant-Scoped Platform Tables):** Role-targeted `RESTRICTIVE` guardrails paired with explicit `PERMISSIVE` policies (worker defect resolved in Section 6 below).
- **Class D (Operational & Immutable Tenant Business Tables):** All tables carry `tenant_id UUID NOT NULL`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, paired `PERMISSIVE` policies for `pasal_app_runtime` & `pasal_worker_relay`, and the **`TO PUBLIC` `RESTRICTIVE` tenant guardrail** (applied **only** to Class D tables where `tenant_id` is mandatory).

---

## 4. Canonical Five-Role Effective-Access Matrix

[Tenant Isolation](./tenant-isolation.md) Section 3 publishes the complete table-by-table / subgroup effective-access matrix across all five roles (`pasal_migrator`, `pasal_app_runtime`, `pasal_platform_runtime`, `pasal_worker_relay`, `pasal_readonly_bi`) plus `pasal_secdef_owner`, covering:
- `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS` on every role and zero runtime role-to-role membership inheritance.
- Full `REVOKE ALL ON SCHEMA public / ALL TABLES, SEQUENCES, FUNCTIONS ... FROM PUBLIC` plus `ALTER DEFAULT PRIVILEGES FOR ROLE pasal_migrator ... REVOKE ALL FROM PUBLIC`.
- Explicit schema `USAGE`, column-restricted grants on `tenant.tenants` and `identity.*`, sequence `USAGE`, and `EXECUTE` strictly on `app_security.safe_current_*` and narrow `pasal_secdef_owner` `SECURITY DEFINER` primitives (`search_path = pg_catalog, pg_temp`).
- All BI/reporting views mandated to use `WITH (security_invoker = true)` in `reporting.*`.

---

## 5. Class B Per-Table Policy & Grant Coverage (All 11 Tables)

| Class B Table | Sensitivity & Type | Effective Access & Immutability Summary |
|---|---|---|
| `platform.plans` | Global catalog | `pasal_platform_runtime`: `SELECT, INSERT, UPDATE`; `pasal_app_runtime` & `pasal_worker_relay`: `SELECT`; `pasal_migrator`: Pattern D seed; BI: denied. |
| `platform.plan_entitlements` | Global catalog | `pasal_platform_runtime`: `SELECT, INSERT, UPDATE, DELETE`; `pasal_app_runtime` & `pasal_worker_relay`: `SELECT`; `pasal_migrator`: Pattern D seed; BI: denied. |
| `platform.platform_users` | Platform-only operators | `pasal_platform_runtime`: `SELECT, INSERT, UPDATE`; app, worker, and BI: **DENIED**. |
| `platform.platform_audit_logs` | Platform-only **Append-only** | `pasal_platform_runtime`: `SELECT, INSERT` only (`UPDATE`/`DELETE` revoked + trigger); app, worker, BI: **DENIED**. |
| `platform.platform_ledger_entries` | Platform-only **Immutable once `POSTED`** | `pasal_platform_runtime`: `SELECT, INSERT` (+ `DRAFT`-only `UPDATE`); app, worker, BI: **DENIED**. |
| `platform.platform_ledger_lines` | Platform-only **Immutable once `POSTED`** | `pasal_platform_runtime`: `SELECT, INSERT` (+ `DRAFT`-only `UPDATE`); app, worker, BI: **DENIED**. |
| `access.permissions` | Global RBAC reference | `pasal_app_runtime`, `pasal_platform_runtime`, `pasal_worker_relay`: `SELECT` only; `pasal_migrator`: Pattern D seed; BI: denied. |
| `identity.users` | Global auth PII | `pasal_app_runtime`: `SELECT` scoped to self actor or active-tenant member, `UPDATE` self `id` (`INSERT` via `IdentityOS`); `pasal_platform_runtime`: onboarding column `SELECT`; `pasal_worker_relay`: active-tenant member locale `SELECT`; BI: denied. |
| `identity.auth_identities` | Global credential bindings | `pasal_app_runtime`: scoped to own `user_id`, pre-tenant login strictly via `pasal_secdef_owner` `SECURITY DEFINER` primitive (PIN hashes never directly exposed); platform, worker, BI: **DENIED** direct table access. |
| `identity.sessions` | Global/tenant sessions | `pasal_app_runtime`: `SELECT, INSERT, UPDATE` scoped to `user_id = safe_current_actor_uuid()` and active/null tenant; `pasal_platform_runtime`: own `user_id`; worker, BI: **DENIED**. |
| `intelligence.ai_evaluations` | Mixed AI eval scores (`tenant_id NULL` + tenant) | `pasal_platform_runtime`: `SELECT, INSERT` (`true`); `pasal_app_runtime`: `SELECT, INSERT` own `tenant_id` only; `pasal_worker_relay`: `INSERT` own `tenant_id` only; BI: denied. |

---

## 6. Class C Worker-Policy Defect Resolution

The Wave 0B.1 ambiguity on `platform.subscriptions` (where `pasal_worker_relay` appeared in policy examples/matrices inconsistently) is resolved cleanly in [Tenant Isolation](./tenant-isolation.md) and [Security Review](./security-review.md):
- **`platform.subscriptions`, `platform.usage_meters`, `platform.saas_invoices`:** **`pasal_worker_relay` is explicitly DENIED** (removed from both `PERMISSIVE` and `RESTRICTIVE` policies, zero grants, matching `security-review.md`). Subscription/metering writes execute synchronously via `pasal_app_runtime` and `pasal_platform_runtime`.
- **`messaging.outbox_events`:** **`pasal_worker_relay` is explicitly AUTHORIZED for minimal cross-tenant envelope dispatch via `PERMISSIVE` policies without a worker-specific `RESTRICTIVE` policy** (column-restricted `GRANT SELECT` omitting `payload` and `GRANT UPDATE (status, attempts, next_retry_at)`, `WITH CHECK (status IN ('PENDING', 'PUBLISHED', 'FAILED', 'DLQ'))`, `INSERT`/`DELETE` withheld; `pasal_app_runtime` retains its `RESTRICTIVE` tenant guardrail). The relay closes its `FOR UPDATE SKIP LOCKED` poll/claim transaction before opening a fresh per-event `withTenantContext(event.tenantId, ...)` transaction.
- **`messaging.inbox_messages`, `messaging.notification_templates`:** **`pasal_worker_relay` is explicitly AUTHORIZED with paired `PERMISSIVE` and `RESTRICTIVE` policies** executed inside single-tenant `withTenantContext` transactions (or explicit `tenant_id IS NULL` platform context).

---

## 7. Corrected Migrator Patterns (Patterns A–D)

Replaced the prior strategy in [Migration Plan](./migration-plan.md) Section 3:
1. **Pattern A — Tenant-by-Tenant Backfill (Default for Class C/D):** One transaction per active tenant, validated `SET LOCAL app.current_tenant_id`, bounded batches, `lock_timeout = '3s'`, `statement_timeout = '30s'`, idempotent predicates, audit logging, and RLS proof blocking sibling tenant modification.
2. **Pattern B — Narrow Temporary Migration Policy (Controlled Exception):** Runner connects directly as `pasal_migrator` (`NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`—no `SET ROLE` escalation), creates transaction-scoped `tmp_mig_*` `TO pasal_migrator`, explicitly preserves runtime/public `RESTRICTIVE` protection (handling Class D `TO PUBLIC` `RESTRICTIVE` composition cleanly inside one atomic TX if ever required), never grants runtime access, drops `tmp_mig_*` before commit, runs preflight/postflight `pg_policies` assertions, and rolls back atomically on failure.
3. **Pattern C — Separately Controlled Maintenance Identity (`DEFERRED`):** Conceptually bounded to `NOSUPERUSER`, `NOBYPASSRLS`, `NOINHERIT`, zero general runtime membership, and audited temporary activation; explicitly marked **DEFERRED (Not Ready for Wave 0C Implementation)** until a dedicated ops activation/audit specification demonstrates safe privilege control under `FORCE RLS`.
4. **Pattern D — Global-Table Migrations (Class A & Class B):** Scoped strictly to Class A/B tables with narrow `pasal_migrator` seed policies, idempotent `ON CONFLICT` operations, bounded transactions, zero weakening of Class C/D isolation, and strict preservation of append-only `platform_audit_logs` and immutable `platform_ledger_*`.

---

## 8. Expanded 30-Case RLS & Migration Verification Matrix

[Security Review](./security-review.md) Section 3 retains all 18 original RLS cases and adds Cases **19–30** covering Class B global reference reads, Class B platform-only denial to app runtime, Class B identity scoping, Class C worker authorization vs. denial, platform governance without tenant business exposure, Class C/D permissive coverage checks, restrictive-only zero-access proof, `row_security = off` error enforcement (not bypass), Pattern B `tmp_mig_*` cleanup, failed-migration rollback integrity, and `NOINHERIT`/`PUBLIC` ACL audits. **None of these 30 cases have been executed against PostgreSQL in Wave 0B.2.**

---

## 9. Static Validator Upgrades & Negative Test Coverage

Upgraded `scripts/validate-architecture-docs.py` (dependency-free Python 3) and expanded `scripts/test-validate-architecture-docs.py` to **18 total unit tests** (1 positive CLI check over real `docs/architecture/` + 17 isolated temporary-copy negative mutation fixtures), verifying:
- Prohibited `row_security = off` / `pg_catalog.row_security` RLS bypass claims are rejected.
- `FORCE ROW LEVEL SECURITY` vs `BYPASSRLS` and `row_security = off` error semantics are documented.
- All 4 RLS classes, 5 DB roles, 11 Class B tables individually, and 6 Class C tables are documented.
- SQL `CREATE POLICY` parser confirms no non-`PUBLIC` role in a `RESTRICTIVE` policy lacks a matching `PERMISSIVE` policy on that table, and no Class A/B table uses a `TO PUBLIC` `RESTRICTIVE` guardrail.
- `migration-plan.md` specifies Patterns A–D (`Pattern C` marked `DEFERRED`), `pg_policies` cleanup, and rollback behavior, consistent with acceptance reports.
- `security-review.md` matches `tenant-isolation.md` worker Class C exclusions and defines all 30 cases.
- All 19 OS domains, 14 schemas + 82 logical + 10 child tables, ADR-001..005 Approved vs ADR-006..010 Proposed status lines, 5 precision dimensions, `OD-*` ref integrity, 5 offline states, Markdown syntax/links/anchors, regex Mermaid syntax, placeholders, and secret hygiene.

---

## 10. Commands Executed, Exact Results & Unavailable Tools

| Command Executed | Exact Observed Result |
|---|---|
| `PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate-architecture-docs.py` | **Exit 0 (`PASS`)** — `39` markdown files discovered, `82` logical + `10` child tables, `12/12` Mermaid blocks passing regex checks, `Warnings: 0`, `Errors: 0`. |
| `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest scripts/test-validate-architecture-docs.py -v` | **Exit 0 (`PASS`)** — `Ran 18 tests`, `OK` (`1` positive real-corpus CLI test + `17` negative mutation fixtures). |
| `git status --short` / `git diff --name-only ea545cb0773f03870c1445eb7f8ad83acf5e277c` | Confirmed zero starter, app, config, or source files modified outside `docs/architecture/` and `scripts/`. |

- **Unavailable Tools & Unexecuted Tests:** `markdownlint` (not installed), `mmdc` (`@mermaid-js/mermaid-cli` not installed), `gh` CLI (not installed), remote GitHub access (`git remote -v` empty), and live PostgreSQL 16+ (`psql`/DB engine prohibited in Wave 0B.2). Static Mermaid checks remain regex-based and do **not** prove PostgreSQL runtime RLS or migration behavior.

---

## 11. Remaining Risks, Unresolved Decisions & Wave 0C Gate

- **Owner-Approved ADRs (Preserved Unchanged):** `ADR-001`..`ADR-005` remain **Approved (Owner-Fixed)**.
- **Proposed ADRs (Unchanged Status):** `ADR-006`..`ADR-010` remain **Proposed (Pending Owner Approval)**.
- **Unresolved Decisions (`open-decisions.md`):** `OD-FIN-01`..`OD-FIN-07` (Nepal CA / legal & owner review) and `OD-TEC-01`..`OD-TEC-08` (Product Owner decisions).
- **Deferred Operational Design:** Migration **Pattern C** (`pasal_maintenance`) remains explicitly deferred until an approved Wave 0C+ ops activation/audit spec exists.
- **Wave 0C Authorization Status:** **NOT AUTHORIZED.** Wave 0C implementation requires explicit Product Owner authorization, resolution of open ADRs/`OD-*` items, and live PostgreSQL CI verification of all 30 RLS/migration cases, 8 migration tests, and 20 release-blocking scenarios.

---

## 12. Non-Execution Confirmation & Acceptance Recommendation

- **Non-Execution Confirmation:** No application implementation, SQL migrations, DDL execution, PostgreSQL connections, database writes, cloud provisioning, credential setup, paid services, production operations, or starter-file changes occurred in Wave 0B.2.
- **Recommendation:** **Accepted** for Wave 0B.2 architecture closure (all documentation inconsistencies resolved and static checks pass; live PostgreSQL execution, external Mermaid/Markdown linting, and Owner/Nepal CA sign-offs remain gates prior to Wave 0C).

---

## 13. Wave 0B.2.1 Addendum — Narrow Outbox Worker Policy Consistency Correction

- **Date:** 2026-12-31
- **Observed External Baseline (Not Present Locally):** `c745c09f35609c86331aad16fdf850468cb1208a` (`git remote -v` empty; verified local parent `f8d5e7e4a6acb6d815ae232b5e17ac414f058c62`)
- **Scope:** Documentation & static validator correction only (**Wave 0C Not Authorized**)

### Defect Identified & Preserved Relay Boundary
- **Inaccuracy Corrected:** Section 6 previously grouped `messaging.outbox_events` with `messaging.inbox_messages` and `messaging.notification_templates` as having paired `PERMISSIVE` and `RESTRICTIVE` policies for `pasal_worker_relay`. In reality, `messaging.outbox_events` intentionally omits a worker-specific `RESTRICTIVE` policy so `pasal_worker_relay` can perform cross-tenant `FOR UPDATE SKIP LOCKED` dispatch polling, while `pasal_app_runtime` keeps its `RESTRICTIVE` policy and `inbox_messages` / `notification_templates` retain paired `PERMISSIVE` + `RESTRICTIVE` worker policies.
- **Safeguards Added Without Breaking Cross-Tenant Dispatch:**
  1. Added explicit `REVOKE ALL` and column-level `GRANT SELECT` (envelope metadata only; raw `payload JSONB` excluded from cross-tenant polling) + `GRANT UPDATE (status, attempts, next_retry_at)` on `messaging.outbox_events` in [Tenant Isolation](./tenant-isolation.md).
  2. Added explicit paired `PERMISSIVE` + `RESTRICTIVE` SQL policy examples for `messaging.inbox_messages` and `messaging.notification_templates`.
  3. Codified the three-phase transaction boundary: Phase 1 short cross-tenant poll/claim TX (`FOR UPDATE SKIP LOCKED` + `next_retry_at` lease) closes before Phase 2 fresh per-event `withTenantContext(event.tenantId, ...)` consumer execution, followed by Phase 3 status update (`PUBLISHED`, `FAILED`, or `DLQ`).
- **Recorded Limitation (Not Masked):** PostgreSQL `WITH CHECK (status IN ('PENDING', 'PUBLISHED', 'FAILED', 'DLQ'))` validates allowed status names only and does not itself prevent non-monotonic status transitions or unleased concurrent updates once a poll TX closes; concurrent correctness relies on `FOR UPDATE SKIP LOCKED` + `next_retry_at` visibility leases + `messaging.inbox_messages` deduplication and remains a mandatory live PostgreSQL verification gate in Wave 0C (`SEC-08` in [Security Review](./security-review.md)).
- **Static Validator Expansion:** Upgraded `scripts/validate-architecture-docs.py` and `scripts/test-validate-architecture-docs.py` to enforce the outbox dispatch vs. inbox/template split, column-restricted `GRANT SELECT`/`UPDATE` on `messaging.outbox_events`, closed-poll-TX -> `withTenantContext` boundaries, and prohibition of false worker-`RESTRICTIVE` claims on `messaging.outbox_events`. **Static documentation checks do not prove live PostgreSQL RLS enforcement.**
