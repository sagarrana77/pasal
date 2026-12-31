# ADR-009: Offline-First Android Architecture (Room + WorkManager)

- **Status:** **Proposed (Pending Owner Approval)**
- **Decision Authority:** Architecture Proposal (Requires Owner Sign-Off)
- **Date:** Wave 0A Baseline

---

## Context

Restaurants in Nepal face frequent Wi-Fi dead zones and ISP outages. Waiters and counter cashiers cannot freeze service whenever internet connectivity drops, yet financial and inventory records cannot tolerate silent Last-Write-Wins overwrites.

## Proposal

Adopt an **Offline-First Android Sync Engine** inside shared Kotlin library `core-sync`:
- **Room** local SQLite persistence holds bounded branch snapshots (menu, tables, open orders, cached permission snapshot with TTL) and an ordered `pending_operations` queue keyed by client-generated UUIDv7 `operation_id`.
- **WorkManager** guarantees durable background upload (`/api/v1/sync/push`) followed by incremental cursor delta pull (`/api/v1/sync/pull`).
- **Strict Non-LWW Semantics:** Locally queued operations show explicit `PENDING_SYNC` state; offline payments remain provisional until server confirmation; stock/shift/permission conflicts enter explicit reconciliation states rather than overwriting server truth.
- **Device Security:** Hardware-backed Keystore identity (`identity.devices`) enables immediate remote revocation.

## Alternatives Considered

1. **Online-Only Android Clients:** Rejected because WAN outages halt restaurant billing and tableside ordering.
2. **Generic Third-Party Sync Engines (LWW / Couchbase-style replication):** Rejected because automatic LWW silently corrupts double-entry accounting, cash shift totals, and batch inventory.

## Consequences

- **Positive:** Resilient frontline operations on standard Android libraries with zero proprietary sync-vendor fees and strict financial correctness.
- **Trade-off:** Requires explicit conflict-resolution UI flows in POS/Waiter/Owner apps and careful Room schema migration testing.
