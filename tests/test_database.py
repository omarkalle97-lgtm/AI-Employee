import sqlite3

from app import database


def test_create_lead_persists_all_fields(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()

    created = database.create_lead(
        name="أحمد",
        email="AHMED@example.com",
        interest="تصميم موقع",
    )
    leads = database.list_leads()

    assert created["id"] == 1
    assert created["created_at"]
    assert leads == [created]
    assert leads[0]["email"] == "ahmed@example.com"


def test_create_lead_rejects_invalid_email(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()

    try:
        database.create_lead("أحمد", "not-an-email", "تصميم موقع")
    except ValueError as exc:
        assert str(exc) == "A valid email address is required."
    else:
        raise AssertionError("Expected an invalid email to be rejected")


def test_init_db_migrates_existing_table_without_data_loss(tmp_path) -> None:
    database.DB_PATH = tmp_path / "legacy.db"
    connection = sqlite3.connect(database.DB_PATH)
    connection.execute(
        """
        CREATE TABLE leads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            interest TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        INSERT INTO leads (name, email, interest, created_at)
        VALUES ('ليلى', 'layla@example.com', 'متجر إلكتروني', '2026-01-01')
        """
    )
    connection.commit()
    connection.close()

    database.init_db()
    lead = database.list_leads()[0]

    assert lead["name"] == "ليلى"
    assert lead["score"] is None
    assert lead["status"] == "Unqualified"
    assert lead["qualification_reason"] is None
