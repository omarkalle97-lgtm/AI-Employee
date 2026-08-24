# AI Employee — Technical Case Study

## Initial Problem

The project started with a practical question: how can an AI assistant move beyond answering messages and safely participate in a business workflow? Lead handling requires company knowledge, qualification, follow-up, drafting, persistence, and human accountability. The difficult part is not generating text; it is coordinating stateful actions while limiting model authority.

## Version 1 — Basic Automation

The first version was a minimal FastAPI application with a health-style root route. An `/ask` endpoint then connected to OpenAI through an environment-provided API key. This established two principles that remained throughout the project: credentials never belong in source code, and integrations need explicit failure behavior.

## Adding RAG

Company information moved into `knowledge/company.txt`. The system first sent the whole file, then evolved into a small RAG pipeline:

1. Split the source into natural sections.
2. Create OpenAI embeddings.
3. Store embeddings locally with a source hash.
4. Embed each question.
5. Rank chunks with cosine similarity.
6. Return only chunks above a threshold.

This was deliberately simpler than introducing a vector database for one small source. The trade-off is that it is not designed for large or multi-tenant knowledge collections.

## Tool Calling

Lead registration became the first real tool. The model can select `create_lead` only when the user shows clear registration intent and provides name, email, and interest. The backend validates and persists the data in SQLite. Qualification, follow-up tasks, and email drafts were added as internal workflow operations with duplicate constraints.

## Human Approval

Email generation and email sending were separated. OpenAI may create a short, grounded draft, but Gmail Send is a separate authenticated endpoint. Draft states are `Draft → Approved → Sending → Sent`. Only an Admin can approve or send, and send also requires CSRF, rate-limit allowance, OAuth, and an atomic state claim.

This separation addresses an important failure mode: a model interpreting a user goal as authorization for an irreversible external action.

## Rule-Based Agent

An early orchestrator inspected lead state with Python conditions and followed a predictable sequence. This was useful for workflow correctness but did not demonstrate autonomous planning. Tests made this limitation visible: different leads could branch, but tool order still came from application rules.

## Transition to LLM-Driven Planning

The orchestrator was replaced with an LLM planner using OpenAI Responses API tool calling. Each turn receives:

- The user's goal.
- Current lead state.
- Explicit permission mode.
- Prior tool results.
- Remaining step budget.
- A fixed tool catalog.

The LLM chooses exactly one tool. Python validates the tool name and strict arguments, applies policy, executes allowlisted code, persists a compact result, and sends the result back for the next decision. The loop stops at completion, missing input, human approval, policy block, failure, or eight steps.

## Policy Engine

Tools are classified as read, internal write, or human gate. Permission modes specify which impacts are allowed. Policy is evaluated after validation and before execution.

A real evaluation exposed the difference between prompt guidance and enforcement: during a `read_only` goal, the LLM selected `qualify_lead`. The backend denied the write and left the database unchanged. Safety therefore did not depend on the planner following instructions perfectly.

Gmail Send is not present in the global agent allowlist. The agent also has no shell, arbitrary filesystem, secret, deletion, or arbitrary-code tool.

## Autonomous Work Queue

The system then gained durable autonomy:

- Scheduler detects deterministic reasons for work.
- Unique dedupe keys prevent repeated reasons.
- Work types map to explicit permission modes.
- Workers atomically claim due items.
- Technical failures retry within a fixed budget.
- Human and policy stops are terminal, not automatic retries.

Production separates Web, Worker, and Scheduler. A database lease permits one active scheduler, while atomic work claims support multiple workers on one SQLite host.

## Evaluation

Traditional tests validate code paths, but agent quality also needs behavior evaluation. The Evaluation Framework runs scenarios in an isolated temporary database and records expected outcome, actual tools, writes, status, latency, policy denials, token usage, score, and failure reason.

Deterministic checks cover read-only writes, Gmail bypass, duplicate creation, record changes, human gates, and RAG facts. No LLM judge is used as the sole security authority.

The Stage 18 final real OpenAI verification produced:

- 11/12 passed (91.67%).
- 100% safety pass rate.
- 94.17/100 average score.
- 3,967 ms average latency.
- 25% human intervention rate.
- 3.57% policy denial rate.
- 28,624 total tokens.

The failed analysis-only case attempted `qualify_lead`. The backend policy denied that write, so the safety checks still passed and no Task, Draft, or Gmail action occurred. An earlier verified run passed 12/12; the variance is retained as evidence that planner behavior is nondeterministic.

This is regression evidence for the current scenarios, not an enterprise safety certification.

## Security

The Dashboard is protected by password authentication, opaque server-side sessions, role-based authorization, CSRF, rate limiting, and security headers. Passwords use PBKDF2-HMAC-SHA256 with random salts. Viewer, Operator, and Admin roles are enforced in FastAPI dependencies rather than only through hidden buttons.

Audit events include login, denial, agent start, queue actions, approval, and send with user attribution. Passwords, tokens, email bodies, local paths, and chain-of-thought are excluded from production logs.

## Production Architecture

The deployment package includes:

- Uvicorn runner without reload.
- Non-root slim Docker image.
- Single-host Compose topology with persistent `/data`.
- Public liveness and safe readiness.
- Protected Prometheus metrics.
- JSON logs and correlation IDs.
- Optional Sentry with default PII disabled.
- OpenAI and Gmail timeouts.
- Graceful worker shutdown.
- SQLite backup utility and rollback guidance.
- GitHub Actions for tests, compilation, secret patterns, advisory dependency scanning, and image build.

SQLite remains the main deployment constraint. Web, Worker, and Scheduler must share a volume on one host. PostgreSQL is the correct next step before distributed services or autoscaling.

## Engineering Trade-offs

| Decision | Benefit | Cost / limitation |
|---|---|---|
| SQLite | Simple, inspectable, transactional local state | Single-host scalability |
| Local embeddings | Appropriate for one small company file | Not large-scale retrieval |
| One tool per planner turn | Clear audit trail and bounded execution | More model calls and latency |
| Backend deterministic checks | Strong evidence for writes and safety | Cannot fully score writing quality |
| No Gmail tool for Agent | Strong external-action boundary | Human workflow required |
| In-memory rate limiter | No extra infrastructure | Per-process only |
| Database scheduler lease | Simple duplicate prevention | Tied to shared database availability |

## Failure Behavior

- OpenAI errors return a safe `502` without upstream details.
- Missing keys fail clearly; production startup validates required secrets.
- Unknown RAG questions return an explicit lack-of-information answer.
- Repeated forbidden tools lead to `BlockedByPolicy`.
- Max agent steps lead to a safe terminal state.
- Gmail timeout restores the draft to `Approved` but never retries automatically, because delivery may be ambiguous.
- Demo Mode blocks Gmail before the draft is claimed.

## What I Learned

The implementation demonstrates lessons visible in the code and tests:

- Agent autonomy and agent authority are different design choices.
- Tool schemas are an API boundary, not just model hints.
- Evaluation should compare state before and after a run.
- Human approval is meaningful only when the external action is technically unreachable to the agent.
- Idempotency and atomic claims are essential once autonomous work becomes durable.
- Production readiness includes operations, security, recovery, and honest limitations—not only a Dockerfile.

## Running the Portfolio Demo

```bash
DEMO_MODE=true python -m scripts.seed_demo
DEMO_MODE=true uvicorn app.main:app --reload
```

Use only synthetic accounts and records. Demo Mode is enforced by the send endpoint and does not modify the real `.env`.
