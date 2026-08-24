import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from openai import AsyncOpenAI

from app.agent import run_agent
from app.database import (
    claim_next_work_item,
    enqueue_work_item,
    finish_work_item,
    get_lead,
    list_email_drafts,
    list_leads,
    list_tasks,
    list_work_items,
    log_activity,
    retry_or_fail_work_item,
)
from app.policy import PermissionMode


WORK_ITEM_STATUSES = {
    "Pending",
    "Running",
    "Completed",
    "AwaitingHumanApproval",
    "NeedsHumanInput",
    "BlockedByPolicy",
    "Failed",
    "Cancelled",
}
MAX_WORK_ITEMS_PER_CYCLE = int(os.getenv("MAX_WORK_ITEMS_PER_CYCLE", "5"))


@dataclass(frozen=True)
class WorkTypePolicy:
    goal: str
    permission_mode: PermissionMode
    priority: str


WORK_TYPE_POLICIES: dict[str, WorkTypePolicy] = {
    "new_lead_review": WorkTypePolicy(
        goal="Granska den här potentiella kunden och rekommendera nästa lämpliga steg utan att ändra några uppgifter.",
        permission_mode=PermissionMode.READ_ONLY,
        priority="Low",
    ),
    "hot_lead_follow_up": WorkTypePolicy(
        goal=(
            "Granska den här heta potentiella kunden, planera lämplig intern uppföljning "
            "och skapa ett e-postutkast om det är motiverat. Skicka inget e-postmeddelande."
        ),
        permission_mode=PermissionMode.INTERNAL_WRITE,
        priority="High",
    ),
    "warm_lead_follow_up": WorkTypePolicy(
        goal=(
            "Granska den här varma potentiella kunden, planera en lugn intern uppföljning "
            "och skapa ett e-postutkast om det är motiverat. Skicka inget e-postmeddelande."
        ),
        permission_mode=PermissionMode.INTERNAL_WRITE,
        priority="Medium",
    ),
    "overdue_task_review": WorkTypePolicy(
        goal="Granska den försenade uppföljningsuppgiften och rekommendera nästa säkra interna åtgärd.",
        permission_mode=PermissionMode.READ_ONLY,
        priority="High",
    ),
    "draft_waiting_review": WorkTypePolicy(
        goal="Granska det aktuella e-postutkastet och stanna vid mänsklig granskning.",
        permission_mode=PermissionMode.READ_ONLY,
        priority="Medium",
    ),
}


def _enqueue(work_type: str, lead_id: int, source_entity_id: int, priority: str | None = None) -> tuple[dict[str, Any], bool]:
    policy = WORK_TYPE_POLICIES[work_type]
    return enqueue_work_item(
        work_type=work_type,
        lead_id=lead_id,
        source_entity_id=source_entity_id,
        goal=policy.goal,
        permission_mode=policy.permission_mode.value,
        priority=priority or policy.priority,
    )


def scan_for_work() -> dict[str, Any]:
    """Discover deterministic database conditions and enqueue each reason once."""
    detected: list[dict[str, Any]] = []
    created_count = 0
    leads = list_leads()
    tasks = list_tasks()
    drafts = list_email_drafts()
    task_by_lead = {task["lead_id"]: task for task in tasks}

    for lead in leads:
        candidates: list[tuple[str, int, str | None]] = []
        if lead["status"] == "Unqualified":
            candidates.append(("new_lead_review", lead["id"], None))
        if lead["status"] == "Hot" and lead["id"] not in task_by_lead:
            candidates.append(("hot_lead_follow_up", lead["id"], None))
        if lead["status"] == "Warm" and lead["id"] not in task_by_lead:
            candidates.append(("warm_lead_follow_up", lead["id"], None))
        for work_type, source_id, priority in candidates:
            item, created = _enqueue(work_type, lead["id"], source_id, priority)
            if created:
                detected.append(item)
                created_count += 1

    now = datetime.now(timezone.utc)
    for task in tasks:
        if task["status"] != "Pending":
            continue
        if datetime.fromisoformat(task["due_at"]) >= now:
            continue
        lead = get_lead(task["lead_id"])
        priority = "Critical" if lead and lead["status"] == "Hot" else "High"
        item, created = _enqueue(
            "overdue_task_review", task["lead_id"], task["id"], priority
        )
        if created:
            detected.append(item)
            created_count += 1

    for draft in drafts:
        if draft["status"] != "Draft":
            continue
        item, created = _enqueue(
            "draft_waiting_review", draft["lead_id"], draft["id"]
        )
        if created:
            detected.append(item)
            created_count += 1

    return {
        "created_count": created_count,
        "created_items": detected,
        "total_items": len(list_work_items()),
    }


AgentRunner = Callable[..., Awaitable[dict[str, Any]]]


async def process_next_work_item(
    client: AsyncOpenAI,
    *,
    agent_runner: AgentRunner = run_agent,
) -> dict[str, Any] | None:
    """Claim and process exactly one work item through the existing safe Agent."""
    item = claim_next_work_item()
    if item is None:
        return None
    try:
        run = await agent_runner(
            goal=item["goal"],
            lead_id=item["lead_id"],
            client=client,
            permission_mode=PermissionMode(item["permission_mode"]),
        )
        log_activity(
            event_type="Agent run created",
            description=(
                f"Work item #{item['id']} created agent run #{run['id']}."
            ),
            lead_id=item["lead_id"],
            entity_type="work_item",
            entity_id=item["id"],
        )
        final_status = run["status"]
        if final_status not in {
            "Completed",
            "AwaitingHumanApproval",
            "NeedsHumanInput",
            "BlockedByPolicy",
            "MaxStepsReached",
            "Failed",
        }:
            final_status = "Failed"
        if final_status == "MaxStepsReached":
            final_status = "Failed"
        return finish_work_item(
            item["id"],
            status=final_status,
            agent_run_id=run["id"],
        )
    except Exception as exc:
        safe_error = f"{type(exc).__name__}: technical processing failure"
        return retry_or_fail_work_item(item["id"], safe_error)


async def process_work_cycle(
    client: AsyncOpenAI,
    *,
    max_items: int = MAX_WORK_ITEMS_PER_CYCLE,
    agent_runner: AgentRunner = run_agent,
) -> list[dict[str, Any]]:
    """Process a bounded number of items without waiting or recursion."""
    limit = max(0, min(int(max_items), MAX_WORK_ITEMS_PER_CYCLE))
    processed: list[dict[str, Any]] = []
    for _ in range(limit):
        item = await process_next_work_item(client, agent_runner=agent_runner)
        if item is None:
            break
        processed.append(item)
    return processed
