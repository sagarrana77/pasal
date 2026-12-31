# Architecture Dependency Rules

**Document Status:** Wave 0B Architecture Acceptance  
**Related Documents:** [Domain Boundaries](./domain-boundaries.md), [Domain Ownership Matrix](./domain-ownership-matrix.md), [ADR-006](./adrs/ADR-006-modular-monolith.md)

---

## 1. Enforced Dependency Hierarchy (DAG)

Within the proposed modular monolith ([ADR-006](./adrs/ADR-006-modular-monolith.md)), dependencies must form a strict **Directed Acyclic Graph (DAG)**. Lower layers may never import or invoke higher layers synchronously.

| Layer | Modules | Allowed Synchronous Downward Dependencies | Forbidden Dependencies |
|---|---|---|---|
| **L0: Kernel Foundations** | `IdentityOS`, `PlatformOS`, `SubscriptionOS` | `PlatformOS` -> `IdentityOS`; `SubscriptionOS` -> `PlatformOS` | Any tenant operational domain (`sales`, `finance`, `inventory`, etc.) |
| **L1: Tenancy & AuthZ** | `TenantOS`, `AccessOS` | `TenantOS` -> `SubscriptionOS`; `AccessOS` -> `IdentityOS`, `TenantOS`, `SubscriptionOS` | `POSOS`, `KitchenOS`, `FinanceOS`, `InventoryOS` |
| **L2: Catalog & Ledger Core** | `BusinessOS`, `FinanceOS` | `BusinessOS` -> `TenantOS`, `AccessOS`; `FinanceOS` -> `TenantOS`, `AccessOS` | `FinanceOS` must **never** depend on `POSOS`, `InventoryOS`, `ProcurementOS`, or `PeopleOS` |
| **L3: Service, Kitchen & Supply** | `TableOS`, `GuestOS`, `InventoryOS`, `KitchenOS`, `POSOS`, `ProcurementOS`, `PeopleOS` | May call L0–L2 + explicit downward operational contracts (`POSOS` -> `BusinessOS`/`TableOS`/`FinanceOS`; `KitchenOS` -> `InventoryOS`; `ProcurementOS` -> `InventoryOS`/`FinanceOS`) | `InventoryOS` calling `POSOS` or `KitchenOS`; `TableOS` calling `POSOS` directly (use events for post-settlement table cleanup) |
| **L4: Intelligence Orchestrators** | `IntelligenceOS`, `ChefAI`, `BusinessBrain` | Read-only scoped query contracts into L0–L3 + `SubscriptionOS`/`AccessOS` | Write commands into `FinanceOS`, `POSOS`, or `InventoryOS` except human-approved draft creation |
| **L5: Messaging & Integration** | `NotificationOS`, `IntegrationOS` | Any domain inserts into `messaging.outbox_events` in-TX; `IntegrationOS` webhook handlers invoke target domain commands (e.g., `POSOS.confirmVerifiedPayment`) | Domain business logic embedded inside webhook/notification adapters |

---

## 2. Structural Anti-Cycle Rules (Automated CI Lint Target for Wave 0C+)

1. **Public Facade Only:** Module `A` may only import `modules/<B>/index.ts` (public commands, queries, DTOs). Importing `modules/<B>/internal/*`, `modules/<B>/repositories/*`, or `modules/<B>/entities/*` is a CI lint failure.
2. **No Cross-Schema DML:** Repository SQL inside module `A` may only `INSERT`/`UPDATE`/`DELETE` tables belonging to `A`'s owned PostgreSQL schema/table list in [Domain Ownership Matrix](./domain-ownership-matrix.md).
3. **Upward Reactions via Outbox Only:** When a lower-layer event affects an upper layer (e.g., `InventoryOS` flags batch stock-out → `BusinessOS` updates `catalog.branch_availability`; `POSOS` settles order → `TableOS` transitions table to `DIRTY`), communication travels via `messaging.outbox_events`, **never** via reverse synchronous imports.
4. **Transaction Ownership:** The outermost application command service owns `db.withTenantContext(tenantId, actorId, async (tx) => ...)`. Sub-domain service methods accept `tx` so synchronous invariants (e.g., `POSOS` settling invoice + `FinanceOS` posting journal + `IntegrationOS` inserting outbox event) commit or roll back atomically.
5. **Adapter Isolation:** External systems (Firebase Auth, Gemini SDK, Fonepay/eSewa/Khalti, WhatsApp, ESC/POS, R2 storage) sit strictly behind port interfaces (`ports/*.ts`) so no domain business logic depends on third-party SDK types.

---

## 3. Dependency Verification Diagram

```mermaid
flowchart TB
    L5["L5: IntegrationOS & NotificationOS"]
    L4["L4: IntelligenceOS / ChefAI / BusinessBrain"]
    L3["L3: POSOS / TableOS / GuestOS / KitchenOS / InventoryOS / ProcurementOS / PeopleOS"]
    L2["L2: BusinessOS & FinanceOS"]
    L1["L1: TenantOS & AccessOS"]
    L0["L0: IdentityOS / PlatformOS / SubscriptionOS"]

    L5 -->|Outbox/Webhook Dispatch| L3
    L4 -->|Read-Only Scoped Queries| L3
    L4 -->|Quota & AuthZ| L1
    L3 -->|Post Journals & Tax| L2
    L3 -->|AuthZ & Settings| L1
    L2 -->|Tenant & Permissions| L1
    L1 -->|Identity & Entitlements| L0
```
