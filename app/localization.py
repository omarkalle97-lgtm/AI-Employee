import re
from typing import Any


SV_LABELS = {
    "Hot": "Het",
    "Warm": "Varm",
    "Cold": "Kall",
    "Unqualified": "Ej kvalificerad",
    "Pending": "Väntar",
    "Done": "Slutförd",
    "Draft": "Utkast",
    "Approved": "Godkänd",
    "Sending": "Skickas",
    "Sent": "Skickad",
    "Running": "Pågår",
    "Completed": "Slutförd",
    "AwaitingHumanApproval": "Väntar på mänskligt godkännande",
    "NeedsHumanInput": "Behöver mänsklig information",
    "BlockedByPolicy": "Blockerad av policy",
    "MaxStepsReached": "Maximalt antal steg uppnått",
    "Failed": "Misslyckad",
    "Cancelled": "Avbruten",
    "High": "Hög",
    "Medium": "Medelhög",
    "Low": "Låg",
    "Critical": "Kritisk",
    "Admin": "Administratör",
    "Operator": "Operatör",
    "Viewer": "Läsbehörig",
    "read_only": "Endast läsning",
    "internal_write": "Intern skrivåtkomst",
    "external_action": "Extern åtgärd",
    "ALLOWED": "Tillåten",
    "DENIED": "Nekad",
    "NOT_EVALUATED": "Inte bedömd",
    "new_lead_review": "Granska ny potentiell kund",
    "hot_lead_follow_up": "Följ upp het potentiell kund",
    "warm_lead_follow_up": "Följ upp varm potentiell kund",
    "overdue_task_review": "Granska försenad uppgift",
    "draft_waiting_review": "Granska väntande e-postutkast",
    "Lead created": "Potentiell kund skapad",
    "Lead qualified": "Potentiell kund kvalificerad",
    "Task created": "Uppgift skapad",
    "Email draft created": "E-postutkast skapat",
    "Email approved": "E-post godkänd",
    "Email sent": "E-post skickad",
    "Agent step": "Agentsteg",
    "Agent run created": "Agentkörning skapad",
    "Agent started by user": "Agent startad av användare",
    "Policy allowed tool": "Verktyg tillåtet av policy",
    "Policy denied tool": "Verktyg nekat av policy",
    "Work Queue action": "Åtgärd i arbetskön",
    "Login success": "Lyckad inloggning",
    "Login failure": "Misslyckad inloggning",
    "Logout": "Utloggning",
    "Permission denied": "Åtkomst nekad",
    "Email send blocked": "E-postsändning blockerad",
    "Evaluation started by user": "Utvärdering startad av användare",
    "Evaluation case started": "Utvärderingsfall startat",
    "Evaluation case passed": "Utvärderingsfall godkänt",
    "Evaluation case failed": "Utvärderingsfall misslyckades",
    "Evaluation completed": "Utvärdering slutförd",
}


def sv_label(value: Any) -> str:
    text = "" if value is None else str(value)
    return SV_LABELS.get(text, text)


def sv_activity_description(value: Any) -> str:
    text = "" if value is None else str(value)
    patterns = (
        (r"^Lead created for (.+)\.$", r"Potentiell kund skapades för \1."),
        (r"^Lead qualified as (Hot|Warm|Cold) with score (\d+)\.$", lambda m: f"Potentiell kund kvalificerades som {sv_label(m.group(1)).lower()} med poängen {m.group(2)}."),
        (r"^(High|Medium|Low|Critical) priority follow-up task created for (.+)\.$", lambda m: f"En uppföljningsuppgift med {sv_label(m.group(1)).lower()} prioritet skapades för {m.group(2)}."),
        (r"^Email draft created and waiting for approval\.$", "E-postutkast skapades och väntar på godkännande."),
        (r"^Email draft approved by a human\.$", "E-postutkastet godkändes av en människa."),
        (r"^Approved email sent successfully through Gmail\.$", "Det godkända e-postmeddelandet skickades via Gmail."),
        (r"^A login attempt failed\.$", "Ett inloggningsförsök misslyckades."),
    )
    for pattern, replacement in patterns:
        if re.match(pattern, text):
            return re.sub(pattern, replacement, text) if isinstance(replacement, str) else replacement(re.match(pattern, text))
    return text


def sv_task_title(value: Any) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"^Follow up with (.+)$", r"Följ upp med \1", text)


def sv_policy_reason(value: Any) -> str:
    text = "" if value is None else str(value)
    match = re.fullmatch(
        r"(READ|INTERNAL_WRITE|HUMAN_GATE) tool is (allowed|denied) in (read_only|internal_write|external_action) mode\.",
        text,
    )
    if not match:
        return text
    impact = {
        "READ": "Läsverktyg",
        "INTERNAL_WRITE": "Internt skrivverktyg",
        "HUMAN_GATE": "Verktyg för mänsklig kontroll",
    }[match.group(1)]
    decision = "är tillåtet" if match.group(2) == "allowed" else "är nekat"
    return f"{impact} {decision} i läget {sv_label(match.group(3)).lower()}."
