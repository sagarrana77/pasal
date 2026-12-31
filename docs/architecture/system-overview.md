# System Overview

**Document Status:** Wave 0A Architecture Foundation  
**Related ADRs:** [ADR-001](./adrs/ADR-001-postgresql.md), [ADR-002](./adrs/ADR-002-hybrid-hosting.md), [ADR-003](./adrs/ADR-003-shared-database-tenancy.md), [ADR-006](./adrs/ADR-006-modular-monolith.md)

---

## 1. Architectural Vision

**Pasal** is an **Intelligent Business Operating System** designed initially for restaurants in Nepal and structured so new business verticals can be onboarded without rebuilding identity, tenancy, authorization, inventory, or double-entry accounting.

The architecture rests on five **Owner-Approved** pillars:

1. **PostgreSQL as the Authoritative Transactional Database** ([ADR-001](./adrs/ADR-001-postgresql.md)) — Every financial, inventory, order, and governance fact lives in PostgreSQL under ACID guarantees.
2. **Hybrid Hosting** ([ADR-002](./adrs/ADR-002-hybrid-hosting.md)) — AI Studio serves as an assisted development environment; production workloads run on independent, open-standard infrastructure outside AI Studio.
3. **Shared PostgreSQL Database with Database-Enforced Tenant Isolation** ([ADR-003](./adrs/ADR-003-shared-database-tenancy.md)) — All tenants share a PostgreSQL cluster protected by Row-Level Security (`ENABLE` + `FORCE ROW LEVEL SECURITY`), non-owner runtime roles, and composite tenant-aware foreign keys.
4. **Separate Native Android Applications Sharing Contracts** ([ADR-004](./adrs/ADR-004-separate-android-apps.md)) — POS, Waiter, Kitchen, and Owner are separate deployable Android apps sharing Kotlin domain/contract/sync libraries.
5. **Double-Entry Accounting at the Core** ([ADR-005](./adrs/ADR-005-double-entry-accounting.md)) — Sales, refunds, stock movements, purchases, cash shifts, and payroll generate balanced, immutable journal entries in `finance` rather than reconstructing accounting later.

---

## 2. Ecosystem Topology

```mermaid
flowchart TB
    subgraph Clients["Pasal Experience & Administration Clients"]
        POS["Android POS App"]
        Waiter["Android Waiter App"]
        KDS["Android Kitchen App"]
        Owner["Android Owner App"]
        WebBiz["Web Business Admin"]
        WebPlat["Web Platform Admin"]
        GuestQR["Customer QR Web Experience"]
    end

    subgraph Edge["API Gateway / Edge & Transport"]
        API["Pasal Core API\n(Proposed: Modular Monolith, REST + OpenAPI)"]
        WS["Realtime Signal Gateway\n(WebSocket Push Signals Only)"]
    end

    subgraph Core["Authoritative Backend & Workers"]
        ModMonolith["19 Bounded OS Modules\n(Transactional Domain Services)"]
        Worker["Background & Outbox Workers\n(Explicit Tenant Context)"]
        AIGateway["IntelligenceOS / AI Gateway\n(Proposed: Provider-Neutral Gemini Adapter)"]
    end

    subgraph Data["Persistence & External Adapters"]
        PG[("PostgreSQL 16+\nAuthoritative DB\n14 Schemas + RLS")]
        R2["S3 / Cloudflare R2-Compatible\nObject Storage (Media, Exports, Backups)"]
        AuthExt["Firebase Auth / Identity Provider\n(Authentication Only - Never Authorization)"]
        FCM["FCM / Push & SMS/Email Gateways"]
        LLM["LLM Provider\n(Gemini via Adapter)"]
    end

    POS & Waiter & KDS & Owner & WebBiz & WebPlat & GuestQR --> API
    POS & Waiter & KDS & GuestQR -. "Signals Only (Never Authoritative)" .-> WS

    API --> ModMonolith
    ModMonolith --> PG
    ModMonolith --> R2
    ModMonolith --> AIGateway
    AIGateway --> LLM
    Worker --> PG
    Worker --> WS
    Worker --> FCM
    API --> AuthExt
```

---

## 3. Core Architectural Planes

| Plane | Responsibility | Primary Components | Trust Boundary |
|---|---|---|---|
| **Experience & Edge Plane** | Offline-capable POS/Waiter/Kitchen/Owner Android apps, Web portals, QR guest web view | Native Kotlin Android apps (Room + WorkManager proposed), React/TS web apps | Untrusted client input; local data is cache/pending queue, never authoritative |
| **Application & Domain Plane** | AuthN token verification, 7-step AuthZ pipeline, transactional domain workflows, OpenAPI contract enforcement | Modular monolith core API + background workers (proposed [ADR-006](./adrs/ADR-006-modular-monolith.md)) | Enforces tenant context, RBAC permissions, maker/checker, and business invariants |
| **Data & Ledger Plane** | ACID storage, RLS isolation, immutable accounting ledger, transactional outbox/inbox | PostgreSQL across 14 logical schemas | Database-level `FORCE ROW LEVEL SECURITY` with non-owner runtime role |
| **Intelligence Plane** | Context assembly, permission/quota checks, tool allowlists, structured proposals | IntelligenceOS, ChefAI, BusinessBrain, provider-neutral adapter ([ADR-010](./adrs/ADR-010-gemini-provider-adapter.md)) | Read-scoped; cannot mutate money, journals, or stock directly |
| **Platform Governance Plane** | SaaS plans, tenant onboarding/suspension, feature entitlements, platform-own billing | PlatformOS & SubscriptionOS | Strictly isolated from tenant operational data; separate platform accounting books |

---

## 4. Non-Negotiable System Invariants

1. **Authentication is never authorization.** External identity tokens (such as Firebase Auth JWTs) prove *who* is calling (`identity`), never *what* they can access. Every request traverses the full authorization chain documented in [Access Control](./access-control.md).
2. **Database-enforced tenant boundary.** Even if application code omits a `WHERE tenant_id = ?` clause, PostgreSQL RLS blocks cross-tenant reads and writes.
3. **Immutable financial and audit history.** Posted journal entries, tax records, stock ledger movements, and audit logs are append-only; corrections occur strictly via reversing entries or compensating movements.
4. **Offline optimism is never financial finality.** Android devices queue offline orders or cash intents in Room as `LOCAL_QUEUED` (slips marked *Offline Provisional — Pending Sync*), but only the server confirms stock reservations (`SERVER_CONFIRMED`), financial settlement (`SETTLED`), and posted accounting journals (`POSTED`).
5. **Realtime channels are signals, not truth.** WebSockets notify KDS, Waiter, or Guest views that state changed; clients reconcile authoritative state from PostgreSQL-backed REST endpoints or versioned sync snapshots.
6. **AI proposes; deterministic workflows dispose.** ChefAI and BusinessBrain produce validated proposals (draft recipes, draft purchase orders, insights) that require explicit human confirmation and authorized deterministic domain workflows.
7. **Every user-facing feature has an administrative control surface.** Operational toggles, tax rules, printer routing, discounts, and AI quotas live in database-backed BusinessOS/PlatformOS configuration with granular RBAC and audit trails—never hardcoded in frontend bundles.

---

## 5. Localization & Multi-Currency Readiness

- **Languages:** English (`en`) and Nepali (`ne`, Devanagari UTF-8) are first-class from day one across database `jsonb`/translation structures, server validation error codes, receipt templates, and UI copy.
- **Currency & Precision:** Monetary amounts avoid floating-point arithmetic everywhere: ledger/invoice storage uses `NUMERIC(18,4)` with currency-aware minor-unit rounding (`NPR` = 2 decimals), unit prices and inventory unit costs use `NUMERIC(18,6)`, and exchange rates use `NUMERIC(18,8)` (see [Accounting Invariants](./accounting-invariants.md)).
- **Calendar & Fiscal Year:** Timestamps are stored in UTC (`TIMESTAMPTZ`), while tenant fiscal periods support Nepal's Bikram Sambat (BS) fiscal year boundaries (Shrawan–Ashadh) alongside Gregorian mappings (see [Accounting Architecture](./accounting-architecture.md) and [Open Decisions](./open-decisions.md)).
