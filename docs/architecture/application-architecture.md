# Application Architecture

**Document Status:** Wave 0A Architecture Foundation  
**Related ADRs:** [ADR-004](./adrs/ADR-004-separate-android-apps.md), [ADR-006](./adrs/ADR-006-modular-monolith.md), [ADR-007](./adrs/ADR-007-rest-openapi.md), [ADR-009](./adrs/ADR-009-offline-first-android.md)

---

## 1. Application Portfolio

Pasal separates user experiences into purpose-built applications tailored to specific hardware form factors, permissions, and offline profiles, backed by shared contracts and domain specifications.

| Application | Platform / Stack | Primary Personas | Connectivity Profile | Deployment Unit |
|---|---|---|---|---|
| **Pasal POS** | Native Android (Kotlin, Jetpack Compose, Room, WorkManager) | Cashier, Counter Supervisor | Offline-first (LAN + WAN resilient) | Independent APK / Play / MDM release |
| **Pasal Waiter** | Native Android (Kotlin, Jetpack Compose, Room, WorkManager) | Floor Captain, Server/Waiter | Offline-tolerant (floor Wi-Fi drops) | Independent APK / Play / MDM release |
| **Pasal Kitchen (KDS)** | Native Android (Kotlin, Jetpack Compose, Room) | Line Cook, Expediter, Head Chef | LAN/Wi-Fi resilient, push + poll reconciliation | Independent APK (tablet/landscape) |
| **Pasal Owner** | Native Android (Kotlin, Jetpack Compose) | Restaurant Owner, GM | Online-first with read cache | Independent APK / Play Store |
| **Pasal Business Admin** | Web SPA (React, TypeScript, Tailwind CSS) | Owner, Branch Manager, Accountant, Storekeeper | Online | Independent Web bundle |
| **Pasal Platform Admin** | Web SPA (React, TypeScript, Tailwind CSS) | Pasal SaaS Admins, Finance, Support | Online (strict MFA/VPN-ready) | Separate Web bundle / origin |
| **Pasal Guest QR** | Mobile Web App (React, TypeScript, Tailwind CSS) | Dining Guests | Online (lightweight, zero install) | Independent public Web bundle |

---

## 2. Native Android Architecture (Owner-Approved Separate Apps + Shared Libraries)

Per [ADR-004](./adrs/ADR-004-separate-android-apps.md), POS, Waiter, Kitchen, and Owner are **four separate Android applications** sharing common multi-module Kotlin libraries:

```text
android/
  apps/
    pos-app/          # Billing, registers, refunds, ESC/POS printing, offline queue
    waiter-app/       # Floor map, tableside ordering, course firing, bill requests
    kitchen-app/      # Station KDS, prep timers, bump/recall, 86 alerts
    owner-app/        # Executive dashboard, approvals, AI summaries, multi-branch KPIs
  shared/
    core-contracts/   # OpenAPI-generated DTOs, enums, error envelopes, operation IDs
    core-domain/      # Deterministic price/tax/discount calculators, UOM helpers
    core-network/     # Retrofit/Ktor client, Firebase token provider, request/idempotency headers
    core-sync/        # Room database abstractions, WorkManager sync engine, device identity
    core-security/    # Android Keystore device keypair, EncryptedSharedPreferences, PIN lock
    core-ui/          # Design tokens, EN/NE localization resources, accessible components
    core-printing/    # ESC/POS thermal formatting (English + Devanagari bitmap/codepage)
```

### Why Separate Apps Instead of One Monolith APK
1. **Least-Privilege Surface:** Kitchen tablets never carry payment/refund/accounting code or permissions; Waiter phones cannot open cash drawers.
2. **Hardware Form-Factor Optimization:** KDS targets 10–15" landscape wall-mounted displays; Waiter targets 6" one-handed phones; POS targets dual-display/printer-attached terminals.
3. **Independent Release Cadence:** A KDS UI improvement or thermal printer driver update ships without forcing re-certification or downtime on POS terminals during lunch rush.
4. **Shared Determinism:** Tax calculation, currency rounding (`NPR`), and OpenAPI contract serialization are shared once in `core-domain` and `core-contracts`, eliminating drift.

---

## 3. Web Applications Architecture

- **Web Business Admin (`web-business`):** Tenant-scoped SPA communicating exclusively with `/api/v1/business/*` endpoints. Enforces feature-gate rendering based on `AccessOS` effective permissions and `SubscriptionOS` entitlements (visual hiding is UX only; backend enforces all gates). Supports full English (`en`) and Nepali (`ne`) switching.
- **Web Platform Admin (`web-platform`):** Physically and logically separated web application communicating with `/api/v1/platform/*` endpoints. Uses separate platform authentication claims and never shares browser storage or session origins with tenant apps.
- **Guest QR Experience (`web-guest`):** Lightweight, zero-login mobile web app accessed via signed QR URL (`/t/{signedToken}`). Receives a short-lived, table-bound `guest_session` token from `/api/v1/guest/sessions`. Cannot access staff routes, other tables, or tenant back-office APIs.

---

## 4. Backend Topology (Proposed Modular Monolith — [ADR-006](./adrs/ADR-006-modular-monolith.md))

Initially, all 19 domains deploy inside a **single modular monolith** process (`pasal-core-api`) plus dedicated background worker processes (`pasal-worker`):

```text
backend/
  src/
    modules/
      platform/
      subscription/
      identity/
      tenant/
      access/
      business/
      table/
      guest/
      pos/
      kitchen/
      inventory/
      procurement/
      people/
      finance/
      intelligence/   # ChefAI & BusinessBrain orchestrators + provider adapter
      notification/
      integration/    # Outbox, inbox, webhooks, PSP/printer bridges
    shared/
      db/             # PostgreSQL pool, transaction + RLS tenant context wrapper
      auth/           # Token verification + 7-step AuthZ pipeline
      http/           # OpenAPI validation, error envelopes, idempotency middleware
      localization/   # EN/NE message bundles & formatters
  workers/
    outbox-relay/     # Polls integration.outbox -> dispatches internal/webhook/notification jobs
    ai-async/         # Executes long-running ChefAI / BusinessBrain generation tasks
    scheduler/        # Recurring stock expiry checks, period reminders, backup verifications
```

### Module Enforcement Rules
- Each module exposes an explicit `index.ts` (or equivalent public facade) containing commands, queries, and DTOs.
- Direct imports into another module's `internal/` or `repository/` directories are blocked via architectural lint rules.
- Every database transaction acquires a PostgreSQL connection via `withTenantContext(tenantId, actorId, fn)` which sets `SET LOCAL app.current_tenant_id = ...` before executing any module query.

---

## 5. Localization & Accessibility Baseline

- **i18n Strategy:** Every user-facing string, validation message, report header, and receipt label uses stable translation keys with complete `en` and `ne` dictionaries. API error responses return machine-readable `error_code` values alongside localized `message` strings resolved from the `Accept-Language` header or user/branch preference.
- **Accessibility:** Web apps target WCAG 2.1 AA (keyboard navigation, semantic landmarks, 4.5:1 text contrast, screen-reader labels). Android apps support TalkBack content descriptions, minimum 48dp touch targets (critical in busy kitchens and POS counters), and high-contrast modes.
- **Ethical UX:** No dark patterns, no disguised subscription upsells, clear confirmation steps on irreversible actions (voids, refunds, period close, stock write-offs).
