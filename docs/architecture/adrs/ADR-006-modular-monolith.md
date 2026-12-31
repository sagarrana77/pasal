# ADR-006: Modular Monolith Initial Backend Topology

- **Status:** **Proposed (Pending Owner Approval)**
- **Decision Authority:** Architecture Proposal (Requires Owner Sign-Off)
- **Date:** Wave 0A Baseline

---

## Context

Pasal comprises 19 well-defined logical OS domains (`IdentityOS` through `PlatformOS`). Splitting into 19 distributed microservices in Release 1 would introduce distributed-transaction complexity, network serialization overhead, multi-repo CI churn, and operational cost on lean infrastructure.

## Proposal

Deploy the initial backend as a **Modular Monolith** (`pasal-core-api`) plus dedicated background worker processes (`pasal-worker`):
- Each of the 19 domains maps to an isolated module with explicit public service interfaces (`index.ts`) and exclusive ownership of its PostgreSQL schema/tables.
- Cross-domain synchronous invariants (e.g., `POSOS` → `FinanceOS` journal posting inside one ACID transaction) use in-process transactional calls rather than distributed 2PC/sagas.
- Asynchronous notifications, webhooks, and decoupled side effects use the PostgreSQL transactional outbox ([ADR-008](./ADR-008-transactional-outbox.md)).
- Any high-load module (e.g., `IntelligenceOS` or `GuestOS`) can be extracted cleanly into an independent service later because module boundaries and schemas are already isolated.

## Alternatives Considered

1. **Microservices from Day One:** Rejected due to premature distributed systems overhead, high ops cost, and harder ACID accounting/inventory consistency.
2. **Unstructured Monolith:** Rejected because uncontrolled cross-table writes erode domain boundaries and invite circular dependencies.

## Consequences

- **Positive:** Single ACID transaction boundary for POS + Inventory + Double-Entry Finance, faster Wave 0B velocity, lower hosting cost, and clear future extraction seams.
- **Trade-off:** Requires strict architectural lint enforcement so modules do not bypass public interfaces or import internal repositories.
