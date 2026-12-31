# Architecture Decision Records (ADRs)

This directory tracks binding **Owner-Approved** architectural decisions alongside **Proposed** technical recommendations awaiting Product Owner sign-off.

---

## Status Legend

- **Approved (Owner-Fixed):** Fixed by Product Owner direction. May not be altered without explicit owner instruction.
- **Proposed (Pending Owner Approval):** Recommended by Wave 0A architecture team; open for owner review before Wave 0B implementation.

---

## ADR Catalogue

| ID | Title | Status | Summary |
|---|---|---|---|
| [ADR-001](./ADR-001-postgresql.md) | PostgreSQL as Authoritative Transactional Database | **Approved (Owner-Fixed)** | PostgreSQL 16+ is the single ACID source of truth across all 14 schemas. |
| [ADR-002](./ADR-002-hybrid-hosting.md) | Hybrid Hosting Model | **Approved (Owner-Fixed)** | AI Studio for assisted development; independent open-standard hosting for production. |
| [ADR-003](./ADR-003-shared-database-tenancy.md) | Shared PostgreSQL Database with Strict Tenant Isolation | **Approved (Owner-Fixed)** | Shared cluster enforced via `FORCE ROW LEVEL SECURITY`, non-owner roles, and composite tenant FKs. |
| [ADR-004](./ADR-004-separate-android-apps.md) | Separate Native Android Applications Sharing Libraries & Contracts | **Approved (Owner-Fixed)** | Four dedicated native Android apps (POS, Waiter, Kitchen, Owner) sharing Kotlin libraries. |
| [ADR-005](./ADR-005-double-entry-accounting.md) | Core Double-Entry Accounting | **Approved (Owner-Fixed)** | Immutable, balanced double-entry accounting embedded in `FinanceOS` from day one. |
| [ADR-006](./ADR-006-modular-monolith.md) | Modular Monolith Initial Backend Topology | **Proposed (Pending Owner Approval)** | Single deployable core API + background workers with strict module boundaries before any microservice split. |
| [ADR-007](./ADR-007-rest-openapi.md) | REST APIs with OpenAPI 3.1 Contracts | **Proposed (Pending Owner Approval)** | Contract-first OpenAPI 3.1 driving typed TypeScript and Kotlin clients. |
| [ADR-008](./ADR-008-transactional-outbox.md) | Transactional Outbox and Inbox Pattern | **Proposed (Pending Owner Approval)** | PostgreSQL outbox/inbox tables guaranteeing reliable events and idempotent consumers. |
| [ADR-009](./ADR-009-offline-first-android.md) | Offline-First Android Architecture (Room + WorkManager) | **Proposed (Pending Owner Approval)** | Local Room store + durable WorkManager sync queue with explicit conflict resolution (no financial LWW). |
| [ADR-010](./ADR-010-gemini-provider-adapter.md) | Provider-Neutral Gemini Integration Adapter | **Proposed (Pending Owner Approval)** | `IntelligenceOS` gateway abstracting Gemini behind a replaceable `LlmProviderPort`. |
