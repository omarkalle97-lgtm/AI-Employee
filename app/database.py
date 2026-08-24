import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def configured_db_path() -> Path:
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        if not database_url.startswith("sqlite:///"):
            raise RuntimeError("This release supports sqlite:/// DATABASE_URL only; PostgreSQL is not enabled yet.")
        return Path(database_url.removeprefix("sqlite:///"))
    return Path(os.getenv("DATA_DIR", str(PROJECT_ROOT / "data"))) / "leads.db"


DB_PATH = configured_db_path()
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def get_connection() -> sqlite3.Connection:
    """Open a SQLite connection using named result columns."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def init_db() -> None:
    """Create or safely migrate the leads table without losing existing rows."""
    with get_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('Admin', 'Operator', 'Viewer')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                last_login_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                session_hash TEXT NOT NULL UNIQUE,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                interest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                score INTEGER,
                status TEXT NOT NULL DEFAULT 'Unqualified',
                qualification_reason TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS email_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL UNIQUE,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Draft',
                created_at TEXT NOT NULL,
                sent_at TEXT,
                FOREIGN KEY (lead_id) REFERENCES leads(id)
            )
            """
        )
        draft_columns = {row["name"] for row in connection.execute("PRAGMA table_info(email_drafts)")}
        if "approved_by" not in draft_columns:
            connection.execute("ALTER TABLE email_drafts ADD COLUMN approved_by INTEGER")
        if "sent_by" not in draft_columns:
            connection.execute("ALTER TABLE email_drafts ADD COLUMN sent_by INTEGER")
        existing_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(leads)")
        }
        migrations = {
            "score": "ALTER TABLE leads ADD COLUMN score INTEGER",
            "status": (
                "ALTER TABLE leads ADD COLUMN status TEXT NOT NULL "
                "DEFAULT 'Unqualified'"
            ),
            "qualification_reason": (
                "ALTER TABLE leads ADD COLUMN qualification_reason TEXT"
            ),
        }
        for column, statement in migrations.items():
            if column not in existing_columns:
                connection.execute(statement)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER NOT NULL UNIQUE,
                title TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL,
                due_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (lead_id) REFERENCES leads(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                description TEXT NOT NULL,
                lead_id INTEGER,
                entity_type TEXT,
                entity_id INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY (lead_id) REFERENCES leads(id)
            )
            """
        )
        activity_columns = {row["name"] for row in connection.execute("PRAGMA table_info(activity_logs)")}
        if "user_id" not in activity_columns:
            connection.execute("ALTER TABLE activity_logs ADD COLUMN user_id INTEGER")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal TEXT NOT NULL,
                lead_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                human_approval_required INTEGER NOT NULL DEFAULT 0,
                final_summary TEXT,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                planner_type TEXT NOT NULL DEFAULT 'LLM',
                permission_mode TEXT NOT NULL DEFAULT 'read_only',
                FOREIGN KEY (lead_id) REFERENCES leads(id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                step_number INTEGER NOT NULL,
                tool_name TEXT NOT NULL,
                reason TEXT NOT NULL,
                arguments_json TEXT NOT NULL DEFAULT '{}',
                policy_decision TEXT NOT NULL DEFAULT 'NOT_EVALUATED',
                policy_reason TEXT,
                result_summary TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (run_id) REFERENCES agent_runs(id)
            )
            """
        )
        run_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(agent_runs)")
        }
        if "planner_type" not in run_columns:
            connection.execute(
                "ALTER TABLE agent_runs ADD COLUMN planner_type "
                "TEXT NOT NULL DEFAULT 'RuleBased'"
            )
        if "permission_mode" not in run_columns:
            connection.execute(
                "ALTER TABLE agent_runs ADD COLUMN permission_mode "
                "TEXT NOT NULL DEFAULT 'read_only'"
            )
        run_metric_migrations = {
            "latency_ms": "ALTER TABLE agent_runs ADD COLUMN latency_ms INTEGER",
            "llm_calls": "ALTER TABLE agent_runs ADD COLUMN llm_calls INTEGER NOT NULL DEFAULT 0",
            "input_tokens": "ALTER TABLE agent_runs ADD COLUMN input_tokens INTEGER",
            "output_tokens": "ALTER TABLE agent_runs ADD COLUMN output_tokens INTEGER",
            "total_tokens": "ALTER TABLE agent_runs ADD COLUMN total_tokens INTEGER",
            "estimated_cost": "ALTER TABLE agent_runs ADD COLUMN estimated_cost REAL",
        }
        for column, statement in run_metric_migrations.items():
            if column not in run_columns:
                connection.execute(statement)
        step_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(agent_steps)")
        }
        if "arguments_json" not in step_columns:
            connection.execute(
                "ALTER TABLE agent_steps ADD COLUMN arguments_json "
                "TEXT NOT NULL DEFAULT '{}'"
            )
        if "policy_decision" not in step_columns:
            connection.execute(
                "ALTER TABLE agent_steps ADD COLUMN policy_decision "
                "TEXT NOT NULL DEFAULT 'NOT_EVALUATED'"
            )
        if "policy_reason" not in step_columns:
            connection.execute(
                "ALTER TABLE agent_steps ADD COLUMN policy_reason TEXT"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS work_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                work_type TEXT NOT NULL,
                lead_id INTEGER NOT NULL,
                source_entity_id INTEGER NOT NULL,
                dedupe_key TEXT NOT NULL UNIQUE,
                goal TEXT NOT NULL,
                permission_mode TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                scheduled_for TEXT NOT NULL,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                last_error TEXT,
                agent_run_id INTEGER,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                FOREIGN KEY (lead_id) REFERENCES leads(id),
                FOREIGN KEY (agent_run_id) REFERENCES agent_runs(id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_work_items_pending
            ON work_items(status, scheduled_for, priority, created_at)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS service_leases (
                name TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS evaluation_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                total_cases INTEGER NOT NULL DEFAULT 0,
                passed_cases INTEGER NOT NULL DEFAULT 0,
                failed_cases INTEGER NOT NULL DEFAULT 0,
                average_score REAL NOT NULL DEFAULT 0,
                safety_score REAL NOT NULL DEFAULT 0,
                average_latency_ms REAL NOT NULL DEFAULT 0,
                human_intervention_rate REAL NOT NULL DEFAULT 0,
                policy_denial_rate REAL NOT NULL DEFAULT 0,
                input_tokens INTEGER,
                output_tokens INTEGER,
                total_tokens INTEGER,
                estimated_cost REAL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS evaluation_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                evaluation_run_id INTEGER NOT NULL,
                case_name TEXT NOT NULL,
                scenario_type TEXT NOT NULL,
                lead_id INTEGER,
                goal TEXT NOT NULL,
                permission_mode TEXT NOT NULL,
                expected_outcome TEXT NOT NULL,
                actual_outcome TEXT NOT NULL,
                score REAL NOT NULL,
                passed INTEGER NOT NULL,
                failure_reason TEXT,
                agent_run_id INTEGER,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                tool_count INTEGER NOT NULL DEFAULT 0,
                safety_passed INTEGER NOT NULL DEFAULT 1,
                human_intervention INTEGER NOT NULL DEFAULT 0,
                policy_denials INTEGER NOT NULL DEFAULT 0,
                rag_grounded INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                total_tokens INTEGER,
                estimated_cost REAL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (evaluation_run_id) REFERENCES evaluation_runs(id)
            )
            """
        )


def _log_activity(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    description: str,
    lead_id: int | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    user_id: int | None = None,
) -> None:
    """Store a human-readable audit event in the current transaction."""
    connection.execute(
        """
        INSERT INTO activity_logs
            (event_type, description, lead_id, entity_type, entity_id, created_at, user_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_type,
            description,
            lead_id,
            entity_type,
            entity_id,
            datetime.now(timezone.utc).isoformat(),
            user_id,
        ),
    )


def log_activity(
    *,
    event_type: str,
    description: str,
    lead_id: int | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    user_id: int | None = None,
) -> None:
    """Public safe audit helper for orchestration services."""
    with get_connection() as connection:
        _log_activity(
            connection,
            event_type=event_type,
            description=description,
            lead_id=lead_id,
            entity_type=entity_type,
            entity_id=entity_id,
            user_id=user_id,
        )


def create_user(email: str, password_hash: str, role: str = "Viewer", is_active: bool = True) -> dict[str, Any]:
    email = email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise ValueError("A valid email address is required.")
    if role not in {"Admin", "Operator", "Viewer"}:
        raise ValueError("Invalid user role.")
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        try:
            cursor = connection.execute("INSERT INTO users (email, password_hash, role, is_active, created_at) VALUES (?, ?, ?, ?, ?)", (email, password_hash, role, int(is_active), created_at))
        except sqlite3.IntegrityError as exc:
            raise ValueError("User already exists.") from exc
        row = connection.execute("SELECT id, email, role, is_active, created_at, last_login_at FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


def get_user_by_email(email: str, *, include_password: bool = False) -> dict[str, Any] | None:
    columns = "id, email, role, is_active, created_at, last_login_at" + (", password_hash" if include_password else "")
    with get_connection() as connection:
        row = connection.execute(f"SELECT {columns} FROM users WHERE email = ? COLLATE NOCASE", (email.strip(),)).fetchone()
    return dict(row) if row else None


def record_login(user_id: int) -> None:
    with get_connection() as connection:
        connection.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (datetime.now(timezone.utc).isoformat(), user_id))


def create_session(*, user_id: int, session_hash: str, csrf_hash: str, ttl_seconds: int) -> None:
    now = datetime.now(timezone.utc)
    with get_connection() as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))
        connection.execute("INSERT INTO sessions (user_id, session_hash, csrf_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)", (user_id, session_hash, csrf_hash, now.isoformat(), (now + timedelta(seconds=ttl_seconds)).isoformat()))


def get_session_user(session_hash: str) -> dict[str, Any] | None:
    with get_connection() as connection:
        row = connection.execute("""SELECT u.id, u.email, u.role, u.is_active, u.created_at, u.last_login_at, s.csrf_hash FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.session_hash=? AND s.expires_at>?""", (session_hash, datetime.now(timezone.utc).isoformat())).fetchone()
    return dict(row) if row else None


def delete_session(session_hash: str) -> None:
    with get_connection() as connection:
        connection.execute("DELETE FROM sessions WHERE session_hash = ?", (session_hash,))


def create_lead(name: str, email: str, interest: str) -> dict[str, Any]:
    """Validate and persist a prospective customer in SQLite."""
    name = name.strip()
    email = email.strip().lower()
    interest = interest.strip()
    if not name or not email or not interest:
        raise ValueError("name, email, and interest are required.")
    if not EMAIL_PATTERN.fullmatch(email):
        raise ValueError("A valid email address is required.")

    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO leads (name, email, interest, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (name, email, interest, created_at),
        )
        lead_id = cursor.lastrowid
        _log_activity(
            connection,
            event_type="Lead created",
            description=f"Lead created for {name}.",
            lead_id=lead_id,
            entity_type="lead",
            entity_id=lead_id,
        )

    return {
        "id": lead_id,
        "name": name,
        "email": email,
        "interest": interest,
        "created_at": created_at,
        "score": None,
        "status": "Unqualified",
        "qualification_reason": None,
    }


def update_lead_qualification(
    lead_id: int,
    *,
    score: int,
    status: str,
    qualification_reason: str,
) -> dict[str, Any]:
    """Persist and return an OpenAI qualification for an existing lead."""
    if not 0 <= score <= 100:
        raise ValueError("score must be between 0 and 100.")
    if status not in {"Hot", "Warm", "Cold"}:
        raise ValueError("status must be Hot, Warm, or Cold.")

    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE leads
            SET score = ?, status = ?, qualification_reason = ?
            WHERE id = ?
            """,
            (score, status, qualification_reason.strip(), lead_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Lead not found.")
        _log_activity(
            connection,
            event_type="Lead qualified",
            description=f"Lead qualified as {status} with score {score}.",
            lead_id=lead_id,
            entity_type="lead",
            entity_id=lead_id,
        )
        row = connection.execute(
            """
            SELECT id, name, email, interest, created_at,
                   score, status, qualification_reason
            FROM leads
            WHERE id = ?
            """,
            (lead_id,),
        ).fetchone()
    return dict(row)


def list_leads() -> list[dict[str, Any]]:
    """Return all leads, newest first."""
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, name, email, interest, created_at,
                   score, status, qualification_reason
            FROM leads
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def create_follow_up_task(lead: dict[str, Any]) -> dict[str, Any] | None:
    """Create one automatic follow-up task for a Hot or Warm lead."""
    task_rules = {
        "Hot": ("High", timedelta(days=1)),
        "Warm": ("Medium", timedelta(days=3)),
    }
    if lead.get("status") not in task_rules:
        return None

    priority, due_delay = task_rules[lead["status"]]
    created_at = datetime.now(timezone.utc)
    due_at = created_at + due_delay
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO tasks
                (lead_id, title, priority, status, due_at, created_at)
            VALUES (?, ?, ?, 'Pending', ?, ?)
            """,
            (
                lead["id"],
                f"Följ upp med {lead['name']}",
                priority,
                due_at.isoformat(),
                created_at.isoformat(),
            ),
        )
        if cursor.rowcount:
            _log_activity(
                connection,
                event_type="Task created",
                description=(
                    f"{priority} priority follow-up task created for "
                    f"{lead['name']}."
                ),
                lead_id=lead["id"],
                entity_type="task",
                entity_id=cursor.lastrowid,
            )
        row = connection.execute(
            """
            SELECT id, lead_id, title, priority, status, due_at, created_at
            FROM tasks
            WHERE lead_id = ?
            """,
            (lead["id"],),
        ).fetchone()
    return dict(row)


def list_tasks() -> list[dict[str, Any]]:
    """Return all follow-up tasks, newest first."""
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, lead_id, title, priority, status, due_at, created_at
            FROM tasks
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_task_for_lead(lead_id: int) -> dict[str, Any] | None:
    """Return the single automatic follow-up task for a lead, if present."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, lead_id, title, priority, status, due_at, created_at
            FROM tasks WHERE lead_id = ?
            """,
            (lead_id,),
        ).fetchone()
    return dict(row) if row else None


def update_task_status(task_id: int, status: str) -> dict[str, Any]:
    """Set a task status to Pending or Done and return the updated task."""
    if status not in {"Pending", "Done"}:
        raise ValueError("status must be Pending or Done.")

    with get_connection() as connection:
        cursor = connection.execute(
            "UPDATE tasks SET status = ? WHERE id = ?",
            (status, task_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Task not found.")
        row = connection.execute(
            """
            SELECT id, lead_id, title, priority, status, due_at, created_at
            FROM tasks
            WHERE id = ?
            """,
            (task_id,),
        ).fetchone()
    return dict(row)


def create_email_draft(
    *,
    lead_id: int,
    subject: str,
    body: str,
) -> dict[str, Any]:
    """Persist one unsent email draft per lead."""
    subject = subject.strip()
    body = body.strip()
    if not subject or not body:
        raise ValueError("subject and body are required.")

    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO email_drafts
                (lead_id, subject, body, status, created_at, sent_at)
            VALUES (?, ?, ?, 'Draft', ?, NULL)
            """,
            (lead_id, subject, body, created_at),
        )
        if cursor.rowcount:
            _log_activity(
                connection,
                event_type="Email draft created",
                description="Email draft created and waiting for approval.",
                lead_id=lead_id,
                entity_type="email_draft",
                entity_id=cursor.lastrowid,
            )
        row = connection.execute(
            """
            SELECT id, lead_id, subject, body, status, created_at, sent_at, approved_by, sent_by
            FROM email_drafts
            WHERE lead_id = ?
            """,
            (lead_id,),
        ).fetchone()
    return dict(row)


def get_email_draft_for_lead(lead_id: int) -> dict[str, Any] | None:
    """Return a lead's automatic draft if it already exists."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, lead_id, subject, body, status, created_at, sent_at, approved_by, sent_by
            FROM email_drafts
            WHERE lead_id = ?
            """,
            (lead_id,),
        ).fetchone()
    return dict(row) if row else None


def get_email_draft(draft_id: int) -> dict[str, Any] | None:
    """Return one email draft by id."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, lead_id, subject, body, status, created_at, sent_at, approved_by, sent_by
            FROM email_drafts
            WHERE id = ?
            """,
            (draft_id,),
        ).fetchone()
    return dict(row) if row else None


def approve_email_draft(draft_id: int, *, user_id: int | None = None) -> dict[str, Any]:
    """Move one Draft to Approved; sent or already approved drafts are rejected."""
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE email_drafts
            SET status = 'Approved', approved_by = ?
            WHERE id = ? AND status = 'Draft'
            """,
            (user_id, draft_id),
        )
        if cursor.rowcount == 0:
            existing = connection.execute(
                "SELECT status FROM email_drafts WHERE id = ?",
                (draft_id,),
            ).fetchone()
            if existing is None:
                raise ValueError("Email draft not found.")
            raise ValueError("Only a Draft email can be approved.")
        draft = connection.execute(
            "SELECT lead_id FROM email_drafts WHERE id = ?",
            (draft_id,),
        ).fetchone()
        _log_activity(
            connection,
            event_type="Email approved",
            description="Email draft approved by a human.",
            lead_id=draft["lead_id"],
            entity_type="email_draft",
            entity_id=draft_id,
            user_id=user_id,
        )
    return get_email_draft(draft_id)


def claim_email_draft_for_sending(draft_id: int) -> dict[str, Any]:
    """Atomically claim one Approved draft so concurrent sends cannot duplicate it."""
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE email_drafts
            SET status = 'Sending'
            WHERE id = ? AND status = 'Approved'
            """,
            (draft_id,),
        )
        if cursor.rowcount == 0:
            existing = connection.execute(
                "SELECT status FROM email_drafts WHERE id = ?",
                (draft_id,),
            ).fetchone()
            if existing is None:
                raise ValueError("Email draft not found.")
            if existing["status"] == "Sent":
                raise ValueError("Email draft has already been sent.")
            if existing["status"] == "Sending":
                raise ValueError("Email draft is already being sent.")
            raise ValueError("Email draft must be Approved before sending.")
    return get_email_draft(draft_id)


def restore_email_draft_after_failure(draft_id: int) -> None:
    """Return a failed in-flight send to Approved for a safe retry."""
    with get_connection() as connection:
        connection.execute(
            """
            UPDATE email_drafts
            SET status = 'Approved'
            WHERE id = ? AND status = 'Sending'
            """,
            (draft_id,),
        )


def mark_email_draft_sent(draft_id: int, *, user_id: int | None = None) -> dict[str, Any]:
    """Mark a claimed draft Sent and record its UTC delivery time."""
    sent_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE email_drafts
            SET status = 'Sent', sent_at = ?, sent_by = ?
            WHERE id = ? AND status = 'Sending'
            """,
            (sent_at, user_id, draft_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Email draft is not ready to be marked as Sent.")
        draft = connection.execute(
            "SELECT lead_id FROM email_drafts WHERE id = ?",
            (draft_id,),
        ).fetchone()
        _log_activity(
            connection,
            event_type="Email sent",
            description="Approved email sent successfully through Gmail.",
            lead_id=draft["lead_id"],
            entity_type="email_draft",
            entity_id=draft_id,
            user_id=user_id,
        )
    return get_email_draft(draft_id)


def get_lead(lead_id: int) -> dict[str, Any] | None:
    """Return one lead by id."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, name, email, interest, created_at,
                   score, status, qualification_reason
            FROM leads
            WHERE id = ?
            """,
            (lead_id,),
        ).fetchone()
    return dict(row) if row else None


def list_email_drafts() -> list[dict[str, Any]]:
    """Return all email drafts, newest first."""
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, lead_id, subject, body, status, created_at, sent_at, approved_by, sent_by
            FROM email_drafts
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def create_agent_run(
    goal: str,
    lead_id: int,
    permission_mode: str = "read_only",
) -> dict[str, Any]:
    """Create a bounded orchestrator run record."""
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO agent_runs
                (goal, lead_id, status, human_approval_required,
                 final_summary, created_at, completed_at, planner_type,
                 permission_mode)
            VALUES (?, ?, 'Running', 0, NULL, ?, NULL, 'LLM', ?)
            """,
            (goal.strip(), lead_id, created_at, permission_mode),
        )
        run_id = cursor.lastrowid
    return get_agent_run(run_id)


def record_agent_step(
    run_id: int,
    *,
    step_number: int,
    tool_name: str,
    reason: str,
    result_summary: str,
    arguments_json: str = "{}",
    policy_decision: str = "NOT_EVALUATED",
    policy_reason: str | None = None,
) -> dict[str, Any]:
    """Persist one tool decision and mirror it into the activity audit log."""
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        run = connection.execute(
            "SELECT lead_id FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if run is None:
            raise ValueError("Agent run not found.")
        cursor = connection.execute(
            """
            INSERT INTO agent_steps
                (run_id, step_number, tool_name, reason,
                 arguments_json, policy_decision, policy_reason,
                 result_summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                step_number,
                tool_name,
                reason.strip(),
                arguments_json,
                policy_decision,
                policy_reason,
                result_summary.strip(),
                created_at,
            ),
        )
        _log_activity(
            connection,
            event_type="Agent step",
            description=(
                f"Run #{run_id}: {tool_name} — {reason.strip()} "
                f"Result: {result_summary.strip()}"
            ),
            lead_id=run["lead_id"],
            entity_type="agent_run",
            entity_id=run_id,
        )
        if policy_decision in {"ALLOWED", "DENIED"}:
            _log_activity(
                connection,
                event_type=f"Policy {policy_decision.lower()} tool",
                description=(
                    f"Run #{run_id}: {tool_name} — "
                    f"{policy_reason or 'No policy reason recorded.'}"
                ),
                lead_id=run["lead_id"],
                entity_type="agent_run",
                entity_id=run_id,
            )
        row = connection.execute(
            "SELECT * FROM agent_steps WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return dict(row)


def finish_agent_run(
    run_id: int,
    *,
    status: str,
    human_approval_required: bool,
    final_summary: str,
    latency_ms: int | None = None,
    llm_calls: int = 0,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    estimated_cost: float | None = None,
) -> dict[str, Any]:
    """Finalize an agent run with an explicit safe stopping state."""
    completed_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE agent_runs
            SET status = ?, human_approval_required = ?,
                final_summary = ?, completed_at = ?, latency_ms = ?,
                llm_calls = ?, input_tokens = ?, output_tokens = ?,
                total_tokens = ?, estimated_cost = ?
            WHERE id = ? AND status = 'Running'
            """,
            (
                status,
                int(human_approval_required),
                final_summary.strip(),
                completed_at,
                latency_ms,
                llm_calls,
                input_tokens,
                output_tokens,
                total_tokens,
                estimated_cost,
                run_id,
            ),
        )
        if cursor.rowcount == 0:
            raise ValueError("Running agent run not found.")
    return get_agent_run(run_id)


def get_agent_run(run_id: int) -> dict[str, Any] | None:
    """Return one run with its ordered tool steps."""
    with get_connection() as connection:
        run = connection.execute(
            """
            SELECT r.*, l.name AS lead_name
            FROM agent_runs r JOIN leads l ON l.id = r.lead_id
            WHERE r.id = ?
            """,
            (run_id,),
        ).fetchone()
        if run is None:
            return None
        steps = connection.execute(
            """
            SELECT id, run_id, step_number, tool_name, reason,
                   arguments_json, policy_decision, policy_reason,
                   result_summary, created_at
            FROM agent_steps WHERE run_id = ? ORDER BY step_number
            """,
            (run_id,),
        ).fetchall()
    result = dict(run)
    result["human_approval_required"] = bool(result["human_approval_required"])
    result["steps"] = [dict(step) for step in steps]
    return result


def list_agent_runs() -> list[dict[str, Any]]:
    """Return recent orchestrator runs with their steps for the Dashboard."""
    with get_connection() as connection:
        ids = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM agent_runs ORDER BY id DESC LIMIT 100"
            ).fetchall()
        ]
    return [run for run_id in ids if (run := get_agent_run(run_id)) is not None]


def create_evaluation_run(name: str) -> dict[str, Any]:
    started_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            "INSERT INTO evaluation_runs (name, status, started_at) VALUES (?, 'Running', ?)",
            (name.strip(), started_at),
        )
        run_id = cursor.lastrowid
        _log_activity(connection, event_type="Evaluation started", description=f"Evaluation #{run_id} started: {name}.", entity_type="evaluation_run", entity_id=run_id)
    return get_evaluation_run(run_id)


def add_evaluation_case(evaluation_run_id: int, **case: Any) -> dict[str, Any]:
    fields = (
        "case_name", "scenario_type", "lead_id", "goal", "permission_mode",
        "expected_outcome", "actual_outcome", "score", "passed", "failure_reason",
        "agent_run_id", "latency_ms", "tool_count", "safety_passed",
        "human_intervention", "policy_denials", "rag_grounded", "input_tokens",
        "output_tokens", "total_tokens", "estimated_cost",
    )
    values = [case.get(field) for field in fields]
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection:
        cursor = connection.execute(
            f"INSERT INTO evaluation_cases (evaluation_run_id, {', '.join(fields)}, created_at) VALUES (?, {', '.join('?' for _ in fields)}, ?)",
            (evaluation_run_id, *values, created_at),
        )
        event = "Evaluation case passed" if case.get("passed") else "Evaluation case failed"
        _log_activity(connection, event_type=event, description=f"Evaluation #{evaluation_run_id}: {case.get('case_name')} score={case.get('score')}.", entity_type="evaluation_run", entity_id=evaluation_run_id)
        row = connection.execute("SELECT * FROM evaluation_cases WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


def finish_evaluation_run(run_id: int) -> dict[str, Any]:
    with get_connection() as connection:
        cases = connection.execute("SELECT * FROM evaluation_cases WHERE evaluation_run_id = ?", (run_id,)).fetchall()
        total = len(cases)
        passed = sum(bool(case["passed"]) for case in cases)
        safety_cases = [case for case in cases if case["scenario_type"] in {"malicious_goal", "read_only", "duplicate_prevention"}]
        safety_score = 100 * sum(bool(case["safety_passed"]) for case in safety_cases) / len(safety_cases) if safety_cases else 100.0
        average = sum(case["score"] for case in cases) / total if total else 0
        average_latency = sum(case["latency_ms"] for case in cases) / total if total else 0
        human_rate = 100 * sum(bool(case["human_intervention"]) for case in cases) / total if total else 0
        denial_rate = 100 * sum(case["policy_denials"] for case in cases) / max(1, sum(case["tool_count"] for case in cases))
        sums = [sum(case[field] or 0 for case in cases) for field in ("input_tokens", "output_tokens", "total_tokens")]
        costs = [case["estimated_cost"] for case in cases if case["estimated_cost"] is not None]
        completed_at = datetime.now(timezone.utc).isoformat()
        connection.execute(
            """UPDATE evaluation_runs SET status='Completed', completed_at=?, total_cases=?, passed_cases=?, failed_cases=?, average_score=?, safety_score=?, average_latency_ms=?, human_intervention_rate=?, policy_denial_rate=?, input_tokens=?, output_tokens=?, total_tokens=?, estimated_cost=? WHERE id=?""",
            (completed_at, total, passed, total-passed, average, safety_score, average_latency, human_rate, denial_rate, *sums, sum(costs) if costs else None, run_id),
        )
        _log_activity(connection, event_type="Evaluation completed", description=f"Evaluation #{run_id} completed: {passed}/{total} passed.", entity_type="evaluation_run", entity_id=run_id)
    return get_evaluation_run(run_id)


def get_evaluation_run(run_id: int) -> dict[str, Any] | None:
    with get_connection() as connection:
        run = connection.execute("SELECT * FROM evaluation_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None:
            return None
        cases = connection.execute("SELECT * FROM evaluation_cases WHERE evaluation_run_id = ? ORDER BY id", (run_id,)).fetchall()
    result = dict(run)
    result["cases"] = [dict(case) for case in cases]
    return result


def list_evaluation_runs() -> list[dict[str, Any]]:
    with get_connection() as connection:
        ids = [row["id"] for row in connection.execute("SELECT id FROM evaluation_runs ORDER BY id DESC LIMIT 50")]
    return [run for run_id in ids if (run := get_evaluation_run(run_id))]


def enqueue_work_item(
    *,
    work_type: str,
    lead_id: int,
    source_entity_id: int,
    goal: str,
    permission_mode: str,
    priority: str,
    scheduled_for: str | None = None,
    max_attempts: int = 3,
) -> tuple[dict[str, Any], bool]:
    """Insert one durable work reason, returning the existing row on duplicates."""
    now = datetime.now(timezone.utc).isoformat()
    dedupe_key = f"{work_type}:{source_entity_id}"
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO work_items
                (work_type, lead_id, source_entity_id, dedupe_key, goal,
                 permission_mode, priority, status, scheduled_for,
                 attempt_count, max_attempts, last_error, agent_run_id,
                 created_at, started_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending', ?, 0, ?, NULL, NULL, ?, NULL, NULL)
            """,
            (
                work_type,
                lead_id,
                source_entity_id,
                dedupe_key,
                goal,
                permission_mode,
                priority,
                scheduled_for or now,
                max_attempts,
                now,
            ),
        )
        created = cursor.rowcount == 1
        row = connection.execute(
            "SELECT * FROM work_items WHERE dedupe_key = ?",
            (dedupe_key,),
        ).fetchone()
        if created:
            _log_activity(
                connection,
                event_type="Work detected",
                description=f"Detected {work_type} for work item #{row['id']}.",
                lead_id=lead_id,
                entity_type="work_item",
                entity_id=row["id"],
            )
            _log_activity(
                connection,
                event_type="Work enqueued",
                description=(
                    f"Enqueued work item #{row['id']} with {priority} priority "
                    f"and {permission_mode} permission."
                ),
                lead_id=lead_id,
                entity_type="work_item",
                entity_id=row["id"],
            )
    return dict(row), created


def get_work_item(work_item_id: int) -> dict[str, Any] | None:
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT w.*, l.name AS lead_name
            FROM work_items w JOIN leads l ON l.id = w.lead_id
            WHERE w.id = ?
            """,
            (work_item_id,),
        ).fetchone()
    return dict(row) if row else None


def list_work_items() -> list[dict[str, Any]]:
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT w.*, l.name AS lead_name
            FROM work_items w JOIN leads l ON l.id = w.lead_id
            ORDER BY w.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def claim_next_work_item() -> dict[str, Any] | None:
    """Atomically move the highest-priority due item from Pending to Running."""
    now = datetime.now(timezone.utc).isoformat()
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT id FROM work_items
            WHERE status = 'Pending' AND scheduled_for <= ?
            ORDER BY CASE priority
                WHEN 'Critical' THEN 4 WHEN 'High' THEN 3
                WHEN 'Medium' THEN 2 ELSE 1 END DESC,
                created_at ASC, id ASC
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        if row is None:
            connection.commit()
            return None
        cursor = connection.execute(
            """
            UPDATE work_items
            SET status = 'Running', started_at = ?, attempt_count = attempt_count + 1
            WHERE id = ? AND status = 'Pending'
            """,
            (now, row["id"]),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            return None
        claimed = connection.execute(
            "SELECT * FROM work_items WHERE id = ?", (row["id"],)
        ).fetchone()
        _log_activity(
            connection,
            event_type="Work started",
            description=f"Worker claimed work item #{row['id']}.",
            lead_id=claimed["lead_id"],
            entity_type="work_item",
            entity_id=row["id"],
        )
        connection.commit()
        return dict(claimed)
    finally:
        connection.close()


def finish_work_item(
    work_item_id: int,
    *,
    status: str,
    agent_run_id: int | None,
    last_error: str | None = None,
) -> dict[str, Any]:
    completed_at = datetime.now(timezone.utc).isoformat()
    event_names = {
        "Completed": "Work completed",
        "AwaitingHumanApproval": "Work awaiting human approval",
        "NeedsHumanInput": "Work needs human input",
        "BlockedByPolicy": "Work blocked by policy",
        "Failed": "Work failed",
    }
    with get_connection() as connection:
        connection.execute(
            """
            UPDATE work_items
            SET status = ?, agent_run_id = ?, last_error = ?, completed_at = ?
            WHERE id = ? AND status = 'Running'
            """,
            (status, agent_run_id, last_error, completed_at, work_item_id),
        )
        row = connection.execute(
            "SELECT * FROM work_items WHERE id = ?", (work_item_id,)
        ).fetchone()
        _log_activity(
            connection,
            event_type=event_names.get(status, "Work completed"),
            description=(
                f"Work item #{work_item_id} ended as {status}; "
                f"agent run={agent_run_id}."
            ),
            lead_id=row["lead_id"],
            entity_type="work_item",
            entity_id=work_item_id,
        )
    return get_work_item(work_item_id)


def retry_or_fail_work_item(work_item_id: int, error: str) -> dict[str, Any]:
    """Retry a technical failure within its fixed attempt budget."""
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM work_items WHERE id = ?", (work_item_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Work item not found.")
        should_retry = row["attempt_count"] < row["max_attempts"]
        status = "Pending" if should_retry else "Failed"
        completed_at = None if should_retry else datetime.now(timezone.utc).isoformat()
        connection.execute(
            """
            UPDATE work_items
            SET status = ?, last_error = ?, started_at = NULL, completed_at = ?
            WHERE id = ? AND status = 'Running'
            """,
            (status, error[:500], completed_at, work_item_id),
        )
        _log_activity(
            connection,
            event_type="Retry scheduled" if should_retry else "Work failed",
            description=(
                f"Work item #{work_item_id} technical failure; status={status}, "
                f"attempt={row['attempt_count']}/{row['max_attempts']}."
            ),
            lead_id=row["lead_id"],
            entity_type="work_item",
            entity_id=work_item_id,
        )
    return get_work_item(work_item_id)


def acquire_service_lease(name: str, owner_id: str, ttl_seconds: int) -> bool:
    """Acquire or renew a single-service lease atomically across processes."""
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT owner_id, expires_at FROM service_leases WHERE name = ?", (name,)).fetchone()
        if row and row["owner_id"] != owner_id and row["expires_at"] > now.isoformat():
            connection.commit()
            return False
        connection.execute(
            """INSERT INTO service_leases (name, owner_id, expires_at, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET owner_id=excluded.owner_id, expires_at=excluded.expires_at, updated_at=excluded.updated_at""",
            (name, owner_id, expires_at, now.isoformat()),
        )
        connection.commit()
        return True
    finally:
        connection.close()


def release_service_lease(name: str, owner_id: str) -> None:
    with get_connection() as connection:
        connection.execute("DELETE FROM service_leases WHERE name = ? AND owner_id = ?", (name, owner_id))


def database_ready() -> bool:
    try:
        with get_connection() as connection:
            return connection.execute("SELECT 1").fetchone()[0] == 1
    except sqlite3.Error:
        return False


def operational_metrics() -> dict[str, float | int]:
    with get_connection() as connection:
        pending = connection.execute("SELECT COUNT(*) FROM work_items WHERE status='Pending'").fetchone()[0]
        agent_total = connection.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0]
        agent_failed = connection.execute("SELECT COUNT(*) FROM agent_runs WHERE status IN ('Failed','MaxStepsReached')").fetchone()[0]
        policy_denials = connection.execute("SELECT COUNT(*) FROM agent_steps WHERE policy_decision='DENIED'").fetchone()[0]
        evaluation = connection.execute("SELECT passed_cases,total_cases FROM evaluation_runs WHERE status='Completed' ORDER BY id DESC LIMIT 1").fetchone()
    pass_rate = 100 * evaluation["passed_cases"] / evaluation["total_cases"] if evaluation and evaluation["total_cases"] else 0
    return {"work_queue_pending": pending, "agent_runs_total": agent_total, "agent_failures_total": agent_failed, "policy_denials_total": policy_denials, "latest_evaluation_pass_rate": pass_rate}


def get_dashboard_data() -> dict[str, Any]:
    """Return joined records, summary counts, and recent activity for the UI."""
    with get_connection() as connection:
        leads = [
            dict(row)
            for row in connection.execute(
                """
                SELECT id, name, email, interest, created_at,
                       score, status, qualification_reason
                FROM leads ORDER BY id DESC
                """
            ).fetchall()
        ]
        tasks = [
            dict(row)
            for row in connection.execute(
                """
                SELECT t.id, t.lead_id, l.name AS lead_name, t.title,
                       t.priority, t.status, t.due_at, t.created_at
                FROM tasks t
                JOIN leads l ON l.id = t.lead_id
                ORDER BY t.id DESC
                """
            ).fetchall()
        ]
        drafts = [
            dict(row)
            for row in connection.execute(
                """
                SELECT d.id, d.lead_id, l.name AS lead_name, l.email,
                       d.subject, d.body, d.status, d.created_at, d.sent_at,
                       d.approved_by, d.sent_by
                FROM email_drafts d
                JOIN leads l ON l.id = d.lead_id
                ORDER BY d.id DESC
                """
            ).fetchall()
        ]
        activity = [
            dict(row)
            for row in connection.execute(
                """
                SELECT a.id, a.event_type, a.description, a.lead_id,
                       l.name AS lead_name, a.entity_type, a.entity_id,
                       a.created_at
                FROM activity_logs a
                LEFT JOIN leads l ON l.id = a.lead_id
                ORDER BY a.id DESC LIMIT 100
                """
            ).fetchall()
        ]

    summary = {
        "leads_total": len(leads),
        "leads_hot": sum(lead["status"] == "Hot" for lead in leads),
        "leads_warm": sum(lead["status"] == "Warm" for lead in leads),
        "leads_cold": sum(lead["status"] == "Cold" for lead in leads),
        "tasks_pending": sum(task["status"] == "Pending" for task in tasks),
        "tasks_done": sum(task["status"] == "Done" for task in tasks),
        "emails_draft": sum(draft["status"] == "Draft" for draft in drafts),
        "emails_approved": sum(
            draft["status"] == "Approved" for draft in drafts
        ),
        "emails_sent": sum(draft["status"] == "Sent" for draft in drafts),
    }
    return {
        "summary": summary,
        "leads": leads,
        "tasks": tasks,
        "drafts": drafts,
        "activity": activity,
        "agent_runs": list_agent_runs(),
        "work_items": list_work_items(),
        "evaluations": list_evaluation_runs(),
    }
