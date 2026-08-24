import json
from typing import Any

from openai import AsyncOpenAI


QUALIFICATION_MODEL = "gpt-5.4-mini"
QUALIFICATION_INSTRUCTIONS = """Bedöm den potentiella kunden enbart utifrån name, email och interest i input.
Dra inga slutsatser om budget, tidplan, företagsstorlek eller uppgifter som saknas.
Beräkna score från 0 till 100 enligt följande regler:
- Tydlig köpavsikt och beredskap att ta nästa steg: högst 50 poäng.
- Fullständigt och giltigt namn, e-post och intresse: högst 20 poäng.
- Tydligt angiven tjänst eller projekttyp: högst 30 poäng.
En uttrycklig önskan att starta eller bli kontaktad om en specifik tjänst höjer poängen.
Allmänna eller otydliga formuleringar och ofullständiga uppgifter sänker poängen.
Skriv en kort professionell reason på svenska som endast hänvisar till befintliga uppgifter."""

QUALIFICATION_FORMAT: dict[str, Any] = {
    "format": {
        "type": "json_schema",
        "name": "lead_qualification",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "score": {"type": "integer", "minimum": 0, "maximum": 100},
                "reason": {"type": "string"},
            },
            "required": ["score", "reason"],
            "additionalProperties": False,
        },
    }
}


def status_for_score(score: int) -> str:
    """Map a qualification score to a consistent business status."""
    if score >= 75:
        return "Hot"
    if score >= 40:
        return "Warm"
    return "Cold"


async def qualify_lead(
    client: AsyncOpenAI,
    lead: dict[str, Any],
) -> dict[str, Any]:
    """Ask OpenAI to score a lead from only its explicitly supplied data."""
    lead_data = {
        "name": lead.get("name"),
        "email": lead.get("email"),
        "interest": lead.get("interest"),
    }
    response = await client.responses.create(
        model=QUALIFICATION_MODEL,
        instructions=QUALIFICATION_INSTRUCTIONS,
        input=json.dumps(lead_data, ensure_ascii=False),
        text=QUALIFICATION_FORMAT,
    )
    result = json.loads(response.output_text)
    score = int(result["score"])
    reason = result["reason"].strip()
    return {
        "score": score,
        "status": status_for_score(score),
        "qualification_reason": reason,
    }
