# Offline-First Android & Synchronization Architecture

**Document Status:** Wave 0A Architecture Foundation  
**Related ADRs:** [ADR-004](./adrs/ADR-004-separate-android-apps.md), [ADR-009 (Proposed)](./adrs/ADR-009-offline-first-android.md)  
**Related Documents:** [Application Architecture](./application-architecture.md), [Access Control](./access-control.md), [API Conventions](./api-conventions.md)

---

## 1. Offline-First Principles

Restaurants in Nepal frequently experience intermittent internet connectivity. POS and Waiter apps must continue taking orders during WAN outages without corrupting accounting, inventory, or multi-device table state.

1. **PostgreSQL Remains Authoritative:** Local Android Room storage is a bounded operational cache + durable outbound mutation queue, **never** the source of truth for stock, ledger balances, or settled external payments.
2. **Five Canonical State Boundaries:** UI and printed slips must never conflate:
   - **Pending offline intent (`LOCAL_QUEUED`):** Saved in local Room DB (`core-sync`), not yet acknowledged by server (slips marked *Offline Provisional — Pending Sync*).
   - **Server accepted (`PROVISIONAL_OFFLINE`):** Server received and persisted the intent via `/api/v1/sync/push`, awaiting shift reconciliation or stock/price conflict clearance.
   - **Server confirmed (`SERVER_CONFIRMED`):** Domain invariants (order, table, stock) validated and accepted in PostgreSQL.
   - **Financially settled (`SETTLED`):** Cash reconciled to an open shift or digital PSP settlement verified via webhook/gateway.
   - **Accounting posted (`POSTED`):** `FinanceOS` committed balanced, immutable `journal_entries` (`accounting_status = 'POSTED'`).
3. **No Last-Write-Wins (LWW) for Financial or Inventory Operations:** LWW is strictly prohibited for orders, payments, refunds, cash shifts, and stock movements.
4. **Offline Payments Are Never Treated as Finalized Digital Settlements:** An offline POS terminal may record a local provisional cash collection intent (`LOCAL_QUEUED` -> `PROVISIONAL_OFFLINE` on sync), but digital QR/card settlements cannot finalize offline, and official invoice issuance/journal posting occurs only server-side. See [Offline Operation Matrix](./offline-operation-matrix.md).

---

## 2. Local Persistence & Sync Engine (Proposed — [ADR-009](./adrs/ADR-009-offline-first-android.md))

| Component | Technology | Responsibility |
|---|---|---|
| **Local Store** | Jetpack **Room** (SQLite + SQLCipher evaluation in Wave 0B) | Stores snapshot tables (`catalog`, `tables`, `open_orders`, `active_shift`, `permissions_snapshot`) and `pending_operations` queue |
| **Durable Scheduler** | **WorkManager** (`Expedited` + `NetworkType.CONNECTED` constraints + periodic reconciliation) | Survives app restarts and OS kills; replays queued operations in causal order with exponential backoff |
| **Device Identity** | Android Keystore (`core-security`) | Signs sync envelopes with device private key; sends `X-Device-Id` and `X-Device-Signature` |
| **Operation IDs** | Client-generated **UUIDv7** `operation_id` per discrete intent | Server deduplicates via `UNIQUE(tenant_id, operation_id)` |

---

## 3. Sync Operation Lifecycle & States

```mermaid
stateDiagram-v2
    [*] --> LOCAL_QUEUED : User performs offline action\n(Room TX + operation_id)
    LOCAL_QUEUED --> UPLOADING : WorkManager online trigger
    UPLOADING --> SERVER_CONFIRMED : 200/201 Accepted or\nIdempotent Replay Match
    UPLOADING --> RETRY_BACKOFF : 5xx / Network Timeout
    RETRY_BACKOFF --> UPLOADING : Exponential Backoff + Jitter
    UPLOADING --> REJECTED_RECONCILE : 403 Revoked / 409 Conflict /\n422 Domain Invariant Fail
    REJECTED_RECONCILE --> RESOLVED_BY_USER : Supervisor reconciles or voids
    SERVER_CONFIRMED --> [*]
```

---

## 4. Device Identity, Revocation, Key Rotation & Stale Authorization

- **Provisioning & Local Storage Encryption:** Devices pair to `(tenant_id, branch_id)` via a short-lived admin pairing code, generating an Android Keystore hardware-backed keypair (`identity.devices`). Local Room database encryption (SQLCipher key wrapped via Keystore) is tracked in [Open Decisions](./open-decisions.md) (`OD-TEC-04`).
- **Device Key Rotation:** Devices support non-disruptive key rotation (`POST /api/v1/sync/device/rotate-key`) signed by the existing Keystore key prior to expiry or compromise suspicion; the previous key is invalidated after grace confirmation.
- **Unresolved Offline Authorization Grace TTL (`OD-TEC-05`):** Offline apps cache a server-signed `permissions_snapshot` and `entitlements_snapshot` with a configurable TTL stored in `tenant.business_settings`. **The exact default offline authorization TTL remains an open decision (`OD-TEC-05`) awaiting Product Owner approval**—no fixed duration is hard-coded in this architecture. Once the configured TTL expires, offline creation of new orders/cash intents locks until online re-verification.
- **Revocation, Tenant Suspension & Staff Deactivation:** On the next `/api/v1/sync/push` or `/sync/pull`:
  - Revoked device (`identity.devices.status = 'REVOKED'`) -> `403 DEVICE_REVOKED`
  - Suspended tenant (`TENANT_SUSPENDED`) or deactivated staff (`MEMBERSHIP_DENIED` / `USER_DISABLED`) -> `403` immediate rejection
  - Client immediately wipes cached tokens/sensitive local snapshots, halts queue upload, and preserves a minimal encrypted diagnostic reference for supervisor reconciliation.
- **High-Risk Actions Prohibited Offline:** Refunds, maker/checker approvals, manual inventory adjustments, stocktake postings, period closes, role edits, and digital PSP confirmations **cannot** execute offline (see [Offline Operation Matrix](./offline-operation-matrix.md)).

---

## 5. Domain-Specific Conflict Handling

| Domain / Entity | Conflict Scenario | Deterministic Resolution Rule |
|---|---|---|
| **Catalog / Prices** | Manager updates item price while Waiter offline | Server applies price policy: either accept queued order at snapshot price with `PRICE_DRIFT_FLAG` for manager review, or reject if branch policy forbids stale pricing |
| **Table Occupancy** | Two offline Waiters open orders on `Table 5` simultaneously | Server detects `table.version` mismatch; first order attaches cleanly; second order either merges into active table check (if policy allows) or enters `CONFLICT_REVIEW` for captain merge |
| **Order Lines (Append)** | Waiter A and Waiter B add items to same open order | Append-only line semantics keyed by `(order_id, operation_id)` merge cleanly without overwriting sibling lines |
| **Inventory Stock** | Offline POS sells last 2 units while online channel sold them | Server does **not** silently drop or corrupt batch balance; order enters `INVENTORY_SHORTAGE_REVIEW` (or provisional backorder if kitchen/inventory policy permits) and alerts supervisor |
| **Cash Shift & Payments** | Offline cash collected on stale/closed register shift | Server rejects posting into `CLOSED` shift (`409 SHIFT_CLOSED`), queues in `RECONCILE_SHIFT` state for manager allocation to open/adjustment shift |
| **Kitchen Tickets (KDS)** | Offline POS creates order while kitchen is unreachable | Local LAN relay (optional future enhancement) or WAN reconnect fires KOT with `offline_created_at`; KDS displays offline badge |

---

## 6. Causal Ordering, Interrupted Sync Recovery & Multi-Device Consistency

1. **Causal Operation Sequencing:** Each device assigns a strictly monotonic local sequence (`client_seq`) alongside UUIDv7 `operation_id` and `parent_operation_id` (e.g., `order.line.add` references `order.create`). `/api/v1/sync/push` validates and applies batches in causal order within a tenant transaction, preventing out-of-order orphan line errors.
2. **Recovery After Interrupted Sync:** If the app crashes or network drops mid-batch, WorkManager resumes from the unacknowledged operations in Room. Because every operation carries a unique `operation_id` (`UNIQUE(tenant_id, operation_id)`), replaying an already-accepted item returns the original server confirmation idempotently without duplicating orders, KOTs, or payments.
3. **Delta Pull Cursor:** Clients maintain `last_sync_cursor` (server monotonic sequence + tie-breaker ID) and pull incremental deltas via `GET /api/v1/sync/pull?branch_id=...&cursor=...`.
4. **Push-Then-Pull:** WorkManager always flushes `pending_operations` in creation/causal order (`/sync/push`) before applying delta snapshots (`/sync/pull`), avoiding local UI flicker.
5. **WebSocket Acceleration:** When online, WebSockets act strictly as wake-up signals (`table.updated`, `ticket.created`), prompting an immediate `/sync/pull` delta fetch rather than mutating Room from raw socket payloads.
