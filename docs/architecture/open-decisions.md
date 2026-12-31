# Open Decisions & Owner Review Register

**Document Status:** Wave 0B.1 Architecture Closure  
**Purpose:** Consolidate every decision that requires **Product Owner approval** or **Nepal-based domain/legal/accounting review** before Wave 0C implementation begins.

---

## 1. Proposed Architecture Decisions (Pending Owner Approval)

Unlike [ADR-001](./adrs/ADR-001-postgresql.md) through [ADR-005](./adrs/ADR-005-double-entry-accounting.md) (which are **Owner-Approved Fixed Decisions**), the following five recommendations are **proposals** awaiting explicit Product Owner sign-off:

| ADR | Proposal | Alternatives Evaluated | Decision Needed Before |
|---|---|---|---|
| [ADR-006](./adrs/ADR-006-modular-monolith.md) | **Modular Monolith** initial backend topology | Microservices from day one; serverless functions | Wave 0C repo scaffolding |
| [ADR-007](./adrs/ADR-007-rest-openapi.md) | **REST APIs with OpenAPI 3.1** contracts | GraphQL; gRPC-only | Wave 0C API & Kotlin contract codegen |
| [ADR-008](./adrs/ADR-008-transactional-outbox.md) | **Transactional Outbox & Inbox** in PostgreSQL | Direct Kafka/Redis pub-sub without outbox | Wave 0C messaging & event handlers |
| [ADR-009](./adrs/ADR-009-offline-first-android.md) | **Offline-First Android** via Room + WorkManager | Online-only Android; third-party sync SDK (e.g., PowerSync/Realm) | Wave 0C Android `core-sync` implementation |
| [ADR-010](./adrs/ADR-010-gemini-provider-adapter.md) | **Provider-Neutral Gemini Adapter** in `IntelligenceOS` | Direct Gemini SDK calls scattered in modules | Wave 0C `IntelligenceOS` gateway build |

---

## 2. Nepal Accounting, Tax & Statutory Decisions (Requires Nepal CA / Legal Review)

| ID | Topic | Architectural Impact | Owner / Reviewer |
|---|---|---|---|
| **OD-FIN-01** | **VAT (13%) & Service Charge Interaction** | Exact tax base calculation order and default `tenant.tax_profiles` behavior for VAT-registered vs. PAN-only restaurants | Nepal CA + Product Owner |
| **OD-FIN-02** | **Invoice Void vs. Credit Note Rules** | Whether post-issued invoice cancellations require formal sequential Credit Notes rather than `VOIDED` status | Nepal CA / IRD compliance advisor |
| **OD-FIN-03** | **IRD CBMS / E-Billing Certification Scope** | Confirm Release 1 explicitly excludes IRD CBMS certification claims vs. scheduling formal IRD certification in a later wave | Product Owner + Legal |
| **OD-FIN-04** | **Default Inventory Valuation Method** | Selecting `FIFO` (batch/FEFO aligned) vs. `WEIGHTED_AVG` as the Nepal restaurant default in `InventoryOS` | Nepal CA |
| **OD-FIN-05** | **Bikram Sambat (BS) Fiscal Calendar Table** | Authoritative BS-to-AD calendar mapping table for `finance.fiscal_years` and `accounting_periods` (`Shrawan`–`Ashadh`) | Nepal CA + Engineering |
| **OD-FIN-06** | **Statutory Data Retention Duration** | Exact mandatory retention years (e.g., 6 vs. 7+ years under Nepal tax/company acts) for invoices, journals, and audit logs | Nepal Legal / CA |
| **OD-FIN-07** | **Tax Rounding Mode, Boundary & Variance GL Policy** | Select `HALF_UP` vs. `HALF_EVEN`, line-level vs. invoice-level tax rounding, and whether bounded rounding residuals route into dominant revenue/tax lines or an explicitly approved `Rounding Variance` GL account (auto-posting disabled until approved) | Nepal CA + Product Owner |

---

## 3. Technical & Operational Decisions Deferred to Owner / Wave 0C Gate

| ID | Topic | Candidate Options | Impacted Modules |
|---|---|---|---|
| **OD-TEC-01** | **Backend Language / Runtime Selection** | TypeScript (Node.js/Fastify/Express + Drizzle/Prisma/Knex) vs. Kotlin (Ktor/Spring Boot) for the modular monolith | Backend (`pasal-core-api`), OpenAPI tooling |
| **OD-TEC-02** | **Production Hosting Provider** | Fly.io / Railway / Hetzner / AWS / GCP Cloud Run + managed PostgreSQL + Cloudflare R2 | `Deployment Environments`, Terraform/IaC |
| **OD-TEC-03** | **Nepal Payment Gateway Priority Order** | Fonepay QR, eSewa, Khalti, ConnectIPS integration sequence and settlement webhook specs | `IntegrationOS`, `POSOS` |
| **OD-TEC-04** | **Room Database Encryption (SQLCipher)** | Whether `POS`/`Waiter` local Room DBs require SQLCipher key wrapping via Android Keystore in Release 1 | `core-sync`, `core-security` |
| **OD-TEC-05** | **Offline AuthZ Grace Window Duration** | Configurable TTL before offline POS/Waiter locks privileged offline actions (remains unapproved; example candidates e.g. `12h` vs. `24h`) | `TenantOS`, `Offline Sync` |
| **OD-TEC-06** | **Nepali Thermal Printing Method** | ESC/POS UTF-8 codepage support vs. rasterized bitmap rendering for crisp Devanagari on low-cost Nepal printers | `core-printing` (Android) |
| **OD-TEC-07** | **Target SLOs & RPO/RTO Approval** | Confirm 99.9% POS API availability and `<= 5m` RPO / `<= 60m` RTO cost/ops trade-off | `Observability and Recovery` |
| **OD-TEC-08** | **WhatsApp-Assisted Payment Adapter** | Select replaceable WhatsApp delivery/link provider (or manual deep-link share without paid BSP) while keeping PSP webhook settlement authoritative | `NotificationOS`, `IntegrationOS`, `POSOS` |
