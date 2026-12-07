from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import accounts as accounts_api
from app.core.database import Base, get_db
from app.main import app


def build_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    return client, engine


def test_chart_of_accounts_seed_and_journal_balances():
    client, engine = build_client()
    try:
        accounts = client.get("/api/v1/accounts").json()
        assert any(item["account_code"] == "1001" for item in accounts)

        cash = next(item for item in accounts if item["account_code"] == "1001")
        sales = next(item for item in accounts if item["account_code"] == "4001")

        entry = client.post(
            "/api/v1/accounts/journal-entries",
            json={
                "transaction_date": "2026-11-11",
                "reference_type": "sale",
                "reference_id": 101,
                "description": "Cash sale",
                "lines": [
                    {"account_id": cash["id"], "debit_amount": "1000.00", "credit_amount": "0.00"},
                    {"account_id": sales["id"], "debit_amount": "0.00", "credit_amount": "1000.00"},
                ],
            },
        )
        assert entry.status_code == 201, entry.text
        payload = entry.json()
        assert Decimal(payload["total_debit"]) == Decimal("1000.00")
        assert Decimal(payload["total_credit"]) == Decimal("1000.00")
        assert payload["status"] == "posted"

        ledger = client.get(f"/api/v1/accounts/{cash['id']}/ledger")
        assert ledger.status_code == 200
        assert ledger.json()[0]["debit_amount"] == "1000.00"

        cash_book = client.get("/api/v1/accounts/cash-book")
        assert cash_book.status_code == 200
        assert len(cash_book.json()) >= 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_unbalanced_journal_is_rejected():
    client, engine = build_client()
    try:
        accounts = client.get("/api/v1/accounts").json()
        cash = next(item for item in accounts if item["account_code"] == "1001")
        sales = next(item for item in accounts if item["account_code"] == "4001")

        response = client.post(
            "/api/v1/accounts/journal-entries",
            json={
                "transaction_date": "2026-11-11",
                "reference_type": "sale",
                "reference_id": 102,
                "description": "Bad entry",
                "lines": [
                    {"account_id": cash["id"], "debit_amount": "1000.00"},
                    {"account_id": sales["id"], "credit_amount": "900.00"},
                ],
            },
        )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_duplicate_account_code_returns_specific_conflict():
    client, engine = build_client()
    try:
        accounts = client.get("/api/v1/accounts")
        assert accounts.status_code == 200
        owner_capital = next(
            item for item in accounts.json() if item["account_code"] == "3001"
        )
        duplicate_default = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "3001",
                "account_name": "Owner Capital",
                "account_type": "EQUITY",
                "normal_balance": "CREDIT",
                "parent_account_id": None,
                "opening_balance": 100000,
                "is_system_account": True,
                "is_active": True,
            },
        )
        assert duplicate_default.status_code == 409, duplicate_default.text
        assert duplicate_default.json()["error"]["code"] == "account_code_conflict"

        updated_default = client.patch(
            f"/api/v1/accounts/{owner_capital['id']}",
            json={"opening_balance": 100000},
        )
        assert updated_default.status_code == 200, updated_default.text
        assert Decimal(updated_default.json()["opening_balance"]) == Decimal("100000.00")

        payload = {
            "account_code": "CUSTOM-1001",
            "account_name": "Custom asset",
            "account_type": "ASSET",
            "normal_balance": "DEBIT",
        }
        created = client.post("/api/v1/accounts", json=payload)
        assert created.status_code == 201, created.text

        duplicate = client.post(
            "/api/v1/accounts",
            json={**payload, "account_name": "Duplicate asset"},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "account_code_conflict"
        assert duplicate.json()["detail"] == "Account code 'CUSTOM-1001' is already in use."

        whitespace_duplicate = client.post(
            "/api/v1/accounts",
            json={**payload, "account_code": " CUSTOM-1001 "},
        )
        assert whitespace_duplicate.status_code == 409

        updated = client.patch(
            f"/api/v1/accounts/{created.json()['id']}",
            json={"account_code": "1001"},
        )
        assert updated.status_code == 409
        assert updated.json()["error"]["code"] == "account_code_conflict"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_account_validation_and_transactional_opening_balance():
    client, engine = build_client()
    try:
        assert client.get("/api/v1/accounts").status_code == 200
        account_types = (
            ("ASSET", "DEBIT"),
            ("LIABILITY", "CREDIT"),
            ("EQUITY", "CREDIT"),
            ("REVENUE", "CREDIT"),
            ("EXPENSE", "DEBIT"),
        )
        created_accounts = {}
        for index, (account_type, normal_balance) in enumerate(account_types, start=1):
            response = client.post(
                "/api/v1/accounts",
                json={
                    "account_code": f"TEST-{index}",
                    "account_name": f"Test {account_type}",
                    "account_type": account_type,
                    "normal_balance": normal_balance,
                    "parent_account_id": None,
                    "opening_balance": 0,
                },
            )
            assert response.status_code == 201, response.text
            created_accounts[account_type] = response.json()

        assert created_accounts["REVENUE"]["account_type"] == "INCOME"

        child = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-CHILD",
                "account_name": "Child account",
                "account_type": "ASSET",
                "normal_balance": "DEBIT",
                "parent_account_id": created_accounts["ASSET"]["id"],
            },
        )
        assert child.status_code == 201, child.text

        invalid_type = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-BAD-TYPE",
                "account_name": "Bad type",
                "account_type": "UNKNOWN",
                "normal_balance": "DEBIT",
            },
        )
        assert invalid_type.status_code == 422

        invalid_balance = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-BAD-BALANCE",
                "account_name": "Bad normal balance",
                "account_type": "ASSET",
                "normal_balance": "CREDIT",
            },
        )
        assert invalid_balance.status_code == 422

        missing_parent = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-BAD-PARENT",
                "account_name": "Missing parent",
                "account_type": "ASSET",
                "normal_balance": "DEBIT",
                "parent_account_id": 999999,
            },
        )
        assert missing_parent.status_code == 404

        opening = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-OPENING",
                "account_name": "Opening asset",
                "account_type": "ASSET",
                "normal_balance": "DEBIT",
                "opening_balance": "125.50",
            },
        )
        assert opening.status_code == 201, opening.text
        opening_account = opening.json()
        assert Decimal(opening_account["opening_balance"]) == Decimal("125.50")
        journal_entries = client.get("/api/v1/accounts/journal-entries").json()
        opening_entries = [
            entry
            for entry in journal_entries
            if entry["reference_type"] == "account_opening_balance"
            and entry["reference_id"] == opening_account["id"]
        ]
        assert len(opening_entries) == 1
        assert Decimal(opening_entries[0]["total_debit"]) == Decimal("125.50")
        assert Decimal(opening_entries[0]["total_credit"]) == Decimal("125.50")

        retry = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-OPENING",
                "account_name": "Opening asset",
                "account_type": "ASSET",
                "normal_balance": "DEBIT",
                "opening_balance": "125.50",
            },
        )
        assert retry.status_code == 409
        assert len(client.get("/api/v1/accounts/journal-entries").json()) == len(
            journal_entries
        )

        update = client.patch(
            f"/api/v1/accounts/{opening_account['id']}",
            json={"opening_balance": "200.00"},
        )
        assert update.status_code == 200, update.text
        assert Decimal(update.json()["opening_balance"]) == Decimal("200.00")
        updated_entries = client.get("/api/v1/accounts/journal-entries").json()
        assert sum(
            1
            for entry in updated_entries
            if entry["reference_type"] == "account_opening_balance"
            and entry["reference_id"] == opening_account["id"]
        ) == 2
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_account_creation_rolls_back_after_database_commit_failure(monkeypatch):
    _, engine = build_client()
    client = TestClient(app, raise_server_exceptions=False)

    def fail_commit(_db, _account):
        raise OperationalError(
            "INSERT INTO accounts", {}, RuntimeError("simulated commit failure")
        )

    monkeypatch.setattr(accounts_api, "_commit_account", fail_commit)
    try:
        response = client.post(
            "/api/v1/accounts",
            json={
                "account_code": "TEST-ROLLBACK",
                "account_name": "Must roll back",
                "account_type": "ASSET",
                "normal_balance": "DEBIT",
                "opening_balance": 0,
            },
        )
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "database_error"
        assert response.headers["X-Request-ID"]

        with sessionmaker(bind=engine)() as db:
            assert (
                db.query(accounts_api.Account)
                .filter_by(account_code="TEST-ROLLBACK")
                .first()
                is None
            )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_financial_accounts_list_and_create():
    client, engine = build_client()
    try:
        response = client.get("/api/v1/accounts/financial-accounts")
        assert response.status_code == 200, response.text
        assert response.json() == []

        created = client.post(
            "/api/v1/accounts/financial-accounts",
            json={
                "account_name": "Main bank",
                "account_type": "BANK",
                "bank_name": "Example Bank",
                "current_balance": "1250.00",
            },
        )
        assert created.status_code == 201, created.text

        listed = client.get("/api/v1/accounts/financial-accounts")
        assert listed.status_code == 200, listed.text
        assert listed.json()[0]["account_name"] == "Main bank"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
