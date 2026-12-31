# Double-Entry Accounting Invariants & Precision Specification

**Document Status:** Wave 0B Architecture Acceptance  
**Owner-Approved Constraint:** [ADR-005: Core Double-Entry Accounting](./adrs/ADR-005-double-entry-accounting.md)  
**Related Documents:** [Accounting Architecture](./accounting-architecture.md), [Database Design](./database-design.md), [Open Decisions](./open-decisions.md)

---

## 1. Numeric Precision Classification (Seven Distinct Domains)

Wave 0A generalized `NUMERIC(18,4)` for money. Wave 0B establishes **seven explicit precision tiers** so high-volume recipe costing, fractional tax math, and currency settlement never accumulate drift or rounding errors:

| # | Numeric Category | Storage Type | Settlement / Display Scale | Rationale |
|---|---|---|---|---|
| **1** | **Transactional & Settlement Money** (`invoices`, `payments`, `refunds`, `cash_shifts`) | `NUMERIC(18,4)` | Currency minor-unit scale (`NPR` = **2 decimals**, `JPY` = 0, `BHD` = 3) | Stores exact settled amounts in currency minor units (`0.01 NPR` = 1 paisa) while retaining schema headroom |
| **2** | **Unit Prices** (`catalog.product_variants.base_price`, `branch_prices`, `order_lines.unit_price`) | `NUMERIC(18,6)` (or `NUMERIC(18,4)` for integer-unit retail) | Input/catalog scale up to 4–6 decimals | Prevents rounding loss when multiplying fractional quantities (e.g., `0.350 kg` by price/kg) |
| **3** | **Tax Intermediate Calculations** | Computed at `NUMERIC(18,6)`+ in memory/SQL | Rounded to currency minor-unit scale at defined boundary (`OD-FIN-07`) | Ensures 13% VAT + service charge arithmetic matches statutory rounding rules |
| **4** | **Quantities & Recipe Yields** (`order_lines.qty`, `recipe_ingredients.qty`, `batches.qty_remaining`) | `NUMERIC(18,6)` | 3–6 decimal places per UOM (`g`, `kg`, `ml`, `L`, `pcs`) | Supports small spice/herb deductions without zeroing out |
| **5** | **Inventory Valuation Unit Cost** (`inventory.batches.unit_cost`, `inventory.movements.unit_cost`) | `NUMERIC(18,6)` unit cost; `NUMERIC(18,4)` extended `total_cost` | 6 decimals unit cost; 2 decimals base-currency extended value | Eliminates weighted-average drift when consuming 100s of small portions from bulk stock |
| **6** | **Exchange Rates** (`finance.journal_lines.exchange_rate`) | `NUMERIC(18,8)` | 6–8 significant decimals | Snapshots exact conversion rate at transaction time for future multi-currency |
| **7** | **Accounting Ledger & Reporting** (`finance.journal_lines.debit/credit`, `base_debit/base_credit`, Trial Balance, P&L, Balance Sheet) | `NUMERIC(18,4)` | Rounded strictly to tenant base currency minor-unit precision (`2` decimals for `NPR`) | Every `POSTED` journal balances to the exact paisa (`0.01`) in `base_currency` (`NPR`) |

---

## 2. Rounding Policy, Tax Order & Rounding Variance

- **Rounding Mode:** Default engineering proposal is `HALF_UP` (standard commercial rounding) to currency minor units (`0.01` for `NPR`), **pending Nepal Chartered Accountant sign-off (`OD-FIN-07`)** vs. `HALF_EVEN` (banker's rounding).
- **Rounding Location (`OD-FIN-07`):** Line-level tax rounding vs. invoice-level tax rounding produces minor-unit (1–2 paisa) differences on multi-line bills. Until Nepal CA sign-off (`OD-FIN-01` / `OD-FIN-07`), the schema supports storing `tax_amount` per line and invoice totals, and **any minor-unit rounding residual on automated journal generation posts deterministically to a dedicated `Rounding Variance` (`EXPENSE`/`REVENUE`) GL account** so `SUM(base_debit) == SUM(base_credit)` holds unconditionally.
- **Tax Calculation Order (`OD-FIN-01`):** For Nepal restaurants charging optional service charge + 13% VAT, `tenant.tax_profiles` models whether VAT applies to `(subtotal - discount + service_charge)` or `(subtotal - discount)`. Exact Nepal statutory default requires CA review (`OD-FIN-01`).

---

## 3. Foreign Currency & Rate Snapshots

- **NPR Default:** Release 1 defaults to `NPR` (`currency = 'NPR'`, `exchange_rate = 1.00000000`).
- **Multi-Currency Readiness:** Foreign-currency documents (e.g., USD supplier invoice or tourist card settlement) store transaction `currency`, snapshot `exchange_rate`, transaction `debit/credit`, and converted `base_debit/base_credit` (`NPR`). Exchange gain/loss on settlement clears against a `Foreign Exchange Gain/Loss` GL account.

---

## 4. Core Double-Entry & Concurrency Invariants

| Invariant | Enforcement Layer | Mechanism |
|---|---|---|
| **Balanced Journals** | `FinanceOS` + PostgreSQL Trigger | `DEFERRABLE INITIALLY DEFERRED` constraint trigger verifies `SUM(base_debit) = SUM(base_credit)` and `SUM(debit) = SUM(credit)` per currency when `status = 'POSTED'` at transaction `COMMIT`. |
| **Posting Atomicity** | Single ACID TX | Operational document (`invoice`, `payment`, `refund`, `grn`, `wastage`, `payroll_run`) and its `finance.journal_entries` + `journal_lines` commit in one PostgreSQL transaction (or idempotent outbox-to-inbox transaction where async). |
| **Immutable Posted Journals** | PostgreSQL `REVOKE` + Trigger | `pasal_app_runtime` has `UPDATE`/`DELETE` revoked on posted entries; trigger blocks changes to `POSTED` rows (allowing only controlled `status -> 'REVERSED'` metadata via reversal function). |
| **Reversal-Only Corrections** | `FinanceOS.reverseJournal` | Generates an equal-and-opposite entry (`reversed_entry_id`) in an `OPEN` accounting period; original entry remains permanently visible. |
| **Period Locking & Concurrency** | Row Lock + Trigger | `ClosePeriod` acquires `SELECT ... FOR UPDATE` on `finance.accounting_periods` before setting `CLOSED`; posting checks period status with `FOR SHARE` (or serialized trigger check) so concurrent transactions cannot slip a posting into a closing period. |
| **Idempotent Operational Posting** | Unique Constraint | `UNIQUE(tenant_id, idempotency_key)` on `finance.journal_entries` guarantees duplicate events/retries never create duplicate journals. |

---

## 5. Subledger & Operational Accounting Rules

1. **Cash Register Reconciliation:** Only one `OPEN` shift per register (`UNIQUE(tenant_id, register_id) WHERE status = 'OPEN'`). Closing locks the shift (`FOR UPDATE`), computes `expected_closing = opening_float + cash_sales - cash_refunds + pay_ins - pay_outs - drops`, and posts any non-zero `variance` to `Cash Over/Short`.
2. **Inventory Valuation & COGS:** `InventoryOS` tracks batch costs (`FIFO` / `FEFO` or `Weighted Average` per `OD-FIN-04`). Recipe sale deductions and wastage log exact `total_cost = ROUND(qty * unit_cost, currency_scale)` and post `Dr COGS / Wastage` / `Cr Inventory Asset`.
3. **Supplier Invoice Posting:** Approved `procurement.supplier_invoices` posts `Dr Inventory / GRN Clearing + Input VAT (if eligible per CA)` / `Cr Accounts Payable`, linking `journal_entry_id`.
4. **Payroll Posting:** Finalized `people.payroll_runs` locks period attendance/paylines and posts `Dr Payroll Expense` / `Cr Payroll Payable + Tax/SSF Withholdings`.
5. **Refund & Credit-Note Accounting:** Approved `sales.refunds` (and `sales.credit_notes` if required by `OD-FIN-02`) reverses revenue and VAT proportionally and credits Cash/PSP Clearing, blocked if `SUM(refunds) > settled_amount`.
6. **Platform vs. Tenant Separation:** Pasal SaaS billing (`platform.saas_invoices`, `platform.platform_ledger_entries`, `platform.platform_ledger_lines`) never intersects `finance.*`.

---

## 6. Nepal Professional Review & Compliance Disclaimer

> **Non-Certification Notice:** Pasal **does not** claim Nepal IRD CBMS / electronic billing certification or statutory tax compliance in Wave 0B. All Nepal-specific statutory rules (`OD-FIN-01` through `OD-FIN-07`) require written sign-off from a Nepal Chartered Accountant / legal counsel prior to production release.
