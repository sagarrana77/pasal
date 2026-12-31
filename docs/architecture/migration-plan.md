# Database Migration & Evolution Plan

**Document Status:** Wave 0B.2 Security Policy & Migrator Consistency Closure (**No Migrations Created or Executed**)  
**Related Documents:** [Database Design](./database-design.md), [Tenant Isolation](./tenant-isolation.md), [Security Review](./security-review.md), [Deployment Environments](./deployment-environments.md)

---

## 1. Migration Governance Rules

1. **Pre-Implementation Boundary:** Zero SQL migration files exist or are executed in Wave 0A–0B.2. This document defines the Wave 0C+ execution blueprint.
2. **Dedicated Migrator Role:** Migrations execute exclusively as `pasal_migrator` (`LOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`) during CI/CD release hooks—never at runtime by `pasal_app_runtime`.
3. **Immutable History:** Once a migration is applied to Integration/Staging/Production, its SQL file is never edited in place; fixes use new numbered forward migrations.
4. **RLS Mandatory on Creation:** Every migration creating a tenant-scoped Class D table **must** in the same migration file:
   - Include `tenant_id UUID NOT NULL`
   - Create `UNIQUE(tenant_id, id)` and composite tenant FKs `(tenant_id, parent_id)`
   - Run `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` and `ALTER TABLE ... FORCE ROW LEVEL SECURITY`
   - Create both the intentional `PERMISSIVE` role-access policy and the `RESTRICTIVE` `TO PUBLIC` tenant-isolation guardrail (see [Tenant Isolation](./tenant-isolation.md))
5. **Expand-and-Contract for Zero-Downtime Upgrades:** Destructive drops or column renames are split across two releases (Expand nullable/new column + dual-write → bounded backfill → Contract old column after older Android/API clients rotate).

---

## 2. Logical Migration Sequence (Wave 0C+ Blueprint)

Dependencies strictly dictate migration order so foreign keys, RLS policies, and triggers resolve cleanly without circular references:

| Phase | Schemas / Tables | Rationale & Key Artifacts |
|---|---|---|
| **M00 — Bootstrap & Roles** | Extensions (`pgcrypto`, `citext` if needed), roles (`pasal_migrator`, `pasal_app_runtime`, `pasal_worker_relay`, `pasal_platform_runtime`, `pasal_readonly_bi`, `pasal_secdef_owner`), helper SQL functions (`app_security.safe_current_tenant_uuid()`, `safe_current_actor_uuid()`), `PUBLIC` & `ALTER DEFAULT PRIVILEGES` revocations | Establishes non-owner, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS` security baseline before any table exists |
| **M01 — Identity & Platform Foundations** | **First:** `identity.users`, `identity.auth_identities`; **Second:** `platform.platform_users` (FK to `identity.users`), `platform.plans`, `platform.plan_entitlements`, `platform.platform_audit_logs` (`target_tenant_id` stored as immutable UUID ref without cross-phase FK), `platform.platform_ledger_entries`, `platform.platform_ledger_lines` | `identity.users` created before `platform.platform_users`; SaaS catalog & immutable platform ledger foundations |
| **M02 — Tenant & Devices** | `tenant.tenants`, `tenant.branches`, `tenant.business_settings`, `tenant.tax_profiles`, `identity.devices`, `identity.sessions`, `platform.subscriptions`, `platform.usage_meters`, `platform.saas_invoices` | Tenant entities, branches, device registry, and SaaS subscription links |
| **M03 — Access & Audit** | `access.permissions`, `access.roles`, `access.role_permissions`, `access.memberships`, `access.membership_branches`, `access.role_assignments`, `access.approval_requests`, `access.audit_logs` | Full RBAC, maker/checker DB constraints, and append-only audit ledger |
| **M04 — Catalog (BusinessOS)** | `catalog.categories`, `catalog.products`, `catalog.product_variants`, `catalog.modifier_groups`, `catalog.modifiers`, `catalog.branch_prices`, `catalog.branch_availability` | Menu/catalog structures referenced by POS, Table, Guest, and Kitchen |
| **M05 — Service & Guest** | `service.floors`, `service.tables`, `service.reservations`, `service.qr_tokens`, `service.guest_sessions` | Restaurant floor plan and table-scoped QR sessions |
| **M06 — Finance Core (Pre-Operational)** | `finance.accounts`, `finance.fiscal_years`, `finance.accounting_periods`, `finance.journal_entries`, `finance.journal_lines`, `finance.cash_registers`, `finance.cash_shifts`, `finance.cash_movements`, `finance.fixed_assets`, plus deferred balance & immutability triggers | Accounting core established *before* operational domains so sales/inventory/procurement link cleanly to ledger entries |
| **M07 — Inventory & Kitchen** | `inventory.items`, `inventory.batches`, `inventory.movements`, `inventory.reservations`, `inventory.stocktakes`, `inventory.stocktake_lines`, `inventory.wastage_logs`, `kitchen.stations`, `kitchen.recipes`, `kitchen.recipe_versions`, `kitchen.recipe_ingredients` | Ingredient stock, batches, BOMs, and append-only stock ledger |
| **M08 — Sales & Kitchen Tickets** | `sales.orders`, `sales.order_lines`, `sales.order_line_modifiers`, `sales.discounts`, `sales.invoices`, `sales.credit_notes`, `sales.payments`, `sales.payment_allocations`, `sales.refunds`, `kitchen.tickets`, `kitchen.ticket_items` | Frontline ordering, billing, credit notes (`OD-FIN-02`), payments, refunds, and KDS execution |
| **M09 — Procurement & People** | `procurement.suppliers`, `procurement.purchase_orders` (`source_proposal_id UUID NULL` FK deferred to M11), `procurement.purchase_order_lines`, `procurement.goods_receipts`, `procurement.goods_receipt_lines`, `procurement.supplier_invoices`, `procurement.supplier_invoice_lines`, `people.employees`, `people.shifts`, `people.attendance_logs`, `people.payroll_runs`, `people.payroll_lines` | Supplier AP/GRN workflows and staff scheduling/payroll |
| **M10 — Messaging & Integrations** | `messaging.outbox_events`, `messaging.inbox_messages`, `messaging.notification_templates`, `messaging.notification_preferences`, `messaging.notifications`, `messaging.integrations`, `messaging.webhook_deliveries` | Reliable async eventing, webhook deduplication, and notification tracking |
| **M11 — Intelligence (AI) & Cross-Phase FKs** | `intelligence.ai_tasks`, `intelligence.ai_generations`, `intelligence.ai_proposals`, `intelligence.ai_usage_ledger`, `intelligence.ai_evaluations`, plus `ALTER TABLE procurement.purchase_orders` FK on `source_proposal_id` → `intelligence.ai_proposals` | ChefAI & BusinessBrain substrate; attaches proposal traceability FK after both tables exist |

---

## 3. Migrator Behavior Under `FORCE ROW LEVEL SECURITY`

### 3.1 PostgreSQL `row_security`, `FORCE ROW LEVEL SECURITY` & `BYPASSRLS` Semantics (Critical Invariant)

Per [Tenant Isolation](./tenant-isolation.md), `pasal_migrator` owns all application tables and holds **`NOSUPERUSER`**, **`NOBYPASSRLS`**, and **`NOINHERIT`**.

- **`FORCE ROW LEVEL SECURITY` vs. `BYPASSRLS`:** `FORCE ROW LEVEL SECURITY` forces RLS policy evaluation even on the **table owner** (`pasal_migrator`). It does **not** exempt the owner and is completely independent of `BYPASSRLS`. Neither `SUPERUSER` nor `BYPASSRLS` may ever be introduced as a migration shortcut.
- **`row_security = off` Is NOT an RLS Bypass:**
  1. `row_security = off` does **not** disable or bypass PostgreSQL RLS.
  2. It does **not** exempt a table owner (`pasal_migrator`) from `FORCE ROW LEVEL SECURITY`.
  3. It must **never** be described or used as a cross-tenant backfill mechanism.
  4. When a query would be filtered by an RLS policy for a non-`SUPERUSER`, non-`BYPASSRLS` role (including `pasal_migrator` under `FORCE RLS`), setting `row_security = off` causes PostgreSQL to raise an **error** (`ERROR: query would be affected by row-level security policy`) rather than returning unrestricted rows.
- **DDL vs. DML Separation:** `pasal_migrator` executes schema **DDL** (`CREATE TABLE`, `ALTER TABLE`, `CREATE INDEX`, `CREATE POLICY`, `GRANT`/`REVOKE`) freely as table owner. Any **DML** (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) on an RLS-forced table still requires passing effective `PERMISSIVE` AND `RESTRICTIVE` RLS policies under one of the explicit patterns below.

### 3.2 Approved Migrator Data-Migration Patterns (Patterns A–D)

| Pattern | Scope & Status | Exact Mechanism, Locking & Role Controls | Cleanup, Rollback & Proof |
|---|---|---|---|
| **Pattern A — Tenant-by-Tenant Backfill** *(Default for Class C/D)* | **Ready / Default** for tenant-scoped data backfills | Migration runner opens **one transaction per active tenant** (`SELECT id FROM tenant.tenants` via Pattern D read or runner manifest), executes `SET LOCAL app.current_tenant_id = '<tenant_uuid>'`, uses bounded row batches (`LIMIT`), `lock_timeout = '3s'`, `statement_timeout = '30s'`, idempotent predicates (`WHERE new_col IS NULL`), and writes an audit record (`platform.platform_audit_logs` / migration log). | Active `PERMISSIVE` + `RESTRICTIVE` policies prove sibling tenant rows cannot be read or modified; any batch failure rolls back cleanly without affecting other tenants. |
| **Pattern B — Narrow Temporary Migration Policy** *(Exception for set-based multi-tenant DML)* | **Conditional** — only when set-based multi-tenant backfill is demonstrably necessary | Runner connects directly as `pasal_migrator` (`NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`—no `SET ROLE` escalation). Inside **one transaction**:<br>1) Creates a narrow temporary policy `tmp_mig_<id>` `AS PERMISSIVE FOR <op> TO pasal_migrator USING (...) WITH CHECK (...)`.<br>2) **PostgreSQL `RESTRICTIVE` composition rule:** On Class C tables whose `RESTRICTIVE` policy targets runtime roles only (`TO pasal_app_runtime`), `pasal_migrator` is unaffected and runtime isolation remains untouched. On Class D tables carrying `RESTRICTIVE ... TO PUBLIC`, `pasal_migrator` (being in `PUBLIC`) would still be filtered; therefore Pattern A is strongly preferred, or Pattern B must take an explicit lock, temporarily scope the restrictive policy to runtime roles (`pasal_app_runtime`, `pasal_worker_relay`, `pasal_readonly_bi`, `pasal_platform_runtime`), execute the bounded DML, `DROP POLICY tmp_mig_<id>`, and **restore** the permanent `RESTRICTIVE ... TO PUBLIC` guardrail before `COMMIT`.<br>3) Never grants access to `pasal_app_runtime` or `pasal_platform_runtime`. | **Preflight:** assert `pg_policies` contains zero `tmp_mig_*` policies.<br>**Postflight:** assert `pg_policies` contains zero `tmp_mig_*` policies and all permanent `RESTRICTIVE` / `PERMISSIVE` policies match expected definitions.<br>**Failure:** Any exception triggers transaction `ROLLBACK`, automatically reverting both `tmp_mig_*` creation and any partial data mutation. |
| **Pattern C — Separately Controlled Maintenance Identity** | **DEFERRED (Not Ready for Wave 0C)** | Conceptual design for a dedicated offline maintenance identity (`pasal_maintenance`, `NOLOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS`, zero general runtime membership or inherited access, temporary audited `SET ROLE` activation and immediate revocation). Because `pasal_maintenance` is non-owner and `NOBYPASSRLS`, `FORCE ROW LEVEL SECURITY` still governs it identically to `pasal_migrator` unless paired with explicit Pattern B policies—offering no safe simplification over Patterns A/B without a dedicated ops activation & audit specification. | **Deferred:** Must not be implemented or treated as ready until an explicit Wave 0C+ operations design demonstrates role membership, `SET ROLE` guardrails, policy applicability, and automated privilege revocation. |
| **Pattern D — Global-Table Migrations** *(Class A & Class B)* | **Ready** for global/platform/reference tables | Explicitly scoped to Class A (`tenant.tenants`) and Class B global tables (`platform.plans`, `platform.plan_entitlements`, `access.permissions`). Uses narrow `PERMISSIVE` seed policies `TO pasal_migrator`, idempotent `INSERT ... ON CONFLICT DO UPDATE/NOTHING` for mutable reference catalogs, bounded transactions (`lock_timeout = '3s'`), and **never** alters or weakens Class C/D tenant isolation. | Strictly preserves append-only `platform.platform_audit_logs` and immutable `platform.platform_ledger_entries` / `platform.platform_ledger_lines` (zero `UPDATE`/`DELETE` on posted/audit rows). |

### 3.3 Concurrency, Preflight & Postflight Verification Gates

- **Concurrent Migration Prevention:** Migration runner acquires a PostgreSQL session advisory lock (`pg_advisory_lock(<pasal_mig_lock_id>)`) at startup so concurrent CI/CD jobs serialize cleanly.
- **Preflight Checks:** Confirm `current_user = 'pasal_migrator'`, `rolsuper = false`, `rolbypassrls = false`, `rolinherit = false`, `lock_timeout = '3s'`, and zero pre-existing `tmp_mig_*` policies in `pg_policies`.
- **Postflight Checks:** Assert `relrowsecurity = true` and `relforcerowsecurity = true` across every Class A–D table, zero leftover `tmp_mig_*` policies in `pg_policies`, exact presence of permanent Class D `TO PUBLIC` `RESTRICTIVE` guardrails, and zero unintended `PUBLIC` grants.

---

## 4. Rollback vs. Forward-Fix Policy

- **Pre-Production (Local / Dev / Integration):** Down-migrations (`*.down.sql`) may be tested during PR CI verification on ephemeral databases to confirm clean teardown.
- **Staging & Production:** **Forward-fix only** for applied schema migrations. Rolling back DDL in production risks irreversible data loss.
- **Pre-Migration Safety Gate:** CI checks `lock_timeout = '3s'` and `statement_timeout = '30s'`, automated PostgreSQL snapshot precedes production migrations, and bad app deploys roll back to the previous expand-compatible release while forward SQL repairs schema defects.

---

## 5. Mandatory Migration Verification Test Cases (Wave 0C+ Gate)

> **Wave 0B.2 Boundary:** No database or SQL migration was executed in this wave. All 8 cases below (paired with Cases 27–29 of the 30-case verification matrix in [Security Review](./security-review.md)) are required Wave 0C+ live PostgreSQL CI gates:

1. **DDL under `pasal_migrator`:** Verify schema/table/index/policy creation succeeds as `pasal_migrator` with `NOSUPERUSER`, `NOBYPASSRLS`, `NOINHERIT`.
2. **Pattern A tenant-scoped backfill:** Verify one-tenant-per-TX `SET LOCAL` backfill updates rows only for the active tenant and leaves sibling tenants completely untouched.
3. **Pattern D global-table migration:** Verify idempotent seeding/updating of `access.permissions`, `platform.plans`, and `platform.plan_entitlements` works without weakening Class C/D tenant isolation or altering `platform_audit_logs`/`platform_ledger_*`.
4. **Missing tenant context & `row_security = off` non-bypass:** Verify `pasal_migrator` running uncontextualized DML on a `FORCE RLS` Class D table fails closed (`0` rows / RLS violation), and attempting `SET LOCAL row_security = off` raises a PostgreSQL error rather than returning unrestricted rows.
5. **Cross-tenant backfill attempt:** Verify Pattern A backfill under `T1` context attempting to link/update `T2` rows fails RLS `WITH CHECK` and composite tenant FKs.
6. **Failed migration rollback (Pattern B):** Verify simulated failure mid-backfill inside Pattern B rolls back atomically, leaving zero partial data mutations and zero leftover `tmp_mig_*` or altered `RESTRICTIVE` policies in `pg_policies`.
7. **Temporary policy cleanup (Pattern B):** Verify successful Pattern B commits leave zero `tmp_mig_*` policies in `pg_policies` and intact permanent runtime/public guardrails (failing CI postflight if any `tmp_mig_*` remains).
8. **Concurrent migration prevention:** Verify two simultaneous migration runners serialize cleanly via PostgreSQL advisory lock without duplicate execution.
