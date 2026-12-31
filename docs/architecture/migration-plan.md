# Database Migration & Evolution Plan

**Document Status:** Wave 0A Architecture Foundation (**No Migrations Created or Executed in Wave 0A**)  
**Related Documents:** [Database Design](./database-design.md), [Tenant Isolation](./tenant-isolation.md), [Deployment Environments](./deployment-environments.md)

---

## 1. Migration Governance Rules

1. **Wave 0A Boundary:** Zero SQL migration files exist or are executed in Wave 0A. This document defines the Wave 0B+ execution blueprint.
2. **Dedicated Migrator Role:** Migrations run exclusively under `pasal_migrator` during CI/CD release hooks—never at runtime by `pasal_app_runtime`.
3. **Immutable History:** Once a migration is applied to Integration/Staging/Production, its SQL file is never edited in place; fixes use new numbered forward migrations.
4. **RLS Mandatory on Creation:** Every migration creating a tenant-scoped table **must** in the same migration file:
   - Include `tenant_id UUID NOT NULL`
   - Create `UNIQUE(tenant_id, id)` and composite tenant FKs
   - Run `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`
   - Create both the intentional `PERMISSIVE` role-access policy and the `RESTRICTIVE` tenant-isolation guardrail (see [Tenant Isolation](./tenant-isolation.md))
5. **Expand-and-Contract for Zero-Downtime Upgrades:** Destructive drops or column renames are split across two releases (Expand nullable/new column + dual-write → backfill → Contract old column after older Android/API clients rotate).

---

## 2. Logical Migration Sequence (Wave 0B+)

Dependencies strictly dictate migration order so foreign keys, RLS policies, and triggers resolve cleanly without circular references:

| Phase | Schemas / Tables | Rationale & Key Artifacts |
|---|---|---|
| **M00 — Bootstrap & Roles** | Extensions (`pgcrypto`, `citext` if needed), roles (`pasal_migrator`, `pasal_app_runtime`, `pasal_worker_relay`, `pasal_platform_runtime`, `pasal_readonly_bi`), helper SQL functions (`current_tenant_uuid()`) | Establishes non-owner, `NO BYPASSRLS` security baseline before any table exists |
| **M01 — Identity & Platform Foundations** | **First:** `identity.users`, `identity.auth_identities`; **Second:** `platform.platform_users` (FK to `identity.users`), `platform.plans`, `platform.plan_entitlements`, `platform.platform_audit_logs` (`target_tenant_id` stored as immutable UUID ref without cross-phase FK), `platform.platform_ledger_entries`, `platform.platform_ledger_lines` | `identity.users` created before `platform.platform_users`; SaaS catalog & immutable platform ledger foundations |
| **M02 — Tenant & Devices** | `tenant.tenants`, `tenant.branches`, `tenant.business_settings`, `tenant.tax_profiles`, `identity.devices`, `identity.sessions`, `platform.subscriptions`, `platform.usage_meters`, `platform.saas_invoices` | Tenant entities, branches, device registry, and SaaS subscription links |
| **M03 — Access & Audit** | `access.permissions`, `access.roles`, `access.role_permissions`, `access.memberships`, `access.membership_branches`, `access.role_assignments`, `access.approval_requests`, `access.audit_logs` | Full RBAC, maker/checker DB constraints, and append-only audit ledger |
| **M04 — Catalog (BusinessOS)** | `catalog.categories`, `catalog.products`, `catalog.product_variants`, `catalog.modifier_groups`, `catalog.modifiers`, `catalog.branch_prices`, `catalog.branch_availability` | Menu/catalog structures referenced by POS, Table, Guest, and Kitchen |
| **M05 — Service & Guest** | `service.floors`, `service.tables`, `service.reservations`, `service.qr_tokens`, `service.guest_sessions` | Restaurant floor plan and table-scoped QR sessions |
| **M06 — Finance Core (Pre-Operational)** | `finance.accounts`, `finance.fiscal_years`, `finance.accounting_periods`, `finance.journal_entries`, `finance.journal_lines`, `finance.cash_registers`, `finance.cash_shifts`, `finance.cash_movements`, `finance.fixed_assets`, plus deferred balance & immutability triggers | Accounting core established *before* operational domains so sales/inventory/procurement link cleanly to ledger entries |
| **M07 — Inventory & Kitchen** | `inventory.items`, `inventory.batches`, `inventory.movements`, `inventory.reservations`, `inventory.stocktakes`, `inventory.stocktake_lines`, `inventory.wastage_logs`, `kitchen.stations`, `kitchen.recipes`, `kitchen.recipe_versions`, `kitchen.recipe_ingredients` | Ingredient stock, batches, BOMs, and append-only stock ledger |
| **M08 — Sales & Kitchen Tickets** | `sales.orders`, `sales.order_lines`, `sales.order_line_modifiers`, `sales.discounts`, `sales.invoices`, `sales.payments`, `sales.payment_allocations`, `sales.refunds`, `kitchen.tickets`, `kitchen.ticket_items` | Frontline ordering, billing, payments, refunds, and KDS execution |
| **M09 — Procurement & People** | `procurement.suppliers`, `procurement.purchase_orders` (`source_proposal_id UUID NULL` FK deferred to M11), `procurement.purchase_order_lines`, `procurement.goods_receipts`, `procurement.goods_receipt_lines`, `procurement.supplier_invoices`, `procurement.supplier_invoice_lines`, `people.employees`, `people.shifts`, `people.attendance_logs`, `people.payroll_runs`, `people.payroll_lines` | Supplier AP/GRN workflows and staff scheduling/payroll |
| **M10 — Messaging & Integrations** | `messaging.outbox_events`, `messaging.inbox_messages`, `messaging.notification_templates`, `messaging.notification_preferences`, `messaging.notifications`, `messaging.integrations`, `messaging.webhook_deliveries` | Reliable async eventing, webhook deduplication, and notification tracking |
| **M11 — Intelligence (AI) & Cross-Phase FKs** | `intelligence.ai_tasks`, `intelligence.ai_generations`, `intelligence.ai_proposals`, `intelligence.ai_usage_ledger`, `intelligence.ai_evaluations`, plus `ALTER TABLE procurement.purchase_orders` FK on `source_proposal_id` → `intelligence.ai_proposals` | ChefAI & BusinessBrain substrate; attaches proposal traceability FK after both tables exist |

---

## 3. Migrator Behavior Under `FORCE ROW LEVEL SECURITY`

Per [Tenant Isolation](./tenant-isolation.md), `pasal_migrator` owns all tables and does **not** hold `SUPERUSER` or `BYPASSRLS`. Because `FORCE ROW LEVEL SECURITY` applies RLS policies **even to the table owner**, `pasal_migrator` must strictly separate **DDL** from **DML data migrations**:

- **DDL Operations (`CREATE TABLE`, `ALTER TABLE`, `CREATE INDEX`, `CREATE POLICY`):** Executed directly by `pasal_migrator` as table owner; RLS does not restrict schema DDL.
- **DML Data Migrations & Historical Backfills:** Under `FORCE ROW LEVEL SECURITY`, uncontextualized `UPDATE`/`INSERT` by `pasal_migrator` on Class C/D tenant tables fails `WITH CHECK` or matches 0 rows. `pasal_migrator` must never be granted `BYPASSRLS` as a shortcut.

### 3.1 Approved Least-Privilege Data-Migration Patterns

| Strategy | Scope & Use Case | Execution, Locking & Audit Controls | Cleanup & Failure Behavior |
|---|---|---|---|
| **1. Tenant-by-Tenant Backfill (Default)** | Backfilling nullable/new columns on Class C/D tenant tables | Executed via controlled migration runner iterating active `tenant_id` list in small batches, opening one transaction per tenant with `SET LOCAL app.current_tenant_id = '<uuid>'`, bounded `lock_timeout = '3s'`, and migration audit log entry | Each tenant batch commits independently or rolls back cleanly; idempotent predicate (`WHERE new_col IS NULL`) allows safe resume |
| **2. Narrow Temporary Migration Policy (Controlled Window)** | Set-based multi-tenant structural backfill where per-tenant loop is impractical | Inside **one** migration transaction (or strictly bounded pre/post window): `CREATE POLICY tmp_mig_backfill ON ... FOR UPDATE TO pasal_migrator_backfill USING (...) WITH CHECK (...)`, run backfill, immediately `DROP POLICY tmp_mig_backfill` before commit | **Preflight:** assert `tmp_mig_*` does not exist; **Postflight:** assert `pg_policies` contains zero `tmp_mig_*` policies; TX rollback drops temporary policy automatically if backfill fails |
| **3. Separately Controlled Maintenance Identity (`NO BYPASSRLS`)** | Large offline/maintenance operations | Dedicated non-runtime role granted strictly to specific migration run via explicit temporary policy (never `BYPASSRLS`, never left active post-window) | Explicit role revocation + postflight `pg_roles`/`pg_policies` verification; use remains an unresolved Wave 0C ops decision if needed beyond Pattern 1/2 |
| **4. Global-Table Migration Procedure** | Class A (`tenant.tenants`) & Class B (`platform.plans`, `access.permissions`) | Executed directly against global tables under explicit platform/global migration policy scoped to `pasal_migrator` (`platform_audit_logs` remains append-only; seed updates use idempotent `ON CONFLICT` on reference catalogs) | Wrapped in single transaction with `lock_timeout` + pre-migration snapshot |

### 3.2 Concurrency, Preflight & Postflight Gates
- **Concurrent Migration Prevention:** Migration runner acquires a PostgreSQL transaction/session advisory lock (`pg_advisory_lock(<pasal_mig_lock_id>)`) at startup so two CI runners can never execute migrations concurrently.
- **Preflight Checks:** Confirm role is `pasal_migrator`, verify `rolbypassrls = false` and `rolsuper = false`, check `lock_timeout`, and verify zero leftover `tmp_mig_*` policies.
- **Postflight Checks:** Assert every Class A–D table in tenant/platform schemas has `relrowsecurity = true` and `relforcerowsecurity = true`, verify zero leftover `tmp_mig_*` policies, and verify `PUBLIC` holds zero unexpected table/function grants.

---

## 4. Rollback vs. Forward-Fix Policy

- **Pre-Production (Local / Dev / Integration):** Down-migrations (`*.down.sql`) may be tested during PR CI verification on ephemeral databases to confirm clean teardown.
- **Staging & Production:** **Forward-fix only** for applied schema migrations. Rolling back DDL in production risks irreversible data loss.
- **Pre-Migration Safety Gate:** CI checks `lock_timeout = '3s'` and `statement_timeout = '30s'`, automated PostgreSQL snapshot precedes production migrations, and bad app deploys roll back to the previous expand-compatible release while forward SQL repairs schema defects.

---

## 5. Mandatory Migration Verification Test Cases (Wave 0C+ Gate)

> **Wave 0B.1 Boundary:** No database or SQL migration was executed in this wave. All 8 cases below are required Wave 0C+ CI gates:

1. **DDL under `pasal_migrator`:** Verify schema/table/index/policy creation succeeds without `SUPERUSER` or `BYPASSRLS`.
2. **Tenant-scoped backfill:** Verify Pattern 1 updates rows only for the active `SET LOCAL app.current_tenant_id` tenant and leaves sibling tenants untouched.
3. **Global-table migration:** Verify seeding/updating `access.permissions` and `platform.plans` works without weakening Class D tenant RLS.
4. **Missing tenant context:** Verify `pasal_migrator` running uncontextualized DML on a `FORCE RLS` Class D table fails closed (`0` rows / RLS violation).
5. **Cross-tenant backfill attempt:** Verify backfill with `T1` context attempting to link/update `T2` fails RLS `WITH CHECK` and composite FKs.
6. **Failed migration rollback:** Verify simulated error mid-backfill leaves zero partial mutations and zero lingering temporary policies.
7. **Temporary policy cleanup:** Verify postflight assertion fails CI if any `tmp_mig_*` policy remains in `pg_policies`.
8. **Concurrent migration prevention:** Verify two simultaneous migration processes serialize cleanly via advisory lock without duplicate execution.

