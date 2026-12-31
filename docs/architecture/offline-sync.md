# Offline-First Android & Synchronization Architecture

**Document Status:** Wave 0A Architecture Foundation  
**Related ADRs:** [ADR-004](./adrs/ADR-004-separate-android-apps.md), [ADR-009 (Proposed)](./adrs/ADR-009-offline-first-android.md)  
**Related Documents:** [Application Architecture](./application-architecture.md), [Access Control](./access-control.md), [API Conventions](./api-conventions.md)

---

## 1. Offline-First Principles

Restaurants in Nepal frequently experience intermittent internet connectivity. POS and Waiter apps must continue taking orders during WAN outages without corrupting accounting, inventory, or multi-device table state.

1. **PostgreSQL Remains Authoritative:** Local Android Room storage is a bounded operational cache + durable outbound mutation queue, **never** the source of truth for stock, ledger balances, or settled external payments.
2. **Explicit Local vs. Server-Confirmed State:** UI and printed slips must visibly distinguish:
   - `PENDING_SYNC` (saved locally in Room, awaiting server acceptance),
   - `CONFIRMED` (accepted and persisted in PostgreSQL),
   - `CONFLICT_REVIEW` / `REJECTED` (server rejected due to stale authorization, stock block, or closed shift).
3. **No Last-Write-Wins (LWW) for Financial or Inventory Operations:** LWW is strictly prohibited for orders, payments, refunds, cash shifts, and stock movements.
4. **Offline Payments Are Never Treated as Finalized Digital Settlements:** An offline POS terminal may record a local `PROVISIONAL_CASH_RECEIPT` (or provisional customer slip marked *Offline Provisional*), but digital QR/card settlements cannot complete offline, and final invoice/journal posting happens only upon server acceptance.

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

## 4. Device Identity, Revocation & Stale Authorization

- **Provisioning:** Devices pair to `(tenant_id, branch_id)` via an admin-generated short-lived pairing code, registering `identity.devices` (`status = 'ACTIVE'`).
- **Cached AuthZ TTL:** Offline apps cache the signed `permissions_snapshot` and `entitlements_snapshot` with a strict policy TTL (e.g., max **24 hours** offline grace window configured in `tenant.business_settings`). Beyond TTL, offline creation of privileged actions locks until online re-verification.
- **Revocation Enforcement:** If an owner revokes a device or membership while the device is offline, the very next `/api/v1/sync/push` or `/sync/pull` request returns `403 DEVICE_REVOKED` / `403 MEMBERSHIP_REVOKED`. The app immediately wipes sensitive local cache, halts queue upload, and flags un-synced provisional operations for supervisor audit.
- **High-Risk Actions Prohibited Offline:** Refunds, maker/checker approvals, manual inventory adjustments, period closes, and role edits **cannot** execute offline—they require live online server validation.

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

## 6. Multi-Device Consistency Protocol

1. **Delta Pull Cursor:** Clients maintain `last_sync_cursor` (server monotonic sequence / timestamp + tie-breaker ID) and pull incremental deltas via `GET /api/v1/sync/pull?branch_id=...&cursor=...`.
2. **Push-Then-Pull:** WorkManager always flushes `pending_operations` in creation order (`/sync/push`) before applying delta snapshots (`/sync/pull`), avoiding local UI flicker.
3. **WebSocket Acceleration:** When online, WebSockets act strictly as wake-up signals (`table.updated`, `ticket.created`), prompting an immediate `/sync/pull` delta fetch rather than mutating Room from raw socket payloads.
