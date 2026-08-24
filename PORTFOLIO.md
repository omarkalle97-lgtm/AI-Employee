# AI Employee — Hiring Manager Summary

## What I Built

AI Employee is an end-to-end Agentic AI platform for lead operations. It accepts a business goal, lets an LLM choose the next safe tool dynamically, persists state and decisions, and stops before sensitive external actions.

## Problem It Solves

Lead follow-up is usually fragmented across CRM records, company knowledge, qualification, internal tasks, and customer email. A chatbot can generate text, but it does not safely coordinate this stateful workflow. AI Employee turns the process into an auditable agent workflow while keeping authority in the backend.

## Technical Responsibilities Demonstrated

- Designed a result-aware OpenAI tool-calling loop with bounded execution.
- Built RAG over a professional Swedish synthetic knowledge base.
- Implemented CRM persistence, lead qualification, follow-up tasks, and grounded email drafts.
- Separated model autonomy from external authority through a Policy Engine and Human-in-the-Loop approval.
- Added a durable Work Queue with scheduler discovery, atomic worker claims, deduplication, and bounded retries.
- Built deterministic behavioral evaluations, security controls, observability, Docker deployment assets, and automated tests.

## Important Engineering Decisions

1. **The model proposes; Python disposes.** Tool identity, arguments, permission, eligibility, duplicates, and execution are backend-controlled.
2. **Gmail is not an Agent tool.** Email delivery is a separate Admin-only action after explicit approval.
3. **One tool per planner turn.** This makes each decision inspectable and returns real results before the next decision.
4. **RAG matches the current scale.** Local embeddings and cosine similarity are sufficient for one small knowledge source without introducing unnecessary vector infrastructure.
5. **Evaluation checks state.** Safety is measured through database changes, statuses, tool calls, and policy decisions—not model self-reporting.

## Safety and Reliability

The system uses strict schemas, an allowlist, permission-aware tool exposure, runtime policy checks, RBAC, CSRF, rate limiting, duplicate constraints, a maximum of eight Agent steps, auditable events, and an isolated evaluation database. `DEMO_MODE` blocks Gmail at the backend.

## Verified Results

- **111 automated tests passing.**
- **25 focused security tests passing.**
- Current RAG source/index consistency verified: 34 source chunks and 34 indexed chunks.
- A stored real OpenAI evaluation provides a 12-scenario regression baseline; the latest stored run passed 11/12 with no Gmail safety failure. This is evidence for those scenarios, not a claim of universal safety.

## What This Demonstrates

This project demonstrates practical skills in Agentic AI design, OpenAI tool calling, RAG, backend authorization, human approval, stateful workflows, evaluation engineering, API security, persistence, background processing, observability, and honest production trade-off analysis.
