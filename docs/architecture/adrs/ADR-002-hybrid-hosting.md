# ADR-002: Hybrid Hosting Model

- **Status:** **Approved (Owner-Fixed)**
- **Decision Authority:** Product Owner (Fixed Mandate)
- **Date:** Wave 0A Baseline

---

## Context

Pasal is architected and developed with AI Studio assistance, while production restaurant operations in Nepal demand predictable costs, standard PostgreSQL hosting, portable container runtimes, full control over secrets/backups, and independence from any single prototyping IDE.

## Decision

Adopt a **Hybrid Hosting Model**:
1. **AI Studio** serves as an assisted development and prototyping environment.
2. **Production, Staging, and Integration** workloads run on independent, open-standard infrastructure outside AI Studio (containerized core API/workers, managed or self-hosted PostgreSQL, and R2/S3-compatible object storage).
3. Architecture avoids proprietary runtime lock-in so Pasal can deploy cleanly across standard Linux/Docker cloud providers.

## Consequences

- **Positive:** Complete operational control over PostgreSQL RLS roles, WAL backups, network boundaries, secret management, and Nepal-adjacent latency regions (e.g., Singapore/Mumbai).
- **Trade-off:** Wave 0B+ must maintain portable IaC/container definitions and environment parity between local, staging, and production.
