# Event Architecture & Realtime Signaling

**Document Status:** Wave 0A Architecture Foundation  
**Related ADR:** [ADR-008 (Proposed): Transactional Outbox and Inbox Pattern](./adrs/ADR-008-transactional-outbox.md)  
**Related Documents:** [Domain Boundaries](./domain-boundaries.md), [Tenant Isolation](./tenant-isolation.md), [Offline Sync](./offline-sync.md)

---

## 1. Transactional Outbox & Inbox Guarantees

Whenever a domain transaction commits state in PostgreSQL (e.g., `POSOS` confirms an order, `ProcurementOS` posts a GRN, `AccessOS` revokes a device), any resulting integration or cross-domain async event is inserted into `messaging.outbox_events` **within the exact same database transaction**.

This eliminates the dual-write problem (where DB commits succeed but message publishing crashes, or vice versa).

```mermaid
sequenceDiagram
    participant Domain as Domain Service (e.g. POSOS)
    participant PG as PostgreSQL (TX)
    participant Relay as Outbox Relay Worker
    participant Inbox as Consumer + messaging.inbox_messages
    participant WS as WebSocket Signal Gateway

    Domain->>PG: BEGIN (SET LOCAL tenant_id)
    Domain->>PG: INSERT/UPDATE sales.orders
    Domain->>PG: INSERT messaging.outbox_events (status='PENDING')
    Domain->>PG: COMMIT
    Relay->>PG: Poll PENDING outbox rows (FOR UPDATE SKIP LOCKED)
    Relay->>Inbox: Dispatch with (event_id, tenant_id)
    Inbox->>PG: BEGIN (SET LOCAL tenant_id)
    Inbox->>PG: INSERT messaging.inbox_messages (ON CONFLICT DO NOTHING)
    alt First Delivery
        Inbox->>PG: Execute idempotent consumer side effect
        Inbox->>PG: COMMIT
    else Duplicate Delivery
        Inbox-->>Relay: Ack immediately (no-op)
    end
    Relay-->>WS: Emit lightweight signal (tenant_id, branch_id, event_type, entity_id)
```

---

## 2. Event Naming & Versioning Convention

- **Format:** `<domain>.<aggregate>.<past_tense_action>.v<major>`
- **Examples:**
  - `sales.order.confirmed.v1`
  - `sales.payment.settled.v1`
  - `kitchen.ticket.status_changed.v1`
  - `inventory.batch.expiring_soon.v1`
  - `finance.journal.posted.v1`
  - `identity.device.revoked.v1`
  - `access.approval.decided.v1`

### Standard Event Envelope
```json
{
  "event_id": "0196a8c0-...",
  "event_type": "sales.order.confirmed.v1",
  "event_version": 1,
  "occurred_at": "2026-05-01T11:22:33.123Z",
  "tenant_id": "0196a001-...",
  "branch_id": "0196a002-...",
  "trace_id": "0196a8b2-...",
  "producer": "POSOS",
  "payload": {
    "order_id": "0196a8bf-...",
    "order_no": "BR1-00412"
  }
}
```

---

## 3. Consumer Idempotency, Retries & Dead-Letter Queue (DLQ)

1. **At-Least-Once Delivery + Exactly-Once Effect:** Outbox relays guarantee at-least-once delivery. Consumers achieve effectively-once execution by inserting `(consumer_name, message_id)` into `messaging.inbox_messages` inside the same tenant-scoped transaction as their domain update.
2. **Tenant-Scoped Consumer Context:** Consumers **never** reuse a multi-tenant transaction; every event handler wraps execution in `withTenantContext(event.tenant_id, ...)`.
3. **Exponential Backoff & DLQ:** Failed deliveries retry with exponential backoff + jitter (`attempts` counter in `messaging.outbox_events`). After `max_attempts` (e.g., 10), status moves to `DLQ`, triggering an operations alert (`NotificationOS` / observability alert). Replaying DLQ messages is idempotent and tenant-filtered.

---

## 4. WebSocket Signals (Non-Authoritative)

- WebSockets exist **strictly as low-latency wake-up signals** for Android KDS, Waiter, POS, and Guest QR status views.
- **Rules:**
  1. WebSocket messages carry minimal metadata (`event_type`, `branch_id`, `entity_id`, `sync_cursor`)—never full financial payloads or unencrypted PII.
  2. Clients authenticate WebSocket subscriptions through `AccessOS` (or `GuestOS` for single-table guest sessions) and receive only events for their authorized `(tenant_id, branch_id)` (or `table_id`).
  3. On receiving a signal—or reconnecting after a drop—clients fetch authoritative state from REST `/api/v1/sync/pull` or resource endpoints. If WebSocket infrastructure is unavailable, clients degrade cleanly to short-interval polling.

---

## 5. External Integration Adapters (Replaceable & Non-Authoritative Messaging)

1. **PSP Webhook Adapters (Fonepay, eSewa, Khalti, etc.):** Implemented behind `PaymentGatewayPort` in `IntegrationOS`; every inbound webhook requires provider signature verification and `messaging.webhook_deliveries` deduplication before invoking `POSOS`.
2. **WhatsApp-Assisted Payment Workflows:** When configured by a tenant, `NotificationOS`/`IntegrationOS` may send an invoice summary or PSP payment link via a replaceable WhatsApp transport adapter (or zero-cost client deep-link share; see `OD-TEC-08`). **WhatsApp messages, screenshots, or chat replies never settle payments or issue official paid receipts**—settlement occurs strictly via verified PSP webhook or authorized manual bank-reconciliation confirmation.
3. **Thermal Printers & Hardware Bridges:** Esc/POS drivers (`core-printing` on Android and optional LAN bridge) sit behind a printer port interface without coupling core `POSOS` or `KitchenOS` tables to vendor hardware protocols.
4. **No Mandatory Paid External Services:** Core messaging, outbox/inbox, and local/LAN printing work without requiring paid third-party message brokers or paid SaaS notification vendors unless explicitly approved by the owner.

