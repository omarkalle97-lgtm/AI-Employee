# CV Snippet

## AI Employee — Agentic Lead Operations Platform

Built a production-oriented AI agent that dynamically plans and executes safe lead-management workflows using grounded company knowledge and backend-enforced permissions.

- Implemented a bounded OpenAI Responses API planning loop with dynamic tool selection, strict Pydantic schemas, permission-aware tool exposure, and persisted decision traces.
- Built RAG over a Swedish B2B knowledge base using OpenAI embeddings, local source-hash validation, cosine similarity, and grounded response constraints.
- Developed CRM workflows for lead capture, qualification, follow-up tasks, and personalized email drafts with duplicate prevention and SQLite persistence.
- Designed Human-in-the-Loop Gmail automation where the Agent cannot send email; Admin approval, CSRF, RBAC, atomic state transitions, and audit logging protect external actions.
- Added a durable scheduler/queue/worker workflow, bounded retries, isolated behavioral evaluations, health/readiness, protected metrics, structured logs, Docker, and CI.
- Verified **111 automated tests**, including **25 focused security tests**, while preserving a backend-enforced Demo Mode that blocks Gmail Send.

**Technologies:** Python, FastAPI, OpenAI Responses API, tool calling, embeddings, RAG, Pydantic, SQLite, Jinja2, Gmail OAuth 2.0, Pytest, Docker, Docker Compose, GitHub Actions, Prometheus-compatible metrics, Sentry.
