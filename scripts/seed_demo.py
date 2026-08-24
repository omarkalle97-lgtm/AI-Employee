from dotenv import load_dotenv

from app.database import create_email_draft, create_follow_up_task, create_lead, get_email_draft_for_lead, get_task_for_lead, init_db, list_leads, update_lead_qualification


DEMO_LEADS = (
    ("Demo Hot Lead", "demo-hot@example.invalid", "Ready to start a company website project", 92, "Hot"),
    ("Demo Warm Lead", "demo-warm@example.invalid", "Exploring an e-commerce store", 61, "Warm"),
    ("Demo Cold Lead", "demo-cold@example.invalid", "General unrelated inquiry", 18, "Cold"),
)


def main() -> None:
    load_dotenv()
    init_db()
    existing = {lead["email"]: lead for lead in list_leads()}
    created = 0
    for name, email, interest, score, status in DEMO_LEADS:
        lead = existing.get(email)
        if lead is None:
            lead = create_lead(name, email, interest)
            lead = update_lead_qualification(lead["id"], score=score, status=status, qualification_reason="Synthetic portfolio demo fixture; no real customer data.")
            created += 1
        if status in {"Hot", "Warm"}:
            if get_task_for_lead(lead["id"]) is None:
                create_follow_up_task(lead)
            if get_email_draft_for_lead(lead["id"]) is None:
                create_email_draft(lead_id=lead["id"], subject=f"Demo follow-up for {name}", body=f"Hello {name}, this is a synthetic draft for a portfolio demonstration. It must not be sent.")
    print(f"Demo data ready. New leads created: {created}.")


if __name__ == "__main__":
    main()
