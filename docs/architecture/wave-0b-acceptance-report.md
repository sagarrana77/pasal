# Wave 0B Architecture Acceptance Report

**Document Status:** Wave 0B Final Acceptance Record  
**Repository & Branch:** Local Git repository initialized in Wave 0B (`main` baseline preserved; review & repairs on `wave-0b/architecture-acceptance`; no remote configured)  
**Starting Baseline Commit (`main`):** `ea545cb` (*chore(baseline): preserve starter template and Wave 0A architecture foundation*)  
**Reviewer Model Note:** No external independent review agents or human reviewers participated in this session; verification was executed via separate focused review passes and automated structural validation (`scripts/validate-architecture-docs.py`).

---

## 1. Review Scope & Coverage

All **31** Wave 0A documents in `docs/architecture/` and `docs/architecture/adrs/` were read and audited directly, alongside the preserved Vite/React/TypeScript starter baseline (`11` pre-existing root/src files). Six new Wave 0B governance artifacts were added:
- `docs/architecture/domain-ownership-matrix.md`
- `docs/architecture/architecture-dependency-rules.md`
- `docs/architecture/security-review.md`
- `docs/architecture/accounting-invariants.md`
- `docs/architecture/offline-operation-matrix.md`
- `docs/architecture/wave-0b-acceptance-report.md` (this report)
- Plus repeatable zero-dependency validator: `scripts/validate-architecture-docs.py`

---

## 2. Findings, Severity & Completed Repairs

| ID | Severity | Original Problem | Correction Implemented | Affected Documents | Classification |
|---|---|---|---|---|---|
| **F-01** | **CRITICAL** | `tenant-isolation.md` showed only a `RESTRICTIVE` RLS policy with zero `PERMISSIVE` policies, which in PostgreSQL denies 100% of queries including valid same-tenant access. | Replaced with explicit **Permissive + Restrictive** dual-policy pattern, added 5-role grant matrix, `security_invoker = true` view rule, `SECURITY DEFINER` constraints, and positive/negative test matrix. | `tenant-isolation.md`, `security-review.md`, `migration-plan.md` | Technical Clarification / Security Fix |
| **F-02** | **CRITICAL** | `pasal_platform_runtime`, `pasal_worker_relay`, and `pasal_app_runtime` lacked explicit per-schema/table access separation across `platform.*`, `tenant.tenants`, and `messaging.outbox_events`. | Documented exact per-role grant and RLS boundaries across all 5 PostgreSQL roles (`pasal_migrator`, `pasal_app_runtime`, `pasal_worker_relay`, `pasal_platform_runtime`, `pasal_readonly_bi`). | `tenant-isolation.md`, `security-review.md` | Technical Clarification / Security Fix |
| **F-03** | **HIGH** | Universal `NUMERIC(18,4)` money assumption omitted precision differences across unit prices, tax intermediates, inventory unit costs, exchange rates, rounding policy, and concurrent period closure locks. | Defined 7 distinct numeric precision tiers, currency-minor-unit rounding (`NPR` = 2 decimals), `Rounding Variance` GL handling, `SELECT ... FOR UPDATE` period-close locking, and CA review items. | `database-design.md`, `system-overview.md`, `accounting-architecture.md`, `accounting-invariants.md`, `open-decisions.md` | Technical Clarification + CA Review Items (`OD-FIN-01`..`07`) |
| **F-04** | **HIGH** | Offline payment status terminology varied (`PENDING_SYNC`, `CONFIRMED`, `PROVISIONAL`, `PROVISIONAL_CASH_RECEIPT`) across docs and DB schema. | Standardized canonical 5-stage lifecycle (`LOCAL_QUEUED` → `PROVISIONAL_OFFLINE` → `SERVER_CONFIRMED` → `SETTLED` → `POSTED`) and explicit app operation matrix. | `database-design.md`, `offline-sync.md`, `offline-operation-matrix.md`, `system-overview.md` | Technical Clarification |
| **F-05** | **HIGH** | `offline-sync.md` cited `24 hours` for offline AuthZ TTL in normative-looking text despite `OD-TEC-05` being an unresolved owner decision. | Removed hardcoded `24 hours` example from normative text and bound TTL configuration strictly to unresolved `OD-TEC-05`. | `offline-sync.md`, `offline-operation-matrix.md`, `open-decisions.md` | Owner Decision Preservation |
| **F-06** | **HIGH** | Migration phase ordering bugs: `M01` listed `platform.platform_users` before `identity.users`; `M09` (`procurement.purchase_orders.source_proposal_id`) referenced `M11` (`intelligence.ai_proposals`); `application-architecture.md` referenced nonexistent `integration.outbox`. | Reordered `M01` creation sequence, deferred cross-phase `source_proposal_id` FK to `M11`, fixed `messaging.outbox_events` reference, and reconciled 82 logical tables + 10 Wave 0C physical child tables. | `migration-plan.md`, `application-architecture.md`, `database-design.md` | Technical Defect Repair |
| **F-07** | **HIGH** | Domain ownership overlaps (`TenantOS` vs `BusinessOS`, `IdentityOS` vs `AccessOS`, `PlatformOS` vs `SubscriptionOS`, `FinanceOS` vs platform ledger, `IntelligenceOS` vs `ChefAI`/`BusinessBrain`, `IntegrationOS` vs `NotificationOS`) and optimistic lock table typos (`stock_items`, `pos_devices`). | Resolved all 6 overlaps explicitly, fixed table names (`inventory.batches`, `identity.devices`), and authored 19-domain ownership matrix + acyclic dependency rules. | `domain-boundaries.md`, `domain-ownership-matrix.md`, `architecture-dependency-rules.md`, `database-design.md` | Technical Clarification |
| **F-08** | **MEDIUM** | AI execution boundary wording needed explicit separation of model generation vs. trusted server draft storage vs. human approval vs. deterministic execution; WhatsApp-assisted payment & accessibility details needed explicit coverage. | Documented 4-stage AI boundary, provider failure degradation, privacy minimization, non-authoritative WhatsApp payment link boundary, `prefers-reduced-motion`, and fixed 3-column table mismatch in `accounting-architecture.md`. | `ai-governance.md`, `product-scope.md`, `event-architecture.md`, `application-architecture.md`, `accounting-architecture.md` | Technical Clarification |

---

## 3. Owner-Approved & Proposed ADR Integrity

- **Approved (Owner-Fixed) — Unchanged:** `ADR-001` (PostgreSQL), `ADR-002` (Hybrid Hosting), `ADR-003` (Shared DB + Strict RLS), `ADR-004` (Four Separate Native Android Apps), `ADR-005` (Double-Entry Core Accounting).
- **Proposed (Pending Owner Approval) — Unchanged Status:** `ADR-006` (Modular Monolith), `ADR-007` (REST + OpenAPI 3.1), `ADR-008` (Transactional Outbox/Inbox), `ADR-009` (Offline-First Room + WorkManager), `ADR-010` (Provider-Neutral Gemini Adapter).

---

## 4. Validation Executed & Honest Limitations

### Executed Checks
- `python3 scripts/validate-architecture-docs.py` — validates all 37 Markdown files, table column parity, relative links & heading anchors, all 12 Mermaid diagrams individually, 19 OS domains, 14 schemas, 82 logical + 10 child tables, ADR status labels, placeholders, and secret patterns.
- `git diff --name-only main` & SHA-256 verification of all 11 starter root/`src` files confirming zero accidental code/config modifications.

### Tests & Tools Not Run (With Reasons)
- **Live PostgreSQL / RLS / Trigger Execution Tests:** **NOT RUN** — Wave 0B is strictly documentation-only; database provisioning and SQL execution are prohibited.
- **External `markdownlint` / Mermaid CLI (`mmdc`) Renderers:** **NOT RUN** — binaries are not installed in the container environment; substituted with structural Python validation across every table and diagram.
- **Application Build (`vite build`) / Android Gradle Build:** **NOT RUN** — no application code was written or modified in Wave 0B.
- **Independent External Subagent Review:** **NOT RUN** — no external subagent tool is available in this environment; separate focused security, accounting, offline, AI, and domain audit passes were performed directly.

---

## 5. Open Decisions & Professional Review Requirements

- **Pending Owner Decisions:** `ADR-006`..`ADR-010` plus `OD-TEC-01`..`OD-TEC-08` (backend runtime, hosting provider, Nepal PSP order, SQLCipher Room encryption, offline AuthZ TTL `OD-TEC-05`, Devanagari thermal print method, SLOs/RPO/RTO, WhatsApp adapter) in [Open Decisions](./open-decisions.md).
- **Pending Nepal CA / Legal Review:** `OD-FIN-01`..`OD-FIN-07` (13% VAT + service charge calculation order, credit note vs. void rules, IRD CBMS non-certification scope confirmation, FIFO vs. weighted average default, BS fiscal calendar table, statutory retention years, tax rounding level & rounding variance).

---

## 6. Remaining Blockers & Acceptance Recommendation

- **Blockers Before Wave 0C Implementation:**
  1. Product Owner sign-off on `ADR-006`..`ADR-010` and `OD-TEC-01`..`OD-TEC-08` (specifically `OD-TEC-01` backend language and `OD-TEC-05` offline AuthZ TTL).
  2. Nepal Chartered Accountant sign-off on `OD-FIN-01`..`OD-FIN-07` prior to finalizing DDL defaults and tax/invoice engines.
  3. Execution of live PostgreSQL RLS + trigger verification suite in Wave 0C.
- **Recommendation:** **CONDITIONALLY ACCEPTED** — All Wave 0A architectural, RLS, accounting, offline, AI, and migration-ordering defects have been repaired and internally validated across all 37 architecture documents, ready for Wave 0C implementation once the listed owner approvals and Nepal CA reviews are resolved.
