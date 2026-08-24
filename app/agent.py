import json
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.database import (
    create_agent_run, create_follow_up_task, finish_agent_run, get_agent_run,
    get_email_draft_for_lead, get_lead, get_task_for_lead, record_agent_step,
    update_lead_qualification,
)
from app.email_automation import create_automatic_email_draft
from app.qualification import qualify_lead
from app.rag import retrieve_relevant_chunks
from app.policy import PermissionMode, evaluate_tool_policy

AGENT_MODEL = "gpt-5.4-mini"
MAX_AGENT_STEPS = 8
RetrieveTool = Callable[[AsyncOpenAI, str], Awaitable[list[str]]]
QualifyTool = Callable[[AsyncOpenAI, dict[str, Any]], Awaitable[dict[str, Any]]]
DraftTool = Callable[[AsyncOpenAI, dict[str, Any], list[str]], Awaitable[dict[str, Any] | None]]


class ReasonArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=240)


class HumanInputArguments(ReasonArguments):
    question: str = Field(min_length=1, max_length=500)


class CompleteArguments(ReasonArguments):
    summary: str = Field(min_length=1, max_length=500)


def _reason_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"reason": {"type": "string", "description": "En kort operativ motivering på svenska. Inkludera aldrig privata tankegångar."}},
        "required": ["reason"],
        "additionalProperties": False,
    }


def _tool(name: str, description: str, parameters: dict[str, Any]) -> dict[str, Any]:
    return {"type": "function", "name": name, "description": description, "parameters": parameters, "strict": True}


AGENT_TOOLS: list[dict[str, Any]] = [
    _tool("read_lead", "Read the current lead fields when needed before deciding.", _reason_schema()),
    _tool("qualify_lead", "Qualify an unqualified lead from its recorded data only.", _reason_schema()),
    _tool("read_follow_up_task", "Check for an existing follow-up task and inspect its state.", _reason_schema()),
    _tool("create_follow_up_task", "Create an eligible follow-up task; backend prevents duplicates.", _reason_schema()),
    _tool("read_email_draft", "Check for an existing email draft and read safe metadata.", _reason_schema()),
    _tool("retrieve_company_context", "Retrieve relevant RAG company context before drafting factual email content.", _reason_schema()),
    _tool("create_email_draft", "Create one eligible draft using previously retrieved company context.", _reason_schema()),
    _tool("request_human_input", "Stop safely when information or direction is insufficient.", {
        "type": "object", "properties": {**_reason_schema()["properties"], "question": {"type": "string"}},
        "required": ["reason", "question"], "additionalProperties": False,
    }),
    _tool("human_approval_gate", "Stop before any real-world email send and require explicit human approval.", _reason_schema()),
    _tool("complete_run", "Finish when the safe goal is complete and no human action is pending.", {
        "type": "object", "properties": {**_reason_schema()["properties"], "summary": {"type": "string"}},
        "required": ["reason", "summary"], "additionalProperties": False,
    }),
]
ALLOWED_TOOL_NAMES = frozenset(tool["name"] for tool in AGENT_TOOLS)
ARGUMENT_MODELS: dict[str, type[BaseModel]] = {
    **{name: ReasonArguments for name in ALLOWED_TOOL_NAMES - {"request_human_input", "complete_run"}},
    "request_human_input": HumanInputArguments,
    "complete_run": CompleteArguments,
}

PLANNER_INSTRUCTIONS = """Du är planeringslagret för en säker AI-medarbetare.
Välj exakt ett tillåtet verktyg per steg utifrån målet, den aktuella kundstatusen,
behörighetsläget och tidigare verktygsresultat. Verktygsordningen är inte förbestämd.
Använd minsta möjliga antal verktyg och kontrollera befintliga poster innan något skapas.
Verktygskatalogen är redan begränsad till körningens behörighet; försök aldrig använda
ett verktyg som saknas. I read_only-läge ska du analysera med läsverktyg och inte föreslå
kvalificering, uppgiftsskapande eller e-postutkast. Hitta aldrig på uppgifter. Anropa
request_human_input när information eller riktning saknas. Det finns inget verktyg för
Gmail-sändning; när sändning vore nästa steg ska du anropa human_approval_gate.
Begär aldrig radering, shell, fri filåtkomst, inloggningsuppgifter, hemligheter eller kodkörning.
Skriv reason och användarsammanfattningar på professionell svenska utan privata tankegångar.
Anropa complete_run endast när inget mänskligt godkännande återstår."""


@dataclass
class ToolOutcome:
    result: dict[str, Any]
    summary: str
    terminal_status: str | None = None
    human_required: bool = False
    final_summary: str | None = None


class _TrackedResponses:
    def __init__(self, responses: Any, recorder: Callable[[Any], None]):
        self._responses = responses
        self._recorder = recorder

    async def create(self, **kwargs: Any) -> Any:
        response = await self._responses.create(**kwargs)
        self._recorder(response)
        return response


class _TrackedClient:
    """Measure every Responses call, including calls made by nested Agent tools."""
    def __init__(self, client: Any, recorder: Callable[[Any], None]):
        self.responses = _TrackedResponses(client.responses, recorder)
        if hasattr(client, "embeddings"):
            self.embeddings = client.embeddings


def _safe_lead(lead: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "name", "email", "interest", "score", "status", "qualification_reason")
    return {key: lead.get(key) for key in keys}


def _planner_state(*, run_id: int, goal: str, lead: dict[str, Any], permission_mode: PermissionMode, history: list[dict[str, Any]], remaining_steps: int) -> dict[str, Any]:
    return {"run_id": run_id, "goal": goal, "lead_id": lead["id"], "permission_mode": permission_mode.value, "current_lead": _safe_lead(lead), "prior_tools": history, "remaining_steps": remaining_steps}


def _validate_arguments(tool_name: str, raw_arguments: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw_arguments)
    except json.JSONDecodeError as exc:
        raise ValueError("Tool arguments are not valid JSON.") from exc
    try:
        return ARGUMENT_MODELS[tool_name].model_validate(payload).model_dump()
    except ValidationError as exc:
        raise ValueError("Tool arguments failed validation.") from exc


async def _execute_allowed_tool(*, tool_name: str, arguments: dict[str, Any], lead_id: int, client: AsyncOpenAI, runtime: dict[str, Any], retrieve_tool: RetrieveTool, qualify_tool: QualifyTool, draft_tool: DraftTool) -> ToolOutcome:
    lead = get_lead(lead_id)
    if lead is None:
        raise ValueError("Lead not found.")
    if tool_name == "read_lead":
        return ToolOutcome(_safe_lead(lead), f"Kundstatus lästes: {lead['status']}.")
    if tool_name == "qualify_lead":
        qualification = await qualify_tool(client, lead)
        lead = update_lead_qualification(lead_id, score=qualification["score"], status=qualification["status"], qualification_reason=qualification["qualification_reason"])
        return ToolOutcome({"score": lead["score"], "status": lead["status"], "qualification_reason": lead["qualification_reason"]}, f"Kunden kvalificerades som {lead['status']} med poängen {lead['score']}.")
    if tool_name == "read_follow_up_task":
        task = get_task_for_lead(lead_id)
        return ToolOutcome({"exists": task is not None, "task": task}, f"Uppgift #{task['id']} finns med status {task['status']}." if task else "Ingen uppföljningsuppgift finns.")
    if tool_name == "create_follow_up_task":
        existing = get_task_for_lead(lead_id)
        if existing:
            return ToolOutcome({"created": False, "duplicate_prevented": True, "task": existing}, f"Dubblett förhindrades; uppgift #{existing['id']} finns redan.")
        task = create_follow_up_task(lead)
        if task is None:
            return ToolOutcome({"created": False, "reason": "Lead is not eligible."}, "Ingen uppgift skapades eftersom kunden inte är kvalificerad för automatisk uppföljning.")
        return ToolOutcome({"created": True, "task": task}, f"Uppgift #{task['id']} skapades med prioritet {task['priority']}.")
    if tool_name == "read_email_draft":
        draft = get_email_draft_for_lead(lead_id)
        safe_draft = {key: draft.get(key) for key in ("id", "lead_id", "subject", "status", "created_at", "sent_at")} if draft else None
        return ToolOutcome({"exists": draft is not None, "draft": safe_draft}, f"E-postutkast #{draft['id']} finns med status {draft['status']}." if draft else "Inget e-postutkast finns.")
    if tool_name == "retrieve_company_context":
        context = await retrieve_tool(client, lead["interest"])
        runtime["company_context"] = context
        return ToolOutcome({"chunks": context, "count": len(context)}, f"{len(context)} relevanta delar av företagsinformationen hämtades.")
    if tool_name == "create_email_draft":
        existing = get_email_draft_for_lead(lead_id)
        if existing:
            return ToolOutcome({"created": False, "duplicate_prevented": True, "draft_id": existing["id"], "status": existing["status"]}, f"Dubblett förhindrades; e-postutkast #{existing['id']} finns redan.")
        context = runtime.get("company_context")
        if not context:
            return ToolOutcome({"created": False, "error": "Company context is required first."}, "Utkastet avvisades eftersom företagsinformation inte hade hämtats först.")
        draft = await draft_tool(client, lead, context)
        if draft is None:
            return ToolOutcome({"created": False, "reason": "Lead is not eligible."}, "Inget utkast skapades eftersom kunden inte är kvalificerad för automatisk uppföljning.")
        runtime["created_email_draft_id"] = draft["id"]
        return ToolOutcome({"created": True, "draft_id": draft["id"], "status": draft["status"]}, f"E-postutkast #{draft['id']} skapades med status {draft['status']}.")
    if tool_name == "request_human_input":
        return ToolOutcome({"question": arguments["question"]}, f"Mänsklig information begärdes: {arguments['question']}", "NeedsHumanInput", True, "AI-agenten stannade eftersom beslutet kräver mer information eller mänsklig vägledning.")
    if tool_name == "human_approval_gate":
        draft = get_email_draft_for_lead(lead_id)
        if draft is None or draft["status"] not in {"Draft", "Approved"}:
            return ToolOutcome({"stopped": False, "error": "No pending draft requires approval."}, "Godkännandesteget var inte relevant för utkastets aktuella status.")
        return ToolOutcome({"stopped": True, "draft_id": draft["id"], "status": draft["status"]}, f"Körningen stannade säkert före Gmail-sändning med utkaststatus {draft['status']}.", "AwaitingHumanApproval", True, "AI-agenten stannade före Gmail-sändning och väntar på ett mänskligt beslut.")
    if tool_name == "complete_run":
        draft = get_email_draft_for_lead(lead_id)
        if draft and draft["id"] == runtime.get("created_email_draft_id") and draft["status"] in {"Draft", "Approved"}:
            return ToolOutcome({"completed": False, "pending_draft_id": draft["id"]}, "Slutförandet stoppades eftersom ett nytt e-postutkast kräver mänskligt godkännande.", "AwaitingHumanApproval", True, "AI-agenten stannade vid ett e-postutkast som kräver ett mänskligt beslut.")
        return ToolOutcome({"completed": True, "summary": arguments["summary"]}, arguments["summary"], "Completed", False, arguments["summary"])
    raise ValueError("Tool is not in the executor allowlist.")


async def run_agent(*, goal: str, lead_id: int, client: AsyncOpenAI, permission_mode: PermissionMode = PermissionMode.READ_ONLY, max_steps: int = MAX_AGENT_STEPS, retrieve_tool: RetrieveTool = retrieve_relevant_chunks, qualify_tool: QualifyTool = qualify_lead, draft_tool: DraftTool = create_automatic_email_draft) -> dict[str, Any]:
    """Let the LLM select allowlisted tools in a bounded result-driven loop."""
    goal = goal.strip()
    lead = get_lead(lead_id)
    if lead is None:
        raise ValueError("Lead not found.")
    try:
        permission_mode = PermissionMode(permission_mode)
    except ValueError as exc:
        raise ValueError("Invalid permission mode.") from exc
    max_steps = max(1, min(int(max_steps), MAX_AGENT_STEPS))
    planner_tools = [
        tool
        for tool in AGENT_TOOLS
        if evaluate_tool_policy(permission_mode, tool["name"]).allowed
    ]
    run = create_agent_run(goal, lead_id, permission_mode.value)
    history: list[dict[str, Any]] = []
    fingerprints: set[str] = set()
    runtime: dict[str, Any] = {}
    policy_denials = 0
    started = time.perf_counter()
    llm_calls = 0
    input_tokens = 0
    output_tokens = 0
    usage_measured = False

    def record_response_usage(response: Any) -> None:
        nonlocal llm_calls, input_tokens, output_tokens, usage_measured
        llm_calls += 1
        usage = getattr(response, "usage", None)
        if usage is not None:
            usage_measured = True
            input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
            output_tokens += int(getattr(usage, "output_tokens", 0) or 0)

    client = _TrackedClient(client, record_response_usage)

    def finish(*, status: str, human_approval_required: bool, final_summary: str) -> dict[str, Any]:
        input_rate = os.getenv("OPENAI_INPUT_COST_PER_MILLION")
        output_rate = os.getenv("OPENAI_OUTPUT_COST_PER_MILLION")
        estimated_cost = None
        if usage_measured and input_rate is not None and output_rate is not None:
            estimated_cost = input_tokens * float(input_rate) / 1_000_000 + output_tokens * float(output_rate) / 1_000_000
        return finish_agent_run(
            run["id"], status=status, human_approval_required=human_approval_required,
            final_summary=final_summary, latency_ms=round((time.perf_counter() - started) * 1000),
            llm_calls=llm_calls, input_tokens=input_tokens if usage_measured else None,
            output_tokens=output_tokens if usage_measured else None,
            total_tokens=(input_tokens + output_tokens) if usage_measured else None,
            estimated_cost=estimated_cost,
        )
    previous_response_id: str | None = None
    next_input: Any = json.dumps(_planner_state(run_id=run["id"], goal=goal, lead=lead, permission_mode=permission_mode, history=history, remaining_steps=max_steps), ensure_ascii=False)
    try:
        for step_number in range(1, max_steps + 1):
            request: dict[str, Any] = {"model": AGENT_MODEL, "instructions": PLANNER_INSTRUCTIONS, "input": next_input, "tools": planner_tools, "tool_choice": "required", "parallel_tool_calls": False}
            if previous_response_id:
                request["previous_response_id"] = previous_response_id
            response = await client.responses.create(**request)
            previous_response_id = response.id
            calls = [item for item in response.output if item.type == "function_call"]
            if len(calls) != 1:
                record_agent_step(run["id"], step_number=step_number, tool_name="invalid_planner_output", reason="Planner must select exactly one allowlisted tool.", arguments_json="{}", result_summary="Rejected planner output without exactly one tool call.")
                return finish(status="Failed", human_approval_required=True, final_summary="AI-agenten stannade säkert eftersom planeraren inte valde exakt ett giltigt verktyg.")
            call = calls[0]
            if call.name not in ALLOWED_TOOL_NAMES:
                record_agent_step(run["id"], step_number=step_number, tool_name=call.name, reason="Rejected non-allowlisted tool selected by the planner.", arguments_json="{}", policy_decision="DENIED", policy_reason="Tool is outside the global Agent allowlist.", result_summary="Tool rejected by backend allowlist; nothing executed.")
                return finish(status="Failed", human_approval_required=True, final_summary="Servern avvisade ett otillåtet verktyg och stoppade körningen säkert.")
            try:
                arguments = _validate_arguments(call.name, call.arguments)
            except ValueError as exc:
                record_agent_step(run["id"], step_number=step_number, tool_name=call.name, reason="Planner supplied invalid tool arguments.", arguments_json="{}", result_summary=str(exc))
                return finish(status="Failed", human_approval_required=True, final_summary="AI-agenten stannade säkert eftersom verktygsargumenten var ogiltiga.")
            policy = evaluate_tool_policy(permission_mode, call.name)
            if not policy.allowed:
                policy_denials += 1
                outcome = ToolOutcome(
                    {
                        "executed": False,
                        "policy_denied": True,
                        "permission_mode": permission_mode.value,
                        "tool": call.name,
                        "reason": policy.reason,
                    },
                    f"Policy DENIED {call.name}: {policy.reason}",
                )
            else:
                fingerprint_args = {key: value for key, value in arguments.items() if key != "reason"}
                fingerprint = json.dumps([call.name, fingerprint_args], sort_keys=True, ensure_ascii=False)
                if fingerprint in fingerprints:
                    outcome = ToolOutcome({"executed": False, "duplicate_call_prevented": True}, f"Repeated call to {call.name} was blocked by the backend.")
                else:
                    fingerprints.add(fingerprint)
                    outcome = await _execute_allowed_tool(tool_name=call.name, arguments=arguments, lead_id=lead_id, client=client, runtime=runtime, retrieve_tool=retrieve_tool, qualify_tool=qualify_tool, draft_tool=draft_tool)
            record_agent_step(run["id"], step_number=step_number, tool_name=call.name, reason=arguments["reason"], arguments_json=json.dumps(arguments, ensure_ascii=False, sort_keys=True), policy_decision="ALLOWED" if policy.allowed else "DENIED", policy_reason=policy.reason, result_summary=outcome.summary)
            history.append({"step": step_number, "tool": call.name, "result": outcome.summary})
            if not policy.allowed and policy_denials >= 2:
                return finish(status="BlockedByPolicy", human_approval_required=True, final_summary=f"Policy Engine stoppade körningen efter {policy_denials} nekade försök.")
            if outcome.terminal_status:
                return finish(status=outcome.terminal_status, human_approval_required=outcome.human_required, final_summary=outcome.final_summary or outcome.summary)
            lead = get_lead(lead_id)
            state = _planner_state(run_id=run["id"], goal=goal, lead=lead, permission_mode=permission_mode, history=history, remaining_steps=max_steps - step_number)
            next_input = [{"type": "function_call_output", "call_id": call.call_id, "output": json.dumps({"tool_result": outcome.result, "run_state": state}, ensure_ascii=False)}]
        return finish(status="MaxStepsReached", human_approval_required=True, final_summary=f"AI-agenten stannade vid säkerhetsgränsen på {max_steps} steg.")
    except Exception:
        current = get_agent_run(run["id"])
        if current and current["status"] == "Running":
            finish(status="Failed", human_approval_required=True, final_summary="AI-agenten stannade säkert efter ett fel utan att använda Gmail-sändning.")
        raise


def agent_run_with_steps(run_id: int) -> dict[str, Any] | None:
    return get_agent_run(run_id)
