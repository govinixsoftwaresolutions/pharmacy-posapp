import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import database
from app.core.database import Base
from app.core.exceptions import integrity_error_http_exception, register_exception_handlers
from app.models import Category


class PostgresError(Exception):
    def __init__(
        self, sqlstate, constraint_name=None, message_detail=None, table_name=None,
        column_name=None, schema_name=None
    ):
        super().__init__("database error detail must not be returned")
        self.sqlstate = sqlstate
        self.diag = SimpleNamespace(
            constraint_name=constraint_name,
            message_detail=message_detail,
            table_name=table_name,
            column_name=column_name,
            schema_name=schema_name,
        )


class MockPostgresSession:
    def __init__(self, columns):
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        self.columns = columns
        self.rollback_count = 0
        self.close_count = 0

    def get_bind(self):
        return self.bind

    def execute(self, statement, params):
        assert "pg_catalog.pg_index" in str(statement)
        assert params["table_name"] == "legacy_suppliers"
        assert params["constraint_name"] == "uq_legacy_supplier_code"
        return SimpleNamespace(
            scalars=lambda: SimpleNamespace(all=lambda: self.columns)
        )

    def rollback(self):
        self.rollback_count += 1

    def close(self):
        self.close_count += 1


@pytest.mark.parametrize(
    ("sqlstate", "constraint", "expected_status", "expected_code"),
    [
        ("23505", "users_username_key", 409, "duplicate_username"),
        ("23505", "users_email_key", 409, "duplicate_email"),
        ("23505", "ix_brands_name", 409, "duplicate_brand"),
        ("23505", "uq_purchase_supplier_invoice", 409, "duplicate_invoice_number"),
        ("23505", "uq_sales_idempotency_key", 409, "duplicate_transaction_reference"),
        ("23503", "users_role_id_fkey", 422, "invalid_reference"),
        ("23502", None, 422, "missing_required_field"),
        ("23514", None, 422, "constraint_violation"),
        ("XX000", None, 500, "database_error"),
    ],
)
def test_postgres_integrity_errors_are_classified(
    sqlstate, constraint, expected_status, expected_code
):
    original = PostgresError(sqlstate, constraint)
    error = IntegrityError("INSERT INTO private_table ...", {}, original)

    mapped = integrity_error_http_exception(error)

    assert mapped.status_code == expected_status
    assert mapped.headers["X-Error-Code"] == expected_code
    assert "private_table" not in mapped.detail
    assert "database error detail" not in mapped.detail


def test_duplicate_category_is_identified_from_sqlite_error():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        db.add(Category(name="Analgesics"))
        db.commit()
        db.add(Category(name="Analgesics"))
        with pytest.raises(IntegrityError) as caught:
            db.commit()

        mapped = integrity_error_http_exception(caught.value, db)

    assert mapped.status_code == 409
    assert mapped.headers["X-Error-Code"] == "duplicate_category"
    assert mapped.detail == "Category name already exists."
    engine.dispose()


def test_postgres_constraint_is_logged_as_model_table_and_column(caplog):
    original = PostgresError("23505", "ix_brands_name")
    error = IntegrityError("INSERT INTO brands ...", {}, original)

    mapped = integrity_error_http_exception(error)

    assert mapped.headers["X-Error-Code"] == "duplicate_brand"
    assert "table=brands" in caplog.text
    assert "columns=('name',)" in caplog.text
    assert "database error detail must not be returned" not in caplog.text


def test_postgres_duplicate_detail_uses_safe_submitted_value():
    original = PostgresError("23505", "ix_users_username")
    error = IntegrityError("INSERT INTO users ...", {}, original)

    mapped = integrity_error_http_exception(
        error, safe_unique_values={"username": "ashokmca"}
    )

    assert mapped.detail == "Username 'ashokmca' already exists."
    assert mapped.headers["X-Error-Code"] == "duplicate_username"
    assert mapped.headers["X-Error-Field"] == "username"


def test_unknown_model_constraint_resolves_from_postgres_catalog():
    original = PostgresError(
        "23505",
        "uq_legacy_supplier_code",
        table_name="legacy_suppliers",
        schema_name="public",
    )
    error = IntegrityError("INSERT INTO legacy_suppliers ...", {}, original)
    db = MockPostgresSession(["supplier_code"])

    mapped = integrity_error_http_exception(error, db)

    assert mapped.detail == "Supplier code already exists."
    assert mapped.headers["X-Error-Code"] == "duplicate_supplier_code"
    assert mapped.headers["X-Error-Field"] == "supplier_code"
    assert db.rollback_count == 2


def test_unhandled_integrity_error_uses_request_session_catalog_lookup(caplog):
    app = FastAPI()
    register_exception_handlers(app)
    original = PostgresError(
        "23505",
        "uq_legacy_supplier_code",
        table_name="legacy_suppliers",
        schema_name="public",
    )
    error = IntegrityError("INSERT INTO legacy_suppliers ...", {}, original)
    db = MockPostgresSession(["supplier_code"])
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/suppliers",
            "query_string": b"",
            "headers": [],
            "state": {"db": db, "request_id": "request-integrity"},
        }
    )
    handler = app.exception_handlers[IntegrityError]

    response = asyncio.run(handler(request, error))
    body = json.loads(response.body)

    assert response.status_code == 409
    assert body["error"]["code"] == "duplicate_supplier_code"
    assert body["error"]["field"] == "supplier_code"
    assert db.close_count == 1
    assert "sqlstate=23505" in caplog.text
    assert "constraint=uq_legacy_supplier_code" in caplog.text
    assert "table=legacy_suppliers" in caplog.text
    assert "operation=INSERT" in caplog.text


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (
            OperationalError(
                "SELECT secret_column FROM private_table", {}, PostgresError("08006")
            ),
            503,
            "database_unavailable",
        ),
        (
            SQLAlchemyError("database operation failed"),
            500,
            "database_error",
        ),
    ],
)
def test_sqlalchemy_errors_are_logged_and_return_safe_responses(
    error, expected_status, expected_code, caplog
):
    app = FastAPI()
    register_exception_handlers(app)
    db = MockPostgresSession([])
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/products",
            "query_string": b"",
            "headers": [],
            "state": {"db": db, "request_id": "request-123"},
        }
    )
    handler = app.exception_handlers[SQLAlchemyError]

    response = asyncio.run(handler(request, error))
    body = json.loads(response.body)

    assert response.status_code == expected_status
    assert body["error"]["code"] == expected_code
    assert "private_table" not in response.body.decode()
    assert response.headers["X-Request-ID"] == "request-123"
    assert "request-123" in caplog.text
    assert "method=POST" in caplog.text
    assert "path=/api/v1/products" in caplog.text
    assert db.rollback_count == 1
    if expected_status == 503:
        assert "sqlstate=08006" in caplog.text
        assert "operation=SELECT" in caplog.text
        assert "table=private_table" in caplog.text


def test_unexpected_error_is_logged_and_rolls_back_request_session(caplog):
    app = FastAPI()
    register_exception_handlers(app)
    db = MockPostgresSession([])
    request = Request(
        {
            "type": "http",
            "method": "PATCH",
            "scheme": "http",
            "path": "/api/v1/products/7",
            "query_string": b"",
            "headers": [],
            "state": {"db": db, "request_id": "request-456"},
        }
    )
    error = ValueError("private implementation detail")
    handler = app.exception_handlers[Exception]

    response = asyncio.run(handler(request, error))
    body = json.loads(response.body)

    assert response.status_code == 500
    assert body["error"]["code"] == "internal_error"
    assert "private implementation detail" not in response.body.decode()
    assert response.headers["X-Request-ID"] == "request-456"
    assert "request-456" in caplog.text
    assert "method=PATCH" in caplog.text
    assert "path=/api/v1/products/7" in caplog.text
    assert db.rollback_count == 1


def test_request_validation_response_does_not_echo_submitted_values():
    app = FastAPI()
    register_exception_handlers(app)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/auth/login",
            "query_string": b"",
            "headers": [],
            "state": {"request_id": "request-validation"},
        }
    )
    error = RequestValidationError(
        [
            {
                "loc": ("body", "password"),
                "type": "string_type",
                "msg": "Input should be a valid string",
                "input": "sensitive-password",
            }
        ]
    )
    handler = app.exception_handlers[RequestValidationError]

    response = asyncio.run(handler(request, error))
    body = json.loads(response.body)

    assert response.status_code == 422
    assert body["error"]["details"][0]["loc"] == ["body", "password"]
    assert "sensitive-password" not in response.body.decode()


def test_response_validation_error_returns_safe_500_and_rolls_back():
    app = FastAPI()
    register_exception_handlers(app)
    db = MockPostgresSession([])
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "http",
            "path": "/api/v1/products",
            "query_string": b"",
            "headers": [],
            "state": {"db": db, "request_id": "request-response-validation"},
        }
    )
    error = ResponseValidationError(
        errors=[
            {
                "loc": ("response", "password"),
                "type": "string_type",
                "msg": "Input should be a valid string",
                "input": "sensitive-password",
            }
        ],
        body={"password": "sensitive-password"},
    )
    handler = app.exception_handlers[ResponseValidationError]

    response = asyncio.run(handler(request, error))
    body = json.loads(response.body)

    assert response.status_code == 500
    assert body["error"]["code"] == "response_validation_error"
    assert "sensitive-password" not in response.body.decode()
    assert response.headers["X-Request-ID"] == "request-response-validation"
    assert db.rollback_count == 1


def test_database_dependency_rolls_back_and_closes_after_failure(monkeypatch):
    class FakeSession:
        rollback_count = 0
        close_count = 0

        def rollback(self):
            self.rollback_count += 1

        def close(self):
            self.close_count += 1

    db = FakeSession()
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/products",
            "query_string": b"",
            "headers": [],
            "state": {"request_id": "request-session"},
        }
    )
    dependency = database.get_db(request)

    assert next(dependency) is db
    with pytest.raises(RuntimeError, match="failed endpoint"):
        dependency.throw(RuntimeError("failed endpoint"))

    assert db.rollback_count == 1
    assert db.close_count == 1


def test_referenced_record_delete_is_conflict():
    original = PostgresError(
        "23503", "products_category_id_fkey", "Key is still referenced."
    )
    error = IntegrityError("DELETE FROM categories WHERE id = %s", {}, original)

    mapped = integrity_error_http_exception(error)

    assert mapped.status_code == 409
    assert mapped.headers["X-Error-Code"] == "related_record_conflict"


def test_failed_transaction_rolls_back_and_session_can_commit_again():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        db.add(Category(name="existing"))
        db.commit()

        db.add(Category(name="existing"))
        with pytest.raises(IntegrityError) as caught:
            db.commit()

        mapped = integrity_error_http_exception(caught.value, db)
        assert mapped.status_code == 409
        assert db.is_active

        db.add(Category(name="after-rollback"))
        db.commit()
        assert db.query(Category).filter_by(name="after-rollback").one()

    engine.dispose()
