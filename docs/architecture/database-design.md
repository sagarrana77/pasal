# Database Design (Logical PostgreSQL Catalogue)

**Document Status:** Wave 0B.1 Architecture Closure (Logical Design Only — No Migrations or DDL Executed)  
**Authoritative Database:** PostgreSQL 16+ ([ADR-001](./adrs/ADR-001-postgresql.md), [ADR-003](./adrs/ADR-003-shared-database-tenancy.md))  
**Related Documents:** [Initial ERD](./initial-erd.md), [Tenant Isolation](./tenant-isolation.md), [Accounting Invariants](./accounting-invariants.md), [Migration Plan](./migration-plan.md)

---

## 1. Global Data, Precision & Isolation Standards

| Concern | Standard | Rationale |
|---|---|---|
| **Primary Keys** | `UUID` (`uuidv7()` recommended for B-tree locality) | Globally unique across offline Android clients and server; avoids sequence contention |
| **Tenant Scoping & RLS Classes** | **Class A** (`tenant.tenants` by `id`), **Class B** (Global/Platform), **Class C** (Mixed/Platform Tenant `tenant_id NULL/NOT NULL`), **Class D** (`tenant_id UUID NOT NULL`) | Matches actual ownership boundary per [Tenant Isolation](./tenant-isolation.md); every table uses `ENABLE` + `FORCE ROW LEVEL SECURITY` |
| **Composite Tenant FKs** | `(tenant_id, target_id)` references `target(tenant_id, id)` on Class D tables | Prevents cross-tenant foreign-key linking even if UUIDs are guessed |
| **Five Precision Dimensions** | **Storage**, **Calculation**, **Currency Quantum**, **Posting**, **Display** | Prevents floating-point drift, sub-quantum posting dust, and NPR-only hardcoding across all 16 field classes in [Accounting Invariants](./accounting-invariants.md) |
| **Transactional & Ledger Money** | `NUMERIC(18,4) NOT NULL` storage + ISO-4217 currency-quantum enforcement (`NPR`/`USD` = 2 decimals, `JPY` = 0, `BHD` = 3) | Retains fixed-decimal headroom while guaranteeing settled documents and `POSTED` ledger lines carry zero sub-quantum remainder |
| **Unit Prices, Unit Costs & Tax Intermediates** | `NUMERIC(18,6)` storage for fractional UOM unit prices & inventory/recipe unit costs; `NUMERIC(18,6)`+ calculation scale for tax intermediates | Eliminates cumulative weighted-average drift and weighted-item truncation prior to boundary rounding (`OD-FIN-07`) |
| **Currency Codes** | `CHAR(3) NOT NULL DEFAULT 'NPR'` | Explicit ISO-4217 code on monetary documents, accounts, and journal lines |
| **Quantities & Yields** | `NUMERIC(18,6) NOT NULL` | Accurate recipe conversions (grams, ml, kg, portions) without float drift |
| **Exchange Rates** | `NUMERIC(18,8)` + rate snapshot timestamp (`> 0`; `1.00000000` for same-currency) | Multi-currency conversion without schema rewrite |
| **Timestamps** | `TIMESTAMPTZ NOT NULL DEFAULT now()` | Always stored in UTC; displayed in tenant timezone (`Asia/Kathmandu`) and AD/BS |
| **Localized Text** | `JSONB` (`{"en": "...", "ne": "..."}`) or explicit `_en`/`_ne` columns on high-query labels | First-class English and Nepali Devanagari UTF-8 support |
| **Optimistic Concurrency** | `version INTEGER NOT NULL DEFAULT 1` on mutable aggregates (`sales.orders`, `service.tables`, `inventory.batches`, `identity.devices`, `kitchen.recipes`) | Detects lost updates across multi-device POS/Waiter/Web clients |
| **Idempotency** | `idempotency_key` / `operation_id UUID` + unique partial/composite indexes `(tenant_id, operation_id)` | Safe retries for offline sync, API requests, webhooks, and journal posting |

---

## 2. Schema Catalogue (14 Logical Schemas — 82 Logical Tables)

### 2.1 `platform` Schema (`PlatformOS`, `SubscriptionOS`)
*Scope: Global SaaS control plane. Strictly separated from tenant operational books (`finance.*`).*

| Table | Owner | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|---|
| `platform.platform_users` | PlatformOS | `Class B` | Global | `id PK`, `identity_user_id FK`, `platform_role`, `mfa_enforced`, `status` | Active/Suspended; changes audited |
| `platform.plans` | SubscriptionOS | `Class B` | Global | `id PK`, `code UNIQUE`, `name_i18n`, `billing_cycle`, `base_price NUMERIC(18,4)`, `currency CHAR(3)`, `is_active` | Versioned; deactivated plans kept for existing subscribers |
| `platform.plan_entitlements` | SubscriptionOS | `Class B` | Global | `id PK`, `plan_id FK`, `feature_key`, `limit_value`, `UNIQUE(plan_id, feature_key)` | Immutable per published plan version or audited update |
| `platform.subscriptions` | SubscriptionOS | `Class C` | Tenant | `id PK`, `tenant_id UNIQUE`, `plan_id FK`, `status` (`TRIAL`,`ACTIVE`,`PAST_DUE`,`SUSPENDED`,`CANCELLED`), `current_period_start/end` | State machine transitions audited |
| `platform.usage_meters` | SubscriptionOS | `Class C` | Tenant | `id PK`, `tenant_id`, `meter_key`, `period_key`, `consumed_value`, `UNIQUE(tenant_id, meter_key, period_key)` | Atomic increment with quota guard |
| `platform.saas_invoices` | SubscriptionOS | `Class C` | Tenant | `id PK`, `tenant_id`, `subscription_id FK`, `invoice_no UNIQUE`, `amount NUMERIC(18,4)`, `tax NUMERIC(18,4)`, `currency CHAR(3)`, `status` | Immutable once `ISSUED`; voided via credit note |
| `platform.platform_audit_logs` | PlatformOS | `Class B` | Global/Tenant-ref | `id PK`, `actor_platform_user_id`, `target_tenant_id`, `action`, `reason`, `ticket_ref`, `created_at` | **Append-only** (`UPDATE`/`DELETE` revoked) |
| `platform.platform_ledger_entries` | PlatformOS | `Class B` | Platform-only | `id PK`, `entry_no UNIQUE`, `saas_invoice_id FK`, `posted_at`, `status` | **Immutable** SaaS-own revenue ledger header; lines in `platform.platform_ledger_lines`; never mixed with `finance.*` |

### 2.2 `identity` Schema (`IdentityOS`)
*Scope: Global authentication subjects, sessions, and registered client devices.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `identity.users` | `Class B` | Global | `id PK`, `primary_email UNIQUE`, `primary_phone`, `display_name`, `preferred_locale` (`en`/`ne`), `status` (`ACTIVE`,`LOCKED`,`DISABLED`) | Soft-disabled; PII anonymization workflow on retention expiry |
| `identity.auth_identities` | `Class B` | Global | `id PK`, `user_id FK`, `provider` (`firebase`,`local_pin_hash`), `provider_subject`, `UNIQUE(provider, provider_subject)` | Provider link revocable without deleting user audit history |
| `identity.sessions` | `Class B` | Global/Tenant-ctx | `id PK`, `user_id FK`, `device_id FK`, `active_tenant_id`, `issued_at`, `expires_at`, `revoked_at` | Revocable immediately on logout/breach |
| `identity.devices` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `app_type` (`POS`,`WAITER`,`KDS`,`OWNER`), `public_key_pem`, `device_fingerprint_hash`, `status` (`PENDING`,`ACTIVE`,`REVOKED`), `revoked_at`, `UNIQUE(tenant_id, id)` | Revoked devices blocked at auth middleware and sync gateway |

### 2.3 `tenant` Schema (`TenantOS`)
*Scope: Business entities, branches, and admin-controlled operational settings.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `tenant.tenants` | `Class A` | Global Directory | `id PK`, `slug UNIQUE`, `legal_name`, `trade_name`, `pan_vat_no`, `country_code` (`NP`), `default_currency CHAR(3)` (`NPR`), `timezone` (`Asia/Kathmandu`), `lifecycle_status` (`ONBOARDING`,`ACTIVE`,`SUSPENDED`,`OFFBOARDED`) | Offboarding schedules retention hold before purge |
| `tenant.branches` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `code`, `name_i18n`, `address_i18n`, `phone`, `is_active`, `UNIQUE(tenant_id, code)`, `UNIQUE(tenant_id, id)` | Deactivated branches preserve historical sales/ledger |
| `tenant.business_settings` | `Class D` | Tenant/Branch | `id PK`, `tenant_id`, `branch_id NULL`, `setting_key`, `setting_value JSONB`, `version`, `updated_by`, `UNIQUE(tenant_id, COALESCE(branch_id, nil_uuid), setting_key)` | Versioned + audited; replaces hardcoded frontend toggles |
| `tenant.tax_profiles` | `Class D` | Tenant | `id PK`, `tenant_id`, `code`, `name_i18n`, `rate NUMERIC(7,4)`, `is_inclusive`, `service_charge_rate NUMERIC(7,4)`, `effective_from/to` | Historical rates retained for order/invoice accuracy |

### 2.4 `access` Schema (`AccessOS`)
*Scope: Tenant memberships, RBAC permissions, maker/checker approvals, and security audit trail.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `access.memberships` | `Class D` | Tenant | `id PK`, `tenant_id`, `user_id FK(identity.users)`, `status` (`INVITED`,`ACTIVE`,`SUSPENDED`,`REVOKED`), `branch_scope_mode` (`ALL`,`SELECTED`), `UNIQUE(tenant_id, user_id)`, `UNIQUE(tenant_id, id)` | Revoking membership immediately invalidates tenant access |
| `access.membership_branches` | `Class D` | Tenant+Branch | `tenant_id`, `membership_id`, `branch_id`, `PRIMARY KEY(tenant_id, membership_id, branch_id)`, composite FKs to `memberships` & `branches` | Restricts user strictly to assigned branches |
| `access.roles` | `Class D` | Tenant | `id PK`, `tenant_id`, `code`, `name_i18n`, `is_system`, `UNIQUE(tenant_id, code)`, `UNIQUE(tenant_id, id)` | System role templates seeded per tenant; custom roles editable |
| `access.permissions` | `Class B` | Global Catalog | `code PK` (e.g., `pos.order.refund`, `finance.journal.post`), `domain`, `description_i18n`, `requires_maker_checker` | Managed by platform schema releases |
| `access.role_permissions` | `Class D` | Tenant | `tenant_id`, `role_id`, `permission_code FK`, `PRIMARY KEY(tenant_id, role_id, permission_code)` | Changes audited |
| `access.role_assignments` | `Class D` | Tenant(+Branch) | `id PK`, `tenant_id`, `membership_id`, `role_id`, `branch_id NULL`, composite FKs | Supports branch-scoped roles (e.g., Manager at Branch A, Cashier at Branch B) |
| `access.approval_requests` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `action_type`, `resource_type`, `resource_id`, `maker_user_id`, `checker_user_id`, `status` (`PENDING`,`APPROVED`,`REJECTED`,`EXPIRED`), `reason`, `CHECK (checker_user_id IS NULL OR checker_user_id <> maker_user_id)` | DB `CHECK` blocks self-approval |
| `access.audit_logs` | `Class D` | Tenant | `id PK`, `tenant_id`, `branch_id`, `actor_user_id`, `device_id`, `action`, `resource_type`, `resource_id`, `before_state JSONB`, `after_state JSONB`, `request_id`, `created_at` | **Append-only**; `UPDATE`/`DELETE` revoked from app role |

### 2.5 `catalog` Schema (`BusinessOS`)
*Scope: Restaurant products, variants, modifiers, branch pricing, and availability.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `catalog.categories` | `Class D` | Tenant | `id PK`, `tenant_id`, `parent_id`, `name_i18n`, `sort_order`, `is_active`, `UNIQUE(tenant_id, id)` | Soft-deactivated |
| `catalog.products` | `Class D` | Tenant | `id PK`, `tenant_id`, `category_id`, `sku`, `name_i18n`, `description_i18n`, `product_type` (`PREPARED`,`RETAIL`,`SERVICE`), `tax_profile_id`, `is_active`, `version`, `UNIQUE(tenant_id, sku)`, `UNIQUE(tenant_id, id)` | Soft-archived; sales snapshot name/tax |
| `catalog.product_variants` | `Class D` | Tenant | `id PK`, `tenant_id`, `product_id`, `name_i18n`, `base_price NUMERIC(18,6)`, `currency CHAR(3)`, `is_default`, `UNIQUE(tenant_id, id)` | Snapshot on `sales.order_lines` |
| `catalog.modifier_groups` | `Class D` | Tenant | `id PK`, `tenant_id`, `name_i18n`, `min_select`, `max_select`, `UNIQUE(tenant_id, id)` | Configurable per item |
| `catalog.modifiers` | `Class D` | Tenant | `id PK`, `tenant_id`, `group_id`, `name_i18n`, `price_delta NUMERIC(18,6)`, `is_active` | Snapshot on `sales.order_line_modifiers` |
| `catalog.branch_prices` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `variant_id`, `price NUMERIC(18,6)`, `currency CHAR(3)`, `effective_from`, `effective_to` | Branch-specific pricing override |
| `catalog.branch_availability` | `Class D` | Tenant+Branch | `tenant_id`, `branch_id`, `product_id`, `is_available`, `out_of_stock_reason`, `updated_at`, `PRIMARY KEY(tenant_id, branch_id, product_id)` | Real-time 86/availability flag |

### 2.6 `sales` Schema (`POSOS`)
*Scope: Orders, lines, discounts, customer invoices, payments, allocations, and refunds.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `sales.orders` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_no`, `order_channel` (`POS`,`WAITER`,`QR_GUEST`), `table_id NULL`, `guest_session_id NULL`, `status` (`DRAFT`,`OPEN`,`CONFIRMED`,`SETTLED`,`CANCELLED`,`VOIDED`), `operation_id UUID`, `version`, `created_by`, `UNIQUE(tenant_id, operation_id)`, `UNIQUE(tenant_id, branch_id, order_no)` | Optimistic concurrency via `version`; cancelled/voided requires reason & permission |
| `sales.order_lines` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `variant_id`, `item_name_snapshot_i18n`, `qty NUMERIC(18,6)`, `unit_price NUMERIC(18,6)`, `modifiers_snapshot JSONB`, `tax_amount NUMERIC(18,4)`, `line_total NUMERIC(18,4)`, `line_status` (`ACTIVE`,`VOIDED`) | Snapshots prevent historical mutation if catalog changes |
| `sales.discounts` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `order_line_id NULL`, `discount_type` (`PERCENT`,`FIXED`), `rate NUMERIC(7,4) NULL`, `amount NUMERIC(18,4)`, `reason`, `approval_request_id NULL` | Threshold discounts linked to `access.approval_requests`; fixed amounts quantized to currency quantum |
| `sales.invoices` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `invoice_no`, `fiscal_year_code`, `subtotal NUMERIC(18,4)`, `discount_total NUMERIC(18,4)`, `service_charge_total NUMERIC(18,4)`, `tax_total NUMERIC(18,4)`, `grand_total NUMERIC(18,4)`, `currency CHAR(3)`, `status` (`PROVISIONAL_OFFLINE`,`ISSUED`,`VOIDED`), `issued_at`, `UNIQUE(tenant_id, branch_id, fiscal_year_code, invoice_no)` | **Immutable** once `ISSUED`; offline receipts remain `PROVISIONAL_OFFLINE` until server acceptance; post-issue reversals follow `OD-FIN-02` |
| `sales.payments` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `cash_shift_id NULL`, `method` (`CASH`,`CARD`,`QR_WALLET`,`BANK_TRANSFER`,`CREDIT`), `provider_ref`, `amount NUMERIC(18,4)`, `currency CHAR(3)`, `status` (`PROVISIONAL_OFFLINE`,`PENDING`,`SERVER_CONFIRMED`,`SETTLED`,`FAILED`,`REVERSED`), `accounting_status` (`UNPOSTED`,`POSTED`), `operation_id UUID`, `UNIQUE(tenant_id, operation_id)` | Offline cash intents enter `PROVISIONAL_OFFLINE` on server accept; external PSP awaits webhook for `SETTLED`; `POSTED` requires `FinanceOS` journal |
| `sales.payment_allocations` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `payment_id`, `invoice_id`, `allocated_amount NUMERIC(18,4)` | Supports split tender & partial allocations (`SUM(allocated) <= payment.amount`) |
| `sales.refunds` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `invoice_id`, `payment_id NULL`, `amount NUMERIC(18,4)`, `currency CHAR(3)`, `reason`, `approval_request_id`, `operation_id UUID`, `status` (`APPROVED`,`POSTED`), `UNIQUE(tenant_id, operation_id)` | Enforces `SUM(refunds) <= settled_amount` and maker/checker approval |

### 2.7 `service` Schema (`TableOS`, `GuestOS`)
*Scope: Restaurant floors, tables, reservations, signed QR tokens, and table-bound guest sessions.*

| Table | Owner | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|---|
| `service.floors` | TableOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `name_i18n`, `sort_order`, `is_active` | Soft-deactivated |
| `service.tables` | TableOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `floor_id`, `table_code`, `capacity`, `status` (`AVAILABLE`,`OCCUPIED`,`RESERVED`,`BILLING`,`DIRTY`), `version`, `UNIQUE(tenant_id, branch_id, table_code)` | Optimistic concurrency on occupancy transitions |
| `service.reservations` | TableOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `table_id NULL`, `guest_name`, `guest_phone`, `party_size`, `reserved_from`, `reserved_to`, `status` | State machine (`BOOKED`,`SEATED`,`COMPLETED`,`NO_SHOW`,`CANCELLED`) |
| `service.qr_tokens` | GuestOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `table_id`, `token_hash UNIQUE`, `is_active`, `rotated_at`, `expires_at` | Rotatable/revocable immediately if table QR abused |
| `service.guest_sessions` | GuestOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `table_id`, `qr_token_id`, `session_token_hash UNIQUE`, `status` (`ACTIVE`,`CLOSED`,`REVOKED`), `expires_at`, `last_activity_at` | Bound strictly to one table; closed on bill settlement or timeout |

### 2.8 `kitchen` Schema (`KitchenOS`)
*Scope: Kitchen stations, KDS tickets, and versioned recipes/BOMs.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `kitchen.stations` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `code`, `name_i18n`, `printer_id NULL`, `is_active` | Station routing target |
| `kitchen.tickets` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `order_id`, `station_id`, `ticket_no`, `status` (`NEW`,`IN_PREP`,`READY`,`SERVED`,`VOIDED`), `fired_at`, `completed_at`, `version` | Tracks prep SLA and station lifecycle |
| `kitchen.ticket_items` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `ticket_id`, `order_line_id`, `qty NUMERIC(18,6)`, `prep_notes`, `allergen_flags JSONB`, `status` (`QUEUED`,`COOKING`,`READY`,`VOIDED`) | Maps 1:1 or split-course to order lines |
| `kitchen.recipes` | `Class D` | Tenant | `id PK`, `tenant_id`, `product_variant_id`, `active_version_id NULL`, `UNIQUE(tenant_id, product_variant_id)` | Links sellable variant to BOM |
| `kitchen.recipe_versions` | `Class D` | Tenant | `id PK`, `tenant_id`, `recipe_id`, `version_no`, `yield_qty NUMERIC(18,6)`, `yield_uom`, `standard_cost NUMERIC(18,6)`, `status` (`DRAFT`,`PUBLISHED`,`ARCHIVED`), `UNIQUE(tenant_id, recipe_id, version_no)` | **Immutable** once `PUBLISHED` & used in consumption/costing |
| `kitchen.recipe_ingredients` | `Class D` | Tenant | `id PK`, `tenant_id`, `recipe_version_id`, `inventory_item_id`, `qty NUMERIC(18,6)`, `uom`, `waste_factor NUMERIC(7,4)` | Defines exact theoretical depletion |

### 2.9 `inventory` Schema (`InventoryOS`)
*Scope: Ingredients/retail items, batches with expiry/allergens, append-only stock ledger, reservations, stocktakes, wastage.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `inventory.items` | `Class D` | Tenant | `id PK`, `tenant_id`, `sku`, `name_i18n`, `base_uom`, `storage_condition` (`AMBIENT`,`CHILLED`,`FROZEN`), `allergens JSONB`, `valuation_method` (`FIFO`,`WEIGHTED_AVG`), `reorder_point NUMERIC(18,6)`, `is_active`, `UNIQUE(tenant_id, sku)` | Allergen & storage metadata consumed by ChefAI |
| `inventory.batches` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `batch_code`, `received_at`, `expiry_date`, `unit_cost NUMERIC(18,6)`, `qty_remaining NUMERIC(18,6)`, `safety_status` (`SAFE`,`HOLD`,`EXPIRED`,`RECALLED`), `version`, `CHECK (qty_remaining >= 0)` | Non-negative constraint blocks silent negative batch corruption |
| `inventory.movements` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `batch_id NULL`, `movement_type` (`RECEIPT`,`SALE_DEDUCTION`,`WASTAGE`,`STOCKTAKE_ADJ`,`TRANSFER_IN`,`TRANSFER_OUT`,`REVERSAL`), `qty_delta NUMERIC(18,6)`, `unit_cost NUMERIC(18,6)`, `total_cost NUMERIC(18,4)`, `source_type`, `source_id`, `idempotency_key`, `created_at`, `UNIQUE(tenant_id, idempotency_key)` | **Append-only ledger**; never updated/deleted |
| `inventory.reservations` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `order_id`, `reserved_qty NUMERIC(18,6)`, `status` (`ACTIVE`,`COMMITTED`,`RELEASED`), `expires_at` | Prevents overselling across concurrent orders |
| `inventory.stocktakes` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `status` (`OPEN`,`COUNTED`,`APPROVED`,`POSTED`), `counted_by`, `approved_by`, `posted_at` | Generates variance movements + FinanceOS adjustment journal on approval |
| `inventory.wastage_logs` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `item_id`, `batch_id`, `qty NUMERIC(18,6)`, `reason_code` (`SPOILAGE`,`EXPIRED`,`PREP_ERROR`,`DAMAGED`), `recorded_by`, `approval_request_id NULL` | Emits inventory movement + FinanceOS wastage expense journal |

### 2.10 `procurement` Schema (`ProcurementOS`)
*Scope: Suppliers, purchase orders, goods receipts, and supplier bills.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `procurement.suppliers` | `Class D` | Tenant | `id PK`, `tenant_id`, `code`, `name`, `pan_vat_no`, `payment_terms_days`, `is_active`, `UNIQUE(tenant_id, code)` | Master vendor registry |
| `procurement.purchase_orders` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `supplier_id`, `po_no`, `status` (`DRAFT`,`SUBMITTED`,`APPROVED`,`PARTIALLY_RECEIVED`,`RECEIVED`,`CANCELLED`), `source_proposal_id NULL`, `approval_request_id NULL`, `UNIQUE(tenant_id, branch_id, po_no)` | ChefAI may only create `DRAFT` with `source_proposal_id` |
| `procurement.goods_receipts` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `po_id NULL`, `supplier_id`, `grn_no`, `received_at`, `status` (`DRAFT`,`POSTED`), `idempotency_key` | Posting creates `inventory.batches` + `inventory.movements` |
| `procurement.supplier_invoices` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `supplier_id`, `grn_id NULL`, `vendor_invoice_no`, `subtotal NUMERIC(18,4)`, `tax_total NUMERIC(18,4)`, `total NUMERIC(18,4)`, `currency CHAR(3)`, `status` (`DRAFT`,`APPROVED`,`POSTED`,`PAID`), `journal_entry_id NULL`, `UNIQUE(tenant_id, supplier_id, vendor_invoice_no)` | Posting creates AP entry in FinanceOS |

### 2.11 `finance` Schema (`FinanceOS`)
*Scope: Tenant-specific double-entry accounting books, cash registers, and subledgers.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `finance.accounts` | `Class D` | Tenant | `id PK`, `tenant_id`, `code`, `name_i18n`, `account_type` (`ASSET`,`LIABILITY`,`EQUITY`,`REVENUE`,`EXPENSE`), `parent_id NULL`, `is_system`, `is_active`, `UNIQUE(tenant_id, code)` | Tenant Chart of Accounts |
| `finance.fiscal_years` | `Class D` | Tenant | `id PK`, `tenant_id`, `code` (e.g., `FY_2083_84`), `start_date`, `end_date`, `status` (`OPEN`,`CLOSED`), `UNIQUE(tenant_id, code)` | Supports Nepal BS fiscal calendar boundaries |
| `finance.accounting_periods` | `Class D` | Tenant | `id PK`, `tenant_id`, `fiscal_year_id`, `period_no`, `name_i18n`, `start_date`, `end_date`, `status` (`OPEN`,`SOFT_CLOSED`,`CLOSED`) | `CLOSED` periods reject new postings via `FOR SHARE` / trigger check |
| `finance.journal_entries` | `Class D` | Tenant+Branch(opt) | `id PK`, `tenant_id`, `branch_id NULL`, `period_id`, `entry_no`, `entry_date`, `source_domain`, `source_type`, `source_id`, `idempotency_key`, `status` (`DRAFT`,`POSTED`,`REVERSED`), `reversed_entry_id NULL`, `posted_by`, `posted_at`, `UNIQUE(tenant_id, idempotency_key)` | **Immutable once `POSTED`** (DB trigger blocks `UPDATE`/`DELETE` on posted rows except linking `reversed_entry_id` via controlled reversal flow) |
| `finance.journal_lines` | `Class D` | Tenant | `id PK`, `tenant_id`, `journal_entry_id`, `line_no`, `account_id`, `branch_id NULL`, `debit NUMERIC(18,4) CHECK (debit >= 0)`, `credit NUMERIC(18,4) CHECK (credit >= 0)`, `currency CHAR(3)`, `exchange_rate NUMERIC(18,8) DEFAULT 1`, `base_debit NUMERIC(18,4)`, `base_credit NUMERIC(18,4)`, `memo`, `CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0))` | Deferred constraint trigger verifies `SUM(base_debit) = SUM(base_credit)` and `SUM(debit) = SUM(credit)` per currency on `POSTED` commit |
| `finance.cash_registers` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `code`, `name`, `gl_account_id`, `is_active` | Physical drawer/till linked to cash GL account |
| `finance.cash_shifts` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `register_id`, `cashier_user_id`, `opening_float NUMERIC(18,4)`, `expected_closing NUMERIC(18,4)`, `counted_closing NUMERIC(18,4)`, `variance NUMERIC(18,4)`, `status` (`OPEN`,`CLOSED`,`RECONCILED`), `opened_at`, `closed_at` | One `OPEN` shift per register (`UNIQUE(tenant_id, register_id) WHERE status='OPEN'`) |
| `finance.cash_movements` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `shift_id`, `movement_type` (`PAY_IN`,`PAY_OUT`,`SALE_CASH`,`REFUND_CASH`,`DROP`), `amount NUMERIC(18,4)`, `reason`, `approval_request_id NULL`, `journal_entry_id NULL` | Append-only drawer events |
| `finance.fixed_assets` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `asset_code`, `name_i18n`, `acquisition_cost NUMERIC(18,4)`, `salvage_value NUMERIC(18,4)`, `useful_life_months`, `depreciation_method`, `accumulated_depreciation NUMERIC(18,4)`, `status` | Periodic depreciation posts balanced journals |

### 2.12 `people` Schema (`PeopleOS`)
*Scope: Staff directory, shift rosters, attendance, and payroll runs.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `people.employees` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `primary_branch_id`, `identity_user_id NULL`, `employee_code`, `full_name`, `role_title`, `base_salary NUMERIC(18,4)`, `currency CHAR(3)`, `status`, `UNIQUE(tenant_id, employee_code)` | Links optionally to `identity.users` for staff login |
| `people.shifts` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `employee_id`, `scheduled_start`, `scheduled_end`, `status` | Roster schedule |
| `people.attendance_logs` | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `employee_id`, `clock_in_at`, `clock_out_at`, `source_device_id` | Auditable clock events |
| `people.payroll_runs` | `Class D` | Tenant | `id PK`, `tenant_id`, `period_start`, `period_end`, `total_gross NUMERIC(18,4)`, `total_net NUMERIC(18,4)`, `currency CHAR(3)`, `status` (`DRAFT`,`APPROVED`,`POSTED`), `journal_entry_id NULL` | Finalized run locks attendance/paylines and posts to FinanceOS |

### 2.13 `intelligence` Schema (`IntelligenceOS`, `ChefAI`, `BusinessBrain`)
*Scope: Provider-neutral AI task orchestration, proposals, usage metering, and evaluations.*

| Table | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|
| `intelligence.ai_tasks` | `Class D` | Tenant+Branch(opt) | `id PK`, `tenant_id`, `branch_id NULL`, `assistant_type` (`CHEF_AI`,`BUSINESS_BRAIN`), `actor_user_id`, `task_type`, `status` (`QUEUED`,`RUNNING`,`COMPLETED`,`FAILED`,`BLOCKED`), `request_id` | Audited entry point for every AI invocation |
| `intelligence.ai_generations` | `Class D` | Tenant | `id PK`, `tenant_id`, `task_id`, `provider` (`gemini`, etc.), `model_id`, `prompt_hash`, `context_manifest JSONB`, `input_tokens`, `output_tokens`, `estimated_cost_usd NUMERIC(12,6)`, `latency_ms`, `safety_status` | Immutable execution trace; avoids storing raw PII if redacted |
| `intelligence.ai_proposals` | `Class D` | Tenant+Branch(opt) | `id PK`, `tenant_id`, `branch_id NULL`, `task_id`, `proposal_type` (`RECIPE_DRAFT`,`MENU_CHANGE`,`PO_DRAFT`,`INSIGHT`), `payload JSONB`, `status` (`PENDING_REVIEW`,`ACCEPTED`,`REJECTED`,`EXPIRED`), `reviewed_by NULL`, `resulting_entity_ref NULL` | AI outputs never mutate business tables directly; human acceptance executes deterministic domain service |
| `intelligence.ai_usage_ledger` | `Class D` | Tenant | `id PK`, `tenant_id`, `period_key`, `tokens_used`, `requests_count`, `cost_units` | Enforces SubscriptionOS quota caps |
| `intelligence.ai_evaluations` | `Class B` | Global/Tenant-ref | `id PK`, `tenant_id NULL`, `generation_id`, `evaluator_type` (`AUTOMATED_RULE`,`HUMAN`), `score`, `policy_violations JSONB` | Tracks groundedness, allergen/expiry safety compliance |

### 2.14 `messaging` Schema (`NotificationOS`, `IntegrationOS`)
*Scope: Transactional outbox/inbox, notifications, webhooks, and external integrations.*

| Table | Owner | RLS Class | Scope | Key Columns & Constraints | Lifecycle & Immutability |
|---|---|---|---|---|---|
| `messaging.outbox_events` | IntegrationOS | `Class C` | Tenant/Platform | `id PK`, `tenant_id NULL`, `event_type`, `event_version`, `aggregate_type`, `aggregate_id`, `payload JSONB`, `trace_id`, `status` (`PENDING`,`PUBLISHED`,`FAILED`,`DLQ`), `attempts`, `next_retry_at`, `created_at` | Written in **same DB TX** as domain state change |
| `messaging.inbox_messages` | IntegrationOS | `Class C` | Tenant/Platform | `id PK`, `consumer_name`, `message_id`, `tenant_id NULL`, `received_at`, `processed_at`, `UNIQUE(consumer_name, message_id)` | Enforces exactly-once consumer side effects |
| `messaging.notifications` | NotificationOS | `Class D` | Tenant | `id PK`, `tenant_id`, `recipient_user_id`, `channel` (`PUSH`,`SMS`,`EMAIL`,`IN_APP`), `template_key`, `locale`, `payload JSONB`, `status`, `idempotency_key` | Localized EN/NE delivery record |
| `messaging.integrations` | IntegrationOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id NULL`, `provider_type` (`PSP`,`PRINTER_BRIDGE`,`WEBHOOK`), `config_encrypted_ref`, `status` | Credentials referenced via vault/env, never plaintext |
| `messaging.webhook_deliveries` | IntegrationOS | `Class D` | Tenant | `id PK`, `tenant_id`, `integration_id`, `direction` (`INBOUND`,`OUTBOUND`), `external_event_id`, `signature_verified BOOLEAN`, `payload_hash`, `status`, `UNIQUE(tenant_id, integration_id, external_event_id)` | Prevents payment/webhook replay |

---

## 3. Logical-to-Physical Child Table Expansion (10 Wave 0C DDL Tables)

The 82 logical tables in Section 2 expand in Wave 0C physical DDL engineering with **10 explicit child/configuration tables** (92 total physical tables), each assigned an explicit RLS class and numeric precision specification:

| Child Table | Owner | RLS Class | Scope | Key Columns, Precision & Constraints |
|---|---|---|---|---|
| `platform.platform_ledger_lines` | PlatformOS | `Class B` | Platform-only | `id PK`, `ledger_entry_id FK`, `line_no`, `account_code`, `debit NUMERIC(18,4)`, `credit NUMERIC(18,4)`, `currency CHAR(3)`, `CHECK (SUM(debit) = SUM(credit))` |
| `sales.order_line_modifiers` | POSOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `order_line_id`, `modifier_id NULL`, `name_snapshot_i18n`, `qty NUMERIC(18,6)`, `unit_price_delta NUMERIC(18,6)`, `line_total NUMERIC(18,4)` |
| `sales.credit_notes` | POSOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `branch_id`, `invoice_id`, `credit_note_no`, `fiscal_year_code`, `subtotal NUMERIC(18,4)`, `tax_total NUMERIC(18,4)`, `grand_total NUMERIC(18,4)`, `currency CHAR(3)`, `reason`, `approval_request_id`, `status`, `UNIQUE(tenant_id, branch_id, fiscal_year_code, credit_note_no)` *(if required by `OD-FIN-02`)* |
| `inventory.stocktake_lines` | InventoryOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `stocktake_id`, `item_id`, `batch_id NULL`, `system_qty NUMERIC(18,6)`, `counted_qty NUMERIC(18,6)`, `variance_qty NUMERIC(18,6)`, `variance_value NUMERIC(18,4)` |
| `procurement.purchase_order_lines` | ProcurementOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `po_id`, `item_id`, `qty NUMERIC(18,6)`, `uom`, `unit_cost NUMERIC(18,6)`, `line_total NUMERIC(18,4)` |
| `procurement.goods_receipt_lines` | ProcurementOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `grn_id`, `item_id`, `batch_id`, `qty NUMERIC(18,6)`, `unit_cost NUMERIC(18,6)`, `line_total NUMERIC(18,4)` |
| `procurement.supplier_invoice_lines` | ProcurementOS | `Class D` | Tenant+Branch | `id PK`, `tenant_id`, `supplier_invoice_id`, `item_id NULL`, `account_id NULL`, `qty NUMERIC(18,6)`, `unit_cost NUMERIC(18,6)`, `tax_amount NUMERIC(18,4)`, `line_total NUMERIC(18,4)` |
| `people.payroll_lines` | PeopleOS | `Class D` | Tenant | `id PK`, `tenant_id`, `payroll_run_id`, `employee_id`, `gross_pay NUMERIC(18,4)`, `ssf_deduction NUMERIC(18,4)`, `tds_withholding NUMERIC(18,4)`, `net_pay NUMERIC(18,4)` |
| `messaging.notification_templates` | NotificationOS | `Class C` | Global (`tenant_id NULL`) / Tenant override | `id PK`, `tenant_id NULL`, `template_key`, `channel`, `locale`, `subject_i18n`, `body_i18n`, `is_active`, `UNIQUE(COALESCE(tenant_id, nil_uuid), template_key, channel, locale)` *(read-only fallback for `tenant_id IS NULL`; `pasal_app_runtime` writes only own `tenant_id`)* |
| `messaging.notification_preferences` | NotificationOS | `Class D` | Tenant | `id PK`, `tenant_id`, `user_id`, `channel`, `event_category`, `is_enabled`, `UNIQUE(tenant_id, user_id, channel, event_category)` |

---

## 4. Retention, Deletion & Audit Considerations

- **Immutable Legal/Financial Records:** `finance.journal_entries`, `finance.journal_lines`, `sales.invoices`, `sales.credit_notes`, `inventory.movements`, `access.audit_logs`, and `platform.platform_audit_logs` are protected from hard deletion during statutory retention windows (mandatory Nepal tax/accounting retention duration tracked in [Open Decisions](./open-decisions.md) `OD-FIN-06`).
- **PII Erasure / Right-to-Be-Forgotten:** When a user or guest requests deletion, `identity.users` PII (`email`, `phone`, `display_name`) is pseudonymized (`redacted-<uuid>`) while retaining surrogate UUID foreign keys so historical financial and audit integrity remains intact.
- **Tenant Offboarding:** Tenant lifecycle transitions to `OFFBOARDED`, exports are generated to encrypted object storage (`R2`), active sessions/devices are revoked, and data is retained for a configurable cooling-off + statutory hold before cryptographic/partitioned purge.
