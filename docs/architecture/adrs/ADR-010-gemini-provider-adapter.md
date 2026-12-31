# ADR-010: Provider-Neutral Gemini Integration Adapter

- **Status:** **Proposed (Pending Owner Approval)**
- **Decision Authority:** Architecture Proposal (Requires Owner Sign-Off)
- **Date:** Wave 0A Baseline

---

## Context

`ChefAI` and `BusinessBrain` deliver high-value culinary and operational intelligence, but coupling business modules directly to one vendor's LLM SDK creates lock-in, complicates offline/CI testing, and risks unguarded model calls bypassing permissions or quotas.

## Proposal

Route all AI features through **`IntelligenceOS`**, backed by a **Provider-Neutral `LlmProviderPort` Adapter** with **Google Gemini** (`@google/genai` server-side SDK) as the primary adapter implementation:
- Domain modules (`ChefAI`, `BusinessBrain`) depend solely on internal `IntelligenceOS` contracts (typed requests, structured JSON proposal schemas, deterministic safety validators).
- `IntelligenceOS` enforces `AccessOS` branch permissions, `SubscriptionOS` token quotas, PII minimization, tool allowlists, and output validation *before and after* calling the provider adapter.
- API keys (`GEMINI_API_KEY`) reside strictly server-side; client apps never call LLM endpoints directly.
- Deterministic mock/replay adapters enable fast, zero-cost CI testing of prompt-injection and safety rules.

## Alternatives Considered

1. **Direct Gemini Calls from Feature Controllers:** Rejected because it fragments quota metering, audit logging, and safety validation, and locks modules to one SDK.
2. **Unconstrained Agentic SQL/Tool Calling:** Rejected due to unacceptable multi-tenant, financial, and food-safety risks.

## Consequences

- **Positive:** Clean provider replaceability, centralized cost metering and evaluation, deterministic food/allergen/financial guardrails, and zero client secret exposure.
- **Trade-off:** Slightly higher initial gateway abstraction work inside `IntelligenceOS` before adding new AI workflows.
