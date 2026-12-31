# ADR-008: Transactional Outbox and Inbox Pattern

- **Status:** **Proposed (Pending Owner Approval)**
- **Decision Authority:** Architecture Proposal (Requires Owner Sign-Off)
- **Date:** Wave 0A Baseline

---

## Context

Domain actions such as confirming an order, receiving goods, or revoking a device must reliably trigger downstream notifications, WebSocket KDS wake-up signals, webhooks, or async workflows without losing events on crashes or duplicating financial/stock effects on retries.

## Proposal

Implement **PostgreSQL Transactional Outbox and Inbox (`messaging.outbox_events`, `messaging.inbox_messages`)** inside `IntegrationOS`:
- Producers insert outbox events in the **same ACID PostgreSQL transaction** as the business mutation.
- A dedicated outbox relay worker polls pending rows (`FOR UPDATE SKIP LOCKED`), enters the target tenant's RLS context (`withTenantContext`), dispatches to consumers/webhooks/notifications, and handles exponential backoff + DLQ.
- Consumers record `(consumer_name, message_id)` in `messaging.inbox_messages` inside their transaction to guarantee exactly-once side effects under at-least-once delivery.

## Alternatives Considered

1. **Direct Best-Effort Event Emission (Post-Commit):** Rejected because process crashes between DB commit and network publish cause silent lost KOTs, missed webhooks, and inconsistent read models.
2. **External Kafka/RabbitMQ Broker Initially:** Rejected to avoid extra stateful infrastructure cost and dual-write complexity before PostgreSQL throughput limits are reached.

## Consequences

- **Positive:** Zero external broker dependency in Release 1, atomic consistency with PostgreSQL state, built-in DLQ and replay safety.
- **Trade-off:** Relay polling adds small sub-second latency (mitigated via short poll interval / `LISTEN-NOTIFY` optimization) and requires periodic archival of processed outbox/inbox rows.
