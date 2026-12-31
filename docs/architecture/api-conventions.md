# REST API & Contract Conventions

**Document Status:** Wave 0A Architecture Foundation  
**Related ADR:** [ADR-007 (Proposed): REST APIs with OpenAPI 3.1 Contracts](./adrs/ADR-007-rest-openapi.md)  
**Related Documents:** [Access Control](./access-control.md), [Offline Sync](./offline-sync.md), [Event Architecture](./event-architecture.md)

---

## 1. Contract-First OpenAPI 3.1 Standard

- Every HTTP endpoint is defined in modular OpenAPI 3.1 specifications (`contracts/openapi/`) prior to handler implementation.
- Typed DTOs and client interfaces are generated from the OpenAPI specs for **TypeScript** (Web apps & backend schema validation) and **Kotlin** (`android/shared/core-contracts`).

---

## 2. URI Versioning & Surface Separation

| Surface | Base Path | Auth Model | Primary Consumers |
|---|---|---|---|
| **Business / Operations** | `/api/v1/business/...` | User Bearer Token + `X-Tenant-Id` + `X-Branch-Id` | Web Business Admin, Owner, POS, Waiter, Kitchen |
| **Offline Sync** | `/api/v1/sync/...` | User Bearer Token + `X-Device-Id` + `X-Device-Signature` + `X-Tenant-Id` | Android POS, Waiter, Kitchen |
| **Guest QR** | `/api/v1/guest/...` | Table-bound `guest_session` Token | Customer QR Web Experience |
| **Platform Admin** | `/api/v1/platform/...` | Platform Admin Bearer Token + MFA claim | Web Platform Admin (`PlatformOS`, `SubscriptionOS`) |
| **Webhooks (Inbound)** | `/api/v1/webhooks/{provider}/{tenantId}` | Provider HMAC/Ed25519 signature | PSPs, external delivery/hardware bridges |

- **Breaking Changes:** Require `/api/v2/...` path increment while keeping `/api/v1` supported for an explicit deprecation window.
- **Additive Changes:** Optional fields and new enum fallbacks (`UNKNOWN_FORWARD_COMPAT`) may be added inside `v1`.

---

## 3. Standard Request Headers

| Header | Required On | Purpose |
|---|---|---|
| `Authorization` | All authenticated routes | `Bearer <jwt_or_session_token>` |
| `X-Tenant-Id` | Tenant-scoped routes | Target tenant UUID (validated against `AccessOS` membership—never trusted blindly) |
| `X-Branch-Id` | Branch-scoped routes | Target branch UUID (validated against `access.membership_branches`) |
| `X-Request-Id` | All requests (generated if absent) | End-to-end distributed tracing UUID echoed in response & audit logs |
| `Idempotency-Key` | All state-mutating `POST`/`PUT`/`PATCH` | UUIDv7 preventing duplicate side effects on retry |
| `X-App-Client` & `X-App-Version` | Android & Web clients | Enables safe deprecation/minimum-version checks (e.g., `pos-android/1.4.2`) |
| `X-Device-Id` | Android apps | Registered `identity.devices.id` |
| `Accept-Language` | All user-facing routes | `en` or `ne` for localized error messages |

---

## 4. Idempotency Semantics

- Mutating endpoints require `Idempotency-Key` (and offline sync payloads carry `operation_id`).
- The server computes a request payload SHA-256 hash alongside `(tenant_id, endpoint, idempotency_key)`:
  - **Same key + same payload hash:** Returns cached original status code & response body without re-executing domain logic.
  - **Same key + different payload hash:** Rejects with `409 IDEMPOTENCY_KEY_CONFLICT`.
  - **Concurrent in-flight duplicate:** Returns `409 IDEMPOTENCY_IN_PROGRESS` with `Retry-After` hint.

---

## 5. Cursor Pagination Standard

Offset (`LIMIT/OFFSET`) pagination is prohibited on unbounded operational tables (`orders`, `journal_entries`, `inventory.movements`, `audit_logs`). All list endpoints use opaque **keyset cursor pagination**:

```json
{
  "data": [ "..." ],
  "page": {
    "next_cursor": "eyJjcmVhdGVkX2F0IjoiMjAyNi0wNS0wMVQxMDowMDowMFoiLCJpZCI6IjAxOTY...In0=",
    "has_more": true,
    "limit": 50
  }
}
```

- Default `limit = 50`, hard maximum `limit = 200` (prevents bulk exfiltration / DoS).

---

## 6. Standard Error Envelope

All `4xx`/`5xx` errors return `application/problem+json`-aligned structured envelopes without leaking stack traces, SQL, or internal secrets:

```json
{
  "error": {
    "code": "ACCOUNTING_PERIOD_CLOSED",
    "message": "The selected accounting period is closed and cannot accept new postings.",
    "localized_message": "चयन गरिएको लेखा अवधि बन्द भइसकेको छ र नयाँ प्रविष्टि स्वीकार गर्न सकिँदैन।",
    "request_id": "0196a8b2-4e10-7c21-9b2a-8d71f3b21900",
    "details": [
      {
        "field": "entry_date",
        "issue": "PERIOD_CLOSED",
        "meta": { "period_code": "2083-01" }
      }
    ]
  }
}
```

---

## 7. Android Backward Compatibility & Minimum Client Gate

- Older Android POS/Waiter APKs in active restaurant shifts must never fail silently when the backend deploys additive fields.
- Clients ignore unknown JSON properties (`ignoreUnknownKeys = true` in `kotlinx.serialization`) and handle unrecognized enum values gracefully.
- If a critical security or accounting invariant requires an older Android version to upgrade, the server returns `426 Upgrade Required` (`CLIENT_VERSION_UNSUPPORTED`) with a clear localized prompt rather than allowing corrupted writes.
