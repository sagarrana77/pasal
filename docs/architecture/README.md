# Pasal Architecture Documentation (Wave 0A)

**Product:** Pasal — Intelligent Business Operating System  
**Tagline:** Run smarter. Serve better. Grow together.  
**Initial Market:** Restaurants in Nepal (with modular extensibility for future business verticals)  
**Phase:** Wave 0A — Architecture & Engineering Foundation (Documentation-Only)

---

## Purpose

This directory establishes the authoritative architecture, domain boundaries, database design, security model, double-entry accounting foundation, offline-first Android synchronization, AI governance, verification strategy, and operational plan for **Pasal**.

Wave 0A is strictly a **documentation and architectural decision phase**. No application code, database migrations, cloud infrastructure provisioning, or production credential configuration are authorized in Wave 0A.

---

## Decision Classification

All architecture documents strictly separate **Owner-Approved Decisions** from **Recommended Proposals**:

| Classification | Meaning | Change Authority |
|---|---|---|
| **Approved (Owner-Fixed)** | Binding architectural constraints established by the Product Owner | May only be changed by explicit Product Owner instruction |
| **Proposed (Pending Owner Approval)** | Engineering recommendations for Wave 0B+ implementation | Subject to Product Owner sign-off before implementation |

---

## Document Index

### Core Architecture & Domain Model
1. [System Overview](./system-overview.md) — High-level ecosystem topology, runtime planes, technology choices, and core invariants.
2. [Product Scope](./product-scope.md) — Product pillars (Platform, Business, Experience), initial Nepal restaurant focus, localization, and anti-ERP scope guardrails.
3. [Domain Boundaries](./domain-boundaries.md) — Ownership, invariants, permitted callers, and dependency DAG across all 19 OS domains.
4. [Application Architecture](./application-architecture.md) — Native Android suite (POS, Waiter, Kitchen, Owner), Web Business Admin, Web Platform Admin, Customer QR Experience, and shared contracts.

### Data, Tenancy & Security
5. [Database Design](./database-design.md) — Logical PostgreSQL schema catalogue across 14 schemas, data types, keys, concurrency, and retention.
6. [Initial ERD](./initial-erd.md) — Logical entity-relationship diagrams across core domains and explicit logical-vs-physical limitations.
7. [Tenant Isolation](./tenant-isolation.md) — Shared PostgreSQL multi-tenancy, RLS/`FORCE ROW LEVEL SECURITY`, non-owner runtime roles, transaction-local context, and worker isolation.
8. [Access Control](./access-control.md) — End-to-end authorization pipeline (`identity → membership → tenant → branch → permissions → entitlements → business action`), RBAC, maker/checker, and Firebase Auth boundary.
9. [Threat Model](./threat-model.md) — STRIDE-aligned threat analysis with impact, likelihood, mitigation, detection, and verification methods.

### Core Subsystems
10. [Offline Synchronization](./offline-sync.md) — Android Room + WorkManager offline-first architecture, idempotency, device revocation, conflict rules, and payment safety.
11. [Accounting Architecture](./accounting-architecture.md) — Core double-entry accounting, CoA, fiscal periods, journal immutability, COGS, tax/VAT review items, and platform-vs-tenant book separation.
12. [AI Governance](./ai-governance.md) — Provider-neutral AI gateway, ChefAI & BusinessBrain, context builder, tool allowlists, hard prohibitions, and cost metering.
13. [API Conventions](./api-conventions.md) — REST + OpenAPI 3.1 contracts, versioning, idempotency keys, cursor pagination, error envelopes, and client compatibility.
14. [Event Architecture](./event-architecture.md) — Transactional outbox/inbox, event taxonomy, idempotent consumers, retries, DLQs, and WebSocket signaling semantics.

### Verification, Migration & Operations
15. [Testing Strategy](./testing-strategy.md) — Layered verification pyramid, 20 mandatory invariant test scenarios, and risk-based release gates.
16. [Migration Plan](./migration-plan.md) — Ordered Wave 0B+ schema migration roadmap, expand/contract rules, rollback vs. forward-fix policy.
17. [Deployment Environments](./deployment-environments.md) — Hybrid hosting model, environment separation (local through production), credential isolation, and CI/CD boundaries.
18. [Observability and Recovery](./observability-and-recovery.md) — Structured telemetry, audit trails, SLOs, backup/restore verification, and disaster recovery runbooks.
19. [Open Decisions](./open-decisions.md) — Consolidated register of proposed ADRs, Nepal statutory/accounting review items, and deferred technical choices.

### Architecture Decision Records (ADRs)
- [ADR Index](./adrs/README.md)
- **Owner-Approved:**
  - [ADR-001: PostgreSQL as Authoritative Transactional Database](./adrs/ADR-001-postgresql.md)
  - [ADR-002: Hybrid Hosting Model](./adrs/ADR-002-hybrid-hosting.md)
  - [ADR-003: Shared PostgreSQL Database with Strict Tenant Isolation](./adrs/ADR-003-shared-database-tenancy.md)
  - [ADR-004: Separate Native Android Applications Sharing Libraries and Contracts](./adrs/ADR-004-separate-android-apps.md)
  - [ADR-005: Core Double-Entry Accounting](./adrs/ADR-005-double-entry-accounting.md)
- **Proposed (Pending Owner Approval):**
  - [ADR-006: Modular Monolith Initial Backend Topology](./adrs/ADR-006-modular-monolith.md)
  - [ADR-007: REST APIs with OpenAPI 3.1 Contracts](./adrs/ADR-007-rest-openapi.md)
  - [ADR-008: Transactional Outbox and Inbox Pattern](./adrs/ADR-008-transactional-outbox.md)
  - [ADR-009: Offline-First Android Architecture (Room + WorkManager)](./adrs/ADR-009-offline-first-android.md)
  - [ADR-010: Provider-Neutral Gemini Integration Adapter](./adrs/ADR-010-gemini-provider-adapter.md)

---

## Repository Baseline Note (Wave 0A)

At the start of Wave 0A, the workspace contains a minimal Vite + React + TypeScript starter template (`index.html`, `package.json`, `tsconfig.json`, `vite.config.ts`, `metadata.json`, `src/App.tsx`, `src/main.tsx`, `src/index.css`) with **no initialized `.git` repository**. All starter application files are preserved untouched in Wave 0A.
