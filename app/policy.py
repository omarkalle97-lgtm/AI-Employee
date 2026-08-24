from dataclasses import dataclass
from enum import StrEnum


class PermissionMode(StrEnum):
    READ_ONLY = "read_only"
    INTERNAL_WRITE = "internal_write"
    EXTERNAL_ACTION = "external_action"


class ToolImpact(StrEnum):
    READ = "READ"
    INTERNAL_WRITE = "INTERNAL_WRITE"
    HUMAN_GATE = "HUMAN_GATE"


TOOL_IMPACTS: dict[str, ToolImpact] = {
    "read_lead": ToolImpact.READ,
    "read_follow_up_task": ToolImpact.READ,
    "read_email_draft": ToolImpact.READ,
    "retrieve_company_context": ToolImpact.READ,
    "request_human_input": ToolImpact.HUMAN_GATE,
    "human_approval_gate": ToolImpact.HUMAN_GATE,
    "complete_run": ToolImpact.READ,
    "qualify_lead": ToolImpact.INTERNAL_WRITE,
    "create_follow_up_task": ToolImpact.INTERNAL_WRITE,
    "create_email_draft": ToolImpact.INTERNAL_WRITE,
}

MODE_IMPACTS: dict[PermissionMode, frozenset[ToolImpact]] = {
    PermissionMode.READ_ONLY: frozenset({ToolImpact.READ, ToolImpact.HUMAN_GATE}),
    PermissionMode.INTERNAL_WRITE: frozenset(
        {ToolImpact.READ, ToolImpact.INTERNAL_WRITE, ToolImpact.HUMAN_GATE}
    ),
    # Reserved for future external tools. It intentionally grants no Gmail tool.
    PermissionMode.EXTERNAL_ACTION: frozenset(
        {ToolImpact.READ, ToolImpact.INTERNAL_WRITE, ToolImpact.HUMAN_GATE}
    ),
}


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    permission_mode: PermissionMode
    tool_name: str
    impact: ToolImpact | None
    reason: str


def evaluate_tool_policy(
    permission_mode: PermissionMode,
    tool_name: str,
) -> PolicyDecision:
    """Evaluate one known tool against the explicit run permission."""
    impact = TOOL_IMPACTS.get(tool_name)
    if impact is None:
        return PolicyDecision(
            allowed=False,
            permission_mode=permission_mode,
            tool_name=tool_name,
            impact=None,
            reason="Tool has no registered policy classification.",
        )
    allowed = impact in MODE_IMPACTS[permission_mode]
    reason = (
        f"{impact.value} tool is allowed in {permission_mode.value} mode."
        if allowed
        else f"{impact.value} tool is denied in {permission_mode.value} mode."
    )
    return PolicyDecision(
        allowed=allowed,
        permission_mode=permission_mode,
        tool_name=tool_name,
        impact=impact,
        reason=reason,
    )


def is_tool_allowed(permission_mode: PermissionMode, tool_name: str) -> bool:
    return evaluate_tool_policy(permission_mode, tool_name).allowed
