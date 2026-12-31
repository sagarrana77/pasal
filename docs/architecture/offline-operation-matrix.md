# Offline Operation & State Boundary Matrix (Android)

**Document Status:** Wave 0B.1 Architecture Closure  
**Related ADRs:** [ADR-004 (Owner-Approved)](./adrs/ADR-004-separate-android-apps.md), [ADR-009 (Proposed)](./adrs/ADR-009-offline-first-android.md)  
**Related Documents:** [Offline Synchronization](./offline-sync.md), [Open Decisions](./open-decisions.md)

---

## 1. Five Distinct Operational & Financial States

No Android UI screen, printed slip, or API payload may conflate these five states:

| Stage | State Label | Where Stored | Authoritative? | Customer / Staff Meaning |
|---|---|---|---|---|
| **1. Pending Offline Intent** | `LOCAL_QUEUED` | Android Room (`pending_operations`) | **No** (local intent only) | Created offline; printed slip marked *"Offline Provisional — Pending Sync"* |
| **2. Server Accepted** | `PROVISIONAL_OFFLINE` | PostgreSQL (`sales.orders`/`payments`) | Provisional server record | Uploaded via `/sync/push`; awaiting shift reconciliation, price/stock conflict clearance |
| **3. Server Confirmed** | `SERVER_CONFIRMED` | PostgreSQL (`orders`, `tickets`, `reservations`) | **Yes** (operational state) | Domain invariants, inventory reservation, and table state validated server-side |
| **4. Financially Settled** | `SETTLED` | PostgreSQL (`sales.payments`) | **Yes** (monetary settlement) | Cash reconciled to valid open shift, verified digital PSP webhook, or audited bank reconciliation |
| **5. Accounting Posted** | `POSTED` | PostgreSQL (`finance.journal_entries`) | **Yes** (immutable ledger) | `FinanceOS` committed balanced, immutable double-entry journal (`accounting_status = 'POSTED'`) |

---

## 2. Operation Matrix Across the Four Android Apps

| Operation | POS App | Waiter App | Kitchen (KDS) | Owner App | Offline Policy & Conflict / Safety Rule |
|---|---|---|---|---|---|
| **View Cached Menu & Floors** | Allowed | Allowed | View station queue | Read cache | Bounded local Room snapshot; refreshes via `/sync/pull` |
| **Create / Append Dine-In or Takeaway Order** | Allowed (`LOCAL_QUEUED`) | Allowed (`LOCAL_QUEUED`) | N/A | Prohibited | UUIDv7 `operation_id` + causal `client_seq`; non-LWW append merge; inventory shortages enter `INVENTORY_SHORTAGE_REVIEW` |
| **Fire KOT to Kitchen (WAN down)** | Queued (`LOCAL_QUEUED`) | Queued (`LOCAL_QUEUED`) | Displays local/WAN-synced tickets | N/A | Fires server KOT on reconnect (optional LAN relay deferred); marked with `offline_created_at` |
| **Collect Provisional Cash Receipt** | Allowed (`LOCAL_QUEUED` -> `PROVISIONAL_OFFLINE`) | **Prohibited** | **Prohibited** | **Prohibited** | Only within cached shift & unexpired AuthZ TTL (`OD-TEC-05`); **not** official settled invoice until server confirms open shift |
| **Share WhatsApp Payment Link / Record Customer Evidence** | Allowed (Online link share / provisional note only) | **Prohibited** | **Prohibited** | View online | Dispatching link or attaching screenshot **never** marks `SETTLED`; remains `PENDING` until PSP webhook or audited manual reconciliation (`OD-TEC-08`) |
| **Digital QR / Card / PSP Payment Settlement** | **ONLINE ONLY** | **Prohibited** | **Prohibited** | **Prohibited** | Requires live PSP API + verified webhook (`IntegrationOS`) or authorized bank reconciliation for `SETTLED` |
| **Order Refund / Post-KOT Void** | **ONLINE ONLY** | **ONLINE ONLY** (request) | **Prohibited** | **ONLINE ONLY** (approve) | Requires live `AccessOS` permission + maker/checker `approval_request` |
| **Cash Shift Open / Close / Pay-In / Pay-Out** | **ONLINE ONLY** (recommended; close strictly online) | **Prohibited** | **Prohibited** | View online | Prevents blind un-reconciled shift splits across offline devices |
| **Inventory Stocktake / Manual Adjustment / GRN** | **Prohibited** | **Prohibited** | **Prohibited** | **ONLINE ONLY** (approve) | Managed online in Web Business Admin / dedicated online workflow to prevent batch corruption |
| **Accounting Period Close / Manual Journal** | **Prohibited** | **Prohibited** | **Prohibited** | **Prohibited** | Strictly online in Web Business Admin by `ACCOUNTANT` / `OWNER` |
| **RBAC Role Edits / Device Revocation** | **Prohibited** | **Prohibited** | **Prohibited** | **ONLINE ONLY** | Server-authoritative; revocation propagates on next `/sync/push` or `/pull` (`403 DEVICE_REVOKED`) |
| **AI Proposals (`ChefAI` / `BusinessBrain`)** | **Prohibited** | **Prohibited** | View published recipes | **ONLINE ONLY** | Requires live `IntelligenceOS` quota & branch permission check |

---

## 3. Unresolved Offline Parameters (Tracked in Open Decisions)

- **Offline AuthZ Grace Window TTL (`OD-TEC-05`):** Remains **open** awaiting owner decision. No fixed hour count is hard-coded as a rule; once the tenant-configured TTL expires without online re-verification, offline creation of queued orders and provisional cash intents automatically locks.
- **Room Local Database Encryption (`OD-TEC-04`):** SQLCipher wrapping with Android Keystore key awaits Wave 0C owner sign-off.
- **Device Key Rotation:** Keystore keys rotate via online signed rotation endpoint; expired/revoked keys trigger immediate cache wipe and supervisor reconciliation queue.
