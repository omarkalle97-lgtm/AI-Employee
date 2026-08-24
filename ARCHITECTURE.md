# AI Employee — Architecture

## Purpose

AI Employee is a bounded agent platform for lead operations. It combines LLM planning with deterministic backend enforcement: the model proposes the next tool, while Python owns validation, permissions, persistence, idempotency, and external-action boundaries.

## System Context

```mermaid
flowchart LR
    User[User / Swedish Dashboard] --> API[FastAPI Backend]
    API --> Auth[Authentication, RBAC, CSRF]
    Auth --> Agent[AI Agent / LLM Planner]
    Agent --> Calls[Dynamic Tool Calling]
    Calls --> Policy[Policy and Permission Layer]
    Policy --> Validate[Strict Backend Validation]

    Validate --> RAG[RAG / Company Knowledge]
    Validate --> CRM[SQLite CRM]
    Validate --> Tools[Internal Tools]
    Tools --> CRM
    RAG --> Agent
    CRM --> Agent

    Tools --> Gate[Human Approval Gate]
    Gate --> Admin[Authenticated Admin Action]
    Admin --> External[External Action: Gmail API]

    Queue[Work Queue] --> Worker[Worker]
    Scheduler[Scheduler] --> Queue
    Worker --> Agent
    API --> Audit[Audit Log / Metrics / Logs]
    Agent --> Audit
    Worker --> Audit
```

The external-action boundary is deliberate: Gmail Send is not an Agent tool. An Agent can prepare a draft and stop for review, but only a separate Admin request can approve and send it. `DEMO_MODE=true` blocks sending again at the backend.

## Agent Loop

```mermaid
flowchart TD
    Goal[Goal + Lead ID + Permission Mode] --> State[Load Current State]
    State --> Planner[LLM Planner]
    Planner --> Call[Select Exactly One Tool Call]
    Call --> Validate[Backend Allowlist + Pydantic Validation]
    Validate --> Policy{Policy Decision}
    Policy -->|Denied| Denied[Record Denial; No Execution]
    Policy -->|Allowed| Execute[Execute Allowlisted Tool]
    Execute --> Result[Persist Step + Return Bounded Result]
    Denied --> Result
    Result --> Next{Terminal?}
    Next -->|No| Planner
    Next -->|Complete| Complete[Completed]
    Next -->|Missing information| Input[NeedsHumanInput]
    Next -->|Sensitive next action| Approval[AwaitingHumanApproval]
    Next -->|Repeated denial| Blocked[BlockedByPolicy]
    Next -->|Step budget exhausted| Limit[MaxStepsReached]
```

The planner receives the original goal, current lead state, prior tool outcomes, permission mode, and remaining step budget. Tool order is not encoded as a fixed Python sequence. Python rules still control eligibility and safety.

## Agent Tool Catalog

| Tool | Impact | Purpose |
|---|---|---|
| `read_lead` | Read | Read the current lead record. |
| `qualify_lead` | Internal write | Score and classify a lead from recorded data. |
| `read_follow_up_task` | Read | Inspect existing task state. |
| `create_follow_up_task` | Internal write | Create one eligible, deduplicated follow-up task. |
| `read_email_draft` | Read | Inspect safe draft metadata. |
| `retrieve_company_context` | Read | Retrieve relevant RAG chunks. |
| `create_email_draft` | Internal write | Create one grounded, unsent draft. |
| `request_human_input` | Human gate | Stop when information or direction is insufficient. |
| `human_approval_gate` | Human gate | Stop before a real-world email action. |
| `complete_run` | Read/terminal | Finish a safe run when no human action remains. |

There is no shell, deletion, unrestricted filesystem, secret-reading, arbitrary-code, or Gmail-send tool.

## Permissions and Policy

`read_only` exposes only read and human-gate tools. `internal_write` also exposes qualification, task creation, and draft creation. `external_action` is reserved but deliberately grants no Gmail tool. Every selected tool is independently classified and checked again by the backend Policy Engine before execution.

This provides two layers:

1. Permission-aware tool filtering reduces invalid model choices.
2. Runtime policy evaluation prevents execution even if a forbidden call is injected.

## RAG Architecture

```mermaid
flowchart LR
    Source[knowledge/company.txt] --> Split[Paragraph-sized chunks]
    Split --> Embed[OpenAI Embeddings]
    Embed --> Store[Local embeddings.json + source hash]
    Question[Swedish question / lead interest] --> Query[Query embedding]
    Query --> Similarity[Cosine similarity]
    Store --> Similarity
    Similarity --> Top[Top 2 above threshold]
    Top --> Prompt[Grounded model context]
    Prompt --> Answer[Answer or explicit unknown-information response]
```

The current store uses `text-embedding-3-small`, 256 dimensions, and 34 Swedish chunks. Local storage is appropriate for one small synthetic knowledge base; it is not presented as a multi-tenant vector platform.

## Persistence

SQLite stores users, server-side sessions, leads, tasks, email drafts, activity logs, Agent Runs and steps, Work Items, scheduler leases, and evaluation reports. Schema initialization uses additive migrations for legacy columns. Uniqueness and transactional claims support duplicate prevention and state transitions.

The deployment uses WAL and a shared persistent volume on one host. PostgreSQL is the appropriate replacement before horizontal scaling.

## Human Approval State Machine

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Approved: Authenticated Admin approval
    Approved --> Sending: Atomic send claim
    Sending --> Sent: Gmail confirms message ID
    Sending --> Approved: Safe failure restoration
    Draft --> Draft: Agent/Worker stops; no send capability
    Sent --> Sent: Duplicate send rejected
```

Approval and send are separate CSRF-protected Admin endpoints. If Gmail fails, the draft is not marked `Sent`. A timeout is not retried automatically because delivery may be ambiguous.

## Autonomous Work

The Scheduler scans deterministic database conditions and enqueues deduplicated reasons such as unqualified leads, eligible Hot/Warm follow-up, overdue tasks, and drafts waiting for review. Workers atomically claim due items and call the same bounded Agent with the permission mode stored on the Work Item. Technical failures use bounded retries; human and policy terminal states do not loop automatically.

## Evaluation and Reliability

The Evaluation Framework runs Agent scenarios in a temporary SQLite database and persists only the report in the application database. It measures actual tool paths, before/after record counts, duplicate behavior, final status, policy denials, human intervention, latency, and token usage. Security outcomes use deterministic backend evidence rather than relying on an LLM judge.

## Security and Trust Boundaries

- PBKDF2-HMAC-SHA256 password hashing with random salts.
- Opaque server-side sessions; HttpOnly, SameSite, expiry, and production Secure cookies.
- Viewer, Operator, and Admin RBAC at API dependencies.
- CSRF protection on mutations and configurable rate limits.
- Strict request and tool schemas with unknown fields rejected.
- Backend tool allowlist, impact classification, and an eight-step cap.
- Duplicate constraints and atomic state claims.
- Security headers, structured safe logs, request IDs, and audit attribution.
- Production validation for `OPENAI_API_KEY`, `SESSION_SECRET`, and `METRICS_TOKEN` by service role.
- Gmail OAuth 2.0 with send-only scope; no passwords or App Passwords.
- `DEMO_MODE=true` rejects Gmail Send with HTTP 403 before claiming a draft.

## Runtime and Deployment

Production is split into Web, Worker, and Scheduler processes. The repository includes a non-root Python 3.12 Docker image, single-host Docker Compose topology, persistent data volume, health check, backup script, GitHub Actions, and graceful worker/scheduler shutdown.

Operational surfaces include `/health`, dependency-aware `/ready`, protected Prometheus-compatible `/metrics`, JSON logs, request correlation, queue and Agent metrics, and optional Sentry with default PII disabled.

## Known Constraints

- SQLite and in-memory rate limiting constrain the current topology to a small single-host deployment.
- Local embeddings are not suitable for large multi-company corpora.
- Gmail OAuth setup and token lifecycle remain operational responsibilities.
- The behavioral evaluation set is a portfolio regression baseline, not a formal safety certification.
- LLM planning remains nondeterministic; deterministic controls limit impact rather than guaranteeing optimal choices.
