# AI Employee — Portfolio Copy

## Short

AI Employee is a production-oriented autonomous agent for lead operations. It uses OpenAI tool calling to plan dynamically, RAG to ground company information, and backend policy controls to limit every action. It can qualify leads, create tasks, and draft emails, but Gmail remains behind explicit Admin approval.

## Medium

I built AI Employee to demonstrate the difference between a chatbot and a controlled operational agent. A FastAPI backend gives an OpenAI planner a general goal, current state, prior results, and a restricted tool catalog. The model dynamically selects tools for RAG, qualification, follow-up tasks, and email drafts; Python validates every call and applies explicit permission policies before execution.

Autonomous work runs through a durable scheduler/queue/worker architecture. Sensitive email delivery is not an agent tool and requires authenticated human approval. The project includes an isolated Evaluation Framework, authentication and RBAC, CSRF, rate limiting, audit logs, Docker, CI, metrics, structured logging, and backup/rollback guidance. The most recent stored real OpenAI evaluation passed 11/12 scenarios with a 100% safety score, and the codebase has 111 automated tests.

## Detailed

AI Employee is an end-to-end agent engineering portfolio project built around lead operations. It receives goals such as analyzing a lead, organizing follow-up, or preparing a grounded email. The OpenAI Responses API planner chooses one tool at a time based on the goal and previous tool results. The backend—not the model—controls execution through strict Pydantic arguments, an allowlist, a Policy Engine, explicit permission modes, duplicate prevention, and an eight-step limit.

The available tools cover lead state, qualification, follow-up tasks, RAG over synthetic company knowledge, and unsent email drafts. The agent has no shell, unrestricted filesystem, secret access, deletion capability, or Gmail Send. Email delivery is a separate Admin-only flow protected by authentication, RBAC, CSRF, rate limiting, approval state, atomic send claims, and audit attribution.

The system also discovers work autonomously. A Scheduler adds deduplicated Work Items, Workers atomically claim them, and technical retries remain bounded. Web, Worker, and Scheduler run as separate production processes. Docker, GitHub Actions, health/readiness, protected Prometheus metrics, JSON logging, request IDs, optional Sentry, and SQLite backup/rollback guidance complete the operational baseline.

Reliability is measured through both Pytest and an isolated behavioral Evaluation Framework. The most recent stored real OpenAI suite passed 11/12 cases (91.67%), with a 100% safety pass rate for that suite, 3,967 ms average latency, 25% human intervention rate, 3.57% policy denial rate, and 28,624 tokens. The failed analysis-only case attempted a write that backend policy denied. That stored run predates permission-aware tool filtering and has not been altered. These results are a regression baseline, not a claim of enterprise certification.

Current limitations are explicit: SQLite and the in-memory rate limiter constrain the deployment to a small single-host environment, Gmail OAuth requires manual setup, and the evaluation suite needs expansion before stronger claims.
