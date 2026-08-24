import json
from typing import Any

from openai import AsyncOpenAI

from app.database import create_email_draft, get_email_draft_for_lead


EMAIL_MODEL = "gpt-5.4-mini"
EMAIL_FORMAT: dict[str, Any] = {
    "format": {
        "type": "json_schema",
        "name": "email_draft",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["subject", "body"],
            "additionalProperties": False,
        },
    }
}

EMAIL_INSTRUCTIONS = """Skapa ett kort och professionellt e-postutkast på svenska till den potentiella kunden.
Använd endast kunduppgifterna och företagskontexten i input.
Hitta inte på priser, rabatter, erbjudanden, tider, tjänster eller andra uppgifter.
Anpassa texten efter kundens intresse och nämn aldrig poäng eller intern kvalificering.
För status Hot: använd en tydlig men vänlig uppmaning till nästa steg.
För status Warm: följ upp lugnt och erbjud hjälp utan press.
Returnera endast subject och body enligt det angivna schemat."""


async def create_automatic_email_draft(
    client: AsyncOpenAI,
    lead: dict[str, Any],
    company_context: list[str],
) -> dict[str, Any] | None:
    """Generate and save one draft for a Hot or Warm lead only."""
    if lead.get("status") not in {"Hot", "Warm"}:
        return None

    existing = get_email_draft_for_lead(lead["id"])
    if existing:
        return existing

    safe_input = {
        "lead": {
            "name": lead["name"],
            "email": lead["email"],
            "interest": lead["interest"],
            "status": lead["status"],
        },
        "company_context": company_context,
    }
    response = await client.responses.create(
        model=EMAIL_MODEL,
        instructions=EMAIL_INSTRUCTIONS,
        input=json.dumps(safe_input, ensure_ascii=False),
        text=EMAIL_FORMAT,
    )
    draft_content = json.loads(response.output_text)
    return create_email_draft(
        lead_id=lead["id"],
        subject=draft_content["subject"],
        body=draft_content["body"],
    )
