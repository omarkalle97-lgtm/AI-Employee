import asyncio
import json
from types import SimpleNamespace

from app.qualification import qualify_lead, status_for_score


class FakeResponses:
    async def create(self, **kwargs):
        lead = json.loads(kwargs["input"])
        assert set(lead) == {"name", "email", "interest"}
        assert "budget" not in kwargs["input"]
        assert kwargs["text"]["format"]["type"] == "json_schema"

        if "أريد البدء" in lead["interest"]:
            result = {"score": 90, "reason": "نية شراء صريحة وخدمة محددة."}
        else:
            result = {"score": 25, "reason": "الاهتمام عام وغامض."}
        return SimpleNamespace(output_text=json.dumps(result, ensure_ascii=False))


class FakeOpenAI:
    def __init__(self):
        self.responses = FakeResponses()


def test_strong_lead_scores_higher_than_vague_lead() -> None:
    client = FakeOpenAI()

    async def run_qualifications():
        strong = await qualify_lead(
            client,
            {
                "name": "نور",
                "email": "noor@example.com",
                "interest": "أريد البدء في إنشاء متجر إلكتروني والتواصل معي",
            },
        )
        vague = await qualify_lead(
            client,
            {
                "name": "سامي",
                "email": "sami@example.com",
                "interest": "مهتم بشيء ما",
            },
        )
        return strong, vague

    strong, vague = asyncio.run(run_qualifications())

    assert strong["score"] > vague["score"]
    assert strong["status"] == "Hot"
    assert vague["status"] == "Cold"


def test_status_boundaries_are_consistent() -> None:
    assert status_for_score(100) == "Hot"
    assert status_for_score(75) == "Hot"
    assert status_for_score(74) == "Warm"
    assert status_for_score(40) == "Warm"
    assert status_for_score(39) == "Cold"
    assert status_for_score(0) == "Cold"
