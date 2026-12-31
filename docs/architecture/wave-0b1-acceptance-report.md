# Pasal — Wave 0B.1 Architecture Closure & Owner Decision Gate Report

**Date:** 2026-12-31  
**Branch:** `wave-0b/architecture-acceptance` (parent baseline `ce769c12ce2e6f7763b224d3b16f6ecbcdf92d8c`)  
**Phase Status:** Documentation & Static Verification Closure Only (No Application Implementation or Database Execution)  
**Acceptance Recommendation:** **CONDITIONALLY ACCEPTED** (Pending Product Owner & Nepal CA Decision Gate; Wave 0C Not Authorized)

---

## 1. Executive Summary

Wave 0B.1 closes the remaining architectural, security, accounting precision, migration, and static-validation gaps identified after Wave 0B across the **Pasal — Intelligent Business Operating System** documentation baseline (`docs/architecture/` and `scripts/`).

All 38 architecture markdown files (14 schemas, 82 logical tables + 10 child tables, 19 OS domains, 10 ADRs, and 12 Mermaid diagrams) pass deterministic static validation (`Errors: 0`, `Warnings: 0`) and 13 positive/negative fixture unit tests. Zero application source files, starter files, or database/cloud environments were modified or executed.

---

## 2. Verified Repository & Git History State

Inspection of the actual container workspace established:
- **Current Branch:** `wave-0b/architecture-acceptance`
- **Local Commit Ancestry Verified:**
  1. `ea545cb0773f03870c1445eb7f8ad83acf5e277c` (`main`) — `chore(baseline): preserve starter template and Wave 0A architecture foundation` (preserves all starter app files intact)
  2. `99281c17b184f55d6053dee067dbb8cbf30ab56e` — `docs(architecture): resolve Wave 0B security, RLS, accounting, offline, AI, and domain findings`
  3. `ce769c12ce2e6f7763b224d3b16f6ecbcdf92d8c` (parent of Wave 0B.1 commit) — `docs(governance): add architecture validation script and Wave 0B acceptance report`
- **Git Remotes & GitHub Discrepancy:** `git remote -v` returned empty (zero configured remotes) and `gh` CLI is unavailable in this environment. The externally observed GitHub `main` SHA (`2c000c2d492db22314675b3414b090bd0aa2e27f`, parent `e5451725a57f7bd5a3616eecf14276c929cb209c`) therefore could not be fetched or compared directly from inside this sandbox. Per safety policy, no remote was invented, no history was rewritten/reset/rebased, and changes remain committed locally on `wave-0b/architecture-acceptance` (**Not pushed to GitHub**).
- **Safe Reconciliation Path Outside Sandbox:** Attach the target remote read-only (`git fetch`), verify commit ancestry between `ea545cb` / `ce769c1` and remote `2c000c2d492db22314675b3414b090bd0aa2e27f`, and integrate `wave-0b/architecture-acceptance` via a fast-forward or non-destructive merge pull request—never via `--force` push.

---

## 3. Summary of Findings & Corrections Applied

| ID | Severity | Gap Identified | Wave 0B.1 Repair Applied | Files Updated |
|---|---|---|---|---|
| **C-01** | **CRITICAL** | Global/platform tables without `tenant_id` (`tenant.tenants`, `platform.*`, `identity.*`, mixed queues) lacked explicit RLS class separation from ordinary tenant tables, risking `TO PUBLIC` policy traps. | Defined **4 Table Isolation Classes (Class A–D)** with canonical `PERMISSIVE` + role-targeted `RESTRICTIVE` SQL patterns and fail-closed `app_security.safe_current_tenant_uuid()`. | `tenant-isolation.md`, `database-design.md` |
| **C-02** | **HIGH** | Role inheritance, `PUBLIC` schema/default grants, `security_invoker = true` views, `SECURITY DEFINER` owner isolation, and why `SET LOCAL` GUC is not AuthN/AuthZ needed explicit closure. | Documented `NOINHERIT`, `PUBLIC` lockdown, `ALTER DEFAULT PRIVILEGES`, explicit 5-role grant matrix, `pasal_secdef_owner` rules, GUC trust boundary, and **18-case RLS verification matrix**. | `tenant-isolation.md`, `security-review.md` |
| **C-03** | **HIGH** | `pasal_migrator` owns tables under `FORCE ROW LEVEL SECURITY` without `BYPASSRLS`, leaving DDL vs. cross-tenant backfill DML behavior unspecified. | Specified DDL vs. least-privilege DML backfill patterns (no `BYPASSRLS`/`SUPERUSER`), session advisory lock, pre/postflight `pg_policies` checks, and **8 migration test cases** *(subsequently reconciled in Wave 0B.2 to remove any `row_security` bypass misconception and mark Pattern C deferred; see [Migration Plan](./migration-plan.md) & [Wave 0B.2 Acceptance Report](./wave-0b2-acceptance-report.md))*. | `migration-plan.md` |
| **C-04** | **CRITICAL** | `accounting-invariants.md` previously stated rounding residuals post automatically to a `Rounding Variance` GL account, violating unresolved `OD-FIN-07`; `database-design.md` mixed `NUMERIC(18,4)`/`(18,6)` on unit prices and recipe costs. | Established **5 Precision Dimensions**, reconciled all **16 field classes**, enforced multi-currency ISO-4217 minor units, upgraded period-close `FOR UPDATE` + posting `FOR SHARE`, aligned DDL precisions (`NUMERIC(18,6)` on unit prices/recipe `standard_cost`), and locked rounding/GL treatment to unresolved `OD-FIN-07`. | `accounting-invariants.md`, `accounting-architecture.md`, `database-design.md`, `open-decisions.md` |
| **C-05** | **MEDIUM** | `messaging.notification_templates` vs. `messaging.notification_preferences` scoping, `sales.credit_notes` ownership, WhatsApp/client payment-evidence vs. verified PSP settlement, and AdminOS control surfaces needed explicit cross-doc parity. | Marked `notification_templates` `Class C` (`tenant_id NULL` fallback), added `sales.credit_notes` to `POSOS` ownership, clarified payment-evidence vs. `SETTLED` boundary, and mandated RBAC+audited admin control surfaces for all 19 domains. | `database-design.md`, `domain-ownership-matrix.md`, `api-conventions.md`, `offline-operation-matrix.md`, `initial-erd.md` |
| **C-06** | **MEDIUM** | Static validator lacked `--docs-dir` isolation, checks for 5 DB roles, 4 RLS classes, 5 precision dimensions, `OD-*` ref integrity, strict ADR status lines, and negative unit tests. | Upgraded validator script, added 13-test negative/positive `unittest` suite, and documented explicit validator non-guarantees. | `scripts/validate-architecture-docs.py`, `scripts/test-validate-architecture-docs.py`, `testing-strategy.md`, `README.md` |

---

## 4. Architecture Closure Highlights

### 4.1 Four-Class RLS, Five Roles & `pasal_migrator` Strategy
- **Table Classes (`tenant-isolation.md`, `database-design.md`):**
  - **Class A (`tenant.tenants`):** Global tenant directory keyed by `id`; `pasal_platform_runtime` (`FOR ALL`) and `pasal_app_runtime`/`pasal_worker_relay` (`FOR SELECT` where `id = safe_current_tenant_uuid()`), never `TO PUBLIC` with `tenant_id`.
  - **Class B:** Global/platform/reference tables (`platform.plans`, `plan_entitlements`, `platform_users`, `platform_audit_logs`, `platform_ledger_entries`, `platform_ledger_lines`, `access.permissions`, `identity.users`, `auth_identities`, `sessions`, `intelligence.ai_evaluations`).
  - **Class C:** Tenant-scoped platform & mixed queue tables (`platform.subscriptions`, `usage_meters`, `saas_invoices`, `messaging.outbox_events`, `inbox_messages`, `notification_templates`) using **role-targeted** `RESTRICTIVE` guardrails (`TO pasal_app_runtime`) so `pasal_platform_runtime` governance is never blocked.
  - **Class D:** All ordinary tenant-owned business tables (`tenant_id UUID NOT NULL`) protected by `PERMISSIVE` role policies paired with `RESTRICTIVE` `TO PUBLIC` guardrails (`ENABLE` + `FORCE ROW LEVEL SECURITY`).
- **Migrator Strategy (`migration-plan.md`):** `pasal_migrator` (`NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`) executes DDL cleanly under `FORCE RLS`. *(Wave 0B.2 correction: the earlier Wave 0B.1 draft note mentioning `pg_catalog.row_security` as a bypass was erroneous and removed—PostgreSQL `row_security = off` does **not** bypass RLS or exempt table owners from `FORCE ROW LEVEL SECURITY` and instead raises an error whenever RLS applies. See [Migration Plan](./migration-plan.md) Patterns A–D, where Pattern A is default, Pattern B uses transaction-scoped `tmp_mig_*` with `pg_policies` assertions, Pattern C is deferred, and Pattern D covers global Class A/B tables.)* Verified via 8 planned Wave 0C migration tests and the expanded 30-case verification matrix in [Security Review](./security-review.md).

### 4.2 Five-Dimension Numeric Precision & Accounting Closure
- Reconciled all **16 field classes** across **Storage**, **Calculation**, **Currency Quantum** (multi-currency ISO-4217 minor units, not assuming NPR-only), **Posting**, and **Display** precision in [Accounting Invariants](./accounting-invariants.md).
- Confirmed **zero auto-posting of rounding differences** without an approved Nepal CA / Product Owner Chart of Accounts policy and tolerance threshold (`OD-FIN-07`).
- Confirmed concurrent period-close safety (`SELECT ... FOR UPDATE` on `finance.accounting_periods` during `ClosePeriod` paired with `SELECT ... FOR SHARE` on posting paths).

---

## 5. Validation Evidence & Tool Availability

- **Commands Executed Locally:**
  - `python3 scripts/validate-architecture-docs.py` — **PASSED** (`38` markdown files, `82` logical + `10` child tables, `12/12` Mermaid blocks passing regex validation, `0` warnings, `0` errors).
  - `python3 -m unittest scripts/test-validate-architecture-docs.py -v` — **PASSED** (`13/13` tests passing: CLI real-corpus pass + 12 negative mutation fixtures).
  - `git diff --name-only ea545cb0773f03870c1445eb7f8ad83acf5e277c` — verified **zero modifications outside `docs/architecture/` and `scripts/`**.
- **Tools Not Available in Environment (Explicitly Not Fabricated):**
  - `markdownlint` (not installed)
  - `@mermaid-js/mermaid-cli` / `mmdc` (not installed)
  - `gh` GitHub CLI & configured Git remotes (absent)
  - Live PostgreSQL 16+ instance (Wave 0B.1 prohibits DB execution; all SQL/RLS/migration tests remain verification gates for Wave 0C).

---

## 6. Governance Boundary, Unresolved Decisions & Acceptance Decision

- **Owner-Approved ADRs (Preserved Unchanged):** `ADR-001`..`ADR-005` remain **Approved (Owner-Fixed)**.
- **Proposed ADRs (Unchanged Status):** `ADR-006`..`ADR-010` remain **Proposed (Pending Owner Approval)**.
- **Open Decisions Register (`open-decisions.md`):**
  - Nepal CA / Statutory: `OD-FIN-01`..`OD-FIN-07` (VAT order, credit notes vs voids, IRD non-certification scope, FIFO vs weighted avg, BS calendar mapping, data retention years, rounding mode/boundary/variance policy).
  - Technical / Product Owner: `OD-TEC-01`..`OD-TEC-08` (backend runtime, hosting provider, PSP order, SQLCipher Room encryption, offline AuthZ TTL, Devanagari print method, SLO/RPO/RTO, WhatsApp adapter).
- **Acceptance Recommendation:** **CONDITIONALLY ACCEPTED** — Ready for Product Owner & Nepal CA review gate. **Wave 0C implementation is not authorized or started** until the owner approves the pending ADRs/`OD-TEC-*` items and Nepal CA sign-off resolves `OD-FIN-01`..`OD-FIN-07`, followed by live PostgreSQL CI execution of the expanded 30 RLS/migration tests, 8 migration tests, and 20 release-blocking scenarios.

### Explicit Non-Execution Attestation
No application code (`src/`), package manifests, starter files, SQL DDL/migrations, PostgreSQL databases, cloud/Firebase resources, OAuth setups, paid services, or remote Git pushes were executed in Wave 0B.1.
