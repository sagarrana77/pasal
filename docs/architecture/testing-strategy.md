# Testing & Release Verification Strategy

**Document Status:** Wave 0A Architecture Foundation  
**Related Documents:** [Threat Model](./threat-model.md), [Tenant Isolation](./tenant-isolation.md), [Accounting Architecture](./accounting-architecture.md), [Offline Sync](./offline-sync.md)

---

## 1. Layered Verification Pyramid

Pasal rejects "coverage percentage only" release gating. Every build of Wave 0B+ must satisfy a layered test pyramid anchored by **financial, isolation, offline, and AI safety invariants**:

| Layer | Scope & Tooling (Wave 0B+) | Execution Cadence |
|---|---|---|
| **1. Unit Tests** | Pure domain math (tax, discounts, recipe yields, double-entry balance builder, state machines) | Every PR & local commit |
| **2. API Integration Tests** | Supertest/HTTP against OpenAPI contract validators + real PostgreSQL container | Every PR |
| **3. Database & Migration Tests** | Fresh migrate up, seed, rollback/forward-fix check, trigger/constraint assertions | Every PR modifying migrations |
| **4. RLS & Tenant Isolation Suite** | Dedicated negative cross-tenant tests using `pasal_app_runtime` role (`NO BYPASSRLS`) | Every PR (blocking gate) |
| **5. Accounting Invariant Suite** | Unbalanced journals, closed periods, immutability triggers, reversal chains, cash shift variance | Every PR touching `finance`/`sales`/`inventory`/`procurement`/`people` |
| **6. Inventory Consistency Suite** | Batch FEFO/FIFO depletion, concurrent reservation races, duplicate movement keys | Every PR touching `inventory`/`kitchen`/`procurement` |
| **7. Offline Sync & Concurrency Suite** | Room + WorkManager replay, network partition simulation, revoked device, conflict states | Every Android & Sync PR |
| **8. Realtime & Outbox Suite** | Outbox same-TX commit, duplicate inbox delivery, DLQ retry, WebSocket signal fallback | Every PR touching `messaging` |
| **9. AI Safety & Permission Suite** | Prompt injection harness, expired-batch rejection, branch-scope restriction, quota enforcement | Every PR touching `intelligence` |
| **10. Android UI & Web E2E** | Compose UI tests (POS/Waiter/KDS/Owner) + Playwright Web E2E (Business/Platform/Guest QR) | Main merge & release candidate |
| **11. Accessibility & i18n Suite** | Axe/WCAG AA checks, TalkBack target sizes, English (`en`) & Nepali (`ne`) Devanagari rendering & thermal receipt layout | Release candidate |
| **12. Performance & Recovery Drills** | Peak-lunch load simulation, PostgreSQL backup restore + ledger-sum integrity check | Pre-release / scheduled cadence |

---

## 2. Mandatory Critical Test Scenarios (20 Required Invariants)

Release candidates **cannot promote** unless all 20 critical scenarios pass automatically:

| # | Critical Scenario | Expected Verified Outcome |
|---|---|---|
| **1** | **Cross-tenant access is denied** | Tenant A token + forged `X-Tenant-Id: B` fails `AccessOS`; direct DB query as `pasal_app_runtime` with `app.current_tenant_id = A` returns 0 rows for Tenant B and rejects writes via RLS. |
| **2** | **Unauthorized cashier refund is denied** | Cashier without `pos.refund.execute` (or missing manager approval) receives `403`/`409`; no refund row or reversal journal is written. |
| **3** | **Duplicate order submission does not create duplicate orders** | Repeating `POST /orders` or `/sync/push` with identical `operation_id` / `Idempotency-Key` returns existing order once; no duplicate KOT or stock deduction. |
| **4** | **Duplicate webhook delivery does not duplicate financial effects** | Replaying the same PSP payment webhook (`external_event_id`) is deduplicated by `messaging.webhook_deliveries`; payment and journal post once. |
| **5** | **Unbalanced journals cannot post** | Attempting to commit a `POSTED` journal where `SUM(debit) <> SUM(credit)` fails `FinanceOS` validation and PostgreSQL deferred constraint trigger. |
| **6** | **Posted journals cannot be silently edited** | Direct `UPDATE` or `DELETE` on `POSTED` `finance.journal_entries` / `journal_lines` is rejected by PostgreSQL permissions & immutability trigger. |
| **7** | **Duplicate inventory movement is prevented** | Re-submitting an inventory receipt or deduction with the same `idempotency_key` rejects/deduplicates cleanly; `batches.qty_remaining` changes once. |
| **8** | **Offline operations reconcile safely after reconnecting** | Offline Room-queued orders sync via WorkManager in causal order, transition from `PENDING_SYNC` to `CONFIRMED`, and surface conflicts without LWW overwrite. |
| **9** | **Expired or unsafe ingredients cannot be recommended** | `ChefAI` given batches marked `EXPIRED`, `HOLD`, or `RECALLED` excludes them from recipe proposals; output validator blocks any unsafe ingredient injection. |
| **10** | **AI cannot query unauthorized branches** | Branch-A-only manager invoking `BusinessBrain` or `ChefAI` for Branch B is blocked by `AccessOS`; context builder never loads Branch B rows. |
| **11** | **Concurrent devices cannot silently corrupt final stock** | Parallel checkouts competing for the last units of a batch serialize cleanly (`FOR UPDATE` / optimistic `version`); total depleted never exceeds `qty_remaining >= 0`. |
| **12** | **Revoked devices cannot continue privileged synchronization** | Device marked `REVOKED` in `identity.devices` gets `403 DEVICE_REVOKED` on next `/sync/push` or `/pull`, and client clears sensitive local state. |
| **13** | **Duplicate outbox delivery cannot repeat an action** | Re-delivering the same `outbox_events.id` to a consumer is absorbed by `messaging.inbox_messages` unique constraint with zero duplicate side effects. |
| **14** | **Backup restoration can be verified** | Automated restore of PostgreSQL snapshot + WAL to clean test instance passes schema checks, RLS verification, and `SUM(debit) == SUM(credit)` across all tenants. |
| **15** | **Nepali receipts render correctly** | Thermal ESC/POS and PDF receipts render Devanagari (`ne`) item names, branch address, totals, and NPR formatting without mojibake or clipping. |
| **16** | **Unauthorized guest sessions cannot access other tables** | Guest session token bound to Table 1 attempting to read or order for Table 2 receives `403 TABLE_SCOPE_DENIED`. |
| **17** | **Self-approval is blocked where maker/checker is required** | User submitting an `approval_request` attempting to approve their own request is rejected by `AccessOS` and PostgreSQL `CHECK (checker_user_id <> maker_user_id)`. |
| **18** | **Closed accounting periods reject new postings** | Posting a journal dated inside a `CLOSED` accounting period fails with `409 ACCOUNTING_PERIOD_CLOSED` at both service and DB trigger levels. |
| **19** | **AI quota enforcement works** | Tenant reaching plan AI usage cap receives `429 AI_QUOTA_EXCEEDED` before any external LLM provider call is made. |
| **20** | **Stale API clients fail safely** | Outdated Android client below minimum supported contract version receives `426 CLIENT_VERSION_UNSUPPORTED` with clean UI prompt rather than partial writes. |

---

## 3. Risk-Based Release Gates

A release to **Staging** or **Production** is blocked automatically if any of the following occur:
1. Any of the 20 mandatory invariant scenarios fails.
2. Any migration lacks a verified forward-fix/rollback test on production-like anonymized data.
3. Static analysis, OpenAPI contract drift check, or secret scan reports critical/high findings.
4. Any `OPEN` critical/high item in the [Threat Model](./threat-model.md) or [Security Review](./security-review.md) lacks implemented mitigation and test proof.
5. Any accounting invariant in [Accounting Invariants](./accounting-invariants.md) or offline boundary in [Offline Operation Matrix](./offline-operation-matrix.md) fails verification.

---

## 4. Static Architecture Documentation Validator & Explicit Limitations

Before Wave 0C implementation begins, deterministic repository hygiene is verified via:
- `python3 scripts/validate-architecture-docs.py` — validates Markdown structure, fenced-code parity, table column parity, relative links & heading anchors, individual Mermaid diagram regex syntax, all 19 OS domains, all 14 schemas + `schema.table` references, ADR-001..010 `Approved (Owner-Fixed)` vs `Proposed (Pending Owner Approval)` markers, all 5 DB roles & 4 RLS classes (`Class A`–`Class D`), individual policy/grant coverage for all 11 Class B tables, SQL `PERMISSIVE`/`RESTRICTIVE` role-composition alignment (preventing orphaned restrictive targets on Class C/D tables), absence of prohibited `row_security = off` bypass claims, Pattern A–D migrator consistency (`Pattern C` deferred + `pg_policies` cleanup), the 5 precision dimensions, `OD-FIN-*`/`OD-TEC-*` open-decision cross-references, 30-case verification matrix completeness, and placeholder/secret patterns.
- `python3 -m unittest scripts/test-validate-architecture-docs.py -v` — executes negative-fixture tests proving each failure mode fails deterministically.

> **Validator Scope Limitations & Non-Guarantees:** The static validator is a deterministic text/structure hygiene gate only. It **does not** replace:
> - Real PostgreSQL 16+ execution of DDL, `FORCE ROW LEVEL SECURITY` policies, `REVOKE`/`GRANT` matrices, `row_security = off` error semantics, deferred journal triggers, or `pasal_migrator` lock/backfill safety (deferred to the 30 RLS/migration cases and 8 migration tests in [Security Review](./security-review.md) and [Migration Plan](./migration-plan.md)).
> - Full CommonMark AST linting (`markdownlint`) or browser/CLI Mermaid rendering (`mmdc`), when those external CLIs are absent from the build container.
> - Domain/statutory validation by a qualified Nepal Chartered Accountant (`OD-FIN-01`..`OD-FIN-07`).

