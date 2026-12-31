# Access Control & Authorization Architecture

**Document Status:** Wave 0A Architecture Foundation  
**Related Documents:** [Tenant Isolation](./tenant-isolation.md), [Domain Boundaries](./domain-boundaries.md), [AI Governance](./ai-governance.md)

---

## 1. Core Security Principle: Authentication ≠ Authorization

External identity providers (such as **Firebase Authentication**) verify **who** a user is (`IdentityOS`). They **never** independently authorize what a user can do inside a restaurant tenant.

- Custom JWT claims (if any) are treated strictly as hints or rejected for authorization decisions.
- All tenant memberships, branch scopes, roles, permissions, device trust, and SaaS entitlements are evaluated **authoritatively on the server** from PostgreSQL (`identity`, `tenant`, `access`, `platform`) at request time.

---

## 2. The 7-Step Authorization Decision Pipeline

Every protected API request and synchronized offline operation must pass all seven gates in order:

```mermaid
flowchart LR
    S1["1. Identity\nVerify JWT/Session\n& Device Trust"] --> S2["2. Membership\nActive user↔tenant\nmembership"]
    S2 --> S3["3. Tenant\nTenant lifecycle\nACTIVE"]
    S3 --> S4["4. Branch\nBranch active &\nuser branch scope"]
    S4 --> S5["5. Permissions\nRBAC role permissions\n(+ Maker/Checker)"]
    S5 --> S6["6. Entitlements\nSubscriptionOS plan\n& quota check"]
    S6 --> S7["7. Business Action\nDomain invariant &\nstate checks"]
```

| Step | Owning Domain | What Is Verified | Failure Behavior |
|---|---|---|---|
| **1. Identity** | `IdentityOS` | Valid Firebase ID token or session; `identity.users.status = 'ACTIVE'`; for Android apps, `X-Device-Id` exists in `identity.devices` with `status = 'ACTIVE'` and valid device signature/attestation | `401 Unauthorized` (or `403 DEVICE_REVOKED`) |
| **2. Membership** | `AccessOS` | `access.memberships` exists for `(tenant_id, user_id)` with `status = 'ACTIVE'` | `403 MEMBERSHIP_DENIED` |
| **3. Tenant** | `TenantOS` / `PlatformOS` | `tenant.tenants.lifecycle_status = 'ACTIVE'` (suspended tenants block writes and operational POS; read-only billing export handled separately) | `403 TENANT_SUSPENDED` |
| **4. Branch** | `AccessOS` / `TenantOS` | Requested `branch_id` belongs to `tenant_id`, `is_active = true`, and membership `branch_scope_mode = 'ALL'` or `(membership_id, branch_id)` exists in `access.membership_branches` | `403 BRANCH_ACCESS_DENIED` |
| **5. Permissions** | `AccessOS` | Effective roles for `(membership_id, branch_id or global)` include required `permission_code` (e.g., `pos.refund.execute`); if action requires maker/checker, valid `APPROVED` `access.approval_requests` exists with `checker_user_id <> maker_user_id` | `403 PERMISSION_DENIED` / `409 APPROVAL_REQUIRED` |
| **6. Entitlements** | `SubscriptionOS` | Tenant's active `platform.subscriptions` includes the required module/feature flag and has remaining quota (e.g., branches, devices, AI credits) | `402/403 ENTITLEMENT_EXCEEDED` |
| **7. Business Action** | Target OS Domain | Domain invariants (e.g., accounting period is `OPEN`, register shift is `OPEN`, refundable balance sufficient, stock batch not expired) | `409`/`422` Domain Error |

---

## 3. Role-Based Access Control (RBAC) & Default Templates

Tenants receive default system roles (customizable within permission boundaries):

| Role Template | Typical Persona | Key Permissions | Explicitly Restricted From |
|---|---|---|---|
| `OWNER` | Restaurant Owner | Full tenant financial, branch, RBAC, approval, and AI governance control | PlatformOS administration; self-approval where dual-control enabled |
| `BRANCH_MANAGER` | Branch GM | Branch catalog overrides, shift reconciliation, PO approvals, refunds (up to branch policy), stocktake approval | Modifying tenant fiscal CoA or deleting audit logs |
| `ACCOUNTANT` | Finance / Bookkeeper | CoA, manual journals, period close, supplier bills, financial reports, tax profiles | Live POS cash drawer operations without cashier assignment |
| `CASHIER` | POS Operator | Open/close own cash shift, create/settle orders, issue receipts, request refunds/discounts | Self-approving refunds/voids above threshold; viewing multi-branch P&L |
| `WAITER` | Floor Staff | View assigned floors/tables, create/fire table orders, request bills | Processing cash payments, applying arbitrary discounts, voiding settled bills |
| `CHEF_KDS` | Kitchen Lead / Cook | View station KDS tickets, update prep status, flag 86 availability, view ChefAI draft recipes | Modifying prices, accessing financial reports, confirming payments |
| `STOREKEEPER` | Inventory Clerk | Receive GRNs, log wastage, perform stocktakes, view batch/expiry | Approving own stocktake variances; editing posted accounting journals |

---

## 4. Maker / Checker (Dual-Control) Workflows

High-risk operations enforce separation of duties via `access.approval_requests`:

- **Protected Operations:** Refunds above threshold, post-KOT order voids, manual stocktake variance adjustments, high-value purchase orders, payroll run finalization, manual accounting period reopen.
- **Database Enforcement:** `CHECK (checker_user_id IS NULL OR checker_user_id <> maker_user_id)` prevents self-approval even if an API caller attempts to pass their own user ID as checker.
- **Auditability:** Approval requests record `before_state`, `after_state`, `reason`, `maker_user_id`, `checker_user_id`, and timestamps in `access.audit_logs`.

---

## 5. Guest QR Session Boundary

Dining guests using **Customer QR Experience** do **not** hold staff `IdentityOS` accounts:
1. Guest scans table QR containing signed `qr_token` (`service.qr_tokens`).
2. `GuestOS` verifies signature, checks `is_active = true` and table status, and issues a short-lived `guest_session` bearer token scoped strictly to `(tenant_id, branch_id, table_id)`.
3. Guest endpoints (`/api/v1/guest/*`) only allow: reading active branch menu, submitting order requests for **that `table_id`**, viewing status of **that `guest_session`'s orders**, and requesting the bill.
4. Guest sessions cannot read other tables, view kitchen queues for other orders, apply staff discounts, or invoke ChefAI/BusinessBrain.

---

## 6. Device Identity & POS Shift PINs

- **Device Binding:** Each Android POS/Waiter/Kitchen/Owner installation generates an asymmetric keypair in **Android Keystore** (`core-security`) during provisioning and registers its public key in `identity.devices`.
- **Shared Counter POS Fast Switch:** On shared counter POS terminals, the device remains bound to the branch, while cashiers switch quickly via short-lived staff PIN verification against `IdentityOS` + `AccessOS`—still logging the exact `actor_user_id` on every order, cash movement, and audit log.
- **Revocation:** Marking a device `REVOKED` in Web Business Admin immediately rejects sync batches and API calls carrying that `device_id`.
