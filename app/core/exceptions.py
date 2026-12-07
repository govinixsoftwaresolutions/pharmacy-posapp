import logging
import re
from collections.abc import Mapping

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Index, PrimaryKeyConstraint, UniqueConstraint
from sqlalchemy import text
from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    OperationalError,
    SQLAlchemyError,
    TimeoutError as SQLAlchemyTimeoutError,
)
from sqlalchemy.orm import Session

from app.core.database import Base

logger = logging.getLogger("govinix")


def _database_operation(exc: BaseException) -> str:
    statement = getattr(exc, "statement", None)
    if not isinstance(statement, str):
        return "UNKNOWN"
    operation = statement.lstrip().split(maxsplit=1)[0].upper() if statement.strip() else ""
    return operation if operation in {"INSERT", "UPDATE", "DELETE", "SELECT"} else "UNKNOWN"


def _database_table(exc: BaseException) -> str | None:
    original = getattr(exc, "orig", exc)
    diagnostic = getattr(original, "diag", None)
    table_name = getattr(diagnostic, "table_name", None) or getattr(
        original, "table_name", None
    )
    if table_name:
        return table_name

    statement = getattr(exc, "statement", None)
    if not isinstance(statement, str):
        return None
    match = re.search(
        r'\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|FROM|JOIN)\s+'
        r'(?:(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*)\.)?'
        r'"?([A-Za-z_][A-Za-z0-9_]*)"?',
        statement,
        flags=re.IGNORECASE,
    )
    return match.group(1) if match else None


def _request_id_headers(request: Request) -> dict[str, str]:
    request_id = getattr(request.state, "request_id", None)
    return {"X-Request-ID": request_id} if request_id else {}


def _log_exception(
    request: Request,
    exc: BaseException,
    *,
    event: str,
    operation: str = "UNKNOWN",
) -> None:
    original = getattr(exc, "orig", exc)
    diagnostic = getattr(original, "diag", None)
    sqlstate = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    )
    constraint_name = getattr(diagnostic, "constraint_name", None) or getattr(
        original, "constraint_name", None
    )
    table_name = _database_table(exc)
    column_name = getattr(diagnostic, "column_name", None) or getattr(
        original, "column_name", None
    )
    logger.error(
        "%s (request_id=%s exception_type=%s driver_exception_type=%s "
        "method=%s path=%s operation=%s sqlstate=%s constraint=%s table=%s column=%s)",
        event,
        getattr(request.state, "request_id", "unknown"),
        type(exc).__name__,
        type(original).__name__,
        request.method,
        request.url.path,
        operation,
        sqlstate,
        constraint_name,
        table_name,
        column_name,
        exc_info=(type(exc), exc, exc.__traceback__),
    )


def _rollback_request_session(request: Request) -> None:
    db = getattr(request.state, "db", None)
    if db is None:
        return
    try:
        db.rollback()
    except SQLAlchemyError as rollback_error:
        _log_exception(
            request,
            rollback_error,
            event="Database rollback failed",
            operation="ROLLBACK",
        )


def _is_database_unavailable(exc: SQLAlchemyError) -> bool:
    if isinstance(exc, SQLAlchemyTimeoutError):
        return True
    if not isinstance(exc, DBAPIError):
        return False
    if exc.connection_invalidated:
        return True

    original = exc.orig
    sqlstate = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    )
    if isinstance(sqlstate, str) and sqlstate.startswith("08"):
        return True

    driver = type(original).__module__.split(".", maxsplit=1)[0]
    return (
        isinstance(exc, OperationalError)
        and not sqlstate
        and driver in {"psycopg", "psycopg2", "pg8000", "asyncpg"}
    )

_UNIQUE_FIELD_MESSAGES = {
    ("categories", "name"): ("duplicate_category", "Category name already exists."),
    ("roles", "name"): ("duplicate_role", "Role name already exists."),
    ("users", "username"): ("duplicate_username", "Username already exists."),
    ("users", "email"): ("duplicate_email", "Email already exists."),
    ("products", "sku"): ("duplicate_sku", "SKU already exists."),
    ("product_barcodes", "barcode"): (
        "duplicate_barcode",
        "Product barcode already exists.",
    ),
    ("product_barcodes", "product_id"): (
        "duplicate_product_barcode",
        "This product already has a barcode.",
    ),
    ("customers", "customer_code"): (
        "duplicate_customer_code",
        "Customer code already exists.",
    ),
    ("purchases", "invoice_number"): (
        "duplicate_invoice_number",
        "Invoice number already exists for this supplier.",
    ),
    ("sales", "sale_number"): ("duplicate_invoice_number", "Invoice number already exists."),
    ("sales", "idempotency_key"): (
        "duplicate_transaction_reference",
        "This transaction reference has already been processed.",
    ),
    ("cash_transactions", "transaction_number"): (
        "duplicate_transaction_number",
        "Transaction number already exists.",
    ),
    ("journal_entries", "journal_number"): (
        "duplicate_journal_number",
        "Journal number already exists.",
    ),
    ("prescriptions", "prescription_number"): (
        "duplicate_prescription_number",
        "Prescription number already exists.",
    ),
    ("brands", "name"): ("duplicate_brand", "Brand name already exists."),
    ("manufacturers", "name"): (
        "duplicate_manufacturer",
        "Manufacturer name already exists.",
    ),
    ("generic_names", "name"): (
        "duplicate_generic_name",
        "Generic name already exists.",
    ),
    ("units", "name"): ("duplicate_unit", "Unit name already exists."),
    ("departments", "name"): ("duplicate_department", "Department name already exists."),
    ("designations", "name"): ("duplicate_designation", "Designation name already exists."),
    ("leave_types", "name"): ("duplicate_leave_type", "Leave type name already exists."),
}

_FIELD_LABELS = {
    "sku": "SKU",
    "barcode": "Barcode",
    "email": "Email",
    "username": "Username",
    "invoice_number": "Invoice number",
    "sale_number": "Invoice number",
    "transaction_number": "Transaction number",
    "idempotency_key": "Transaction reference",
}

_FIELD_BY_DUPLICATE_CODE = {
    "duplicate_username": "username",
    "duplicate_email": "email",
    "duplicate_sku": "sku",
    "duplicate_barcode": "barcode",
    "duplicate_invoice_number": "invoice_number",
    "duplicate_transaction_reference": "idempotency_key",
    "duplicate_transaction_number": "transaction_number",
    "duplicate_customer_code": "customer_code",
    "duplicate_batch": "batch_number",
}

_CONSTRAINT_MESSAGES = {
    "ix_categories_name": ("duplicate_category", "Category name already exists."),
    "categories_name_key": ("duplicate_category", "Category name already exists."),
    "ix_roles_name": ("duplicate_role", "Role name already exists."),
    "roles_name_key": ("duplicate_role", "Role name already exists."),
    "ix_users_username": ("duplicate_username", "Username is already in use."),
    "users_username_key": ("duplicate_username", "Username is already in use."),
    "uq_users_username": ("duplicate_username", "Username is already in use."),
    "ix_users_email": ("duplicate_email", "Email is already in use."),
    "users_email_key": ("duplicate_email", "Email is already in use."),
    "uq_users_email": ("duplicate_email", "Email is already in use."),
    "ix_products_sku": ("duplicate_sku", "SKU is already assigned to another product."),
    "products_sku_key": ("duplicate_sku", "SKU is already assigned to another product."),
    "uq_products_sku": ("duplicate_sku", "SKU is already assigned to another product."),
    "uq_batch_product_number": (
        "duplicate_batch",
        "This batch number is already assigned to the product.",
    ),
    "ix_customers_customer_code": (
        "duplicate_customer_code",
        "Customer code is already in use.",
    ),
    "customers_customer_code_key": (
        "duplicate_customer_code",
        "Customer code is already in use.",
    ),
    "ix_product_barcodes_barcode": (
        "duplicate_barcode",
        "Barcode is already assigned to another product.",
    ),
    "product_barcodes_barcode_key": (
        "duplicate_barcode",
        "Barcode is already assigned to another product.",
    ),
    "uq_product_barcodes_barcode": (
        "duplicate_barcode",
        "Barcode is already assigned to another product.",
    ),
    "ix_product_barcodes_product_id": (
        "duplicate_product_barcode",
        "This product already has a barcode.",
    ),
    "uq_purchase_supplier_invoice": (
        "duplicate_invoice_number",
        "This invoice number is already recorded for the supplier.",
    ),
    "ix_sales_sale_number": (
        "duplicate_invoice_number",
        "Invoice number already exists.",
    ),
    "sales_sale_number_key": (
        "duplicate_invoice_number",
        "Invoice number already exists.",
    ),
    "uq_sales_idempotency_key": (
        "duplicate_transaction_reference",
        "This transaction reference has already been processed.",
    ),
    "ix_cash_transactions_transaction_number": (
        "duplicate_transaction_number",
        "Transaction number already exists.",
    ),
    "cash_transactions_transaction_number_key": (
        "duplicate_transaction_number",
        "Transaction number already exists.",
    ),
    "uq_journal_entries_journal_number": (
        "duplicate_journal_number",
        "Journal number already exists.",
    ),
    "ix_journal_entries_journal_number": (
        "duplicate_journal_number",
        "Journal number already exists.",
    ),
    "uq_prescriptions_prescription_number": (
        "duplicate_prescription_number",
        "Prescription number already exists.",
    ),
    "ix_prescriptions_prescription_number": (
        "duplicate_prescription_number",
        "Prescription number already exists.",
    ),
    "company_profiles_pkey": (
        "profile_exists",
        "Company profile already exists.",
    ),
    "fk_products_category_id": (
        "invalid_reference",
        "Selected category does not exist.",
    ),
    "products_category_id_fkey": (
        "invalid_reference",
        "Selected category does not exist.",
    ),
    "fk_users_role_id": ("invalid_reference", "Selected role does not exist."),
    "users_role_id_fkey": ("invalid_reference", "Selected role does not exist."),
}


def _unique_violation_columns(
    constraint_name: str | None,
    diagnostic: object,
    original: BaseException,
    *,
    parse_driver_message: bool,
) -> tuple[str | None, tuple[str, ...]]:
    table_name = (
        getattr(diagnostic, "table_name", None)
        or getattr(original, "table_name", None)
    )
    column_name = (
        getattr(diagnostic, "column_name", None)
        or getattr(original, "column_name", None)
    )
    if table_name and column_name:
        return table_name, (column_name,)

    sqlite_match = None
    if parse_driver_message:
        sqlite_match = re.search(
            r"unique constraint failed:\s*([A-Za-z0-9_.,\s]+)",
            str(original),
            flags=re.IGNORECASE,
        )
    if sqlite_match:
        qualified_columns = [
            item.strip().split(".")
            for item in sqlite_match.group(1).split(",")
        ]
        if all(len(item) == 2 for item in qualified_columns):
            tables = {item[0] for item in qualified_columns}
            if len(tables) == 1:
                return next(iter(tables)), tuple(item[1] for item in qualified_columns)

    if constraint_name:
        for table in Base.metadata.tables.values():
            candidates = (*table.constraints, *table.indexes)
            for candidate in candidates:
                if candidate.name == constraint_name and isinstance(
                    candidate, (UniqueConstraint, PrimaryKeyConstraint, Index)
                ):
                    if isinstance(candidate, Index) and not candidate.unique:
                        continue
                    return table.name, tuple(column.name for column in candidate.columns)

    if table_name:
        return table_name, ()
    return None, ()


def _postgres_unique_index_columns(
    db: Session | None,
    table_name: str | None,
    constraint_name: str | None,
    diagnostic: object,
) -> tuple[str, ...]:
    if (
        db is None
        or not table_name
        or not constraint_name
        or db.get_bind().dialect.name != "postgresql"
    ):
        return ()

    schema_name = (
        getattr(diagnostic, "schema_name", None)
        or getattr(diagnostic, "schema", None)
    )
    schema_filter = (
        "AND namespace.nspname = :schema_name"
        if schema_name
        else "AND pg_catalog.pg_table_is_visible(table_relation.oid)"
    )
    statement = text(
        f"""
        SELECT attribute.attname
        FROM pg_catalog.pg_class AS table_relation
        JOIN pg_catalog.pg_namespace AS namespace
          ON namespace.oid = table_relation.relnamespace
        JOIN pg_catalog.pg_index AS index_info
          ON index_info.indrelid = table_relation.oid
         AND index_info.indisunique
        JOIN pg_catalog.pg_class AS index_relation
          ON index_relation.oid = index_info.indexrelid
        CROSS JOIN LATERAL
          unnest(index_info.indkey) WITH ORDINALITY AS key_column(attnum, ordinal)
        JOIN pg_catalog.pg_attribute AS attribute
          ON attribute.attrelid = table_relation.oid
         AND attribute.attnum = key_column.attnum
        WHERE table_relation.relname = :table_name
          AND index_relation.relname = :constraint_name
          AND key_column.ordinal <= index_info.indnkeyatts
          {schema_filter}
        ORDER BY key_column.ordinal
        """
    )
    params = {"table_name": table_name, "constraint_name": constraint_name}
    if schema_name:
        params["schema_name"] = schema_name

    try:
        columns = tuple(db.execute(statement, params).scalars().all())
    except SQLAlchemyError as lookup_error:
        db.rollback()
        logger.warning(
            "Could not resolve PostgreSQL unique index columns (error_type=%s)",
            type(lookup_error).__name__,
        )
        return ()
    db.rollback()
    return columns


def _unique_violation_response(
    table_name: str | None, columns: tuple[str, ...]
) -> tuple[str, str] | None:
    if table_name == "purchases" and "invoice_number" in columns:
        return (
            "duplicate_invoice_number",
            "Invoice number already exists for this supplier.",
        )
    if table_name == "medicine_batches" and "batch_number" in columns:
        return (
            "duplicate_batch",
            "This batch number is already assigned to the product.",
        )
    if table_name == "attendance" and {
        "employee_id",
        "attendance_date",
    }.issubset(columns):
        return (
            "duplicate_attendance",
            "Attendance already exists for this employee and date.",
        )

    if len(columns) == 1:
        column_name = columns[0]
        known_message = _UNIQUE_FIELD_MESSAGES.get((table_name, column_name))
        if known_message:
            return known_message
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", column_name):
            label = _FIELD_LABELS.get(
                column_name, column_name.replace("_", " ").capitalize()
            )
            return f"duplicate_{column_name}", f"{label} already exists."

    if columns and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", c) for c in columns):
        labels = [
            _FIELD_LABELS.get(column, column.replace("_", " "))
            for column in columns
        ]
        joined_labels = " and ".join(labels)
        return (
            "duplicate_combination",
            f"The combination of {joined_labels} already exists.",
        )
    return None


def _format_unique_detail(
    field: str | None, detail: str, values: Mapping[str, str] | None
) -> str:
    value = values.get(field) if values is not None and field is not None else None
    if not isinstance(value, str) or field not in {
        "username",
        "email",
        "sku",
        "invoice_number",
    }:
        return detail
    label = _FIELD_LABELS.get(field, field.replace("_", " ").capitalize())
    return f"{label} '{value}' already exists."


def duplicate_field_http_exception(field: str, value: str) -> HTTPException:
    code = {
        "username": "duplicate_username",
        "email": "duplicate_email",
        "sku": "duplicate_sku",
        "barcode": "duplicate_barcode",
    }.get(field, f"duplicate_{field}")
    detail = _format_unique_detail(
        field,
        _FIELD_LABELS.get(field, field.replace("_", " ").capitalize())
        + " already exists.",
        {field: value},
    )
    if field == "barcode":
        detail = "Product barcode already exists."
    return HTTPException(
        status_code=409,
        detail=detail,
        headers={"X-Error-Code": code, "X-Error-Field": field},
    )


class AppException(Exception):
    """Base class for business-rule errors with a clean HTTP mapping."""

    def __init__(self, message: str, status_code: int = 400, code: str = "app_error"):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


def integrity_error_http_exception(
    exc: IntegrityError,
    db: Session | None = None,
    *,
    safe_unique_values: Mapping[str, str] | None = None,
) -> HTTPException:
    catalog_db = db
    if db is not None:
        try:
            db.rollback()
        except SQLAlchemyError as rollback_error:
            logger.error(
                "Database rollback failed while handling IntegrityError "
                "(exception_type=%s operation=%s)",
                type(rollback_error).__name__,
                _database_operation(rollback_error),
                exc_info=(
                    type(rollback_error),
                    rollback_error,
                    rollback_error.__traceback__,
                ),
            )
            catalog_db = None

    original = exc.orig
    diagnostic = getattr(original, "diag", None)
    constraint = (
        getattr(diagnostic, "constraint_name", None)
        or getattr(original, "constraint_name", None)
    )
    sqlstate = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    )
    message = str(original).lower() if sqlstate is None else ""
    statement = (exc.statement or "").lstrip().upper()
    operation = statement.split(maxsplit=1)[0] if statement else "UNKNOWN"
    if operation not in {"INSERT", "UPDATE", "DELETE"}:
        operation = "UNKNOWN"

    if sqlstate == "23505" or (
        sqlstate is None
        and ("unique constraint failed" in message or "unique violation" in message)
    ):
        table_name, columns = _unique_violation_columns(
            constraint,
            diagnostic,
            original,
            parse_driver_message=sqlstate is None,
        )
        mapped = _unique_violation_response(table_name, columns)
        if mapped is None:
            mapped = _CONSTRAINT_MESSAGES.get(constraint)
        if mapped is None:
            mapped = (
                "duplicate_record",
                "A record with this unique value already exists.",
            )
        code, detail = mapped
        if not columns:
            columns = _postgres_unique_index_columns(
                catalog_db, table_name, constraint, diagnostic
            )
            if columns:
                mapped = _unique_violation_response(table_name, columns)
                if mapped is not None:
                    code, detail = mapped
        field = (
            columns[0]
            if len(columns) == 1
            else _FIELD_BY_DUPLICATE_CODE.get(code)
        )
        if field is None and constraint in _CONSTRAINT_MESSAGES:
            field = _FIELD_BY_DUPLICATE_CODE.get(_CONSTRAINT_MESSAGES[constraint][0])
        detail = _format_unique_detail(field, detail, safe_unique_values)
        logger.warning(
            "Database unique violation (operation=%s, sqlstate=%s, constraint=%s, table=%s, columns=%s)",
            operation,
            sqlstate,
            constraint,
            table_name,
            columns,
        )
        headers = {"X-Error-Code": code}
        if field:
            headers["X-Error-Field"] = field
        elif columns:
            headers["X-Error-Fields"] = ",".join(columns)
        return HTTPException(
            status_code=409, detail=detail, headers=headers
        )

    if sqlstate == "23503" or (
        sqlstate is None and "foreign key constraint failed" in message
    ):
        code, detail = _CONSTRAINT_MESSAGES.get(
            constraint, ("invalid_reference", "A referenced record does not exist.")
        )
        diagnostic_detail = str(
            getattr(diagnostic, "message_detail", "") or ""
        ).lower()
        if operation == "DELETE" or "still referenced" in diagnostic_detail or (
            sqlstate is None and "still referenced" in message
        ):
            code, detail = (
                "related_record_conflict",
                "This record cannot be deleted while related records exist.",
            )
            return HTTPException(
                status_code=409, detail=detail, headers={"X-Error-Code": code}
            )
        if sqlstate is None and constraint is None and "foreign key" in message:
            # SQLite does not provide the violated constraint name; request-level
            # validation remains responsible for identifying the missing reference.
            detail = "A referenced record does not exist."
        return HTTPException(
            status_code=422, detail=detail, headers={"X-Error-Code": code}
        )

    if sqlstate == "23502" or (
        sqlstate is None and "not null constraint failed" in message
    ):
        return HTTPException(
            status_code=422,
            detail="A required field is missing.",
            headers={"X-Error-Code": "missing_required_field"},
        )

    if sqlstate == "23514" or (
        sqlstate is None and "check constraint failed" in message
    ):
        return HTTPException(
            status_code=422,
            detail="The record does not satisfy a required validation rule.",
            headers={"X-Error-Code": "constraint_violation"},
        )

    return HTTPException(
        status_code=500,
        detail="A database error prevented the operation.",
        headers={"X-Error-Code": "database_error"},
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppException)
    async def app_exception_handler(request: Request, exc: AppException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.message,
                "error": {"code": exc.code, "message": exc.message},
            },
            headers=_request_id_headers(request),
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        codes = {
            400: "invalid_request",
            401: "authentication_required",
            403: "insufficient_permission",
            404: "not_found",
            409: "conflict",
            422: "invalid_request",
        }
        detail = exc.detail
        message = detail if isinstance(detail, str) else "The request could not be completed."
        error = {
            "code": (exc.headers or {}).get("X-Error-Code", codes.get(exc.status_code, "http_error")),
            "message": message,
        }
        if field := (exc.headers or {}).get("X-Error-Field"):
            error["field"] = field
        if fields := (exc.headers or {}).get("X-Error-Fields"):
            error["fields"] = fields.split(",")
        if not isinstance(detail, str):
            error["details"] = jsonable_encoder(detail)
        headers = dict(exc.headers or {})
        headers.update(_request_id_headers(request))
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": jsonable_encoder(detail), "error": error},
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError):
        details = [
            {
                "loc": jsonable_encoder(error.get("loc", ())),
                "type": error.get("type", "value_error"),
                "msg": "Invalid request value.",
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "detail": details,
                "error": {
                    "code": "invalid_request",
                    "message": "Request validation failed.",
                    "details": details,
                },
            },
            headers=_request_id_headers(request),
        )

    @app.exception_handler(ResponseValidationError)
    async def response_validation_handler(
        request: Request, exc: ResponseValidationError
    ):
        _log_exception(
            request,
            exc,
            event="Response validation error",
        )
        _rollback_request_session(request)
        message = "The server encountered an error. Please try again later."
        return JSONResponse(
            status_code=500,
            content={
                "detail": message,
                "error": {
                    "code": "response_validation_error",
                    "message": message,
                },
            },
            headers=_request_id_headers(request),
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, exc: IntegrityError):
        db = getattr(request.state, "db", None)
        _log_exception(
            request,
            exc,
            event="Database integrity error",
            operation=_database_operation(exc),
        )
        try:
            mapped = integrity_error_http_exception(exc, db)
            message = mapped.detail
            error = {
                "code": (mapped.headers or {}).get("X-Error-Code", "database_error"),
                "message": message,
            }
            if field := (mapped.headers or {}).get("X-Error-Field"):
                error["field"] = field
            if fields := (mapped.headers or {}).get("X-Error-Fields"):
                error["fields"] = fields.split(",")
            return JSONResponse(
                status_code=mapped.status_code,
                content={
                    "detail": message,
                    "error": error,
                },
                headers=_request_id_headers(request),
            )
        finally:
            if db is not None:
                db.close()

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError):
        _log_exception(
            request,
            exc,
            event="SQLAlchemy error",
            operation=_database_operation(exc),
        )
        _rollback_request_session(request)
        unavailable = _is_database_unavailable(exc)
        status_code = 503 if unavailable else 500
        code = "database_unavailable" if unavailable else "database_error"
        message = (
            "The database is temporarily unavailable. Please try again."
            if unavailable
            else "A database error prevented the operation."
        )
        return JSONResponse(
            status_code=status_code,
            content={
                "detail": message,
                "error": {"code": code, "message": message},
            },
            headers=_request_id_headers(request),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        _log_exception(
            request,
            exc,
            event="Unhandled application exception",
            operation=_database_operation(exc),
        )
        _rollback_request_session(request)
        message = "The server encountered an error. Please try again later."
        return JSONResponse(
            status_code=500,
            content={
                "detail": message,
                "error": {"code": "internal_error", "message": message},
            },
            headers=_request_id_headers(request),
        )
