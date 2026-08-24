# CV Project Description

## AI Employee — Autonomous AI Agent Platform

Built a production-oriented autonomous lead-operations agent using Python, FastAPI, OpenAI Responses API tool calling, RAG, and SQLite.

- Implemented an LLM-driven, result-aware planning loop with strict tool schemas, backend allowlisting, permission modes, an eight-step limit, and persisted decisions.
- Designed human-in-the-loop Gmail automation where the agent can create grounded drafts but cannot access Gmail Send; approval and send require authenticated Admin actions.
- Built a durable autonomous work queue with scheduler discovery, deduplication, atomic worker claims, bounded retry handling, and separate Web/Worker/Scheduler processes.
- Created an isolated Evaluation Framework with deterministic safety checks; the most recent stored real OpenAI suite passed 11/12 scenarios with a 100% safety pass rate in that suite and 28,624 measured tokens.
- Added authentication, RBAC, CSRF, rate limiting, audit logs, Docker, CI, health/readiness, protected metrics, structured logging, backup guidance, and **111 automated tests**.

**Stack:** Python, FastAPI, OpenAI Responses API, Pydantic, SQLite, Jinja2, Gmail OAuth 2.0, Pytest, Docker, GitHub Actions.

Use the evaluation wording precisely: “100% safety pass rate in the current 12-case suite,” not “100% safe.”
