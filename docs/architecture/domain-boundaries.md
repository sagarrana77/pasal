# Domain Boundaries & Ownership (19 OS Modules)

**Document Status:** Wave 0B Reviewed & Accepted Foundation  
**Related Documents:** [Domain Ownership Matrix](./domain-ownership-matrix.md), [Architecture Dependency Rules](./architecture-dependency-rules.md), [Database Design](./database-design.md), [Event Architecture](./event-architecture.md), [ADR-006](./adrs/ADR-006-modular-monolith.md)

---

## 1. Domain Isolation Rules

1. **Single Schema/Table Owner:** Every PostgreSQL table is owned by exactly **one** domain module. No other domain may execute `INSERT`, `UPDATE`, or `DELETE` against another domain's tables.
2. **No Cross-Domain Joins on Write Paths:** Domain invariants are enforced through the owning domain's public TypeScript/module contract (in-process transactional service calls within the modular monolith) or asynchronously via `IntegrationOS` outbox events.
3. **Acyclic Dependency Graph:** Dependencies flow strictly downward toward foundational layers (`PlatformOS`/`IdentityOS`/`TenantOS`/`AccessOS`). Circular service dependencies are forbidden; upward reactions use domain events.
4. **Invariant Ownership:** Each business invariant (e.g., "journal debits equal credits", "stock cannot drop below zero unless policy allows", "closed fiscal periods reject postings") is validated inside the owning domain, never trusted to callers or UI clients.

---

## 2. Complete Domain Catalogue (19 Domains)

### Layer 0: Platform & Identity Foundations

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **PlatformOS** | `platform` | SaaS governance, platform admin identities, tenant lifecycle states (`TRIAL`, `ACTIVE`, `SUSPENDED`, `OFFBOARDED`), global feature flags, platform audit logs, platform-own accounting config | Platform admin actions require platform MFA/role; tenant lifecycle transitions follow valid state machine; platform scope isolated from tenant rows | Web Platform Admin API, internal bootstrapper |
| **SubscriptionOS** | `platform` | SaaS plans, plan entitlements/quotas (branches, devices, AI credits, modules), tenant subscriptions, usage meters, SaaS billing/invoices | Tenant cannot exceed active plan entitlements; subscription state governs module/quota gates; SaaS billing never mixes with tenant books | PlatformOS, AccessOS (entitlement checks), IntelligenceOS (AI quota), TenantOS (branch/device caps) |
| **IdentityOS** | `identity` | Global user accounts, external auth provider links (e.g., Firebase UID mapping), sessions, refresh tokens, trusted device registrations, device revocation | One active identity per provider subject; revoked devices/sessions fail verification immediately; auth credentials never grant tenant permissions | Auth middleware, AccessOS, TenantOS, PlatformOS |

### Layer 1: Tenancy & Authorization Kernel

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **TenantOS** | `tenant` | Tenants (business entities), branch locations, tenant/branch operational settings, localized tax/currency/fiscal preferences, printer/terminal metadata | Every branch belongs to one tenant; tenant/branch codes unique per scope; critical operational settings require authorized BusinessOS/Admin change | AccessOS, BusinessOS, POSOS, TableOS, KitchenOS, FinanceOS, PeopleOS |
| **AccessOS** | `access` | Memberships (user ↔ tenant ↔ branch scopes), RBAC roles, fine-grained permissions, role assignments, maker/checker approval requests, security audit trail | Evaluates 7-step authorization decision; enforces maker != checker (no self-approval); every sensitive override/grant writes immutable audit record | API AuthZ middleware, all operational domains needing approval gates |

### Layer 2: Operational Configuration & Catalog

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **BusinessOS** | `catalog` | Product/menu catalog, categories, variants, modifier groups, branch-specific pricing, time/availability schedules, menu publishing, and admin-governed operational configuration workflows (delegating storage writes to `TenantOS` for `tenant.business_settings` / `tenant.tax_profiles`) | Prices non-negative; branch overrides cannot violate tenant catalog integrity; item deactivation preserves historical order snapshots | Web Business Admin, POSOS, TableOS, GuestOS, KitchenOS, ChefAI (read) |

### Layer 3: Frontline Restaurant & Fulfillment Operations

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **TableOS** | `service` | Restaurant floors, tables, table capacity/layout, table occupancy state, reservations, waiter table assignments | Table belongs to single branch; reservation overlaps follow branch rules; table state transitions are auditable | Android Waiter, Android POS, GuestOS, Web Business Admin |
| **GuestOS** | `service` | Signed table QR tokens, rotating/revocable guest sessions, guest self-order intake, guest bill-request signaling | Guest session strictly bound to `(tenant_id, branch_id, table_id)` and expiration; guest cannot read other tables or apply staff discounts | Customer QR Web Experience, TableOS, POSOS (order handoff) |
| **POSOS** | `sales` | Orders, order lines, modifiers snapshot, discounts, split/merge bills, customer invoices, payment intents/records, payment allocations, refunds/voids | Order totals match deterministic line/tax/discount math; idempotent `operation_id` prevents duplicates; refund cannot exceed settled refundable amount; discount/refund thresholds require AccessOS approval | Android POS, Android Waiter, GuestOS (validated cart submission), Android Owner (approvals), FinanceOS (read/event) |
| **KitchenOS** | `kitchen` | Kitchen stations, routing rules, KOT/KDS tickets & ticket items, prep states (`NEW`, `IN_PREP`, `READY`, `SERVED`, `VOIDED`), recipes & versioned BOMs | Ticket items trace to valid order lines; recipe versions are immutable once used in production/costing; voiding fired ticket records reason and alerts stock/finance workflows | Android Kitchen (KDS), POSOS (order firing), ChefAI (read), InventoryOS (recipe BOM lookup) |

### Layer 4: Supply Chain, Stock & Workforce

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **InventoryOS** | `inventory` | Stock items, UOMs, batch/lot records, expiry dates, storage conditions, allergens, immutable stock ledger movements, soft/hard stock reservations, stocktakes, wastage logs | Stock movements are append-only; non-expired/safe batch selection (FEFO/FIFO); batch depletion cannot silently go negative; movement idempotency key unique per tenant | KitchenOS (BOM deduction), ProcurementOS (GRN stock-in), POSOS (direct-sale items), ChefAI (read-only stock/expiry query), Web Business Admin |
| **ProcurementOS** | `procurement` | Suppliers, purchase orders (POs), goods receipt notes (GRNs), supplier invoices, 3-way match status, supplier returns | GRN cannot exceed ordered tolerance without approval; approved supplier invoice triggers FinanceOS AP posting; supplier master scoped to tenant | Web Business Admin, Android Owner (PO approvals), ChefAI (draft PO proposals only), InventoryOS (via GRN event/contract), FinanceOS (AP handoff) |
| **PeopleOS** | `people` | Employee profiles (linked optionally to IdentityOS user), shift schedules, attendance clock-in/out, leave, payroll runs & payslips | Employee belongs to tenant; attendance pairs validated; finalized payroll run locks period entries and posts via FinanceOS | Web Business Admin, Android Owner, POS/Waiter (clock-in), FinanceOS (payroll journal handoff) |

### Layer 5: Authoritative Financial Ledger

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **FinanceOS** | `finance` | Chart of accounts (CoA), fiscal years, accounting periods, journal entries & lines, cash registers, cash shifts & cash movements, AR/AP subledgers, fixed assets & depreciation, financial statements | **Balanced ledger (`SUM(debit) == SUM(credit)` per journal)**; posted journals immutable (reversals only); closed periods reject postings; idempotent source-document posting; cash shift variance reconciled; tenant books strictly separated from SaaS books | POSOS (sales/payments/refunds/shifts), ProcurementOS (supplier bills/payments), InventoryOS (COGS/wastage/adjustments), PeopleOS (payroll), Web Business Admin (manual journals/period close) |

### Layer 6: Intelligence & Advisory Layer

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **IntelligenceOS** | `intelligence` | AI Gateway, provider-neutral LLM adapter, context builder, RBAC/branch-scope filter, tool allowlist, output schema validator, AI tasks, generations, proposals, usage metering, evaluation logs | Enforces SubscriptionOS AI quota & AccessOS branch permissions before invocation; **prohibits** direct SQL, payment confirmation, journal posting, or stock mutation; all outputs logged | ChefAI, BusinessBrain, Web/Android AI surfaces |
| **ChefAI** | `intelligence` (contracts from `catalog`, `kitchen`, `inventory`) | Kitchen copilot: recipe creation/costing proposals, surplus/near-expiry prep specials, allergen checks, menu engineering suggestions | Never recommends expired, recalled, or unsafe-storage batches; honors allergen constraints; produces `DRAFT` proposals requiring human confirmation | Android Owner, Web Business Admin, Kitchen/Chef lead (permission-gated) |
| **BusinessBrain** | `intelligence` (read contracts across `sales`, `finance`, `inventory`, `people`) | Business intelligence copilot: margin analysis, wastage anomaly explanations, demand forecasts, reorder PO proposals | Read-only analytical context scoped strictly to caller's authorized tenant & branches; proposals require human acceptance before creating ProcurementOS/BusinessOS drafts | Android Owner, Web Business Admin |

### Layer 7: Messaging & External Integration

| Domain | PostgreSQL Schema | Primary Responsibilities | Core Invariants Owned | Permitted Direct Callers |
|---|---|---|---|---|
| **NotificationOS** | `messaging` | Localized notification templates (EN/NE), notification preferences, email/SMS/push delivery tracking, WebSocket push dispatch | Notifications are tenant-scoped; WebSocket signals carry minimal identifiers (never sensitive PII payloads); delivery state tracked idempotently | Outbox worker, all domains emitting user-facing events |
| **IntegrationOS** | `messaging` | Transactional outbox & inbox tables, webhook endpoints, HMAC signature verification, payment/PSP adapters, printer/hardware bridge logs, DLQ management | Outbox written in same PostgreSQL transaction as domain state; inbox `message_id` deduplicates deliveries; webhook payloads verified before domain invocation | All domains (outbox insert), Outbox/Inbox worker, external webhook endpoints |

---

## 3. Domain Dependency Matrix (DAG)

```mermaid
flowchart LR
    Plat["PlatformOS & SubscriptionOS"]
    Id["IdentityOS"]
    Ten["TenantOS"]
    Acc["AccessOS"]
    Biz["BusinessOS"]
    Tbl["TableOS & GuestOS"]
    Pos["POSOS"]
    Kit["KitchenOS"]
    Inv["InventoryOS"]
    Proc["ProcurementOS"]
    Ppl["PeopleOS"]
    Fin["FinanceOS"]
    Int["IntelligenceOS\n(ChefAI / BusinessBrain)"]
    Msg["NotificationOS & IntegrationOS"]

    Acc --> Id
    Acc --> Ten
    Acc --> Plat

    Biz --> Ten
    Biz --> Acc

    Tbl --> Biz
    Tbl --> Ten
    Pos --> Biz
    Pos --> Tbl
    Pos --> Acc

    Kit --> Pos
    Kit --> Biz
    Kit --> Inv

    Inv --> Ten
    Inv --> Acc
    Proc --> Inv
    Proc --> Ten

    Ppl --> Ten
    Ppl --> Id

    Fin --> Ten
    Fin --> Acc

    Pos --> Fin
    Proc --> Fin
    Inv --> Fin
    Ppl --> Fin

    Int -. "Read-Only Scoped Context" .-> Biz & Kit & Inv & Pos & Fin & Ppl
    Int --> Plat
    Int --> Acc

    Pos & Kit & Inv & Proc & Fin & Ppl -. "Same-TX Outbox Write" .-> Msg
```

**Acyclicity Rule:** Notice `FinanceOS` does **not** call `POSOS`, `InventoryOS`, `ProcurementOS`, or `PeopleOS`. Operational domains call `FinanceOS` (or emit outbox events consumed into `FinanceOS` with strict idempotency), keeping the dependency graph strictly acyclic. See [Architecture Dependency Rules](./architecture-dependency-rules.md).

---

## 4. Resolution of Domain Ownership Overlaps

1. **TenantOS vs. BusinessOS:** `TenantOS` exclusively owns `tenant.tenants`, `tenant.branches`, `tenant.business_settings`, and `tenant.tax_profiles` (entity identity, lifecycle, branch registry, fiscal/tax configuration). `BusinessOS` exclusively owns `catalog.*` (menus, variants, modifiers, branch prices/availability) and exposes business back-office workflows that delegate tenant setting mutations to `TenantOS` commands rather than writing `tenant.*` tables directly.
2. **IdentityOS vs. AccessOS:** `IdentityOS` owns global authentication subjects (`identity.users`, `identity.auth_identities`), sessions, and cryptographic device identity/revocation (`identity.devices`). `AccessOS` owns tenant memberships, branch scopes, RBAC roles/permissions, maker/checker approvals, and tenant security audits (`access.*`). Authentication (`IdentityOS`) never implies authorization (`AccessOS`).
3. **PlatformOS vs. SubscriptionOS:** Both reside in the `platform` schema with strictly partitioned tables: `PlatformOS` owns `platform_users`, `platform_audit_logs`, `platform_ledger_entries`, and `platform_ledger_lines` (tenant onboarding/suspension/support governance + SaaS-own accounting), whereas `SubscriptionOS` owns `plans`, `plan_entitlements`, `subscriptions`, `usage_meters`, and `saas_invoices` (entitlements, metering, SaaS billing).
4. **FinanceOS vs. Platform Accounting:** `FinanceOS` owns tenant restaurant double-entry books (`finance.*`, RLS-isolated per tenant). `PlatformOS` owns Pasal SaaS company ledger entries (`platform.platform_ledger_entries` / `platform_ledger_lines`). Neither domain reads or writes the other's ledger tables.
5. **IntelligenceOS vs. ChefAI & BusinessBrain:** `IntelligenceOS` owns the AI gateway, `LlmProviderPort` adapter, quota enforcement, tool allowlists, safety validators, and all `intelligence.*` tables. `ChefAI` and `BusinessBrain` are domain-specialized intelligence orchestrators (not separate schemas) that invoke `IntelligenceOS` using distinct read-only context contracts and proposal schemas.
6. **IntegrationOS vs. NotificationOS:** Both share `messaging` schema with distinct table ownership: `IntegrationOS` owns `outbox_events`, `inbox_messages`, `integrations`, and `webhook_deliveries` (reliable messaging, PSP/WhatsApp/printer adapters); `NotificationOS` owns `notification_templates`, `notification_preferences`, and `notifications` (localized EN/NE push/SMS/email/WhatsApp template rendering and delivery tracking).

See [Domain Ownership Matrix](./domain-ownership-matrix.md) for the authoritative per-domain table, command, query, event, and prohibition matrix.

