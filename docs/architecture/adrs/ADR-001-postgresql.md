# ADR-001: PostgreSQL as Authoritative Transactional Database

- **Status:** **Approved (Owner-Fixed)**
- **Decision Authority:** Product Owner (Fixed Mandate)
- **Date:** Wave 0A Baseline

---

## Context

Pasal operates multi-tenant restaurant POS, kitchen fulfillment, batch/expiry inventory, procurement, payroll, and double-entry accounting. Financial ledgers, stock movements, and authorization records require strict ACID transactions, strong relational invariants, and zero silent drift.

## Decision

**PostgreSQL (16+)** is the single authoritative transactional database for Pasal across all 14 logical schemas.

- External auth providers (Firebase Auth) handle identity verification only—never transactional authorization or business state.
- Object storage (S3/Cloudflare R2-compatible) stores media, exports, and backups—never transactional records.
- Local Android databases (Room/SQLite) serve strictly as offline caches and durable pending-operation queues, never authoritative system truth.

## Consequences

- **Positive:** Serializable/read-committed ACID transactions, `NUMERIC(18,4)` exact decimal math, deferred constraint triggers for balanced journals, native Row-Level Security (RLS), and zero vendor lock-in.
- **Trade-off:** Requires disciplined migration governance, connection pooling, and query/index tuning as tenant volume grows.
