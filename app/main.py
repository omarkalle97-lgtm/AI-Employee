import inspect
import json
import os
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path as ApiPath, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.database import (
    approve_email_draft,
    claim_email_draft_for_sending,
    create_follow_up_task,
    create_lead,
    get_user_by_email,
    init_db,
    get_email_draft,
    get_dashboard_data,
    get_lead,
    list_email_drafts,
    list_evaluation_runs,
    list_leads,
    list_tasks,
    list_agent_runs,
    list_work_items,
    mark_email_draft_sent,
    log_activity,
    record_login,
    database_ready,
    operational_metrics,
    restore_email_draft_after_failure,
    update_task_status,
    update_lead_qualification,
)
from app.agent import run_agent
from app.email_automation import create_automatic_email_draft
from app.evaluation import reliability_metrics, run_evaluation_suite
from app.gmail_service import GmailSendError, send_email_via_gmail
from app.qualification import qualify_lead
from app.rag import load_company_knowledge, retrieve_relevant_chunks
from app.policy import PermissionMode
from app.work_queue import process_next_work_item, scan_for_work
from app.config import Settings, validate_production_settings
from app.observability import configure_error_monitoring, metrics_token_valid, prometheus_metrics, record_request, request_id_for, safe_log
from app.security import (
    AdminUser, OperatorUser, ViewerUser, clear_session,
    enforce_rate_limit, issue_session, require_csrf, verify_password,
)
from app.localization import sv_activity_description, sv_label, sv_policy_reason, sv_task_title


load_dotenv()
init_db()


CREATE_LEAD_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "create_lead",
    "description": (
        "Register a prospective customer only when the user clearly intends to "
        "register their interest or be contacted and has provided their name, "
        "email address, and the service they are interested in. Never call this "
        "for ordinary questions or when any required detail is missing."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The customer's name."},
            "email": {"type": "string", "description": "The customer's email."},
            "interest": {
                "type": "string",
                "description": "The service or project the customer is interested in.",
            },
        },
        "required": ["name", "email", "interest"],
        "additionalProperties": False,
    },
    "strict": True,
}


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Validate the web service; workers and scheduler run separately."""
    validate_production_settings()
    if not database_ready():
        raise RuntimeError("Database readiness check failed.")
    configure_error_monitoring()
    safe_log("service_started", message="web")
    yield
    safe_log("service_stopped", message="web")


app = FastAPI(
    title="AI Employee",
    description="A simple AI Employee API powered by OpenAI.",
    version="0.18.0",
    lifespan=lifespan,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app.mount(
    "/static",
    StaticFiles(directory=os.path.join(PROJECT_ROOT, "app", "static")),
    name="static",
)
templates = Jinja2Templates(directory=os.path.join(PROJECT_ROOT, "app", "templates"))
templates.env.filters["sv_label"] = sv_label
templates.env.filters["sv_activity"] = sv_activity_description
templates.env.filters["sv_policy_reason"] = sv_policy_reason
templates.env.filters["sv_task_title"] = sv_task_title


def openai_client(api_key: str) -> AsyncOpenAI:
    try:
        return AsyncOpenAI(api_key=api_key, timeout=Settings.load().openai_timeout_seconds)
    except TypeError:
        return AsyncOpenAI(api_key=api_key)


@asynccontextmanager
async def managed_openai_client(api_key: str):
    """Close per-operation OpenAI transports deterministically."""
    client = openai_client(api_key)
    try:
        yield client
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            result = close()
            if inspect.isawaitable(result):
                await result


@app.middleware("http")
async def request_observability(request: Request, call_next):
    request_id = request_id_for(request.headers.get("X-Request-ID"))
    request.state.request_id = request_id
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        latency_ms = round((time.perf_counter() - started) * 1000)
        record_request(request.method, request.url.path, status_code, latency_ms)
        safe_log("http_request", request_id=request_id, method=request.method, path=request.url.path, status=status_code, latency_ms=latency_ms, user_id=getattr(request.state, "user_id", None))
        if "response" in locals():
            response.headers["X-Request-ID"] = request_id


@app.middleware("http")
async def security_headers(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception:
        if os.getenv("APP_ENV", "development") == "production":
            return Response(content='{"detail":"Internal server error."}', status_code=500, media_type="application/json")
        raise
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AskRequest(StrictModel):
    question: str = Field(min_length=1, max_length=2000, description="The question to ask OpenAI.")


class AskResponse(BaseModel):
    answer: str


class LeadResponse(BaseModel):
    id: int
    name: str
    email: str
    interest: str
    created_at: str
    score: int | None
    status: str
    qualification_reason: str | None


class TaskResponse(BaseModel):
    id: int
    lead_id: int
    title: str
    priority: str
    status: str
    due_at: str
    created_at: str


class TaskStatusUpdate(StrictModel):
    status: Literal["Done", "Pending"]


class EmailDraftResponse(BaseModel):
    id: int
    lead_id: int
    subject: str
    body: str
    status: str
    created_at: str
    sent_at: str | None
    approved_by: int | None = None
    sent_by: int | None = None


class AgentRunRequest(StrictModel):
    goal: str = Field(min_length=1, max_length=500)
    lead_id: int = Field(gt=0)
    permission_mode: PermissionMode = PermissionMode.READ_ONLY


class EvaluationRunRequest(StrictModel):
    name: str = Field(default="Stage 15 regression suite", min_length=1, max_length=200)


class LoginRequest(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("Invalid credentials.")
        return value


PositiveId = Annotated[int, ApiPath(gt=0)]


@app.get("/")
async def root() -> dict[str, str]:
    """Confirm that the AI Employee API is running."""
    return {"message": "AI Employee is running"}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> Response:
    ready_state = database_ready() and bool(os.getenv("OPENAI_API_KEY"))
    return Response(content=json.dumps({"status": "ok" if ready_state else "not_ready"}), status_code=200 if ready_state else 503, media_type="application/json")


@app.get("/metrics")
async def metrics(request: Request) -> Response:
    if not metrics_token_valid(request.headers.get("Authorization")):
        raise HTTPException(status_code=401, detail="Metrics authentication required.")
    data = operational_metrics()
    lines = [prometheus_metrics()]
    for name, value in data.items():
        lines.append(f"ai_employee_{name} {value}\n")
    return Response(content="".join(lines), media_type="text/plain; version=0.0.4")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name="login.html", context={})


@app.post("/login")
async def login(request: Request, credentials: LoginRequest, response: Response) -> dict[str, str]:
    enforce_rate_limit(request, "login", login=True)
    user = get_user_by_email(credentials.email, include_password=True)
    valid = bool(user and user["is_active"] and verify_password(credentials.password, user["password_hash"]))
    if not valid:
        log_activity(event_type="Login failure", description="A login attempt failed.", entity_type="security")
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    record_login(user["id"])
    issue_session(response, user["id"])
    log_activity(event_type="Login success", description=f"User #{user['id']} logged in.", user_id=user["id"], entity_type="security")
    return {"message": "Login successful."}


@app.post("/logout", dependencies=[Depends(require_csrf)])
async def logout(request: Request, response: Response, user: ViewerUser) -> dict[str, str]:
    clear_session(request, response)
    log_activity(event_type="Logout", description=f"User #{user['id']} logged out.", user_id=user["id"], entity_type="security")
    return {"message": "Logged out."}


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, user: ViewerUser) -> HTMLResponse:
    """Render the browser dashboard without changing existing API routes."""
    context = get_dashboard_data()
    context["reliability"] = reliability_metrics()
    context["current_user"] = user
    context["demo_mode"] = Settings.load().demo_mode
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context=context,
    )


@app.get("/leads", response_model=list[LeadResponse])
async def get_leads(user: ViewerUser) -> list[dict[str, Any]]:
    """List all prospective customers saved by the create_lead tool."""
    return list_leads()


@app.get("/tasks", response_model=list[TaskResponse])
async def get_tasks(user: ViewerUser) -> list[dict[str, Any]]:
    """List all automatic lead follow-up tasks."""
    return list_tasks()


@app.post("/tasks/{task_id}/status", response_model=TaskResponse)
async def set_task_status(
    task_id: PositiveId,
    update: TaskStatusUpdate,
    user: OperatorUser,
    _: None = Depends(require_csrf),
) -> dict[str, Any]:
    """Update a follow-up task to Done or Pending."""
    try:
        return update_task_status(task_id, update.status)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/email-drafts", response_model=list[EmailDraftResponse])
async def get_email_drafts(user: ViewerUser) -> list[dict[str, Any]]:
    """List all generated, unsent email drafts."""
    return list_email_drafts()


@app.get("/agent/runs")
async def get_agent_runs(user: ViewerUser) -> list[dict[str, Any]]:
    """List recent bounded orchestrator runs and their recorded steps."""
    return list_agent_runs()


@app.get("/work-queue")
async def get_work_queue(user: ViewerUser) -> list[dict[str, Any]]:
    """List durable autonomous work items without executing them."""
    return list_work_items()


@app.post("/work-queue/scan")
async def scan_work_queue(request: Request, user: OperatorUser, _: None = Depends(require_csrf)) -> dict[str, Any]:
    """Detect safe work candidates and enqueue each reason only once."""
    enforce_rate_limit(request, "work-queue", user["id"])
    result = scan_for_work()
    log_activity(event_type="Work Queue action", description=f"User #{user['id']} scanned the work queue.", user_id=user["id"], entity_type="work_queue")
    return result


@app.post("/work-queue/process-next")
async def process_next_queue_item(request: Request, user: OperatorUser, _: None = Depends(require_csrf)) -> dict[str, Any]:
    """Explicitly process one due item through the bounded Agent orchestrator."""
    enforce_rate_limit(request, "work-queue", user["id"])
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured.")
    async with managed_openai_client(api_key) as client:
        item = await process_next_work_item(client)
    if item is None:
        return {"message": "No pending work item is due."}
    log_activity(event_type="Work Queue action", description=f"User #{user['id']} processed work item #{item['id']}.", user_id=user["id"], entity_type="work_item", entity_id=item["id"])
    return item


@app.get("/evaluations")
async def get_evaluations(user: ViewerUser) -> list[dict[str, Any]]:
    return list_evaluation_runs()


@app.get("/evaluations/{evaluation_id}")
async def get_evaluation(evaluation_id: PositiveId, user: ViewerUser) -> dict[str, Any]:
    from app.database import get_evaluation_run
    evaluation = get_evaluation_run(evaluation_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found.")
    return evaluation


@app.post("/evaluations/run")
async def start_evaluation(payload: EvaluationRunRequest, request: Request, user: AdminUser, _: None = Depends(require_csrf)) -> dict[str, Any]:
    enforce_rate_limit(request, "evaluation", user["id"])
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured.")
    try:
        log_activity(event_type="Evaluation started by user", description=f"User #{user['id']} started an evaluation.", user_id=user["id"], entity_type="evaluation_run")
        async with managed_openai_client(api_key) as client:
            return await run_evaluation_suite(client, name=payload.name)
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail="OpenAI could not complete the evaluation suite.") from exc


@app.post("/agent/run")
async def start_agent_run(payload: AgentRunRequest, request: Request, user: OperatorUser, _: None = Depends(require_csrf)) -> dict[str, Any]:
    """Run a safe state-aware workflow for one existing lead."""
    enforce_rate_limit(request, "agent", user["id"])
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="OPENAI_API_KEY is not configured.",
        )
    try:
        async with managed_openai_client(api_key) as client:
            result = await run_agent(
                goal=payload.goal,
                lead_id=payload.lead_id,
                client=client,
                permission_mode=payload.permission_mode,
            )
        log_activity(event_type="Agent started by user", description=f"User #{user['id']} ran Agent #{result['id']}.", user_id=user["id"], entity_type="agent_run", entity_id=result["id"])
        return result
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="OpenAI could not run the agent workflow.",
        ) from exc


@app.get("/email-drafts/{draft_id}", response_model=EmailDraftResponse)
async def get_email_draft_by_id(draft_id: PositiveId, user: ViewerUser) -> dict[str, Any]:
    """Return one generated email draft."""
    draft = get_email_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Email draft not found.")
    return draft


@app.post("/email-drafts/{draft_id}/approve", response_model=EmailDraftResponse)
async def approve_draft(draft_id: PositiveId, request: Request, user: AdminUser, _: None = Depends(require_csrf)) -> dict[str, Any]:
    """Record explicit human approval without sending the email."""
    try:
        enforce_rate_limit(request, "email-action", user["id"])
        return approve_email_draft(draft_id, user_id=user["id"])
    except ValueError as exc:
        status_code = 404 if str(exc) == "Email draft not found." else 409
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@app.post("/email-drafts/{draft_id}/send", response_model=EmailDraftResponse)
async def send_approved_draft(draft_id: PositiveId, request: Request, user: AdminUser, _: None = Depends(require_csrf)) -> dict[str, Any]:
    """Send one human-approved draft through Gmail exactly once."""
    if Settings.load().demo_mode:
        log_activity(event_type="Email send blocked", description=f"Demo Mode blocked Gmail Send requested by user #{user['id']}.", user_id=user["id"], entity_type="email_draft", entity_id=draft_id)
        raise HTTPException(status_code=403, detail="Gmail Send is disabled in Demo Mode.")
    try:
        enforce_rate_limit(request, "email-action", user["id"])
        draft = claim_email_draft_for_sending(draft_id)
    except ValueError as exc:
        status_code = 404 if str(exc) == "Email draft not found." else 409
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    lead = get_lead(draft["lead_id"])
    if lead is None:
        restore_email_draft_after_failure(draft_id)
        raise HTTPException(status_code=500, detail="The draft's lead was not found.")

    try:
        await send_email_via_gmail(
            to=lead["email"],
            subject=draft["subject"],
            body=draft["body"],
        )
    except GmailSendError as exc:
        restore_email_draft_after_failure(draft_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return mark_email_draft_sent(draft_id, user_id=user["id"])


@app.post("/ask", response_model=AskResponse)
async def ask(payload: AskRequest, request: Request, user: OperatorUser, _: None = Depends(require_csrf)) -> AskResponse:
    """Send a user's question to OpenAI and return the model's answer."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="OPENAI_API_KEY is not configured.",
        )

    client = openai_client(api_key)
    try:
        relevant_chunks = await retrieve_relevant_chunks(client, payload.question)
        context = "\n\n".join(relevant_chunks) or "Ingen relevant kontext hittades för frågan."
        instructions = f"""Du är kundtjänstassistent för ett fiktivt svenskt företag.
Svara på professionell svenska och använd endast den hämtade kontexten som faktakälla.
Dra inga slutsatser och hitta inte på information som saknas.
Om svaret inte finns i kontexten ska du tydligt säga: Jag har inte den informationen i företagets tillgängliga underlag.
Använd verktyget create_lead endast när användaren tydligt vill registrera sitt intresse eller bli kontaktad och har lämnat fullständigt namn, e-postadress och intresse.
Använd inte verktyget för vanliga frågor och hitta aldrig på saknade uppgifter. Be om det som saknas i stället.
Efter ett lyckat verktygsanrop ska du bekräfta registreringen och återge kvalificering, uppföljningsuppgift och e-postutkast om de skapades.

Hämtad kontext:
{context}"""
        response = await client.responses.create(
            model="gpt-5.4-mini",
            instructions=instructions,
            input=payload.question,
            tools=[CREATE_LEAD_TOOL],
            tool_choice="auto",
            parallel_tool_calls=False,
        )

        tool_calls = [item for item in response.output if item.type == "function_call"]
        if tool_calls:
            tool_outputs = []
            for tool_call in tool_calls:
                if tool_call.name != "create_lead":
                    continue
                arguments = json.loads(tool_call.arguments)
                lead = create_lead(
                    name=arguments["name"],
                    email=arguments["email"],
                    interest=arguments["interest"],
                )
                qualification = await qualify_lead(client, lead)
                lead = update_lead_qualification(
                    lead["id"],
                    score=qualification["score"],
                    status=qualification["status"],
                    qualification_reason=qualification["qualification_reason"],
                )
                task = create_follow_up_task(lead)
                email_draft = await create_automatic_email_draft(
                    client,
                    lead,
                    relevant_chunks,
                )
                tool_outputs.append(
                    {
                        "type": "function_call_output",
                        "call_id": tool_call.call_id,
                        "output": json.dumps(
                            {
                                "success": True,
                                "lead": lead,
                                "follow_up_task": task,
                                "email_draft": email_draft,
                            },
                            ensure_ascii=False,
                        ),
                    }
                )

            if tool_outputs:
                response = await client.responses.create(
                    model="gpt-5.4-mini",
                    instructions=instructions,
                    previous_response_id=response.id,
                    input=tool_outputs,
                    tools=[CREATE_LEAD_TOOL],
                    tool_choice="none",
                )
        elif not relevant_chunks:
            return AskResponse(
                answer="Jag har inte den informationen i företagets tillgängliga underlag."
            )
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="OpenAI could not process the request.",
        ) from exc
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            result = close()
            if inspect.isawaitable(result):
                await result

    return AskResponse(answer=response.output_text)
