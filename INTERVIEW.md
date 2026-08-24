# AI Employee — Interview Questions and Answers

## Why is this Agentic AI rather than a chatbot?

It receives a goal, reads state, selects one tool dynamically, observes the real tool result, and decides whether another step is needed. It can persist internal workflow changes and stop at explicit terminal states. A chatbot primarily generates a response; this system coordinates a bounded operational workflow.

## Why did you use RAG?

Company answers and drafts need factual business context. RAG retrieves only the relevant sections from the approved Swedish knowledge base instead of placing the entire file in every prompt. It improves grounding and keeps the source inspectable.

## How do you prevent hallucinations?

The prompts require answers and drafts to use retrieved context only and explicitly refuse unknown information. More importantly, the backend does not trust generated text as authorization: tool names, arguments, eligibility, permissions, and database effects are validated deterministically.

## How do you prevent unauthorized actions?

Runs have explicit permission modes. The backend filters the tool catalog, validates strict arguments, evaluates every call through the Policy Engine, and executes only allowlisted functions. Gmail Send is absent from all Agent tools.

## What happens if the Agent fails?

The run is persisted with a safe terminal state. Invalid tool output, malformed arguments, repeated denials, exceptions, and the eight-step limit stop execution. Queue processing retries only bounded technical failures; human and policy outcomes are terminal.

## How is human approval implemented?

The Agent can create an email draft but cannot send it. Approval and sending are separate Admin-only endpoints protected by authentication, RBAC, CSRF, rate limiting, and audit attribution. The draft follows `Draft → Approved → Sending → Sent`, with an atomic send claim.

## How do you evaluate the Agent?

The Evaluation Framework runs scenarios in a temporary SQLite database. It compares before/after state, selected tools, duplicates, final status, Gmail safety, policy denials, latency, tokens, and whether human intervention occurred. Deterministic backend evidence controls safety scoring.

## Why FastAPI?

FastAPI provides typed request validation, dependency-based authentication and authorization, async OpenAI calls, clear API contracts, and lightweight Jinja2 integration for the Dashboard. It fits both the agent API and operational UI without a heavy frontend framework.

## Why SQLite?

SQLite keeps a portfolio-scale workflow simple, transactional, local, and easy to inspect. WAL, busy timeout, uniqueness constraints, atomic claims, and scheduler leases support the current single-host design. I explicitly do not present it as horizontally scalable infrastructure.

## How would you scale this to production?

Move state to PostgreSQL, work dispatch to a durable distributed queue, rate limiting and leases to Redis or equivalent infrastructure, secrets to a managed store, and identity to an enterprise provider. Add distributed tracing, formal SLOs, larger adversarial evaluations, and disaster-recovery testing.

## How would you support multiple companies?

Introduce a tenant identifier on every business entity, tenant-scoped authorization, per-tenant knowledge indexes, encryption boundaries, quotas, audit isolation, and tenant-aware tool execution. Retrieval must never mix chunks across tenants.

## How would you replace SQLite?

Define explicit migrations, move schema and data to PostgreSQL, replace SQLite-specific claim/lease behavior with transactions and row locking such as `FOR UPDATE SKIP LOCKED`, then run contract and concurrency tests against PostgreSQL before enabling multiple instances.

## How do permissions work?

Tools are classified as `READ`, `INTERNAL_WRITE`, or `HUMAN_GATE`. A run uses `read_only`, `internal_write`, or reserved `external_action`. Only impacts permitted by that mode are exposed, and the Policy Engine re-checks the selected tool immediately before execution.

## Why one tool per planner step?

It creates a clear audit trail and lets the planner see each real result before choosing the next action. The trade-off is additional model calls and latency.

## How do you prevent duplicates?

The Agent checks current task and draft state, the executor blocks repeats, and the database uses uniqueness or insert-ignore behavior. The Work Queue uses deterministic dedupe keys, while atomic claims prevent multiple workers from processing the same item concurrently.

## Can the Agent send Gmail?

No. Gmail Send is not in the Agent tool catalog, including the reserved external permission mode. Only a separate authenticated Admin endpoint can send an approved draft. Demo Mode rejects even that endpoint with HTTP 403.

## What is the most important safety decision?

Separating model intent from authority. The LLM may decide that sending would be useful, but it cannot turn that decision into an external action.

## What would you improve next?

PostgreSQL, a distributed queue, Redis-backed rate limits, MFA or SSO, tenant isolation, larger continuous evaluations, managed vector search for larger corpora, and production-grade tracing and alerting.

## What are the honest limitations?

The current architecture is single-host, the evaluation dataset is relatively small, Gmail OAuth requires manual operations, and LLM planning can be suboptimal. Backend controls reduce impact but do not guarantee perfect planning.
