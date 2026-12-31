# Double-Entry Accounting Invariants & Precision Specification

**Document Status:** Wave 0B.1 Architecture Closure  
**Owner-Approved Constraint:** [ADR-005: Core Double-Entry Accounting](./adrs/ADR-005-double-entry-accounting.md)  
**Related Documents:** [Accounting Architecture](./accounting-architecture.md), [Database Design](./database-design.md), [Open Decisions](./open-decisions.md)

---

## 1. Five Precision Dimensions (Cross-Cutting Standard)

Wave 0A used a generic `NUMERIC(18,4)` shorthand for monetary columns. Wave 0B.1 reconciles every numeric field across PostgreSQL DDL, SQL/domain arithmetic, currency validation, GL posting, and UI rendering across **five explicit precision dimensions**:

| # | Dimension | Definition & Authority | Enforcement Boundary |
|---|---|---|---|
| **1** | **Storage Precision** | Exact PostgreSQL column type & scale (`NUMERIC(18,4)`, `NUMERIC(18,6)`, `NUMERIC(18,8)`, `NUMERIC(7,4)`). | PostgreSQL column definitions in [Database Design](./database-design.md) — fixed scale never uses floating-point (`REAL`/`DOUBLE PRECISION`). |
| **2** | **Calculation Precision** | Intermediate arithmetic scale in Kotlin/TypeScript decimal math or SQL CTEs (`>= 6` fractional digits; `8+` for FX multiplication) prior to boundary rounding. | `POSOS`, `InventoryOS`, and `FinanceOS` domain calculators preserve intermediate precision (`NUMERIC(18,6)`+) until explicit quantization. |
| **3** | **Currency Quantum Precision** | Minor-unit step (`10^-minor_units`) dictated by ISO-4217 currency code (`JPY`/`KRW` = `0`, `NPR`/`INR`/`USD`/`EUR` = `2`, `BHD`/`KWD`/`OMR` = `3`). **Never assumes `NPR` is the only currency.** | Domain validators + DB checks assert `(amount * 10^currency_minor_units)` has zero fractional remainder for every settled monetary document and ledger line. |
| **4** | **Posting Precision** | Quantized ledger value committed to `finance.journal_lines` (`debit`/`credit` in tx currency quantum; `base_debit`/`base_credit` in tenant base currency quantum) and `platform.platform_ledger_lines`. | `FinanceOS` + `DEFERRABLE` PostgreSQL trigger require `SUM(debit) == SUM(credit)` per tx currency and `SUM(base_debit) == SUM(base_credit)` in base currency with zero sub-quantum dust. |
| **5** | **Display Precision** | Locale-aware formatting (`en-NP` / `ne-NP`) for UI, receipts, and reports without altering underlying stored unit costs, yields, or FX rates. | Presentation formatters render monetary totals to currency minor units while showing 3–6 decimals on recipes/unit costs/quantities where operationally needed. |

---

## 2. Sixteen Monetary, Quantity, Cost & FX Field Classes Reconciled

Every monetary, quantity, valuation, rate, and billing field across all 14 schemas maps to one of the **16 reconciled field classes** below:

| # | Field Class | Authoritative Columns | Storage Precision | Calculation Precision | Currency Quantum / Posting Rule |
|---|---|---|---|---|---|
| **1** | **Catalog & Order Unit Prices** | `catalog.product_variants.base_price`, `catalog.branch_prices.price`, `catalog.modifiers.price_delta`, `sales.order_lines.unit_price`, `sales.order_line_modifiers.unit_price_delta` | `NUMERIC(18,6)` | `>= 6` decimals | Supports fractional UOM pricing (e.g., per kg/g/ml) without mid-line truncation; line extension rounds at currency quantum. |
| **2** | **Quantities & UOM Yields** | `sales.order_lines.qty`, `kitchen.recipe_versions.yield_qty`, `kitchen.recipe_ingredients.qty`, `inventory.batches.qty_remaining`, `inventory.movements.qty_delta`, `inventory.reservations.reserved_qty`, `inventory.stocktake_lines.*`, `inventory.wastage_logs.qty`, `procurement.*_lines.qty` | `NUMERIC(18,6)` | `>= 6` decimals | Non-monetary (`N/A` currency quantum); fractional gram/ml deductions never underflow to zero. |
| **3** | **Discounts (Rate & Fixed Amount)** | `sales.discounts.rate` (`PERCENT`), `sales.discounts.amount` (`FIXED` / computed) | `rate NUMERIC(7,4)`; `amount NUMERIC(18,4)` | `>= 6` decimals before rounding | Fixed monetary discounts must conform to transaction currency quantum (`NPR` = `0.01`); percentage discounts round at currency quantum. |
| **4** | **Taxable Bases & Service Charge** | `sales.invoices.subtotal`, `discount_total`, `service_charge_total`, line/invoice taxable base | `NUMERIC(18,4)` (headers); intermediate `NUMERIC(18,6)` | `>= 6` decimals | Document summary fields quantized to transaction currency quantum; tax calculation order (`OD-FIN-01`) remains unresolved pending Nepal CA sign-off. |
| **5** | **Tax Rates & Tax Intermediates** | `tenant.tax_profiles.rate`, `service_charge_rate`, intermediate tax math | `rate NUMERIC(7,4)`; intermediate `NUMERIC(18,6)` | `>= 6` decimals | Never posted unrounded; quantized only at the approved statutory boundary (`OD-FIN-07`). |
| **6** | **Rounded Tax Amounts** | `sales.order_lines.tax_amount`, `sales.invoices.tax_total`, `sales.credit_notes.tax_total`, `procurement.supplier_invoices.tax_total` | `NUMERIC(18,4)` | Derived from `NUMERIC(18,6)` tax math | Quantized to transaction currency quantum at line or invoice boundary per `OD-FIN-07`. |
| **7** | **Order Line, Invoice & Bill Totals** | `sales.order_lines.line_total`, `sales.invoices.grand_total`, `sales.credit_notes.grand_total`, `procurement.supplier_invoices.subtotal/total` | `NUMERIC(18,4)` | `>= 6` decimals on components | Strictly quantized to document ISO-4217 currency minor units; `sales.invoices` immutable once `ISSUED`. |
| **8** | **Payments & Split Allocations** | `sales.payments.amount`, `sales.payment_allocations.allocated_amount` | `NUMERIC(18,4)` | Exact decimal sum | Quantized to payment currency quantum; invariant `SUM(allocated_amount) <= payment.amount` and settled allocation `<= invoice.grand_total`. |
| **9** | **Refunds & Cash Register Movements** | `sales.refunds.amount`, `finance.cash_shifts.opening_float/expected_closing/counted_closing/variance`, `finance.cash_movements.amount` | `NUMERIC(18,4)` | Exact minor-unit reconciliation | Quantized to cash/payment currency quantum; `SUM(refunds) <= settled_amount`. |
| **10** | **Tenant Double-Entry Journal Lines** | `finance.journal_lines.debit`, `credit`, `base_debit`, `base_credit` | `NUMERIC(18,4)` | Derived from quantized posting lines | `debit`/`credit` quantized to `journal_lines.currency`; `base_debit`/`base_credit` quantized to tenant `base_currency` (`NPR` = 2 decimals by default). |
| **11** | **Inventory Unit Costs & Recipe Standard Cost** | `inventory.batches.unit_cost`, `inventory.movements.unit_cost`, `kitchen.recipe_versions.standard_cost`, `procurement.*_lines.unit_cost` | `NUMERIC(18,6)` | `>= 6` decimals (weighted avg / FIFO) | Unit cost stays 6 decimals to eliminate cumulative weighted-average drift across hundreds of small recipe deductions. |
| **12** | **Inventory Extended Valuation** | `inventory.movements.total_cost`, `inventory.stocktake_lines.variance_value`, `procurement.goods_receipt_lines.line_total` | `NUMERIC(18,4)` | `qty * unit_cost` before rounding | Rounded to tenant base currency minor units at movement/stocktake posting so `Inventory Asset` GL ties to valuation subledger. |
| **13** | **Foreign Exchange (FX) Snapshot Rates** | `finance.journal_lines.exchange_rate` (and FX document snapshots) | `NUMERIC(18,8)` | `>= 8` significant decimals | Non-currency scale (`> 0`; `1.00000000` when tx currency equals base currency); converted base lines quantize to base currency quantum. |
| **14** | **Fixed Assets & Depreciation** | `finance.fixed_assets.acquisition_cost`, `salvage_value`, `accumulated_depreciation` | `NUMERIC(18,4)` | Period schedule in `>= 6` decimals | Monthly depreciation entry rounds to base currency quantum; final month absorbs residual down to `salvage_value`. |
| **15** | **People Payroll & Withholdings** | `people.employees.base_salary`, `people.payroll_runs.total_gross/total_net`, `people.payroll_lines.*` | `NUMERIC(18,4)` | `>= 6` decimals on pro-rata / SSF / TDS | Net + withholdings quantized to payroll currency quantum so `Payroll Expense == Payroll Payable + Withholdings`. |
| **16** | **Pasal Platform SaaS Billing & Books** | `platform.plans.base_price`, `platform.saas_invoices.amount/tax`, `platform.platform_ledger_lines.debit/credit` | `NUMERIC(18,4)` | `>= 6` decimals for tax/proration | Quantized to SaaS invoice/platform ledger currency minor units; strictly isolated in `platform.*` (never touches `finance.*`). |

---

## 3. Rounding Policy, Tax Order & Unresolved Controls (`OD-FIN-01`, `OD-FIN-07`)

> **Pending Owner & Nepal CA Decision Notice:** Rounding mode, rounding boundary, and any rounding-variance GL treatment remain **explicitly unresolved (`OD-FIN-07`)**. Engineering **must not** hardcode statutory tax order or silently auto-enable GL rounding postings without written Nepal CA and Product Owner sign-off.

1. **Rounding Mode (`OD-FIN-07` — Unresolved):**
   - Candidate options: `HALF_UP` (commercial rounding, common on retail POS receipts) vs. `HALF_EVEN` (banker's rounding to reduce statistical bias).
   - **Requirement:** `FinanceOS` and `POSOS` must keep rounding mode configurable via `tenant.tax_profiles` / policy configuration once approved, quantized strictly to ISO-4217 currency minor units (`SCALE_OF(currency)` — e.g., `2` for `NPR`, `0` for `JPY`, `3` for `BHD`).
2. **Rounding Location (`OD-FIN-07` — Unresolved):**
   - Candidate options: **line-level rounding** (`ROUND(line_tax, minor_units)` summed across lines) vs. **invoice-level rounding** (`ROUND(SUM(line_tax_unrounded), minor_units)`).
   - Because line-level vs. invoice-level rounding can differ by 1–2 minor units on multi-line invoices, the schema stores `NUMERIC(18,6)` intermediate tax capacity while enforcing that settled `sales.invoices.grand_total` equals the exact sum of settled payment allocations.
3. **Rounding Variance Control (`OD-FIN-07` — Proposed Option Only, Not Auto-Enabled):**
   - **Strict Rule:** Automated journal generation **must never** silently fabricate or auto-post rounding differences to a GL account unless a Chart of Accounts policy and tolerance threshold have been explicitly approved by the Nepal CA and Product Owner (`OD-FIN-07`).
   - **Proposed Candidate Mechanism (Pending Approval):** If the approved statutory design rounds taxes per-invoice while subledgers/COGS/lines accumulate per-line (or converts multi-currency splits with minor-unit remainders), `FinanceOS` can be configured to route bounded sub-threshold differences (e.g., `<= 2` currency minor units) deterministically either into the dominant revenue/tax component or into an explicitly configured `Rounding Variance` GL account; any residual exceeding the approved threshold **hard-fails transaction commit**.
4. **Tax Calculation Order (`OD-FIN-01` — Unresolved):**
   - Whether Nepal 13% VAT applies to `(subtotal - discount + service_charge)` or `(subtotal - discount)`, and non-VAT PAN-only restaurant rules, remain modeled as tenant profile configuration pending Nepal CA sign-off.

---

## 4. Foreign Currency & Multi-Currency Minor Units

- **NPR Default Without Hardcoding NPR-Only Assumptions:** Release 1 defaults new Nepal tenants to `base_currency = 'NPR'` (`2` minor units, `exchange_rate = 1.00000000`), but all monetary validators look up ISO-4217 currency quantum metadata (`minor_units`) rather than hardcoding `2` decimal places.
- **Dual-Amount Ledger Integrity:** Multi-currency journal lines store transaction-currency `debit`/`credit` (quantized to `currency`) alongside snapshot `exchange_rate NUMERIC(18,8)` and converted `base_debit`/`base_credit` (quantized to tenant `base_currency`).
- **Realized FX Gain/Loss:** Settling an open foreign-currency AR/AP balance at a different rate than recognition posts the converted difference explicitly to `Foreign Exchange Gain/Loss` (`REVENUE`/`EXPENSE`) so both subledger and `base_currency` GL stay zero-sum.

---

## 5. Core Double-Entry & Concurrency Invariants

| Invariant | Enforcement Layer | Mechanism |
|---|---|---|
| **Zero-Sum Balanced Journals** | `FinanceOS` + PostgreSQL Trigger | `DEFERRABLE INITIALLY DEFERRED` constraint trigger verifies `SUM(base_debit) = SUM(base_credit)`, `SUM(debit) = SUM(credit)` per transaction currency, and `SUM(base_debit) > 0` when `status = 'POSTED'` at `COMMIT`. |
| **Posting Atomicity** | Single ACID TX | Operational document (`invoice`, `payment`, `refund`, `grn`, `wastage`, `payroll_run`) and its `finance.journal_entries` + `journal_lines` commit in one PostgreSQL transaction (or idempotent outbox-to-inbox transaction where async). |
| **Immutable Posted Journals** | PostgreSQL `REVOKE` + Trigger | `pasal_app_runtime` has `UPDATE`/`DELETE` revoked on posted entries; trigger blocks changes to `POSTED` rows (allowing only controlled `status -> 'REVERSED'` + `reversed_entry_id` linkage via dedicated reversal path). |
| **Reversal-Only Corrections** | `FinanceOS.reverseJournal` | Generates an equal-and-opposite entry (`reversed_entry_id`) in an `OPEN` accounting period; original entry remains permanently visible and auditable. |
| **Period Locking & Concurrency** | Row Lock + Serialized Trigger | `ClosePeriod` acquires `SELECT ... FOR UPDATE` on the target `finance.accounting_periods` row before changing status to `SOFT_CLOSED` / `CLOSED`; every journal posting acquires `SELECT ... FOR SHARE` on its target `period_id` (verified in posting trigger) so concurrent transactions cannot race past period closure. |
| **Idempotent Operational Posting** | Unique Constraint | `UNIQUE(tenant_id, idempotency_key)` on `finance.journal_entries` guarantees retries or duplicate outbox messages never double-post. |

---

## 6. Subledger & Operational Accounting Invariants

1. **Cash Register Reconciliation:** Only one `OPEN` shift per register (`UNIQUE(tenant_id, register_id) WHERE status = 'OPEN'`). Closing acquires `SELECT ... FOR UPDATE` on `finance.cash_shifts`, computes `expected_closing = opening_float + cash_sales - cash_refunds + pay_ins - pay_outs - drops` (all quantized to register currency minor units), and posts non-zero `variance` to `Cash Over/Short`.
2. **Payment Allocation Integrity:** Across `sales.payment_allocations`, `SUM(allocated_amount) <= payment.amount` and total settled allocations against an invoice never exceed `invoice.grand_total` (overpayments require explicit customer deposit/advance liability handling, never silent truncation).
3. **Refund & Credit-Note Accounting (`OD-FIN-02`):** Approved `sales.refunds` (and `sales.credit_notes` where sequential credit notes apply per Nepal CA review) reverse revenue, service charge, and VAT proportionally and credit Cash/PSP Clearing, blocked unconditionally if `SUM(refunds) > settled_amount`.
4. **Inventory Valuation & COGS (`OD-FIN-04`):** `InventoryOS` tracks batch unit costs at `NUMERIC(18,6)` (`FIFO`/`FEFO` or `Weighted Average`). Recipe sale depletion and wastage log `total_cost = ROUND(qty * unit_cost, base_currency_minor_units)` and post `Dr COGS / Wastage` / `Cr Inventory Asset`.
5. **Supplier Invoice & 3-Way Match:** Approved `procurement.supplier_invoices` posts `Dr Inventory / GRN Clearing (+ Input VAT if eligible per CA)` / `Cr Accounts Payable`, linking `journal_entry_id`.
6. **Payroll Posting:** Finalized `people.payroll_runs` locks attendance/paylines and posts `Dr Payroll Expense` / `Cr Payroll Payable + Tax/SSF Withholdings`.
7. **Platform vs. Tenant Separation:** Pasal SaaS billing (`platform.saas_invoices`, `platform.platform_ledger_entries`, `platform.platform_ledger_lines`) stays strictly in `platform.*` and never mixes rows or accounts with tenant `finance.*`.

---

## 7. Nepal Professional Review & Compliance Disclaimer

> **Non-Certification Notice:** Pasal **does not** claim Nepal IRD CBMS / electronic billing certification or statutory tax compliance in Wave 0B / Wave 0B.1. All Nepal-specific statutory rules (`OD-FIN-01` through `OD-FIN-07`) require written sign-off from a Nepal Chartered Accountant / legal counsel prior to production release.
