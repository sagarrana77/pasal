# Product Scope & Ecosystem Boundaries

**Document Status:** Wave 0A Architecture Foundation  
**Related Documents:** [System Overview](./system-overview.md), [Domain Boundaries](./domain-boundaries.md), [Application Architecture](./application-architecture.md)

---

## 1. Product Identity & Positioning

- **Product Name:** Pasal
- **Positioning:** Intelligent Business Operating System
- **Tagline:** *Run smarter. Serve better. Grow together.*
- **Initial Market:** Restaurants in Nepal (single-branch cafes/restaurants through multi-branch hospitality groups).
- **Long-Term Trajectory:** A modular multi-vertical operating system where core platform, identity, tenancy, access, inventory, procurement, finance, people, and intelligence modules extend to retail, pharmacy, or salon verticals via new vertical operation modules—without turning Release 1 into a bloated generic ERP.

---

## 2. Three Product Ecosystem Pillars

### 2.1 Pasal Platform (SaaS Governance & Administration)
Operated by the Pasal SaaS organization (`PlatformOS`, `SubscriptionOS`):
- Tenant onboarding, verification, plan assignment, suspension, and offboarding.
- Subscription plans, feature entitlements, usage metering (branches, devices, AI tokens, storage), and SaaS invoicing.
- Platform-level operational support (explicit, time-bounded, audited break-glass policies), global template management, and SaaS financial books (strictly separate from tenant restaurant books).

### 2.2 Pasal Business (Restaurant Operations & Back-Office Administration)
Operated by restaurant owners, branch managers, accountants, and storekeepers via Web Business Admin and Android Owner:
- Organization and multi-branch setup, operating hours, localized tax/service-charge configuration, and hardware/station routing.
- Menu catalog (categories, items, variants, modifiers, branch pricing, time/stock availability).
- Floor plans, table layouts, QR token lifecycle, and reservation policies.
- Recipes, yield/costing, batch/expiry inventory control, stocktakes, wastage tracking, and supplier procurement.
- Double-entry accounting, chart of accounts, cash register shifts, expense recording, supplier payables, and financial reporting.
- Staff scheduling, attendance, role/permission management, maker/checker approvals, and payroll preparation.
- BusinessBrain insights and ChefAI menu/prep/procurement proposals.

### 2.3 Pasal Experience (Frontline & Guest Execution)
Operated in real time by cashiers, waiters, kitchen staff, owners, and dining guests:
- **Android POS:** Counter billing, dine-in/takeaway/delivery order capture, split/merge bills, discount/refund requests (subject to permissions/approvals), cash register shift management, thermal/Nepali receipt printing, offline order queuing.
- **Android Waiter:** Floor/table occupancy view, tableside order taking, course firing, modification/void requests, bill presentation, offline tableside queuing.
- **Android Kitchen (KDS):** Station-filtered live tickets, prep timers, item bump/ready status, recall, 86/out-of-stock signaling, allergen flags.
- **Android Owner:** Mobile executive cockpit—live branch sales, cash position, void/discount alerts, approval queue (refunds, POs, stock adjustments), AI operational summaries.
- **Customer QR Experience:** Mobile web menu localized in English/Nepali, table-bound session ordering (when enabled by branch policy), allergen/dietary tags, order status tracking, and bill request.

---

## 3. Release-1 (Nepal Restaurant) Scope vs. Anti-ERP Guardrails

To preserve focus and prevent overengineering in Wave 0B+, scope is explicitly bounded:

| Capability Area | Included in Initial Restaurant Scope | Explicitly Deferred / Out of Initial Scope |
|---|---|---|
| **Catalog & Ordering** | Dine-in, takeaway, counter POS, QR table ordering, variants, modifiers, combos, KOT routing | Multi-brand cloud-kitchen marketplace aggregation, complex hotel PMS room-charging |
| **Table & Guest** | Floors, tables, QR table tokens, guest sessions, basic reservations | Loyalty coalition networks across unrelated merchants |
| **Kitchen & Recipes** | Multi-station KDS, versioned recipes, ingredient yield, allergen tagging, ChefAI prep/menu proposals | Industrial food manufacturing MRP / multi-plant batch scheduling |
| **Inventory & Procurement** | Batch & expiry tracking, FIFO/weighted valuation (per accounting review), stock reservations, wastage, stocktakes, supplier POs, GRNs, supplier bills | Automated EDI supply-chain logistics, customs/import brokerage |
| **Accounting & Cash** | Core double-entry CoA, automated operational postings, fiscal periods, cash shifts, AR/AP, basic fixed assets, trial balance/P&L/balance sheet | Consolidated multi-country statutory tax filing, automated bank treasury sweeps |
| **People** | Staff roster, shift schedules, attendance logs, basic payroll runs | Complex multi-state tax withholding engines, enterprise recruiting/ATS |
| **Payments** | Cash, card/QR external terminal recording, Nepal QR/wallet webhook verification adapters (e.g., Fonepay/eSewa/Khalti adapters via `IntegrationOS`), WhatsApp-assisted payment link/invoice sharing (via replaceable `NotificationOS`/`IntegrationOS` adapter; WhatsApp messages never self-confirm settlement—requires verified PSP webhook or authorized manual reconciliation) | Becoming a licensed Payment Service Provider (PSP) or holding regulated escrow funds |
| **Localization** | English & Nepali UI/receipts, NPR currency, BS/AD date display support | Multi-language RTL packs beyond EN/NE in Release 1 |

---

## 4. Nepal Market Operational Realities

1. **Connectivity & Power Resilience:** Restaurant floors and kitchens experience intermittent Wi-Fi and power fluctuations. POS, Waiter, and KDS workflows must remain operational during WAN outages (see [Offline Synchronization](./offline-sync.md)).
2. **Bilingual Operations:** Front-of-house or back-of-house staff may prefer Nepali (`ne`) while accountants or owners switch between English (`en`) and Nepali (`ne`). Receipts must cleanly render Devanagari script alongside English item names and VAT/PAN details.
3. **Thermal Printers & Low-Cost Android Hardware:** Native Android apps must support standard ESC/POS thermal receipt/KOT printers over LAN/Bluetooth/USB and perform smoothly on mid-range Android tablets/phones.
4. **Regulatory Caution:** Nepal Inland Revenue Department (IRD) VAT billing, CBMS/e-billing certification, and BS fiscal-year rules carry strict legal requirements. Pasal will **not** claim IRD CBMS certification until formally audited and certified (see [Accounting Architecture](./accounting-architecture.md) and [Open Decisions](./open-decisions.md)).
