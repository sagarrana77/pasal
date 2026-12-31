# Database Design (Logical PostgreSQL Catalogue)

**Document Status:** Wave 0A Architecture Foundation (Logical Design Only — No Migrations Created)  
**Authoritative Database:** PostgreSQL 16+ ([ADR-001](./adrs/ADR-001-postgresql.md), [ADR-003](./adrs/ADR-003-shared-database-tenancy.md))  
**Related Documents:** [Initial ERD](./initial-erd.md), [Tenant Isolation](./tenant-isolation.md), [Migration Plan](./migration-plan.md)

---

## 1. Global Data & Precision Standards

| Concern | Standard | Rationale |
|---|---|---|
| **Primary Keys** | `UUID` (`uuidv7()` recommended for B-tree locality) | Globally unique across offline Android clients and server; avoids sequence contention |
| **Tenant Scoping** | `tenant_id UUID NOT NULL` on every tenant-owned table | Required for PostgreSQL RLS (`tenant_id = current_setting('app.current_tenant_id', true)::uuid`) |
| **Composite Tenant FKs** | `(tenant_id, target_id)` references `target(tenant_id, id)` | Prevents cross-tenant foreign-key linking even if UUIDs are guessed |
| **Transactional Money** | `NUMERIC(18, 4) NOT NULL` storage + currency-aware minor-unit scale (`NPR` = 2 decimals; see [Accounting Invariants](./accounting-invariants.md)) | Prevents float drift while enforcing currency-specific rounding on settlement & posting |
| **Unit Prices & Tax Intermediates** | `NUMERIC(18, 6)` for fractional UOM unit prices & tax intermediates; `NUMERIC(18, 4)` for settled line/invoice amounts | Avoids mid-calculation rounding loss on weighted items and tax splits |
| **Currency Codes** | `CHAR(3) NOT NULL DEFAULT 'NPR'` | Explicit ISO-4217 code on monetary documents and accounts |
| **Quantities & Yields** | `NUMERIC(18, 6) NOT NULL` | Accurate recipe conversions (grams, ml, kg, portions) without float drift |
| **Inventory Valuation Unit Cost** | `NUMERIC(18, 6) NOT NULL` unit cost; `NUMERIC(18, 4)` extended value | Prevents weighted-average cost drift across high-volume small-UOM deductions |
| **Exchange Rates** | `NUMERIC(18, 8)` + rate snapshot timestamp | Future multi-currency conversion without schema rewrite |
| **Timestamps** | `TIMESTAMPTZ NOT NULL DEFAULT now()` | Always stored in UTC; displayed in tenant timezone (`Asia/Kathmandu`) and AD/BS |
| **Localized Text** | `JSONB` (e.g., `{"en": "...", "ne": "..."}`) or explicit `_en`/`_ne` columns on high-query labels | First-class English and Nepali Devanagari UTF-8 support |
| **Optimistic Concurrency** | `version INTEGER NOT NULL DEFAULT 1` on mutable aggregates (`sales.orders`, `service.tables`, `inventory.batches`, `identity.devices`, `kitchen.recipes`) | Detects lost updates across multi-device POS/Waiter/Web clients |
| **Idempotency** | `idempotency_key` / `operation_id UUID` + unique partial/composite indexes `(tenant_id, operation_id)` | Safe retries for offline sync, API requests, webhooks, and journal posting |

---

## 2. Schema Catalogue (14 Logical Schemas)

### 2.1 `platform` Schema (`PlatformOS`, `SubscriptionOS`)
*Scope: Global SaaS control plane. Strictly separated from tenant operational books. Protected by platform-admin RLS/role isolation.*

| Table | Owner | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `platform.platform_users` | PlatformOS | Global | `id PK`, `identity_user_id FK`, `platform_role`, `mfa_enforced`, `status` | Active/Suspended; changes audited |
| `platform.plans` | SubscriptionOS | Global | `id PK`, `code UNIQUE`, `name_i18n`, `billing_cycle`, `base_price NUMERIC(18,4)`, `currency`, `is_active` | Versioned; deactivated plans kept for existing subscribers |
| `platform.plan_entitlements` | SubscriptionOS | Global | `id PK`, `plan_id FK`, `feature_key`, `limit_value`, `UNIQUE(plan_id, feature_key)` | Immutable per published plan version or audited update |
| `platform.subscriptions` | SubscriptionOS | Tenant | `id PK`, `tenant_id UNIQUE`, `plan_id FK`, `status` (`TRIAL`,`ACTIVE`,`PAST_DUE`,`SUSPENDED`,`CANCELLED`), `current_period_start/end` | State machine transitions audited |
| `platform.usage_meters` | SubscriptionOS | Tenant | `id PK`, `tenant_id`, `meter_key`, `period_key`, `consumed_value`, `UNIQUE(tenant_id, meter_key, period_key)` | Atomic increment with quota guard |
| `platform.saas_invoices` | SubscriptionOS | Tenant | `id PK`, `tenant_id`, `subscription_id FK`, `invoice_no UNIQUE`, `amount`, `tax`, `status` | Immutable once `ISSUED`; voided via credit note |
| `platform.platform_audit_logs` | PlatformOS | Global/Tenant-ref | `id PK`, `actor_platform_user_id`, `target_tenant_id`, `action`, `reason`, `ticket_ref`, `created_at` | **Append-only** (`UPDATE`/`DELETE` revoked) |
| `platform.platform_ledger_entries` | PlatformOS | Platform-only | `id PK`, `entry_no UNIQUE`, `saas_invoice_id FK`, `posted_at`, `lines_json/subtable` | **Immutable** SaaS-own revenue ledger; never mixed with `finance.*` |

### 2.2 `identity` Schema (`IdentityOS`)
*Scope: Global authentication subjects, sessions, and registered client devices.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `identity.users` | Global | `id PK`, `primary_email UNIQUE`, `primary_phone`, `display_name`, `preferred_locale` (`en`/`ne`), `status` (`ACTIVE`,`LOCKED`,`DISABLED`) | Soft-disabled; PII anonymization workflow on retention expiry |
| `identity.auth_identities` | Global | `id PK`, `user_id FK`, `provider` (`firebase`,`local_pin_hash`), `provider_subject`, `UNIQUE(provider, provider_subject)` | Provider link revocable without deleting user audit history |
| `identity.sessions` | Global/Tenant-ctx | `id PK`, `user_id FK`, `device_id FK`, `active_tenant_id`, `issued_at`, `expires_at`, `revoked_at` | Revocable immediately on logout/breach |
| `identity.devices` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `app_type` (`POS`,`WAITER`,`KDS`,`OWNER`), `public_key_pem`, `device_fingerprint_hash`, `status` (`PENDING`,`ACTIVE`,`REVOKED`), `revoked_at`, `UNIQUE(tenant_id, id)` | Revoked devices blocked at auth middleware and sync gateway |

### 2.3 `tenant` Schema (`TenantOS`)
*Scope: Business entities, branches, and admin-controlled operational settings.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `tenant.tenants` | Tenant | `id PK`, `slug UNIQUE`, `legal_name`, `trade_name`, `pan_vat_no`, `country_code` (`NP`), `default_currency` (`NPR`), `timezone` (`Asia/Kathmandu`), `lifecycle_status` (`ONBOARDING`,`ACTIVE`,`SUSPENDED`,`OFFBOARDED`) | Offboarding schedules retention hold before purge |
| `tenant.branches` | Tenant+Branch | `id PK`, `tenant_id`, `code`, `name_i18n`, `address_i18n`, `phone`, `is_active`, `UNIQUE(tenant_id, code)`, `UNIQUE(tenant_id, id)` | Deactivated branches preserve historical sales/ledger |
| `tenant.business_settings` | Tenant/Branch | `id PK`, `tenant_id`, `branch_id NULL`, `setting_key`, `setting_value JSONB`, `version`, `updated_by`, `UNIQUE(tenant_id, COALESCE(branch_id, nil_uuid), setting_key)` | Versioned + audited; replaces hardcoded frontend toggles |
| `tenant.tax_profiles` | Tenant | `id PK`, `tenant_id`, `code`, `name_i18n`, `rate NUMERIC(7,4)`, `is_inclusive`, `service_charge_rate NUMERIC(7,4)`, `effective_from/to` | Historical rates retained for order/invoice accuracy |

### 2.4 `access` Schema (`AccessOS`)
*Scope: Tenant memberships, RBAC permissions, maker/checker approvals, and security audit trail.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `access.memberships` | Tenant | `id PK`, `tenant_id`, `user_id FK(identity.users)`, `status` (`INVITED`,`ACTIVE`,`SUSPENDED`,`REVOKED`), `branch_scope_mode` (`ALL`,`SELECTED`), `UNIQUE(tenant_id, user_id)`, `UNIQUE(tenant_id, id)` | Revoking membership immediately invalidates tenant access |
| `access.membership_branches` | Tenant+Branch | `tenant_id`, `membership_id`, `branch_id`, `PRIMARY KEY(tenant_id, membership_id, branch_id)`, composite FKs to `memberships` & `branches` | Restricts user strictly to assigned branches |
| `access.roles` | Tenant | `id PK`, `tenant_id`, `code`, `name_i18n`, `is_system`, `UNIQUE(tenant_id, code)`, `UNIQUE(tenant_id, id)` | System role templates seeded per tenant; custom roles editable |
| `access.permissions` | Global Catalog | `code PK` (e.g., `pos.order.refund`, `finance.journal.post`), `domain`, `description_i18n`, `requires_maker_checker` | Managed by platform schema releases |
| `access.role_permissions` | Tenant | `tenant_id`, `role_id`, `permission_code FK`, `PRIMARY KEY(tenant_id, role_id, permission_code)` | Changes audited |
| `access.role_assignments` | Tenant(+Branch) | `id PK`, `tenant_id`, `membership_id`, `role_id`, `branch_id NULL`, composite FKs | Supports branch-scoped roles (e.g., Manager at Branch A, Cashier at Branch B) |
| `access.approval_requests` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `action_type`, `resource_type`, `resource_id`, `maker_user_id`, `checker_user_id`, `status` (`PENDING`,`APPROVED`,`REJECTED`,`EXPIRED`), `reason`, `CHECK (checker_user_id IS NULL OR checker_user_id <> maker_user_id)` | DB `CHECK` blocks self-approval |
| `access.audit_logs` | Tenant | `id PK`, `tenant_id`, `branch_id`, `actor_user_id`, `device_id`, `action`, `resource_type`, `resource_id`, `before_state JSONB`, `after_state JSONB`, `request_id`, `created_at` | **Append-only**; `UPDATE`/`DELETE` revoked from app role |

### 2.5 `catalog` Schema (`BusinessOS`)
*Scope: Restaurant products, variants, modifiers, branch pricing, and availability.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `catalog.categories` | Tenant | `id PK`, `tenant_id`, `parent_id`, `name_i18n`, `sort_order`, `is_active`, `UNIQUE(tenant_id, id)` | Soft-deactivated |
| `catalog.products` | Tenant | `id PK`, `tenant_id`, `category_id`, `sku`, `name_i18n`, `description_i18n`, `product_type` (`PREPARED`,`RETAIL`,`SERVICE`), `tax_profile_id`, `is_active`, `version`, `UNIQUE(tenant_id, sku)`, `UNIQUE(tenant_id, id)` | Soft-archived; sales snapshot name/tax |
| `catalog.product_variants` | Tenant | `id PK`, `tenant_id`, `product_id`, `name_i18n`, `base_price NUMERIC(18,4)`, `is_default`, `UNIQUE(tenant_id, id)` | Snapshot on `sales.order_lines` |
| `catalog.modifier_groups` | Tenant | `id PK`, `tenant_id`, `name_i18n`, `min_select`, `max_select`, `UNIQUE(tenant_id, id)` | Configurable per item |
| `catalog.modifiers` | Tenant | `id PK`, `tenant_id`, `group_id`, `name_i18n`, `price_delta NUMERIC(18,4)`, `is_active` | Snapshot on order lines |
| `catalog.branch_prices` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `variant_id`, `price NUMERIC(18,4)`, `effective_from`, `effective_to` | Branch-specific pricing override |
| `catalog.branch_availability` | Tenant+Branch | `tenant_id`, `branch_id`, `product_id`, `is_available`, `out_of_stock_reason`, `updated_at`, `PRIMARY KEY(tenant_id, branch_id, product_id)` | Real-time 86/availability flag |

### 2.6 `sales` Schema (`POSOS`)
*Scope: Orders, lines, discounts, customer invoices, payments, allocations, and refunds.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `sales.orders` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_no`, `order_channel` (`POS`,`WAITER`,`QR_GUEST`), `table_id NULL`, `guest_session_id NULL`, `status` (`DRAFT`,`OPEN`,`CONFIRMED`,`SETTLED`,`CANCELLED`,`VOIDED`), `operation_id UUID`, `version`, `created_by`, `UNIQUE(tenant_id, operation_id)`, `UNIQUE(tenant_id, branch_id, order_no)` | Optimistic concurrency via `version`; cancelled/voided requires reason & permission |
| `sales.order_lines` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `variant_id`, `item_name_snapshot_i18n`, `qty NUMERIC(18,6)`, `unit_price NUMERIC(18,4)`, `modifiers_snapshot JSONB`, `tax_amount NUMERIC(18,4)`, `line_total NUMERIC(18,4)`, `line_status` (`ACTIVE`,`VOIDED`) | Snapshots prevent historical mutation if catalog changes |
| `sales.discounts` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `order_line_id NULL`, `discount_type` (`PERCENT`,`FIXED`), `amount NUMERIC(18,4)`, `reason`, `approval_request_id NULL` | Threshold discounts linked to `access.approval_requests` |
| `sales.invoices` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `invoice_no`, `fiscal_year_code`, `subtotal`, `discount_total`, `service_charge_total`, `tax_total`, `grand_total`, `currency`, `status` (`PROVISIONAL_OFFLINE`,`ISSUED`,`VOIDED`), `issued_at`, `UNIQUE(tenant_id, branch_id, fiscal_year_code, invoice_no)` | **Immutable** once `ISSUED`; offline receipts remain `PROVISIONAL_OFFLINE` until server acceptance; post-issue reversals follow `OD-FIN-02` |
| `sales.payments` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `cash_shift_id NULL`, `method` (`CASH`,`CARD`,`QR_WALLET`,`BANK_TRANSFER`,`CREDIT`), `provider_ref`, `amount NUMERIC(18,4)`, `currency`, `status` (`PROVISIONAL_OFFLINE`,`PENDING`,`SERVER_CONFIRMED`,`SETTLED`,`FAILED`,`REVERSED`), `accounting_status` (`UNPOSTED`,`POSTED`), `operation_id UUID`, `UNIQUE(tenant_id, operation_id)` | Offline cash intents enter `PROVISIONAL_OFFLINE` on server accept; external PSP awaits webhook for `SETTLED`; `POSTED` requires `FinanceOS` journal |
| `sales.payment_allocations` | Tenant+Branch | `id PK`, `tenant_id`, `payment_id`, `invoice_id`, `allocated_amount NUMERIC(18,4)` | Supports split tender & partial allocations |
| `sales.refunds` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `invoice_id`, `payment_id NULL`, `amount NUMERIC(18,4)`, `reason`, `approval_request_id`, `operation_id UUID`, `status` (`APPROVED`,`POSTED`), `UNIQUE(tenant_id, operation_id)` | Enforces `SUM(refunds) <= settled_amount` and maker/checker approval |

### 2.7 `service` Schema (`TableOS`, `GuestOS`)
*Scope: Restaurant floors, tables, reservations, signed QR tokens, and table-bound guest sessions.*

| Table | Owner | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `service.floors` | TableOS | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `name_i18n`, `sort_order`, `is_active` | Soft-deactivated |
| `service.tables` | TableOS | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `floor_id`, `table_code`, `capacity`, `status` (`AVAILABLE`,`OCCUPIED`,`RESERVED`,`BILLING`,`DIRTY`), `version`, `UNIQUE(tenant_id, branch_id, table_code)` | Optimistic concurrency on occupancy transitions |
| `service.reservations` | TableOS | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `table_id NULL`, `guest_name`, `guest_phone`, `party_size`, `reserved_from`, `reserved_to`, `status` | State machine (`BOOKED`,`SEATED`,`COMPLETED`,`NO_SHOW`,`CANCELLED`) |
| `service.qr_tokens` | GuestOS | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `table_id`, `token_hash UNIQUE`, `is_active`, `rotated_at`, `expires_at` | Rotatable/revocable immediately if table QR abused |
| `service.guest_sessions` | GuestOS | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `table_id`, `qr_token_id`, `session_token_hash UNIQUE`, `status` (`ACTIVE`,`CLOSED`,`REVOKED`), `expires_at`, `last_activity_at` | Bound strictly to one table; closed on bill settlement or timeout |

### 2.8 `kitchen` Schema (`KitchenOS`)
*Scope: Kitchen stations, KDS tickets, and versioned recipes/BOMs.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `kitchen.stations` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `code`, `name_i18n`, `printer_id NULL`, `is_active` | Station routing target |
| `kitchen.tickets` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `station_id`, `ticket_no`, `status` (`NEW`,`IN_PREP`,`READY`,`SERVED`,`VOIDED`), `fired_at`, `completed_at`, `version` | Tracks prep SLA and station lifecycle |
| `kitchen.ticket_items` | Tenant+Branch | `id PK`, `tenant_id`, `ticket_id`, `order_line_id`, `qty NUMERIC(18,6)`, `prep_notes`, `allergen_flags JSONB`, `status` (`QUEUED`,`COOKING`,`READY`,`VOIDED`) | Maps 1:1 or split-course to order lines |
| `kitchen.recipes` | Tenant | `id PK`, `tenant_id`, `product_variant_id`, `active_version_id NULL`, `UNIQUE(tenant_id, product_variant_id)` | Links sellable variant to BOM |
| `kitchen.recipe_versions` | Tenant | `id PK`, `tenant_id`, `recipe_id`, `version_no`, `yield_qty NUMERIC(18,6)`, `yield_uom`, `standard_cost NUMERIC(18,4)`, `status` (`DRAFT`,`PUBLISHED`,`ARCHIVED`), `UNIQUE(tenant_id, recipe_id, version_no)` | **Immutable** once `PUBLISHED` & used in consumption/costing |
| `kitchen.recipe_ingredients` | Tenant | `id PK`, `tenant_id`, `recipe_version_id`, `inventory_item_id`, `qty NUMERIC(18,6)`, `uom`, `waste_factor NUMERIC(7,4)` | Defines exact theoretical depletion |

### 2.9 `inventory` Schema (`InventoryOS`)
*Scope: Ingredients/retail items, batches with expiry/allergens, append-only stock ledger, reservations, stocktakes, wastage.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `inventory.items` | Tenant | `id PK`, `tenant_id`, `sku`, `name_i18n`, `base_uom`, `storage_condition` (`AMBIENT`,`CHILLED`,`FROZEN`), `allergens JSONB`, `valuation_method` (`FIFO`,`WEIGHTED_AVG`), `reorder_point NUMERIC(18,6)`, `is_active`, `UNIQUE(tenant_id, sku)` | Allergen & storage metadata consumed by ChefAI |
| `inventory.batches` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `batch_code`, `received_at`, `expiry_date`, `unit_cost NUMERIC(18,6)`, `qty_remaining NUMERIC(18,6)`, `safety_status` (`SAFE`,`HOLD`,`EXPIRED`,`RECALLED`), `version`, `CHECK (qty_remaining >= 0)` | Non-negative constraint blocks silent negative batch corruption |
| `inventory.movements` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `batch_id NULL`, `movement_type` (`RECEIPT`,`SALE_DEDUCTION`,`WASTAGE`,`STOCKTAKE_ADJ`,`TRANSFER_IN`,`TRANSFER_OUT`,`REVERSAL`), `qty_delta NUMERIC(18,6)`, `unit_cost NUMERIC(18,6)`, `total_cost NUMERIC(18,4)`, `source_type`, `source_id`, `idempotency_key`, `created_at`, `UNIQUE(tenant_id, idempotency_key)` | **Append-only ledger**; never updated/deleted |
| `inventory.reservations` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `order_id`, `reserved_qty NUMERIC(18,6)`, `status` (`ACTIVE`,`COMMITTED`,`RELEASED`), `expires_at` | Prevents overselling across concurrent orders |
| `inventory.stocktakes` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `status` (`OPEN`,`COUNTED`,`APPROVED`,`POSTED`), `counted_by`, `approved_by`, `posted_at` | Generates variance movements + FinanceOS adjustment journal on approval |
| `inventory.wastage_logs` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `batch_id`, `qty NUMERIC(18,6)`, `reason_code` (`SPOILAGE`,`EXPIRED`,`PREP_ERROR`,`DAMAGED`), `recorded_by`, `approval_request_id NULL` | Emits inventory movement + FinanceOS wastage expense journal |

### 2.10 `procurement` Schema (`ProcurementOS`)
*Scope: Suppliers, purchase orders, goods receipts, and supplier bills.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `procurement.suppliers` | Tenant | `id PK`, `tenant_id`, `code`, `name`, `pan_vat_no`, `payment_terms_days`, `is_active`, `UNIQUE(tenant_id, code)` | Master vendor registry |
| `procurement.purchase_orders` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `supplier_id`, `po_no`, `status` (`DRAFT`,`SUBMITTED`,`APPROVED`,`PARTIALLY_RECEIVED`,`RECEIVED`,`CANCELLED`), `source_proposal_id NULL`, `approval_request_id NULL`, `UNIQUE(tenant_id, branch_id, po_no)` | ChefAI may only create `DRAFT` with `source_proposal_id` |
| `procurement.goods_receipts` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `po_id NULL`, `supplier_id`, `grn_no`, `received_at`, `status` (`DRAFT`,`POSTED`), `idempotency_key` | Posting creates `inventory.batches` + `inventory.movements` |
| `procurement.supplier_invoices` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `supplier_id`, `grn_id NULL`, `vendor_invoice_no`, `subtotal`, `tax_total`, `total`, `status` (`DRAFT`,`APPROVED`,`POSTED`,`PAID`), `journal_entry_id NULL`, `UNIQUE(tenant_id, supplier_id, vendor_invoice_no)` | Posting creates AP entry in FinanceOS |

### 2.11 `finance` Schema (`FinanceOS`)
*Scope: Tenant-specific double-entry accounting books, cash registers, and subledgers.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `finance.accounts` | Tenant | `id PK`, `tenant_id`, `code`, `name_i18n`, `account_type` (`ASSET`,`LIABILITY`,`EQUITY`,`REVENUE`,`EXPENSE`), `parent_id NULL`, `is_system`, `is_active`, `UNIQUE(tenant_id, code)` | Tenant Chart of Accounts |
| `finance.fiscal_years` | Tenant | `id PK`, `tenant_id`, `code` (e.g., `FY_2083_84`), `start_date`, `end_date`, `status` (`OPEN`,`CLOSED`), `UNIQUE(tenant_id, code)` | Supports Nepal BS fiscal calendar boundaries |
| `finance.accounting_periods` | Tenant | `id PK`, `tenant_id`, `fiscal_year_id`, `period_no`, `name_i18n`, `start_date`, `end_date`, `status` (`OPEN`,`SOFT_CLOSED`,`CLOSED`) | `CLOSED` periods reject new postings via trigger/constraint |
| `finance.journal_entries` | Tenant+Branch(opt) | `id PK`, `tenant_id`, `branch_id NULL`, `period_id`, `entry_no`, `entry_date`, `source_domain`, `source_type`, `source_id`, `idempotency_key`, `status` (`DRAFT`,`POSTED`,`REVERSED`), `reversed_entry_id NULL`, `posted_by`, `posted_at`, `UNIQUE(tenant_id, idempotency_key)` | **Immutable once `POSTED`** (DB trigger blocks `UPDATE`/`DELETE` on posted rows except linking `reversed_entry_id` via controlled reversal flow) |
| `finance.journal_lines` | Tenant | `id PK`, `tenant_id`, `journal_entry_id`, `line_no`, `account_id`, `branch_id NULL`, `debit NUMERIC(18,4) CHECK (debit >= 0)`, `credit NUMERIC(18,4) CHECK (credit >= 0)`, `currency`, `exchange_rate NUMERIC(18,8) DEFAULT 1`, `base_debit NUMERIC(18,4)`, `base_credit NUMERIC(18,4)`, `memo`, `CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0))` | Deferred constraint trigger verifies `SUM(base_debit) = SUM(base_credit)` and `SUM(debit) = SUM(credit)` per currency on `POSTED` commit |
| `finance.cash_registers` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `code`, `name`, `gl_account_id`, `is_active` | Physical drawer/till linked to cash GL account |
| `finance.cash_shifts` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `register_id`, `cashier_user_id`, `opening_float NUMERIC(18,4)`, `expected_closing NUMERIC(18,4)`, `counted_closing NUMERIC(18,4)`, `variance NUMERIC(18,4)`, `status` (`OPEN`,`CLOSED`,`RECONCILED`), `opened_at`, `closed_at` | One `OPEN` shift per register (`UNIQUE(tenant_id, register_id) WHERE status='OPEN'`) |
| `finance.cash_movements` | Tenant+Branch | `id PK`, `tenant_id`, `shift_id`, `movement_type` (`PAY_IN`,`PAY_OUT`,`SALE_CASH`,`REFUND_CASH`,`DROP`), `amount NUMERIC(18,4)`, `reason`, `approval_request_id NULL`, `journal_entry_id NULL` | Append-only drawer events |
| `finance.fixed_assets` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `asset_code`, `name_i18n`, `acquisition_cost NUMERIC(18,4)`, `salvage_value NUMERIC(18,4)`, `useful_life_months`, `depreciation_method`, `accumulated_depreciation NUMERIC(18,4)`, `status` | Periodic depreciation posts balanced journals |

### 2.12 `people` Schema (`PeopleOS`)
*Scope: Staff directory, shift rosters, attendance, and payroll runs.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `people.employees` | Tenant+Branch | `id PK`, `tenant_id`, `primary_branch_id`, `identity_user_id NULL`, `employee_code`, `full_name`, `role_title`, `base_salary NUMERIC(18,4)`, `status`, `UNIQUE(tenant_id, employee_code)` | Links optionally to `identity.users` for staff login |
| `people.shifts` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `employee_id`, `scheduled_start`, `scheduled_end`, `status` | Roster schedule |
| `people.attendance_logs` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `employee_id`, `clock_in_at`, `clock_out_at`, `source_device_id` | Auditable clock events |
| `people.payroll_runs` | Tenant | `id PK`, `tenant_id`, `period_start`, `period_end`, `total_gross NUMERIC(18,4)`, `total_net NUMERIC(18,4)`, `status` (`DRAFT`,`APPROVED`,`POSTED`), `journal_entry_id NULL` | Finalized run locks attendance/paylines and posts to FinanceOS |

### 2.13 `intelligence` Schema (`IntelligenceOS`, `ChefAI`, `BusinessBrain`)
*Scope: Provider-neutral AI task orchestration, proposals, usage metering, and evaluations.*

| Table | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|
| `intelligence.ai_tasks` | Tenant+Branch(opt) | `id PK`, `tenant_id`, `branch_id NULL`, `assistant_type` (`CHEF_AI`,`BUSINESS_BRAIN`), `actor_user_id`, `task_type`, `status` (`QUEUED`,`RUNNING`,`COMPLETED`,`FAILED`,`BLOCKED`), `request_id` | Audited entry point for every AI invocation |
| `intelligence.ai_generations` | Tenant | `id PK`, `tenant_id`, `task_id`, `provider` (`gemini`, etc.), `model_id`, `prompt_hash`, `context_manifest JSONB`, `input_tokens`, `output_tokens`, `estimated_cost_usd NUMERIC(12,6)`, `latency_ms`, `safety_status` | Immutable execution trace; avoids storing raw PII if redacted |
| `intelligence.ai_proposals` | Tenant+Branch(opt) | `id PK`, `tenant_id`, `branch_id NULL`, `task_id`, `proposal_type` (`RECIPE_DRAFT`,`MENU_CHANGE`,`PO_DRAFT`,`INSIGHT`), `payload JSONB`, `status` (`PENDING_REVIEW`,`ACCEPTED`,`REJECTED`,`EXPIRED`), `reviewed_by NULL`, `resulting_entity_ref NULL` | AI outputs never mutate business tables directly; human acceptance executes deterministic domain service |
| `intelligence.ai_usage_ledger` | Tenant | `id PK`, `tenant_id`, `period_key`, `tokens_used`, `requests_count`, `cost_units` | Enforces SubscriptionOS quota caps |
| `intelligence.ai_evaluations` | Global/Tenant | `id PK`, `tenant_id NULL`, `generation_id`, `evaluator_type` (`AUTOMATED_RULE`,`HUMAN`), `score`, `policy_violations JSONB` | Tracks groundedness, allergen/expiry safety compliance |

### 2.14 `messaging` Schema (`NotificationOS`, `IntegrationOS`)
*Scope: Transactional outbox/inbox, notifications, webhooks, and external integrations.*

| Table | Owner | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `messaging.outbox_events` | IntegrationOS | Tenant/Platform | `id PK`, `tenant_id NULL`, `event_type`, `event_version`, `aggregate_type`, `aggregate_id`, `payload JSONB`, `trace_id`, `status` (`PENDING`,`PUBLISHED`,`FAILED`,`DLQ`), `attempts`, `next_retry_at`, `created_at` | Written in **same DB TX** as domain state change |
| `messaging.inbox_messages` | IntegrationOS | Tenant/Platform | `id PK`, `consumer_name`, `message_id`, `tenant_id NULL`, `received_at`, `processed_at`, `UNIQUE(consumer_name, message_id)` | Enforces exactly-once consumer side effects |
| `messaging.notifications` | NotificationOS | Tenant | `id PK`, `tenant_id`, `recipient_user_id`, `channel` (`PUSH`,`SMS`,`EMAIL`,`IN_APP`), `template_key`, `locale`, `payload JSONB`, `status`, `idempotency_key` | Localized EN/NE delivery record |
| `messaging.integrations` | IntegrationOS | Tenant+Branch | `id PK`, `tenant_id`, `branch_id NULL`, `provider_type` (`PSP`,`PRINTER_BRIDGE`,`WEBHOOK`), `config_encrypted_ref`, `status` | Credentials referenced via vault/env, never plaintext |
| `messaging.webhook_deliveries` | IntegrationOS | Tenant | `id PK`, `tenant_id`, `integration_id`, `direction` (`INBOUND`,`OUTBOUND`), `external_event_id`, `signature_verified BOOLEAN`, `payload_hash`, `status`, `UNIQUE(tenant_id, integration_id, external_event_id)` | Prevents payment/webhook replay |

---

## 3. Logical-to-Physical Child Table Expansion (Wave 0C DDL Scope)

The 82 tables catalogued above represent the **logical entity inventory**. During Wave 0C physical DDL engineering, header aggregates explicitly normalize into child tables including:
- `platform.platform_ledger_lines` (PlatformOS SaaS ledger double-entry lines)
- `sales.order_line_modifiers` (normalized modifier snapshots per order line) and `sales.credit_notes` (if Nepal CA review `OD-FIN-02` mandates distinct credit-note documents)
- `inventory.stocktake_lines` (per-item/batch physical count variances)
- `procurement.purchase_order_lines`, `procurement.goods_receipt_lines`, `procurement.supplier_invoice_lines`
- `people.payroll_lines` (per-employee earnings, deductions, SSF/TDS withholdings)
- `messaging.notification_templates` and `messaging.notification_preferences`

---

## 4. Retention, Deletion & Audit Considerations

- **Immutable Legal/Financial Records:** `finance.journal_entries`, `finance.journal_lines`, `sales.invoices`, `inventory.movements`, `access.audit_logs`, and `platform.platform_audit_logs` are protected from hard deletion during statutory retention windows (mandatory Nepal tax/accounting retention duration tracked in [Open Decisions](./open-decisions.md) `OD-FIN-06`).
- **PII Erasure / Right-to-Be-Forgotten:** When a user or guest requests deletion, `identity.users` PII (`email`, `phone`, `display_name`) is pseudonymized (`redacted-<uuid>`) while retaining surrogate UUID foreign keys so historical financial and audit integrity remains intact.
- **Tenant Offboarding:** Tenant lifecycle transitions to `OFFBOARDED`, exports are generated to encrypted object storage (`R2`), active sessions/devices are revoked, and data is retained for a configurable cooling-off + statutory hold before cryptographic/partitioned purge.

