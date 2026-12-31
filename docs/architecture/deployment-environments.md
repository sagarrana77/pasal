# Deployment Environments & Hybrid Hosting Plan

**Document Status:** Wave 0A Architecture Foundation (**No Infrastructure Provisioned in Wave 0A**)  
**Owner-Approved Constraint:** [ADR-002: Hybrid Hosting Model](./adrs/ADR-002-hybrid-hosting.md)  
**Related Documents:** [Observability and Recovery](./observability-and-recovery.md), [Migration Plan](./migration-plan.md)

---

## 1. Hybrid Hosting Topology

Per [ADR-002](./adrs/ADR-002-hybrid-hosting.md), AI Studio is an **assisted development workspace**, not the production hosting runtime. Production infrastructure runs on portable, open-standard infrastructure (containers + managed/self-hosted PostgreSQL 16+ + S3/Cloudflare R2-compatible object storage) outside AI Studio.

---

## 2. Five-Environment Separation

| Environment | Purpose | Database & Storage | Auth & External Integrations | Who Can Access |
|---|---|---|---|---|
| **1. Local** | Developer workstation & AI Studio assisted prototyping | Local Docker PostgreSQL 16 + MinIO (S3-compatible) + Mailpit | Mock/sandbox PSPs, Firebase Auth Emulator or dev project | Individual developer |
| **2. Development (`dev`)** | Shared feature integration for Web & Android internal builds | Dedicated `pasal_dev` PostgreSQL DB & `pasal-dev-r2` bucket | Sandbox PSPs, dev Firebase project, throttled AI dev key | Engineering team |
| **3. Integration (`int`)** | Automated CI/CD contract, RLS, accounting, and E2E test execution | Ephemeral containerized PostgreSQL per CI run (migrated from scratch) | Mocked/stubbed PSPs & LLM replay fixtures | CI runners only |
| **4. Staging (`staging`)** | Pre-production release candidate verification, restore drills, Android UAT | Dedicated `pasal_staging` PostgreSQL DB (production-parity RLS/roles) + `pasal-staging-r2` | Sandbox PSPs, staging Firebase project, synthetic/anonymized data only | Engineering, QA, Owner UAT |
| **5. Production (`prod`)** | Live Nepal restaurant operations & Pasal SaaS control plane | Dedicated HA PostgreSQL (`pasal_prod` + WAL archiving) + `pasal-prod-r2` (cross-region backup copy) | Live PSPs, prod Firebase project, strict MFA platform access | Automated CI/CD + break-glass SRE only |

---

## 3. Strict Isolation & Credential Rules

1. **Zero Cross-Environment Credential Sharing:** Each environment has distinct database passwords, JWT/QR signing keys, object-storage keys, PSP merchant secrets, and `GEMINI_API_KEY` quotas.
2. **Never Use Production Data in Lower Environments:** Production PostgreSQL dumps are **never** restored into `dev` or `local`. Staging tests use synthetic seed generators or strictly scrubbed/anonymized fixtures.
3. **Secret Injection:** Secrets live in the hosting platform's secret manager (or `.env` locally, gitignored), never committed to Git, documentation, or client APK/web bundles.
4. **Separate Origins:** Web Platform Admin (`platform.pasal...`) deploys on a separate origin/CSP policy from Web Business Admin (`app.pasal...`) and Guest QR (`qr.pasal...`).
5. **Cost Discipline:** Avoid paid managed add-ons unless explicitly approved by the owner; prefer standard PostgreSQL (`pg_cron`/worker queues), open-source observability, and R2-compatible object storage with clear egress economics.
