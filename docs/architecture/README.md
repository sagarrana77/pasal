# Pasal Architecture Documentation (Wave 0A – Wave 0B.2)

**Product:** Pasal — Intelligent Business Operating System  
**Tagline:** Run smarter. Serve better. Grow together.  
**Initial Market:** Restaurants in Nepal (with modular extensibility for future business verticals)  
**Phase:** Wave 0B.2 — Security Policy and Migrator Consistency Closure (Documentation-Only)

---

## Purpose

This directory establishes the authoritative architecture, domain boundaries, database design, security model, double-entry accounting foundation, offline-first Android synchronization, AI governance, verification strategy, and operational plan for **Pasal**.

Wave 0A through Wave 0B.2 are strictly **documentation and architecture governance phases**. No application implementation, database migrations, cloud infrastructure provisioning, or production credential configuration are authorized.

---

## Decision Classification

All architecture documents strictly separate **Owner-Approved Decisions** from **Recommended Proposals**:

| Classification | Meaning | Change Authority |
|---|---|---|
| **Approved (Owner-Fixed)** | Binding architectural constraints established by the Product Owner | May only be changed by explicit Product Owner instruction |
| **Proposed (Pending Owner Approval)** | Engineering recommendations for Wave 0C+ implementation | Subject to Product Owner sign-off before implementation |

---

## Document Index

### Core Architecture & Domain Model
1. [System Overview](./system-overview.md) — High-level ecosystem topology, runtime planes, technology choices, and core invariants.
2. [Product Scope](./product-scope.md) — Product pillars (Platform, Business, Experience), initial Nepal restaurant focus, localization, and anti-ERP scope guardrails.
3. [Domain Boundaries](./domain-boundaries.md) — Ownership, invariants, overlap resolutions, and dependency DAG across all 19 OS domains.
4. [Domain Ownership Matrix](./domain-ownership-matrix.md) — Authoritative per-domain tables, commands, queries, events, admin controls, and prohibited cross-writes.
5. [Architecture Dependency Rules](./architecture-dependency-rules.md) — Enforceable module DAG, anti-cycle rules, and cross-domain invocation contracts.
6. [Application Architecture](./application-architecture.md) — Native Android suite (POS, Waiter, Kitchen, Owner), Web Business Admin, Web Platform Admin, Customer QR Experience, and shared contracts.

### Data, Tenancy & Security
7. [Database Design](./database-design.md) — Logical PostgreSQL schema catalogue across 14 schemas, data types, keys, concurrency, and retention.
8. [Initial ERD](./initial-erd.md) — Logical entity-relationship diagrams across core domains and explicit logical-vs-physical limitations.
9. [Tenant Isolation](./tenant-isolation.md) — Shared PostgreSQL multi-tenancy, Class A–D effective RLS policies (all 11 Class B and 6 Class C tables audited individually), canonical 5-role effective-access matrix, `NOINHERIT`/`PUBLIC`/`security_invoker` hardening, and GUC trust boundaries.
10. [Access Control](./access-control.md) — End-to-end authorization pipeline (`identity → membership → tenant → branch → permissions → entitlements → business action`), RBAC, maker/checker, and Firebase Auth boundary.
11. [Security Review](./security-review.md) — Release-blocking Wave 0B.2 security closure log, 5-role effective summary, and 30-case positive/negative RLS & migration verification matrix.
12. [Threat Model](./threat-model.md) — STRIDE-aligned threat analysis with impact, likelihood, mitigation, detection, and verification methods.

### Core Subsystems
13. [Offline Synchronization](./offline-sync.md) — Android Room + WorkManager offline-first architecture, 5-stage payment lifecycle, device revocation, conflict rules, and unresolved TTL governance.
14. [Offline Operation Matrix](./offline-operation-matrix.md) — Explicit matrix of offline-allowed, provisional, and strictly online-only operations across all Android apps.
15. [Accounting Architecture](./accounting-architecture.md) — Core double-entry accounting, CoA, fiscal periods, journal immutability, COGS, tax/VAT review items, and platform-vs-tenant book separation.
16. [Accounting Invariants](./accounting-invariants.md) — Five precision dimensions, 16 monetary/quantity/cost/FX field classes, unresolved rounding policy (`OD-FIN-07`), deferred trigger concurrency, multi-currency minor units, and Nepal CA review items.
17. [AI Governance](./ai-governance.md) — Provider-neutral AI gateway, 4-stage execution boundary, ChefAI & BusinessBrain, context builder, tool allowlists, hard prohibitions, and cost metering.
18. [API Conventions](./api-conventions.md) — REST + OpenAPI 3.1 contracts, versioning, idempotency keys, cursor pagination, error envelopes, client compatibility, and admin/settlement boundaries.
19. [Event Architecture](./event-architecture.md) — Transactional outbox/inbox, event taxonomy, idempotent consumers, retries, DLQs, and WebSocket signaling semantics.

### Verification, Migration, Operations & Governance
20. [Testing Strategy](./testing-strategy.md) — Layered verification pyramid, 20 mandatory invariant test scenarios, risk-based release gates, and static validator scope/limitations.
21. [Migration Plan](./migration-plan.md) — Ordered Wave 0C+ schema migration roadmap, PostgreSQL `row_security` & `FORCE ROW LEVEL SECURITY` semantics, Patterns A–D (`Pattern C` deferred), preflight/postflight `pg_policies` checks, rollback policy, and 8 migration tests.
22. [Deployment Environments](./deployment-environments.md) — Hybrid hosting model, environment separation (local through production), credential isolation, and CI/CD boundaries.
23. [Observability and Recovery](./observability-and-recovery.md) — Structured telemetry, audit trails, SLOs, backup/restore verification, and disaster recovery runbooks.
24. [Open Decisions](./open-decisions.md) — Consolidated register of proposed ADRs, Nepal statutory/accounting review items, and deferred technical choices.
25. [Wave 0B Acceptance Report](./wave-0b-acceptance-report.md) — Independent Wave 0B architecture review, findings/repairs log, validation evidence, and acceptance recommendation.
26. [Wave 0B.1 Acceptance Report](./wave-0b1-acceptance-report.md) — Wave 0B.1 architecture closure report covering Class A–D RLS, 16-field numeric reconciliation, validator tests, and owner decision gate.
27. [Wave 0B.2 Acceptance Report](./wave-0b2-acceptance-report.md) — Wave 0B.2 (+ Wave 0B.2.1 addendum) security policy and migrator consistency closure covering `row_security` semantics, Patterns A–D (`Pattern C` deferred), Class B per-table & Class C worker policies (`outbox_events` `PERMISSIVE` column-restricted dispatch vs. `inbox_messages`/`notification_templates` paired `PERMISSIVE`+`RESTRICTIVE`), 5-role access matrix, and 30-case verification matrix.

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
