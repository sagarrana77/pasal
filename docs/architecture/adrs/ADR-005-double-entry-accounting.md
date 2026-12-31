# ADR-005: Core Double-Entry Accounting

- **Status:** **Approved (Owner-Fixed)**
- **Decision Authority:** Product Owner (Fixed Mandate)
- **Date:** Wave 0A Baseline

---

## Context

Many POS systems bolt on basic sales summaries and defer accounting to external CSV exports, causing inventory shrinkage, tax discrepancies, cash register variances, and unreconciled receivables to go undetected.

## Decision

Embed **full double-entry accounting (`FinanceOS`)** in the core PostgreSQL ledger from Release 1:
- Every financially significant operational event (sales invoice, payment, refund, COGS depletion, wastage, supplier bill, cash shift variance, payroll, depreciation) generates balanced, source-traceable journal entries (`SUM(debit) == SUM(credit)`).
- Posted journals are immutable and corrected solely via reversals.
- Closed accounting periods reject new postings at both domain and PostgreSQL trigger levels.
- Pasal SaaS's own platform books (`platform.*`) remain strictly separate from tenant restaurant books (`finance.*`).

## Consequences

- **Positive:** Audit-grade financial integrity, real-time branch P&L and balance sheets, exact COGS/inventory tie-out, and cash drawer accountability.
- **Trade-off:** Higher upfront domain rigor and mandatory Nepal CA review for VAT, service charge, and fiscal period conventions ([Open Decisions](../open-decisions.md)).
