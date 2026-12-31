# Initial Logical Entity-Relationship Diagram (ERD)

**Document Status:** Wave 0A Architecture Foundation  
**Important Notice:** This document presents a **logical ERD** for domain alignment. It is **not** a complete physical DDL implementation. See [Section 5: Explicit Limitations](#5-explicit-limitations-logical-vs-physical).

---

## 1. Tenancy, Identity & Access Core

```mermaid
erDiagram
    PLANS ||--o{ PLAN_ENTITLEMENTS : defines
    PLANS ||--o{ SUBSCRIPTIONS : billed_under
    TENANTS ||--|| SUBSCRIPTIONS : subscribes
    TENANTS ||--o{ BRANCHES : operates
    TENANTS ||--o{ BUSINESS_SETTINGS : configures
    USERS ||--o{ AUTH_IDENTITIES : links
    USERS ||--o{ SESSIONS : opens
    TENANTS ||--o{ DEVICES : registers
    DEVICES ||--o{ SESSIONS : hosts

    TENANTS ||--o{ MEMBERSHIPS : has
    USERS ||--o{ MEMBERSHIPS : holds
    MEMBERSHIPS ||--o{ MEMBERSHIP_BRANCHES : scoped_to
    BRANCHES ||--o{ MEMBERSHIP_BRANCHES : permits
    TENANTS ||--o{ ROLES : defines
    ROLES ||--o{ ROLE_PERMISSIONS : grants
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : mapped_in
    MEMBERSHIPS ||--o{ ROLE_ASSIGNMENTS : assigned
    ROLES ||--o{ ROLE_ASSIGNMENTS : applies
    TENANTS ||--o{ APPROVAL_REQUESTS : governs
    TENANTS ||--o{ AUDIT_LOGS : records
```

---

## 2. Restaurant Service, POS, Kitchen & Guest Flow

```mermaid
erDiagram
    BRANCHES ||--o{ FLOORS : contains
    FLOORS ||--o{ TABLES : arranges
    TABLES ||--o{ RESERVATIONS : books
    TABLES ||--o{ QR_TOKENS : issues
    QR_TOKENS ||--o{ GUEST_SESSIONS : spawns

    CATEGORIES ||--o{ PRODUCTS : groups
    PRODUCTS ||--o{ PRODUCT_VARIANTS : has
    PRODUCTS ||--o{ MODIFIER_GROUPS : attaches
    MODIFIER_GROUPS ||--o{ MODIFIERS : offers
    BRANCHES ||--o{ BRANCH_PRICES : overrides

    BRANCHES ||--o{ ORDERS : receives
    TABLES ||--o{ ORDERS : serves
    GUEST_SESSIONS ||--o{ ORDERS : submits
    ORDERS ||--o{ ORDER_LINES : contains
    PRODUCT_VARIANTS ||--o{ ORDER_LINES : snapshots
    ORDERS ||--o{ DISCOUNTS : applies
    ORDERS ||--o{ INVOICES : bills
    INVOICES ||--o{ PAYMENT_ALLOCATIONS : settled_by
    PAYMENTS ||--o{ PAYMENT_ALLOCATIONS : allocates
    INVOICES ||--o{ REFUNDS : reverses

    BRANCHES ||--o{ STATIONS : routes
    ORDERS ||--o{ TICKETS : fires
    STATIONS ||--o{ TICKETS : displays
    TICKETS ||--o{ TICKET_ITEMS : tracks
    ORDER_LINES ||--o{ TICKET_ITEMS : fulfills
    PRODUCT_VARIANTS ||--|| RECIPES : defined_by
    RECIPES ||--o{ RECIPE_VERSIONS : versions
    RECIPE_VERSIONS ||--o{ RECIPE_INGREDIENTS : consumes
```

---

## 3. Inventory, Procurement, People & Double-Entry Finance

```mermaid
erDiagram
    INVENTORY_ITEMS ||--o{ RECIPE_INGREDIENTS : used_in
    INVENTORY_ITEMS ||--o{ BATCHES : stocked_as
    BATCHES ||--o{ INVENTORY_MOVEMENTS : tracks
    INVENTORY_ITEMS ||--o{ INVENTORY_RESERVATIONS : holds
    INVENTORY_ITEMS ||--o{ WASTAGE_LOGS : loses
    BRANCHES ||--o{ STOCKTAKES : audits

    SUPPLIERS ||--o{ PURCHASE_ORDERS : receives
    PURCHASE_ORDERS ||--o{ GOODS_RECEIPTS : fulfilled_by
    GOODS_RECEIPTS ||--o{ SUPPLIER_INVOICES : billed_by
    GOODS_RECEIPTS ||--o{ BATCHES : creates

    BRANCHES ||--o{ EMPLOYEES : staffs
    EMPLOYEES ||--o{ SHIFTS : scheduled
    EMPLOYEES ||--o{ ATTENDANCE_LOGS : clocks
    TENANTS ||--o{ PAYROLL_RUNS : settles

    ACCOUNTS ||--o{ JOURNAL_LINES : classifies
    FISCAL_YEARS ||--o{ ACCOUNTING_PERIODS : contains
    ACCOUNTING_PERIODS ||--o{ JOURNAL_ENTRIES : dates
    JOURNAL_ENTRIES ||--o{ JOURNAL_LINES : balances

    CASH_REGISTERS ||--o{ CASH_SHIFTS : opens
    CASH_SHIFTS ||--o{ CASH_MOVEMENTS : logs
    CASH_SHIFTS ||--o{ PAYMENTS : collects
    JOURNAL_ENTRIES ||--o| SUPPLIER_INVOICES : posts
    JOURNAL_ENTRIES ||--o| PAYROLL_RUNS : posts
```

---

## 4. Intelligence & Messaging Cross-Cutting Layer

```mermaid
erDiagram
    TENANTS ||--o{ AI_TASKS : requests
    AI_TASKS ||--o{ AI_GENERATIONS : executes
    AI_TASKS ||--o{ AI_PROPOSALS : produces
    AI_GENERATIONS ||--o{ AI_EVALUATIONS : scored_by
    AI_PROPOSALS ||--o| PURCHASE_ORDERS : drafts
    AI_PROPOSALS ||--o| RECIPE_VERSIONS : drafts

    TENANTS ||--o{ OUTBOX_EVENTS : emits
    OUTBOX_EVENTS ||--o{ INBOX_MESSAGES : deduplicated_by
    TENANTS ||--o{ NOTIFICATIONS : delivers
    INTEGRATIONS ||--o{ WEBHOOK_DELIVERIES : logs
```

---

## 5. Explicit Limitations (Logical vs. Physical)

This ERD intentionally abstracts physical PostgreSQL implementation details that will be finalized during Wave 0C physical schema engineering:

1. **Composite Tenant Foreign Keys Omitted from Diagram Lines:** Mermaid ER edges show domain cardinality (`ORDERS ||--o{ ORDER_LINES`), whereas the physical schema **requires** composite foreign keys `(tenant_id, order_id)` referencing `(tenant_id, id)` on all Class D tenant-scoped relationships.
2. **Intersection & Junction Subtables Summarized:** All 10 physical child/configuration tables (`platform.platform_ledger_lines`, `sales.order_line_modifiers`, `sales.credit_notes`, `inventory.stocktake_lines`, `procurement.purchase_order_lines`, `procurement.goods_receipt_lines`, `procurement.supplier_invoice_lines`, `people.payroll_lines`, `messaging.notification_templates`, `messaging.notification_preferences`) are explicitly catalogued in [Database Design Section 3](./database-design.md#3-logical-to-physical-child-table-expansion-10-wave-0c-ddl-tables).
3. **Partitioning & Indexing Not Represented:** High-volume append-only tables (`inventory.movements`, `finance.journal_lines`, `access.audit_logs`, `messaging.outbox_events`) may require monthly/annual time partitioning and BRIN/GIN indexes in physical DDL.
4. **Database Triggers & Four-Class RLS Policies Not Shown:** Deferred balance-check triggers (`SUM(debit) = SUM(credit)`), immutability triggers on posted journals, and `ENABLE`/`FORCE ROW LEVEL SECURITY` policies across Class A–D tables are specified in [Tenant Isolation](./tenant-isolation.md) and [Accounting Architecture](./accounting-architecture.md) rather than ER notation.
5. **Polymorphic Source References:** Fields like `source_domain` / `source_type` / `source_id` on `finance.journal_entries` and `inventory.movements` represent logical traceability links rather than native multi-target PostgreSQL FKs; integrity is enforced via application contracts and optional typed foreign-key bridge columns where needed.
