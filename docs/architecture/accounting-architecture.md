# Accounting Architecture (Double-Entry Core)

**Document Status:** Wave 0B.1 Architecture Closure  
**Owner-Approved Constraint:** [ADR-005: Double-Entry Accounting from the Core](./adrs/ADR-005-double-entry-accounting.md)  
**Related Documents:** [Accounting Invariants](./accounting-invariants.md), [Database Design](./database-design.md), [Domain Boundaries](./domain-boundaries.md), [Open Decisions](./open-decisions.md)

---

## 1. Architectural Mandate

Per [ADR-005](./adrs/ADR-005-double-entry-accounting.md), **FinanceOS** implements full double-entry accounting at the core of Pasal—never bolted on as an export-only afterthought. Every operational transaction with financial impact deterministically generates balanced ledger entries inside PostgreSQL.

---

## 2. Strict Separation: Platform SaaS Books vs. Tenant Restaurant Books

| Dimension | Pasal Platform Books (`platform.*`) | Tenant Restaurant Books (`finance.*`) |
|---|---|---|
| **Legal Entity** | Pasal SaaS company | Individual restaurant tenant |
| **Events Recorded** | SaaS subscriptions, usage overages, SaaS invoices, SaaS receipts | Restaurant sales, COGS, wastage, supplier bills, cash shifts, payroll, expenses, VAT/service charge |
| **Tables** | `platform.saas_invoices`, `platform.platform_ledger_entries`, `platform.platform_ledger_lines` | `finance.accounts`, `finance.journal_entries`, `finance.journal_lines` |
| **Access** | `PlatformOS` finance/admin roles only | Tenant `OWNER` / `ACCOUNTANT` roles only (RLS isolated) |
| **Rule** | **Zero commingling:** SaaS fee is Pasal Platform AR/Revenue | **Zero commingling:** SaaS fee (if recorded) is tenant Expense/AP, never shared rows |

---

## 3. Core Accounting Data Model & Invariants

### 3.1 Chart of Accounts (`finance.accounts`)
Seeded per tenant during onboarding from a customizable Nepal restaurant template across five standard root types:
- `ASSET` (Cash in Drawer, Bank/QR Clearing, Accounts Receivable, Inventory Asset, Prepaid, Fixed Assets, Accumulated Depreciation Contra)
- `LIABILITY` (Accounts Payable, VAT Payable, Service Charge Payable, Staff Tips Payable, Payroll Payable, Unearned/Advance Deposits)
- `EQUITY` (Owner Capital, Retained Earnings, Current Year Earnings)
- `REVENUE` (Food Sales, Beverage Sales, Takeaway/Delivery Sales, Discounts Contra-Revenue, Sales Returns/Refunds Contra)
- `EXPENSE` (Cost of Goods Sold — Food/Beverage, Inventory Wastage & Shrinkage, Staff Payroll, Rent/Utilities, Depreciation Expense, Payment Gateway Fees)

### 3.2 Fiscal Years & Accounting Periods (`finance.fiscal_years`, `finance.accounting_periods`)
- Tenants configure fiscal years (defaulting to Nepal's **Shrawan 1 – Ashadh End** Bikram Sambat cycle mapped to UTC/Gregorian date ranges).
- Period lifecycle: `OPEN` → `SOFT_CLOSED` (restricted to accountant adjustment role) → `CLOSED`.
- **Closed Period Invariant:** Database constraint/trigger rejects any new `POSTED` journal entry whose `entry_date` falls in a `CLOSED` period. Adjustments to prior closed periods must post into the current `OPEN` period or follow a formal, maker/checker-approved, audited period-reopen workflow.

### 3.3 Balanced Journal, Precision & Concurrency Invariants
1. **Zero-Sum Balance:** For every `POSTED` `journal_entry`, `SUM(base_debit) == SUM(base_credit)` (and `SUM(debit) == SUM(credit)` per transaction currency) with `SUM(base_debit) > 0`, enforced both in `FinanceOS` domain logic and via a PostgreSQL `DEFERRABLE INITIALLY DEFERRED` constraint trigger on `finance.journal_lines`/`finance.journal_entries`.
2. **Five-Dimension Precision & Currency Quantum Discipline:** Storage, Calculation, Currency Quantum (ISO-4217 minor units, defaulting to `NPR` = `2` decimals without hardcoding NPR-only behavior), Posting, and Display scales are reconciled across all 16 monetary/quantity/cost/FX field classes in [Accounting Invariants](./accounting-invariants.md). Rounding mode, rounding boundary, and any GL rounding-variance handling remain unresolved under `OD-FIN-07`.
3. **Concurrent Posting Safety:** Period closure acquires an explicit `SELECT ... FOR UPDATE` lock on the target `finance.accounting_periods` row, while every posting path acquires `SELECT ... FOR SHARE` on the target period row inside the posting transaction/trigger so concurrent postings cannot race into a closing period. Cash register shifts enforce a partial unique open-shift constraint and `FOR UPDATE` locking on reconciliation.
4. **Immutability:** Once `status = 'POSTED'`, `journal_entries` and `journal_lines` **cannot** be updated or deleted (`REVOKE UPDATE, DELETE` + immutability trigger).
5. **Corrections via Reversal Only:** Mistakes on posted journals are corrected by creating a new reversing entry (`reversed_entry_id` pointing to original) plus a corrected entry, preserving complete audit lineage.
6. **Source Traceability & Idempotency:** Every automated journal carries `(source_domain, source_type, source_id)` and `UNIQUE(tenant_id, idempotency_key)` so retries or duplicate outbox deliveries never double-post.

---

## 4. Automated Operational Posting Matrix

| Source Domain & Event | Debit Accounts | Credit Accounts | Notes |
|---|---|---|---|
| **POSOS: Invoice Issued (Dine-in/Credit)** | `AR / Customer Clearing` | `Sales Revenue`, `Service Charge Payable`, `VAT Payable` | Net of trade discounts (or gross + contra discount) |
| **POSOS: Payment Settled (Cash / QR / Card)** | `Cash in Register` or `PSP/Bank Clearing` | `AR / Customer Clearing` (or direct Revenue if cash sale) | Tied to `cash_shift_id` for cash |
| **POSOS: Approved Refund** | `Sales Returns / Refunds`, `VAT Payable` (if applicable) | `Cash in Register` or `PSP Clearing` | Reverses revenue/tax proportionally |
| **InventoryOS: Recipe / Sale Depletion** | `COGS — Food/Beverage` | `Inventory Asset` | Valued via tenant method (FIFO/Weighted Avg) |
| **InventoryOS: Wastage / Negative Stocktake** | `Inventory Wastage / Shrinkage Expense` | `Inventory Asset` | Requires reason code / approval for threshold |
| **ProcurementOS: Supplier Invoice Posted** | `Inventory Asset` (or `GRN Clearing`) + `VAT Receivable/Input` | `Accounts Payable (Supplier)` | Supports 3-way match against GRN |
| **FinanceOS: Cash Shift Variance** | `Cash Over/Short Expense` (shortage) or `Cash in Register` (overage) | `Cash in Register` (shortage) or `Cash Over/Short` (overage) | Recorded at shift reconciliation |
| **PeopleOS: Payroll Run Posted** | `Payroll Expense` | `Payroll Payable`, `Tax/SSF Withholdings Payable` | Links to finalized `payroll_run_id` |
| **FinanceOS: Monthly Depreciation** | `Depreciation Expense` | `Accumulated Depreciation` | Computed from `finance.fixed_assets` |

---

## 5. Cash & Bank Reconciliation, AR/AP, and Statements

- **Cash Register Shifts:** Each physical till tracks opening float, cash sales, cash refunds, pay-ins/pay-outs, expected closing, physical count, and variance (`counted - expected`).
- **Bank & Digital Wallet Clearing:** External QR/card settlements post first to a `PSP Clearing Account` (`ASSET`) and clear to `Bank Account` upon bank/PSP settlement reconciliation, isolating gateway fee deductions cleanly.
- **AR & AP Subledgers:** Customer credit/corporate tabs and supplier invoices reconcile against `AR` and `AP` control accounts via `payment_allocations`.
- **Financial Statements:** Deterministic SQL/domain queries over `POSTED` `journal_lines` produce Trial Balance, Profit & Loss (branch-filterable), Balance Sheet, Cash Flow summary, and Aged AR/AP—all exportable to CSV/PDF (stored in R2 exports if scheduled).

---

## 6. Nepal Regulatory & Professional Accounting Review Required

> **Explicit Compliance Disclaimer:** Pasal **does not** claim Nepal Inland Revenue Department (IRD) CBMS/e-billing certification or statutory tax compliance in Wave 0B / Wave 0B.1. Any future IRD e-billing integration requires formal regulatory audit, certification, and verified evidence.

The following accounting design choices are flagged in [Open Decisions](./open-decisions.md) for sign-off by a **Nepal-qualified Chartered Accountant (CA) / tax advisor** prior to Wave 0C implementation:
1. **VAT & Service Charge Treatment (`OD-FIN-01`):** Exact 13% VAT calculation order relative to optional service charges, non-VAT vs. VAT-registered restaurant regimes, and PAN/VAT threshold rules.
2. **Credit Notes vs. Voided Invoices (`OD-FIN-02`):** Statutory sequence numbering and mandatory credit-note formats for post-issuance refunds/cancellations in Nepal.
3. **Fiscal Year & BS Calendar Mapping (`OD-FIN-05`):** Exact handling of Nepal BS leap/month-length variations (`Shrawan` to `Ashadh`) when closing periods and reporting year-end balances.
4. **Inventory Valuation Policy (`OD-FIN-04`):** Whether FIFO (FEFO batch-linked) or Weighted Average is mandated/preferred as default for Nepal restaurant tax reporting.
5. **Input VAT Recovery & Withholding (TDS):** Supplier invoice input-VAT eligibility and TDS withholding on rent/services/payroll.
6. **Statutory Report Formats:** Exact Trial Balance, Schedule, and Annex formats expected by Nepali auditors.
7. **Tax Rounding Mode, Boundary & Variance GL Policy (`OD-FIN-07`):** Selection of `HALF_UP` vs. `HALF_EVEN`, line-level vs. invoice-level tax rounding, and any GL rounding-variance account rules.
