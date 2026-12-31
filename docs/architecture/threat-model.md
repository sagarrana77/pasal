# Security Threat Model

**Document Status:** Wave 0A Architecture Foundation  
**Methodology:** STRIDE-informed threat register across multi-tenant SaaS, offline Android POS, QR guest web, double-entry finance, and AI subsystems.  
**Related Documents:** [Tenant Isolation](./tenant-isolation.md), [Access Control](./access-control.md), [Offline Sync](./offline-sync.md), [AI Governance](./ai-governance.md)

---

## 1. Threat Register

| ID | Threat Scenario | Impact | Likelihood | Preventive Mitigations | Detection Signals | Verification Method |
|---|---|---|---|---|---|---|
| **T-01** | **Cross-tenant data leakage** (missing `WHERE tenant_id`, IDOR, pooled connection bleed) | Critical | Medium | Non-owner DB role (`NO BYPASSRLS`), `FORCE ROW LEVEL SECURITY`, `SET LOCAL` per TX, composite `(tenant_id, id)` FKs, strict `AccessOS` membership check | RLS violation DB errors, anomalous cross-tenant 403 spikes | Negative cross-tenant & unset-context integration tests |
| **T-02** | **Privilege escalation** (staff accessing manager/owner/platform routes or forging JWT claims) | Critical | Medium | Ignore auth-provider custom claims for AuthZ; 7-step server-side pipeline; separate `PlatformOS` origin & role | Audit log privilege failures (`403 PERMISSION_DENIED`), role-grant alerts | RBAC matrix API tests; platform vs. tenant boundary tests |
| **T-03** | **Malicious or compromised staff** (unauthorized refunds, silent voids, self-approval, cash skimming) | High | High | Maker/checker `CHECK (checker_user_id <> maker_user_id)`, threshold approvals, immutable `access.audit_logs`, cash shift blind-count reconciliation | High void/refund ratio alerts in BusinessBrain/Owner app; shift variance alerts | Self-approval negative tests; unauthorized cashier refund tests |
| **T-04** | **QR token abuse** (table spoofing, ordering to wrong table, mass spam orders) | Medium | High | Signed rotating `service.qr_tokens`, table-bound `guest_session`, rate limiting, branch setting to require staff confirmation before KOT fire | Spike in unconfirmed guest orders per IP/table; revoked token hits | Guest session cross-table access negative tests; rate-limit tests |
| **T-05** | **Payment replay & webhook spoofing** (forged PSP callbacks, duplicate settlement webhooks) | Critical | Medium | HMAC/provider signature verification + timestamp window; `UNIQUE(tenant_id, integration_id, external_event_id)` in `messaging.webhook_deliveries` | Signature verification failures; duplicate webhook hit counters | Replay & invalid-signature webhook integration tests |
| **T-06** | **Duplicate orders & financial double-posting** (network retries, double taps, outbox redelivery) | High | High | Client UUIDv7 `operation_id`, `Idempotency-Key` header, `UNIQUE(tenant_id, idempotency_key)` on orders/payments/movements/journals, inbox table | Idempotency conflict/replay telemetry | Duplicate order, payment, movement, and outbox delivery tests |
| **T-07** | **Offline replay & stale/stolen devices** (revoked tablet continuing to sync orders or cash) | High | Medium | Keystore device keypair (`identity.devices`), immediate server check on `status = 'REVOKED'`, offline AuthZ TTL, ban high-risk ops offline | Sync requests from `REVOKED` device IDs trigger security alert | Revoked device sync rejection tests; offline TTL expiry tests |
| **T-08** | **Accounting manipulation** (backdating into closed periods, editing posted journals, unbalanced entries) | Critical | Low–Med | `DEFERRABLE` balance trigger (`SUM(debit)=SUM(credit)`), `REVOKE UPDATE/DELETE` + immutability trigger on `POSTED` journals, `CLOSED` period trigger | Attempted DML rejection logs; trial balance invariant checks | Unbalanced journal, posted edit, and closed-period negative tests |
| **T-09** | **Inventory tampering** (negative batch corruption, silent deletions, concurrent device oversell) | High | Medium | Append-only `inventory.movements`, `CHECK (qty_remaining >= 0)` on batches, optimistic `version` + row locking (`SELECT ... FOR UPDATE`) on depletion | Unexpected wastage/stocktake variance spikes | Concurrent depletion race tests; duplicate movement idempotency tests |
| **T-10** | **AI prompt injection & data leakage** (malicious menu/note text exfiltrating other branches/tenants or altering data) | High | Medium | Untrusted-data delimiters, zero SQL generation, read-only branch-scoped context builder, tool allowlist, deterministic safety re-check | Policy violation flags in `intelligence.ai_evaluations` | Adversarial prompt injection & cross-branch AI test suite |
| **T-11** | **Credential theft & secret exposure** (leaked `GEMINI_API_KEY`, DB credentials, PSP secrets in code/logs) | Critical | Medium | Zero secrets in repo/client bundles; server-side proxy routes; secret manager per environment; structured log redaction | Secret scanning in CI; anomaly alerts on API keys | CI secret-scan gate; log redaction unit tests |
| **T-12** | **Data exfiltration & Denial of Service** (bulk scraping, AI token exhaustion, expensive report floods) | High | Medium | Cursor pagination caps, per-tenant/IP rate limits, `SubscriptionOS` AI quota enforcement, query timeouts (`statement_timeout`) | Rate-limit 429 metrics, slow-query alerts, AI quota alerts | Quota exhaustion tests; pagination bound & timeout tests |
| **T-13** | **Backup & recovery failures** (corrupt backups, untested restores, cross-environment restore leaks) | Critical | Low–Med | Encrypted automated PostgreSQL backups + WAL archiving to isolated R2 bucket, regular automated restore drills into isolated sandbox | Failed backup job alerts; missed restore-drill SLA alerts | Scheduled automated restore & ledger-checksum verification test |

---

## 2. Explicit Security Boundaries Summary

- **Browser / Mobile Clients:** Untrusted execution environments. Never store long-lived admin secrets, DB credentials, or `GEMINI_API_KEY`.
- **Firebase Auth:** Identity assertion only; compromised or custom-modified client tokens cannot escalate tenant/branch permissions because `AccessOS` + PostgreSQL RLS remain authoritative.
- **Database Connections:** Runtime pool uses `pasal_app_runtime` with `NO BYPASSRLS` and transaction-local `SET LOCAL`.
