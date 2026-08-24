# Screenshot Checklist

Capture screenshots manually from `DEMO_MODE=true` with synthetic `example.invalid` records. Crop browser chrome where appropriate, keep labels readable, and never expose `.env`, credentials, tokens, real customer emails, OAuth screens, terminal history containing secrets, or full production paths.

## 1. Dashboard Overview

Show the summary cards, current role, system status, and the yellow Demo Mode banner. Use synthetic counts that are visible in the application; do not edit numbers into the image.

## 2. Leads

Show the Hot, Warm, and Cold demo leads with score, status, interest, qualification reason, and `.invalid` email addresses. Include enough rows to demonstrate different paths.

## 3. Agent Runs

Show one completed run with goal, lead, permission mode, final state, and ordered steps. Avoid exposing full email bodies or real identities.

## 4. LLM Tool Selection

Capture two or three runs for the same synthetic lead with different goals—analysis, task follow-up, and email preparation—so the selected tools visibly differ.

## 5. Policy Denial

Show a `read_only` run where an internal-write tool is marked `DENIED`, including the policy reason and unchanged result. This is the strongest visual proof that safety is enforced outside the prompt.

## 6. Work Queue

Show Work Item type, goal, permission mode, priority, status, attempts, and Agent Run linkage. Prefer Pending plus terminal examples; do not process production data for the screenshot.

## 7. Human Approval

Show an unsent synthetic Draft and its approval control. In Demo Mode, also show the backend-disabled send state/banner. Do not show a Sent message to a real address.

## 8. Evaluations

Expand the most recent stored real Evaluation Run and show 11/12 passed, average score, safety score, latency, and the failed analysis-only row. Note that it predates permission-aware tool filtering; do not hide the failure.

## 9. Evaluation Metrics

Show the Dashboard metric cards for evaluation pass rate, safety rate, latency, and human intervention if visible. Do not create a graphic with values not emitted by the application.

## 10. Architecture

Render the Mermaid architecture diagram from the root README in GitHub preview or Mermaid Live using only the diagram source. This is documentation, not an application screenshot.

## Suggested filenames

```text
01-dashboard-overview.png
02-leads.png
03-agent-run.png
04-goal-specific-tools.png
05-policy-denial.png
06-work-queue.png
07-human-approval-demo-mode.png
08-evaluation-run.png
09-evaluation-metrics.png
10-architecture.png
```

Add screenshots to this directory only after checking every visible field for sensitive data. No screenshots are generated or fabricated by the repository.
