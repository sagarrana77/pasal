# Observability, Backup & Disaster Recovery

**Document Status:** Wave 0A Architecture Foundation  
**Related Documents:** [Deployment Environments](./deployment-environments.md), [Testing Strategy](./testing-strategy.md), [Threat Model](./threat-model.md)

---

## 1. Observability Pillars (Without Secret or PII Leakage)

1. **Structured JSON Logs:** Every API/worker log includes `timestamp`, `level`, `request_id`, `tenant_id` (UUID), `branch_id` (UUID), `actor_user_id` (UUID), `domain`, `duration_ms`, and `error_code`. Passwords, tokens, `GEMINI_API_KEY`, raw SQL params with PII, and guest phone numbers are automatically redacted.
2. **Metrics & Health Probes:**
   - Golden signals per surface (`/api/v1/business`, `/sync`, `/guest`, `/platform`): RPS, latency p50/p95/p99, 4xx/5xx error rates.
   - Domain health gauges: `outbox_pending_count`, `outbox_dlq_count`, `sync_rejection_rate`, `rls_context_missing_errors` (target: **0**), `ai_quota_rejections`.
   - Separate `/health/live` (process alive) and `/health/ready` (PostgreSQL pool reachable).
3. **Immutable Audit Trails:** Business-critical actions live in PostgreSQL (`access.audit_logs`, `platform.platform_audit_logs`), separate from ephemeral application logs.
4. **Clean User Experience:** Internal telemetry, debug stack traces, or system log viewers are never exposed in POS/Waiter/KDS/Guest UIs.

---

## 2. Service Level Objectives (Initial Targets — Pending Owner Sign-Off)

| Flow | Target Availability | Latency Target (p95) | Notes |
|---|---|---|---|
| **POS / Waiter Sync & Billing API** | 99.9% monthly | `< 250ms` | Local Room queue absorbs WAN drops cleanly |
| **Guest QR Menu & Order Submit** | 99.5% monthly | `< 300ms` | Edge-cached menu reads; fast order accept |
| **Web Business Admin & Reports** | 99.5% monthly | `< 500ms` (standard), `< 3s` (financial statements) | Cursor pagination + indexed period summaries |
| **Outbox Dispatch Latency** | 99.9% | `< 2s` | KDS wake-up signal & internal consumers |

---

## 3. Backup & Point-in-Time Recovery (PITR) Strategy

- **PostgreSQL Automated Backups:**
  - Continuous Write-Ahead Log (WAL) archiving to encrypted S3/Cloudflare R2-compatible storage.
  - Daily automated logical/physical base backups retained per schedule (e.g., 30 days hot, 365 days monthly archive).
  - **Target RPO:** `<= 5 minutes` (via continuous WAL archiving).
  - **Target RTO:** `<= 60 minutes` (automated restore playbook to standby PostgreSQL instance).
- **Object Storage Versioning:** Media, generated invoices, and statutory exports in R2-compatible storage enable bucket versioning and lifecycle policies.
- **Continuous Restore Verification:** A scheduled CI/staging job periodically restores the latest encrypted backup into an isolated verification database and runs:
  1. `FORCE ROW LEVEL SECURITY` audit across all tenant tables.
  2. Double-entry integrity query (`SUM(debit) == SUM(credit)` for all `POSTED` journals per tenant).
  3. Inventory batch non-negativity check (`qty_remaining >= 0`).

---

## 4. Incident & Recovery Runbooks (Wave 0B+ Deliverables)

1. **Suspected Cross-Tenant or AuthZ Bug:** Immediately revoke affected tokens/sessions, inspect `access.audit_logs` by `request_id`, patch & verify with negative RLS test before restoring traffic.
2. **Compromised Android Device:** Admin marks `identity.devices.status = 'REVOKED'` in BusinessOS; next sync call fails with `403 DEVICE_REVOKED` and wipes client cache.
3. **Outbox DLQ Backlog:** Inspect failing `event_type` and tenant context, fix downstream integration or bug, and trigger idempotent DLQ replay (`messaging.inbox_messages` guarantees no duplicates).
4. **Corrupted Release / Bad Deployment:** Roll back container image to previous expand-compatible version; execute forward-fix SQL migration if schema repair is required.
