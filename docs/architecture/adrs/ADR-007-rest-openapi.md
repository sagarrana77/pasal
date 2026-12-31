# ADR-007: REST APIs with OpenAPI 3.1 Contracts

- **Status:** **Proposed (Pending Owner Approval)**
- **Decision Authority:** Architecture Proposal (Requires Owner Sign-Off)
- **Date:** Wave 0A Baseline

---

## Context

Pasal serves four separate native Kotlin Android apps, three React/TypeScript web apps, and external webhooks. Schema drift between backend routes and mobile/web clients causes runtime failures in live restaurant shifts.

## Proposal

Standardize external APIs on **REST over HTTPS with contract-first OpenAPI 3.1 specifications**:
- OpenAPI specs (`contracts/openapi/`) act as the single contract source for request/response validation, error envelopes, cursor pagination, and idempotency headers.
- Generate typed Kotlin models (`core-contracts`) for Android and TypeScript types/clients for Web apps directly from OpenAPI specs.
- Keep WebSockets strictly for lightweight change-notification signals ([Event Architecture](../event-architecture.md)), while authoritative state reads/writes use versioned REST (`/api/v1/...`).

## Alternatives Considered

1. **GraphQL:** Rejected due to caching complexity, harder strict idempotency/REST semantics for POS sync, and increased risk of unbounded nested query DoS across multi-tenant tables.
2. **gRPC-Only:** Poor browser ergonomics for Web Business Admin, Platform Admin, and Guest QR without an extra gRPC-Web proxy layer.

## Consequences

- **Positive:** Universal HTTP tooling, trivial CDN/proxy compatibility, strong Kotlin + TypeScript codegen, and clear `/api/v1` backward-compatibility governance.
- **Trade-off:** Requires discipline to update OpenAPI specs before implementing handlers and keeping additive compatibility for older Android APKs.
