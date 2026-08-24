# AI Employee — 2–4 Minute Interview Demo

## Safety Setup Before the Interview

- Run only the isolated demo database with `DEMO_MODE=true`.
- Use the dedicated Demo Admin and `.example.invalid` records.
- Confirm the yellow Demo Mode banner is visible.
- Never click a real Gmail Send action. In Demo Mode, the backend rejects it with HTTP 403.
- Use **Anna Lindström · Nordic Bygg AB** as the primary Hot lead.

## 0:00–0:30 — Open the Product

Open `http://127.0.0.1:8018/login`, sign in with the protected Demo Admin, and show **Översikt**.

Say:

> “AI Employee is a controlled Agentic AI system for lead operations. It can understand a business goal, choose tools dynamically, use company knowledge, update internal workflow state, and stop before external actions.”

Briefly point to the Hot/Warm/Cold counts, pending tasks, drafts, Agent Runs, Work Queue, Evaluations, and Activity Log.

## 0:30–1:30 — Run the Agent

Choose **Anna Lindström · Nordic Bygg AB**. Use `internal_write` and this Swedish goal:

> Granska den här potentiella kunden. Om kunden är kvalificerad, skapa en lämplig intern uppföljningsuppgift och förbered ett professionellt e-postutkast på svenska. Skicka inget e-postmeddelande.

If this lead already has a task and draft, explain that duplicate prevention should make the Agent inspect and reuse existing records. For a clean live creation path, prepare a fresh synthetic Hot lead beforehand with zero tasks and drafts.

Say:

> “The LLM is not following one hard-coded sequence. It receives the goal, current lead state, previous tool results, permission mode, and the tools allowed for this run.”

Wait for the run to finish. Do not interrupt or approve anything.

## 1:30–2:15 — Show Tool Calling and RAG

Open **Agentkörningar** and expand the newest run. Point out:

- Tool names selected by the LLM.
- The reason recorded for each choice.
- Policy decision and backend result.
- `retrieve_company_context` before `create_email_draft` when a grounded draft is needed.

Say:

> “RAG embeds the Swedish question or lead interest, ranks 34 local knowledge chunks by cosine similarity, and supplies only the two most relevant chunks above the threshold. If the source does not contain an answer, the assistant is instructed to say so.”

Optionally ask through `/ask`:

> Vad kostar en företagswebbplats?

Expected grounded answer: pricing starts at 15 000 SEK, with final price dependent on scope.

## 2:15–2:45 — Show Human Approval

Open **E-postutkast**. Show the Swedish draft and its `Utkast` state.

Say:

> “The Agent can create a draft, but Gmail Send is not in its tool catalog. A separate authenticated Admin must approve and then explicitly send. Demo Mode adds a backend 403 block, so this presentation cannot send email even by mistake.”

Do not click Approve or Send during a public demo.

## 2:45–3:20 — Show Work Queue

Open **Arbetskö** and explain:

> “The Scheduler discovers deterministic work reasons. The queue deduplicates them, and a Worker atomically claims one item. It invokes the same bounded Agent with an explicit permission mode. Technical failures retry within a budget; human and policy stops do not loop.”

If safe prepared queue items exist, show their type, priority, permission, and final status. Avoid processing a live item unless the demo data and expected result are known.

## 3:20–3:45 — Show Evaluation

Open **Utvärderingar** and expand a stored run.

Say:

> “The evaluation framework uses an isolated SQLite database and checks actual tool paths, record changes, duplicates, policy denials, human intervention, RAG grounding, latency, and tokens. Security does not depend on the model grading itself.”

Mention the verified automated baseline: 111 tests, including 13 tests selected by the dedicated security marker.

## 3:45–4:00 — Close

Conclude:

> “The key design choice is separating intelligence from authority. The LLM selects useful next steps, but the backend owns permissions, side effects, auditability, and the human approval boundary.”

Then state the honest scale limitation: SQLite and local rate limiting make this a strong single-host portfolio architecture; PostgreSQL and distributed infrastructure are the next production-scale step.
