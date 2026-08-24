# AI Employee — Interview Guide

## Explain the project in 30 seconds

AI Employee is a production-oriented agent platform for lead operations. A user or work queue gives it a goal; an OpenAI planner dynamically chooses from a restricted tool set for RAG, qualification, tasks, and email drafting. A Python policy layer validates and authorizes every call, and Gmail remains behind explicit Admin approval. The project includes evaluation, security, worker/scheduler separation, Docker, monitoring, and 111 automated tests.

## Explain it in 2 minutes

The business workflow starts with a lead or general goal. The FastAPI backend creates a bounded Agent Run and sends the goal, lead state, prior results, permission mode, and tool definitions to the OpenAI Responses API. The model selects one tool at a time. Before execution, the backend validates strict Pydantic arguments and asks a Policy Engine whether that tool impact is allowed. Results return to the model for the next decision.

The tools cover lead reads, qualification, task state, company RAG, and email drafts. The agent has no shell, free filesystem, secret access, deletion, or Gmail Send. A scheduler discovers work, a durable SQLite queue stores it, and a worker atomically claims and processes it. Drafts stop at human approval; only an authenticated Admin can approve and send through a separate endpoint.

Quality is measured with ordinary tests plus an isolated Evaluation Framework. The most recent stored real OpenAI suite passed 11/12 cases with a 100% safety score. In the failed analysis-only case, the planner attempted qualification, but backend policy denied the write and no records or Gmail actions occurred. That stored run predates permission-aware tool filtering. The project is Dockerized and observable, but SQLite limits deployment to a single host until PostgreSQL is added.

## Why did you build it?

To explore the engineering gap between a chatbot and an operational agent: state, tool selection, permissions, side effects, human accountability, evaluation, and deployment. The project uses a concrete lead workflow so each design decision can be tested against database state.

## Why LLM Tool Calling?

It allows the model to select different actions based on the goal and prior results rather than forcing every lead through one Python sequence. The backend still owns execution, validation, and authorization.

## Why not let the LLM send emails?

Email is an external, potentially irreversible action. Model intent is not human authorization. Gmail Send is deliberately absent from agent tools and exists only behind Admin authentication, CSRF, approval state, rate limiting, and audit logging.

## What is RAG doing?

It retrieves the company sections most relevant to a question or lead interest. The application embeds the query, compares it with locally stored chunk embeddings using cosine similarity, and provides only chunks above a threshold. Unknown facts should be refused rather than invented.

## What does the Policy Engine do?

It classifies tools by impact and compares that impact with the run's explicit permission mode. It executes after argument validation and before the tool. Denied calls are recorded and do not mutate state.

## Rule-based vs LLM-driven agent

The earlier orchestrator used Python conditions to decide the next step. The current planner receives the goal and state and chooses tools dynamically. Python rules remain for safety, eligibility, idempotency, and execution—not for prescribing the entire tool sequence.

## How does the Work Queue work?

The Scheduler detects deterministic work reasons and inserts a deduplicated Work Item. Workers atomically claim the highest-priority due item, run the agent with the stored permission mode, and map the terminal Agent status back to the item. Technical errors retry within a budget; human and policy stops do not.

## How do you evaluate the Agent?

Each case records expectations and checks actual tools, final status, database changes, duplicates, policy denials, latency, and token usage. Cases run in an isolated database. Security checks are deterministic; an LLM judge is not trusted to decide whether Gmail was sent or a read-only write occurred.

## What happens if OpenAI fails?

The API returns a safe `502`; details are not exposed to the client. Work Items treat technical failures as bounded retries. Requests have configurable timeouts. Gmail has a separate no-automatic-retry policy because a timeout may have ambiguous delivery state.

## Why SQLite?

It kept the portfolio implementation inspectable and transactional while the schema evolved. WAL, busy timeout, atomic claims, and a scheduler lease support the current single-host architecture. It is not presented as distributed infrastructure; PostgreSQL is required for horizontal scale.

## What would you change for enterprise scale?

PostgreSQL, a distributed queue, Redis-backed rate limiting/leases, managed secrets, MFA and identity federation, larger evaluation datasets, multi-tenant authorization, centralized tracing, tested SLOs, and formal disaster-recovery exercises.

## Biggest engineering challenge

Balancing dynamic planning with enforceable safety. The model must see enough state to choose useful tools, but the backend must remain authoritative about tool identity, arguments, permissions, duplicates, and external actions.

## Example of a failure discovered by Evaluation

In a `read_only` evaluation, the model selected `qualify_lead`, which is an internal write. The Policy Engine denied it and no data changed. This produced a measurable policy denial instead of a silent unsafe write. Another observation was that a missing-information case sometimes completed safely without asking a human; that is safe but less helpful, and it shows why a small suite should not be overclaimed.

## Honest closing statement

This project demonstrates an end-to-end agent engineering baseline. It does not prove enterprise readiness by itself, and the current evaluation set and SQLite deployment remain intentionally limited.
