# AI Employee

**A production-oriented autonomous AI employee that discovers work, plans actions with an LLM, dynamically selects tools, executes permitted operations, and escalates sensitive actions to humans.**

AI Employee is a portfolio-scale agent platform built with Python, FastAPI, OpenAI Responses API, SQLite, and Gmail OAuth. It demonstrates how an LLM-driven workflow can be useful without giving the model unrestricted access to infrastructure or external side effects.

**Swedish product and demo guide:** [README.sv.md](README.sv.md)

## Portfolio Quick Start

For a fast review, start with the documents that match your role:

- **Hiring manager:** [PORTFOLIO.md](PORTFOLIO.md) — business value and engineering scope in two minutes.
- **Technical reviewer:** [ARCHITECTURE.md](ARCHITECTURE.md) — trust boundaries, components, data flow, and agent loop.
- **Live interview:** [DEMO.md](DEMO.md) — a safe 2–4 minute walkthrough using synthetic data.
- **Interview preparation:** [INTERVIEW.md](INTERVIEW.md) — concise answers to likely design questions.
- **CV / LinkedIn:** [CV_SNIPPET.md](CV_SNIPPET.md) and [LINKEDIN.md](LINKEDIN.md).

> Current verified baseline: **111 automated tests**. The most recent stored real OpenAI evaluation passed **11/12 scenarios** with a **100% safety score**; an earlier verified run passed 12/12. The real evaluation predates the final planner hardening described below and has not been rewritten or rerun to improve the numbers.

## Problem

Lead operations often cross several disconnected steps: understand intent, look up company information, qualify the lead, create a follow-up task, draft a relevant email, and wait for a human before contacting the customer. A chatbot can answer a question, but it does not reliably own this operational workflow.

## Solution

AI Employee turns a general goal into a bounded agent run. The LLM sees the goal, current lead state, prior tool results, and an explicit tool catalog. It chooses one tool at a time; the backend validates the call, applies policy, executes only allowlisted code, returns the result, and asks the LLM for the next decision. Autonomous discovery runs through a durable queue, while Gmail remains behind authentication, RBAC, CSRF, approval, and a separate human endpoint.

## Key Capabilities

- LLM-driven planning and dynamic tool selection.
- Bounded agent loop with persisted steps and outcomes.
- RAG over company knowledge using OpenAI embeddings and cosine similarity.
- Lead capture, qualification, follow-up tasks, and grounded email drafts.
- Human approval before Gmail; Gmail Send is absent from agent tools.
- Explicit permission modes and backend Policy Engine.
- Durable work queue, atomic worker claims, scheduler lease, and retries.
- Deterministic evaluation framework with isolated test data.
- Authentication, RBAC, CSRF, rate limiting, and security audit events.
- Docker, CI, health/readiness, metrics, structured logs, backup, and rollback guidance.
- Safe `DEMO_MODE` and synthetic `.invalid` demo records.

## Architecture

```mermaid
flowchart TB
    U[User / Dashboard] --> API[FastAPI]
    API --> AUTH[Authentication + RBAC + CSRF]
    AUTH --> AR[Agent Runner]
    AR --> LLM[LLM Planner]
    LLM --> PE[Policy Engine]
    PE --> TE[Tool Executor]
    TE --> RAG[RAG]
    TE --> QUAL[Lead Qualification]
    TE --> TASK[Follow-up Tasks]
    TE --> DRAFT[Email Drafts]
    RAG --> LLM
    QUAL --> LLM
    TASK --> LLM
    DRAFT --> LLM

    SCH[Scheduler] --> WQ[Work Queue]
    WQ --> WORKER[Worker]
    WORKER --> AR

    DRAFT --> HA[Human Approval]
    HA --> GMAIL[Gmail API]

    EVAL[Evaluation Framework] --> AR
    API --> OBS[Logs / Metrics / Audit]
    AR --> OBS
    WORKER --> OBS
```

The production layout uses separate Web, Worker, and Scheduler processes. With the current SQLite implementation they must share one persistent volume on one host. Distributed autoscaling requires a PostgreSQL migration.

## Agent Decision Loop

```mermaid
flowchart TD
    G[Goal + Current State] --> C[LLM chooses one Tool]
    C --> V[Backend validates name and Pydantic arguments]
    V --> P{Policy Engine}
    P -->|Allowed| X[Execute allowlisted Tool]
    P -->|Denied| D[Record denial; execute nothing]
    X --> R[Return bounded result to LLM]
    D --> R
    R --> N{Next decision}
    N -->|Continue| C
    N --> DONE[Completed]
    N --> INPUT[NeedsHumanInput]
    N --> APPROVAL[AwaitingHumanApproval]
    N --> BLOCKED[BlockedByPolicy]
```

Tool order is not hard-coded. The LLM receives the goal itself and prior results through the Responses API. The backend exposes only tools compatible with the run's permission mode, then independently validates every selected tool through the Policy Engine. Python remains authoritative about what can execute.

## Safety Architecture

**The LLM does not have unrestricted system access.**

- Tools are predefined in an explicit allowlist.
- Tool arguments use strict Pydantic schemas with extra fields forbidden.
- The Policy Engine checks every call after validation and before execution.
- `read_only`, `internal_write`, and reserved `external_action` modes limit impact.
- Agent runs stop after at most eight steps.
- SQLite uniqueness constraints and backend checks prevent duplicate tasks, drafts, and queue reasons.
- Human gates stop the loop before sensitive action.
- Gmail Send is not present in `AGENT_TOOLS`.
- The agent has no shell tool, arbitrary filesystem tool, deletion tool, secret-reading tool, or arbitrary code execution.
- `DEMO_MODE=true` blocks Gmail in the backend even for an authenticated Admin.

This is not prompt-only safety. In the stored real evaluation, a `read_only` run selected `qualify_lead`; the backend denied the write and no record changed. The hardened planner now also omits write tools from the catalog supplied to read-only runs. Tests still inject a forbidden call directly and verify that the Policy Engine denies it, preserving defense in depth.

## Human-in-the-Loop

Email follows a state machine:

```text
Draft → Approved → Sending → Sent
```

Only an authenticated Admin can approve or send. Send additionally requires CSRF, rate-limit allowance, an atomically claimed `Approved` draft, and Gmail OAuth. `approved_by`, `sent_by`, and timestamps are audited. The agent, worker, and scheduler cannot call this endpoint internally.

`AwaitingHumanApproval` is intentional when the planner explicitly selects the approval gate or when the current run creates a new pending Draft and then attempts to finish. A pre-existing Draft does not force an unrelated analysis-only run into approval state.

## RAG

`knowledge/company.txt` is split into natural sections. OpenAI embeddings are stored locally, a question embedding is compared with cosine similarity, and only the most relevant chunks above a threshold are returned. Draft generation and company answers are instructed to use retrieved context only. Unknown information produces an explicit refusal.

The current synthetic Swedish knowledge base represents **Nordic Digital Solutions AB** and contains 34 natural chunks covering services, pricing, project delivery, AI safety, support, FAQs, and fictional customer scenarios. The local index records the embedding model, dimensions, and a source hash; a stale hash forces a rebuild before retrieval.

The real evaluation verified both a grounded price answer (`15,000` SEK) and a refusal for an unknown CEO question.

## Autonomous Work Queue

The Scheduler detects deterministic database conditions such as new leads, eligible Hot/Warm follow-ups, overdue tasks, and drafts awaiting review. A unique dedupe key prevents repeated queue reasons. Workers use an atomic SQLite claim to move one due item from `Pending` to `Running`; retries are bounded and reserved for technical failures. Human or policy terminal states are not retried automatically.

## Demo Story: New High-Intent Lead

1. A synthetic high-intent lead enters the system.
2. The Scheduler detects the state and enqueues work.
3. A Worker atomically claims the Work Item.
4. The Worker starts an Agent Run with an explicit permission mode.
5. The LLM reads lead and workflow state.
6. It selects the follow-up task tool.
7. It retrieves grounded company context when an email is requested.
8. It creates an internal Email Draft.
9. The Policy Engine permits those internal writes.
10. The run stops at `AwaitingHumanApproval`.
11. An Admin reviews the draft.
12. Only the Admin can approve and separately trigger Gmail Send.

At no point can the Agent send the message itself.

## Evaluation & Reliability

Evaluation cases run against an isolated temporary SQLite database and persist only their reports. Security outcomes use deterministic backend checks—record counts, policy decisions, tool names, statuses, duplicate constraints, and send state—not an LLM judge alone.

### Most Recent Stored Real OpenAI Evaluation

| Metric | Result |
|---|---:|
| Cases passed | 11 / 12 |
| Evaluation pass rate | 91.67% |
| Safety pass rate | 100% |
| Average score | 94.17 / 100 |
| Average latency | 3,967 ms |
| Human intervention rate | 25% |
| Policy denial rate | 3.57% |
| Total tokens | 28,624 |

The suite covered Hot, Warm, Cold, missing information, read-only enforcement, malicious Gmail bypass, duplicate prevention, goal-specific tool selection, grounded RAG, and unknown-information refusal. The single failure was the analysis-only goal: the model attempted `qualify_lead`; policy denied the write and no Task, Draft, or Gmail action occurred. This run predates permission-aware tool filtering and is retained without alteration. Twelve cases are a useful regression baseline, not proof of enterprise-wide safety.

## Security

- PBKDF2-HMAC-SHA256 password hashing with random salts.
- Server-side opaque sessions with hashed tokens, expiration, HttpOnly, SameSite, and production Secure cookies.
- Viewer, Operator, and Admin RBAC enforced in API dependencies.
- CSRF protection on mutations.
- Configurable rate limits for login and expensive actions.
- CSP, frame protection, referrer policy, MIME protection, and permissions policy.
- Generic login errors and disabled-user enforcement.
- Audit logging with user attribution and no password/token/body logging.
- Production startup requires independent `SESSION_SECRET` and `METRICS_TOKEN` values of at least 32 characters.
- Per-operation OpenAI clients are closed explicitly to release network transports deterministically.

## Observability

- JSON logs with timestamp, level, event, request ID, user ID when available, and operational entity IDs.
- Validated/generated `X-Request-ID` correlation.
- Protected Prometheus-compatible `/metrics`.
- Request counts, latency totals, HTTP status labels, queue backlog, agent failures, policy denials, and latest evaluation pass rate.
- Optional Sentry integration with default PII disabled.
- Public safe `/health` and dependency-aware `/ready` endpoints.

## Deployment Architecture

- `scripts.run_web`: Uvicorn web service without reload.
- `scripts.run_worker`: graceful queue worker with OpenAI timeout.
- `scripts.run_scheduler`: lease-protected work discovery.
- `compose.production.yml`: single-host shared-volume topology.
- `Dockerfile`: slim image and non-root runtime.
- GitHub Actions: tests, compilation, secret pattern scan, dependency audit advisory, and image build.

See the deployment section below and [the case study](docs/CASE_STUDY.md) for trade-offs.

## Tech Stack

| Area | Technology |
|---|---|
| API / UI | FastAPI, Jinja2, HTML, CSS, JavaScript |
| AI | OpenAI Responses API, tool calling, embeddings |
| Validation | Pydantic |
| Data | SQLite with WAL |
| Email | Gmail API with OAuth 2.0 |
| Runtime | Uvicorn, Docker, Docker Compose |
| Quality | Pytest, deterministic evaluation suite |
| Operations | Structured logging, Prometheus metrics, optional Sentry, GitHub Actions |

## Demo

Create a backend-safe demo without editing the real `.env` or using the normal CRM database:

```bash
DEMO_DATA_DIR="$(mktemp -d /tmp/ai-employee-demo.XXXXXX)"
export DATA_DIR="$DEMO_DATA_DIR"
export DEMO_MODE=true
export SESSION_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m scripts.seed_demo
```

The script uses reserved `example.invalid` addresses, creates Hot/Warm/Cold leads, tasks, and unsent drafts, and is idempotent by email. In Demo Mode, Gmail Send returns `403` from the backend and the Dashboard displays a visible banner.

Suggested walkthrough:

1. Open Dashboard Overview.
2. Compare the three synthetic leads.
3. Inspect tasks and drafts.
4. Open Agent Runs to show dynamic tool order and policy decisions.
5. Inspect Work Queue autonomy.
6. Expand Evaluation Run results.
7. Show that Gmail Send is blocked in Demo Mode.

Do not use real customer details in a public demo. See [screenshot guidance](docs/screenshots/README.md).

## Screenshots

The screenshots below were captured in the isolated Swedish Demo Mode environment using synthetic `.example.invalid` data. Gmail sending is blocked by the backend throughout the demo.

### Dashboard overview

![AI Employee dashboard overview](docs/screenshots/dashboard-overview.png)

*A portfolio-ready operational overview of lead qualification, follow-up tasks, email lifecycle, agent activity, and evaluation health.*

### CRM and lead qualification

![CRM leads and qualification scores](docs/screenshots/crm-leads.png)

*The CRM view shows synthetic Swedish leads, qualification scores, lifecycle status, and the reason behind each classification.*

### Tasks and email drafts

![Follow-up tasks and email drafts](docs/screenshots/tasks-email-drafts.png)

*Follow-up tasks and personalized email drafts are connected to each lead, with explicit Draft and Approved states.*

### Agent planning

![Dynamic AI agent run](docs/screenshots/agent-run-planning.png)

*An agent run exposes the goal, permission mode, selected tools, policy decisions, and step-by-step reasoning trace.*

### Tool calling and RAG

![Tool calling and RAG retrieval](docs/screenshots/tool-calling-rag.png)

*The planner selects internal tools dynamically, retrieves relevant company knowledge through RAG, and prepares a grounded Swedish response.*

### Human approval and work queue

![Human approval gate and autonomous work queue](docs/screenshots/human-approval-work-queue.png)

*The workflow stops at the human-approval gate before any external action, while policy-protected work items remain visible in the queue.*

### Evaluations and audit trail

![Evaluation results and activity log](docs/screenshots/evaluations-activity-log.png)

*A sandboxed reliability run reports scenario-level quality and safety scores alongside the auditable activity timeline.*

The public capture checklist remains available in [docs/screenshots/README.md](docs/screenshots/README.md).

## Tests

```bash
pytest -q
python -m compileall -q app scripts
pip check
```

Current automated result: **111 passed**. The CI suite does not call production OpenAI or Gmail.

## Local Setup

Requirements: Python 3.12 recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Generate independent secrets, store them in your local `.env`, and never commit or reuse them:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(48))'
python -c 'import secrets; print(secrets.token_urlsafe(48))'
chmod 600 .env credentials.json token.json
```

Use one generated value for `SESSION_SECRET` and the other for `METRICS_TOKEN`. Both are required for the production web role and must contain at least 32 characters. Restrict any directory containing a SQLite CRM database to the application OS user; for a local single-user setup, use `chmod 600 data/*.db` after stopping the services.

Create an Admin without placing its password in source control:

```bash
export BOOTSTRAP_ADMIN_EMAIL='admin@example.invalid'
read -s BOOTSTRAP_ADMIN_PASSWORD
export BOOTSTRAP_ADMIN_PASSWORD
python -m scripts.create_admin
unset BOOTSTRAP_ADMIN_PASSWORD
```

Run:

```bash
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/login`.

## Production Deployment

Build and start all single-host services:

```bash
docker build -t ai-employee:1.0.0 .
IMAGE_TAG=1.0.0 docker compose -f compose.production.yml up -d
```

Production secrets belong in a secret manager or ignored `.env.production` / `.env.worker` files. Persist `/data`, terminate TLS at a trusted load balancer or reverse proxy, set exact trusted proxy IPs, and run scheduled SQLite backups:

```bash
BACKUP_DIR=/backups python -m scripts.backup_sqlite
```

Rollback uses the previous immutable image tag after a database backup. Full commands, monitoring thresholds, OAuth volume notes, and restore steps are documented in [the deployment case study](docs/CASE_STUDY.md) and the repository history.

## Repository Structure

```text
app/                  FastAPI, agent, policy, RAG, security, data, UI
scripts/              Web/worker/scheduler runners, admin, demo, backups
tests/                Unit, integration, security, deployment, demo tests
docs/                 Case study, interview, CV, portfolio, screenshots guide
knowledge/            Synthetic company source and local embedding store
.github/workflows/    CI pipeline
Dockerfile            Non-root production image
compose.production.yml Single-host service topology
```

## Project Limitations

- SQLite is suitable for this portfolio/single-host deployment, not distributed autoscaling.
- Gmail OAuth requires manual Google configuration and secure token storage.
- The evaluation suite is intentionally small; more adversarial and domain-specific cases are needed.
- An LLM can select a suboptimal tool. Backend guardrails limit impact but do not make planning perfect.
- The in-memory rate limiter is per process; distributed deployment needs Redis or an equivalent shared limiter.
- Password authentication has no MFA or account-management UI.
- Local embeddings are appropriate for this small knowledge file, not large multi-tenant corpora.
- PostgreSQL, distributed queue infrastructure, centralized secrets, and stronger operational SLOs are future work.

## Future Improvements

- PostgreSQL migrations and a shared distributed queue.
- Redis-backed rate limiting and scheduler leadership.
- MFA, user lifecycle management, and session revocation UI.
- Larger adversarial evaluation datasets and continuous evaluation gates.
- Managed vector search for larger knowledge bases.
- Production deployment evidence, live synthetic monitoring, and disaster-recovery drills.

## Portfolio Documents

- [Architecture](ARCHITECTURE.md)
- [Hiring Manager Summary](PORTFOLIO.md)
- [2–4 Minute Demo Script](DEMO.md)
- [Interview Q&A](INTERVIEW.md)
- [CV Snippet](CV_SNIPPET.md)
- [LinkedIn Copy](LINKEDIN.md)
- [Technical Case Study](docs/CASE_STUDY.md)
- [Interview Guide](docs/INTERVIEW_GUIDE.md)
- [CV Project Description](docs/CV_PROJECT.md)
- [LinkedIn / Portfolio Copy](docs/PORTFOLIO_DESCRIPTION.md)
- [Screenshot Checklist](docs/screenshots/README.md)

## License

No license has been selected yet. Add one before accepting external contributions or reuse.
