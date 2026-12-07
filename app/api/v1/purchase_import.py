from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import math
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import integrity_error_http_exception
from xlrd.biffh import XLRDError

from app.core.database import get_db
from app.models import MedicineBatch, Product, Purchase, Supplier
from app.schemas.transactions import (
    PurchaseOrderCreate,
    PurchaseOrderImportItemPreview,
    PurchaseOrderImportPreview,
    PurchaseOrderItemCreate,
    PurchaseOrderRead,
)
from app.services.purchasing import (
    prepare_purchase_order,
    receive_purchase_order_inventory,
    validate_product_for_purchase,
)

router = APIRouter(tags=["Purchase orders"])

MAX_UPLOAD_SIZE = 10 * 1024 * 1024
TEMPLATE_COLUMNS = [
    "product_id",
    "sku",
    "product_name",
    "batch_number",
    "manufacture_date",
    "expiry_date",
    "quantity",
    "free_quantity",
    "purchase_price",
    "selling_price",
    "mrp",
    "discount_amount",
]
REQUIRED_COLUMNS = set(TEMPLATE_COLUMNS) - {
    "product_id",
    "free_quantity",
    "mrp",
    "discount_amount",
}
ALLOWED_MIME_TYPES = {
    ".xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    ".xls": {"application/vnd.ms-excel"},
    ".csv": {
        "text/csv",
        "application/csv",
        "text/plain",
        "application/vnd.ms-excel",
    },
}
def _is_empty(value: object) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _display_value(value: object) -> object:
    if _is_empty(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return (
            value.date().isoformat()
            if isinstance(value, datetime)
            else value.isoformat()
        )
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _parse_date(value: object, field: str, errors: list[str]) -> date | None:
    if _is_empty(value):
        return None
    try:
        if isinstance(value, pd.Timestamp):
            return value.date()
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, (int, float, Decimal)):
            raise ValueError("Numeric dates are not supported")
        parsed = pd.to_datetime(str(value).strip(), errors="raise")
        if pd.isna(parsed):
            raise ValueError("Invalid date")
        return parsed.date()
    except (TypeError, ValueError, OverflowError):
        errors.append(f"{field} must be a valid date.")
        return None


def _parse_decimal(
    value: object,
    field: str,
    errors: list[str],
    *,
    required: bool = True,
    positive: bool = False,
    decimal_places: int = 2,
) -> Decimal | None:
    if _is_empty(value):
        if required:
            errors.append(f"{field} is required.")
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        errors.append(f"{field} must be a valid number.")
        return None
    if not parsed.is_finite():
        errors.append(f"{field} must be a finite number.")
        return None
    if positive and parsed <= 0:
        errors.append(f"{field} must be greater than zero.")
        return None
    if not positive and parsed < 0:
        errors.append(f"{field} cannot be negative.")
        return None
    if parsed.as_tuple().exponent < -decimal_places:
        errors.append(f"{field} can have at most {decimal_places} decimal places.")
        return None
    integer_digits = max(parsed.adjusted() + 1, 1) if parsed else 1
    decimal_digits = max(-parsed.as_tuple().exponent, 0)
    if integer_digits + decimal_digits > 12:
        errors.append(f"{field} exceeds the supported precision.")
        return None
    return parsed


def _parse_product_id(value: object, errors: list[str]) -> int | None:
    if _is_empty(value):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        errors.append("product_id must be a positive integer.")
        return None
    if not parsed.is_finite() or parsed <= 0 or parsed != parsed.to_integral_value():
        errors.append("product_id must be a positive integer.")
        return None
    return int(parsed)


def _match_product(
    db: Session,
    product_id: int | None,
    sku: object,
    product_name: object,
    errors: list[str],
) -> Product | None:
    candidates: list[tuple[str, int | str]] = []
    if product_id is not None:
        candidates.append(("id", product_id))
    if not _is_empty(sku):
        candidates.append(("sku", str(sku).strip()))
    if not _is_empty(product_name):
        candidates.append(("name", str(product_name).strip()))

    if not candidates:
        errors.append("Provide product_id, sku, or product_name to match a product.")
        return None

    for field, value in candidates:
        if field == "id":
            product = db.get(Product, value)
        elif field == "sku":
            product = db.scalar(
                select(Product)
                .where(func.lower(Product.sku) == str(value).casefold())
                .limit(1)
            )
        else:
            matches = list(
                db.scalars(
                    select(Product)
                    .where(func.lower(Product.name) == str(value).casefold())
                    .order_by(Product.id)
                    .limit(2)
                ).all()
            )
            if len(matches) > 1:
                errors.append(f"Product name '{value}' matches multiple products.")
                return None
            product = matches[0] if matches else None
        if product is not None:
            if not product.is_active:
                errors.append(f"Product '{product.name}' is inactive.")
                return None
            return product

    errors.append("No product matched the supplied product_id, sku, or product_name.")
    return None


def _read_dataframe(filename: str, content: bytes) -> pd.DataFrame:
    extension = Path(filename).suffix.lower()
    try:
        if extension == ".csv":
            return pd.read_csv(BytesIO(content), dtype=object)
        engine = "openpyxl" if extension == ".xlsx" else "xlrd"
        return pd.read_excel(BytesIO(content), dtype=object, engine=engine)
    except (
        BadZipFile,
        ImportError,
        InvalidFileException,
        OSError,
        UnicodeDecodeError,
        ValueError,
        IndexError,
        KeyError,
        XLRDError,
        pd.errors.EmptyDataError,
        pd.errors.ParserError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is corrupted or cannot be read.",
        ) from exc


async def _read_upload(file: UploadFile) -> pd.DataFrame:
    if not file.filename:
        raise HTTPException(status_code=400, detail="A filename is required.")
    extension = Path(file.filename).suffix.lower()
    if extension not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Upload a .xlsx, .xls, or .csv file.",
        )
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if content_type not in ALLOWED_MIME_TYPES[extension]:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="The file extension and MIME type do not match.",
        )

    content = await file.read(MAX_UPLOAD_SIZE + 1)
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Upload size must not exceed {MAX_UPLOAD_SIZE // (1024 * 1024)} MB.",
        )
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    dataframe = _read_dataframe(file.filename, content)
    if dataframe.empty:
        raise HTTPException(status_code=400, detail="The uploaded file contains no data rows.")
    normalized_columns = [str(column).strip().lower() for column in dataframe.columns]
    if len(normalized_columns) != len(set(normalized_columns)):
        raise HTTPException(status_code=422, detail="The file contains duplicate column names.")
    dataframe.columns = normalized_columns
    missing_columns = sorted(REQUIRED_COLUMNS - set(normalized_columns))
    if missing_columns:
        raise HTTPException(
            status_code=422,
            detail=f"Missing required columns: {', '.join(missing_columns)}.",
        )
    dataframe = dataframe.dropna(how="all")
    if dataframe.empty:
        raise HTTPException(status_code=400, detail="The uploaded file contains no data rows.")
    return dataframe


def _validate_supplier(db: Session, supplier_id: int) -> Supplier:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=422, detail=f"Supplier {supplier_id} does not exist.")
    if not supplier.is_active:
        raise HTTPException(status_code=422, detail=f"Supplier {supplier_id} is inactive.")
    return supplier


def _validate_rows(
    dataframe: pd.DataFrame,
    db: Session,
    purchase_date: date,
) -> tuple[
    list[PurchaseOrderImportItemPreview],
    list[PurchaseOrderItemCreate | None],
    list[Product | None],
    list[Decimal | None],
]:
    previews: list[PurchaseOrderImportItemPreview] = []
    purchase_items: list[PurchaseOrderItemCreate | None] = []
    matched_products: list[Product | None] = []
    mrps: list[Decimal | None] = []
    batch_rows: dict[tuple[int, str], int] = {}

    for index, row in dataframe.iterrows():
        errors: list[str] = []
        product_id = _parse_product_id(row.get("product_id"), errors)
        sku = row.get("sku")
        product_name = row.get("product_name")
        product = _match_product(db, product_id, sku, product_name, errors)
        if product is not None:
            try:
                validate_product_for_purchase(db, product)
            except HTTPException as exc:
                errors.append(str(exc.detail))

        batch_number_value = row.get("batch_number")
        batch_number = (
            str(batch_number_value).strip() if not _is_empty(batch_number_value) else ""
        )
        if not batch_number:
            errors.append("batch_number is required.")
        elif len(batch_number) > 100:
            errors.append("batch_number cannot exceed 100 characters.")

        manufacture_date = _parse_date(row.get("manufacture_date"), "manufacture_date", errors)
        expiry_date = _parse_date(row.get("expiry_date"), "expiry_date", errors)
        if expiry_date is None and _is_empty(row.get("expiry_date")):
            errors.append("expiry_date is required.")
        if (
            manufacture_date is not None
            and expiry_date is not None
            and expiry_date <= manufacture_date
        ):
            errors.append("expiry_date must be later than manufacture_date.")
        if expiry_date is not None and expiry_date < purchase_date:
            errors.append("expiry_date cannot be earlier than purchase_date.")
        if expiry_date is not None and expiry_date <= date.today():
            errors.append("expiry_date must be after today to receive this purchase order.")

        quantity = _parse_decimal(
            row.get("quantity"),
            "quantity",
            errors,
            positive=True,
            decimal_places=3,
        )
        free_quantity = _parse_decimal(
            row.get("free_quantity"),
            "free_quantity",
            errors,
            required=False,
            decimal_places=3,
        ) or Decimal("0")
        purchase_price = _parse_decimal(row.get("purchase_price"), "purchase_price", errors)
        selling_price = _parse_decimal(row.get("selling_price"), "selling_price", errors)
        mrp = _parse_decimal(
            row.get("mrp"), "mrp", errors, required=False
        )
        discount_amount = _parse_decimal(
            row.get("discount_amount"), "discount_amount", errors, required=False
        ) or Decimal("0")

        if product is not None and batch_number and expiry_date is not None:
            existing_batch = db.scalar(
                select(MedicineBatch).where(
                    MedicineBatch.product_id == product.id,
                    MedicineBatch.batch_number == batch_number,
                )
            )
            if existing_batch is not None and (
                existing_batch.manufacture_date != manufacture_date
                or existing_batch.expiry_date != expiry_date
                or (purchase_price is not None and existing_batch.purchase_price != purchase_price)
                or (selling_price is not None and existing_batch.selling_price != selling_price)
                or (
                    product is not None
                    and (existing_batch.mrp or product.mrp)
                    != (mrp if mrp is not None else product.mrp)
                )
            ):
                errors.append(
                    f"Batch '{batch_number}' already exists with different batch details."
                )

        if product is not None and batch_number:
            key = (product.id, batch_number.casefold())
            if key in batch_rows:
                errors.append(f"Duplicate batch_number '{batch_number}' for this product.")
                first_index = batch_rows[key]
                previews[first_index].validation_errors.append(
                    f"Duplicate batch_number '{batch_number}' for this product."
                )
            else:
                batch_rows[key] = len(previews)

        item: PurchaseOrderItemCreate | None = None
        if (
            product is not None
            and batch_number
            and expiry_date is not None
            and quantity is not None
            and purchase_price is not None
            and selling_price is not None
            and not errors
        ):
            try:
                item = PurchaseOrderItemCreate(
                    product_id=product.id,
                    batch_number=batch_number,
                    manufacture_date=manufacture_date,
                    expiry_date=expiry_date,
                    quantity=quantity,
                    free_quantity=free_quantity,
                    unit_cost=purchase_price,
                    mrp=mrp if mrp is not None else product.mrp,
                    selling_price=selling_price,
                    discount_amount=discount_amount,
                    gst_rate_id=product.gst_rate_id,
                )
            except ValidationError as exc:
                errors.extend(error["msg"] for error in exc.errors())

        preview = PurchaseOrderImportItemPreview(
            row_number=int(index) + 2,
            product_id=_display_value(row.get("product_id")),
            sku=_display_value(sku),
            product_name=_display_value(product_name),
            batch_number=_display_value(batch_number_value),
            manufacture_date=(
                manufacture_date.isoformat()
                if manufacture_date
                else _display_value(row.get("manufacture_date"))
            ),
            expiry_date=(
                expiry_date.isoformat()
                if expiry_date
                else _display_value(row.get("expiry_date"))
            ),
            quantity=str(quantity) if quantity is not None else _display_value(row.get("quantity")),
            free_quantity=str(free_quantity),
            purchase_price=(
                str(purchase_price)
                if purchase_price is not None
                else _display_value(row.get("purchase_price"))
            ),
            selling_price=(
                str(selling_price)
                if selling_price is not None
                else _display_value(row.get("selling_price"))
            ),
            mrp=str(mrp) if mrp is not None else _display_value(row.get("mrp")),
            discount_amount=str(discount_amount),
            validation_errors=errors,
            matched_product_id=product.id if product else None,
            matched_product_name=product.name if product else None,
        )
        previews.append(preview)
        if item is not None and not errors:
            purchase_items.append(item)
            matched_products.append(product)
            mrps.append(mrp)
        else:
            purchase_items.append(None)
            matched_products.append(product)
            mrps.append(mrp)

    return previews, purchase_items, matched_products, mrps


def _preview_response(
    previews: list[PurchaseOrderImportItemPreview],
) -> PurchaseOrderImportPreview:
    valid_rows = sum(not item.validation_errors for item in previews)
    return PurchaseOrderImportPreview(
        total_rows=len(previews),
        valid_rows=valid_rows,
        invalid_rows=len(previews) - valid_rows,
        items=previews,
    )


async def _preview_file(
    file: UploadFile,
    db: Session,
    supplier_id: int,
    purchase_date: date,
) -> tuple[
    PurchaseOrderImportPreview,
    list[PurchaseOrderItemCreate | None],
    list[Product | None],
    list[Decimal | None],
]:
    _validate_supplier(db, supplier_id)
    dataframe = await _read_upload(file)
    preview_items, purchase_items, products, mrps = _validate_rows(
        dataframe, db, purchase_date
    )
    return (
        _preview_response(preview_items),
        purchase_items,
        products,
        mrps,
    )


@router.get(
    "/purchase-orders/import/template",
    summary="Download purchase order import template",
)
def download_purchase_order_import_template():
    output = BytesIO()
    pd.DataFrame(columns=TEMPLATE_COLUMNS).to_excel(
        output, index=False, engine="openpyxl"
    )
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="purchase_order_template.xlsx"'
        },
    )


@router.post(
    "/purchase-orders/import/preview",
    response_model=PurchaseOrderImportPreview,
    summary="Validate and preview a purchase order spreadsheet",
)
async def preview_purchase_order_import(
    file: UploadFile = File(...),
    supplier_id: int = Form(gt=0),
    purchase_date: date = Form(...),
    db: Session = Depends(get_db),
):
    preview, _, _, _ = await _preview_file(file, db, supplier_id, purchase_date)
    return preview


@router.post(
    "/purchase-orders/import/confirm",
    response_model=PurchaseOrderRead,
    status_code=status.HTTP_201_CREATED,
    summary="Import and receive a purchase order from a spreadsheet",
)
async def confirm_purchase_order_import(
    file: UploadFile = File(...),
    supplier_id: int = Form(gt=0),
    warehouse_id: int | None = Form(default=None, gt=0),
    purchase_date: date = Form(...),
    invoice_number: str | None = Form(default=None, max_length=100),
    tax_amount: Decimal = Form(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2),
    notes: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    normalized_invoice_number = invoice_number.strip() if invoice_number else None
    preview, parsed_items, products, mrps = await _preview_file(
        file, db, supplier_id, purchase_date
    )
    if preview.invalid_rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "The uploaded file has validation errors.",
                "total_rows": preview.total_rows,
                "valid_rows": preview.valid_rows,
                "invalid_rows": preview.invalid_rows,
                "items": [item.model_dump(mode="json") for item in preview.items],
            },
        )

    items = [item for item in parsed_items if item is not None]
    try:
        payload = PurchaseOrderCreate(
            supplier_id=supplier_id,
            warehouse_id=warehouse_id,
            invoice_number=normalized_invoice_number,
            purchase_date=purchase_date,
            tax_amount=tax_amount,
            notes=notes,
            items=items,
        )
        purchase = None
        if normalized_invoice_number:
            purchase = db.scalar(
                select(Purchase)
                .where(
                    Purchase.supplier_id == supplier_id,
                    Purchase.invoice_number == normalized_invoice_number,
                )
                .options(selectinload(Purchase.items))
                .with_for_update()
            )
            if purchase is not None and purchase.status != "draft":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only a draft purchase order can be replaced by an import.",
                )

        purchase = prepare_purchase_order(db, payload, purchase)
        db.add(purchase)
        db.flush()
        receive_purchase_order_inventory(db, purchase)
        imported_purchase = db.scalar(
            select(Purchase)
            .options(selectinload(Purchase.items))
            .where(Purchase.id == purchase.id)
        )
        response = PurchaseOrderRead.model_validate(imported_purchase)
        db.commit()
        return response
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc
    except Exception:
        db.rollback()
        raise
