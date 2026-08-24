# CV Project Description

## AI Employee — Agentic Lead Operations System

Built a production-style lead-operations agent using Python, FastAPI, OpenAI Responses API tool calling, RAG, and SQLite.

- Implemented an LLM-driven, result-aware planning loop with strict tool schemas, backend allowlisting, permission modes, an eight-step limit, and persisted decisions.
- Designed human-in-the-loop Gmail automation where the agent can create grounded drafts but cannot access Gmail Send; approval and send require authenticated Admin actions.
- Built a durable autonomous work queue with scheduler discovery, deduplication, atomic worker claims, bounded retry handling, and separate Web/Worker/Scheduler processes.
- Created an isolated 12-case Evaluation Framework with deterministic checks for state changes, tool paths, policy decisions, duplicates, RAG grounding, and Gmail safety.
- Added authentication, RBAC, CSRF, rate limiting, audit logs, Docker, CI, health/readiness, protected metrics, structured logging, backup guidance, and **111 automated tests**, including **13 security-marked tests**.

**Stack:** Python, FastAPI, OpenAI Responses API, Pydantic, SQLite, Jinja2, Gmail OAuth 2.0, Pytest, Docker, GitHub Actions.

Do not present a live evaluation score without rerunning the suite and recording the model and run context.
