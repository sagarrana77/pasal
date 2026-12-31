# ADR-004: Separate Native Android Applications Sharing Libraries & Contracts

- **Status:** **Approved (Owner-Fixed)**
- **Decision Authority:** Product Owner (Fixed Mandate)
- **Date:** Wave 0A Baseline

---

## Context

Restaurant frontline roles operate on distinct devices with very different security profiles and ergonomics: counter POS terminals (cash drawers, thermal printers), waiter handhelds (floor mobility), wall-mounted kitchen KDS tablets (heat/grease, landscape ticket queues), and owner phones (approvals, analytics).

## Decision

Build **four separate native Kotlin Android applications**—**POS**, **Waiter**, **Kitchen (KDS)**, and **Owner**—sharing common Kotlin libraries (`core-contracts`, `core-domain`, `core-network`, `core-sync`, `core-security`, `core-ui`, `core-printing`).

## Consequences

- **Positive:** Least-privilege attack surface per app (e.g., KDS has zero payment/refund capabilities), tailored hardware UX, independent rollout cadence, and zero business-logic drift via shared `core-domain` & OpenAPI `core-contracts`.
- **Trade-off:** Multi-module Gradle repository maintenance and coordinating shared-contract version compatibility across 4 APKs (mitigated by API compatibility rules).
