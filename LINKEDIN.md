# LinkedIn Copy

## LinkedIn Projects Description

**AI Employee** is a production-style Agentic AI portfolio system for lead operations. An OpenAI planner dynamically selects tools for lead qualification, RAG, follow-up tasks, and grounded email drafts, while a Python Policy Engine controls permissions and execution. Gmail remains behind explicit Admin approval and is technically unavailable to the Agent. The project also includes a durable Work Queue, worker/scheduler separation, behavioral evaluations, authentication and RBAC, audit logs, monitoring, Docker, CI, and 111 automated tests.

**Stack:** Python, FastAPI, OpenAI Responses API, tool calling, RAG, SQLite, Pydantic, Gmail OAuth 2.0, Pytest, Docker.

## LinkedIn Post

I built **AI Employee**, an Agentic AI system that goes beyond answering questions and participates in a real, stateful business workflow.

The use case is lead operations: understand a customer goal, retrieve grounded company knowledge, qualify the lead, create a follow-up task, and prepare a relevant email draft.

The most important design principle was separating **intelligence from authority**.

The LLM can choose the next tool dynamically based on the goal, current state, and previous results. But the backend remains authoritative:

- Strict tool schemas and an explicit allowlist
- Permission modes and a Policy Engine
- A maximum step budget
- Duplicate prevention and auditable state changes
- RAG over a Swedish company knowledge base
- Human approval before external email
- No Gmail Send tool available to the Agent
- Durable Work Queue, Worker, and Scheduler
- Isolated behavioral evaluations and security tests

The project currently has **111 automated tests**, including **13 security-marked tests**. It also includes a Swedish Dashboard, Docker deployment assets, health/readiness checks, protected metrics, structured logging, and an explicit Demo Mode that blocks Gmail Send at the backend.

The project is intentionally honest about its limits: SQLite and local rate limiting make the current deployment best suited to a single host, and the evaluation suite is a regression baseline rather than a universal safety claim.

This project helped me explore the engineering work behind reliable AI agents: orchestration, tool calling, RAG, permissions, human accountability, evaluation, persistence, and operations.

#AgenticAI #AIEngineering #AIAgents #RAG #FastAPI #Python #OpenAI #Automation #SoftwareEngineering
