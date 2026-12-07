from decimal import Decimal
from pathlib import Path
from typing import TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import Base, get_db
from app.core.config import settings
from app.core.security import get_optional_current_user
from app.core.exceptions import (
    duplicate_field_http_exception,
    integrity_error_http_exception,
)
from app.core.security import hash_password
from app.core.security import require_permission
from app.models import (
    Brand,
    Category,
    Customer,
    GstRate,
    GenericName,
    HsnCode,
    MedicineBatch,
    Product,
    ProductBarcode,
    ProductImage,
    Manufacturer,
    Role,
    Supplier,
    StockTransaction,
    Unit,
    User,
    WarehouseStock,
)
from app.schemas.master_data import (
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    CustomerCreate,
    CustomerRead,
    CustomerUpdate,
    MedicineBatchCreate,
    MedicineBatchRead,
    MedicineBatchUpdate,
    ProductCreate,
    ProductRead,
    ProductUpdate,
    RoleCreate,
    RoleRead,
    RoleUpdate,
    SupplierCreate,
    SupplierRead,
    SupplierUpdate,
    UserCreate,
    UserRegistrationCreate,
    UserRead,
    UserUpdate,
)
from app.services.purchasing import validate_product_for_purchase
from app.services.warehouse_stock import (
    adjust_warehouse_stock,
    get_active_warehouse,
    get_default_warehouse,
)

router = APIRouter(tags=["Master data"])

ModelT = TypeVar("ModelT", bound=Base)

_PUBLIC_REGISTRATION_ROLE_NAME = "public-registration"

_UNIQUE_VALUE_FIELDS = {
    "username",
    "email",
    "sku",
    "barcode",
    "invoice_number",
}


def _safe_unique_values(values: dict) -> dict[str, str]:
    return {
        field: value
        for field, value in values.items()
        if field in _UNIQUE_VALUE_FIELDS and isinstance(value, str)
    }


def _commit(db: Session, *, duplicate_values: dict[str, str] | None = None) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(
            exc, db, safe_unique_values=duplicate_values
        ) from exc


def _apply_batch_stock_delta(
    db: Session,
    batch: MedicineBatch,
    quantity_delta: Decimal,
    *,
    actor_user_id: int | None,
    reference_type: str,
    transaction_type: str = "adjustment",
) -> None:
    if quantity_delta == 0:
        return

    warehouse = get_default_warehouse(db)
    if quantity_delta > 0:
        previous_quantity = batch.quantity_on_hand
        adjust_warehouse_stock(
            db,
            warehouse_id=warehouse.id,
            batch=batch,
            quantity_delta=quantity_delta,
        )
        db.add(
            StockTransaction(
                product_id=batch.product_id,
                batch_id=batch.id,
                warehouse_id=warehouse.id,
                transaction_type=transaction_type,
                quantity=quantity_delta,
                actor_user_id=actor_user_id,
                previous_quantity=previous_quantity,
                new_quantity=batch.quantity_on_hand,
                reference_type=reference_type,
                reference_id=batch.id,
            )
        )
        return

    remaining = -quantity_delta
    stocks = list(
        db.scalars(
            select(WarehouseStock)
            .where(WarehouseStock.batch_id == batch.id)
            .order_by(WarehouseStock.warehouse_id)
            .with_for_update()
        ).all()
    )
    stocks.sort(
        key=lambda stock: (stock.warehouse_id != warehouse.id, stock.warehouse_id)
    )
    for stock in stocks:
        available = stock.quantity_on_hand - stock.quantity_reserved
        quantity_to_remove = min(remaining, available)
        if quantity_to_remove <= 0:
            continue
        previous_quantity = batch.quantity_on_hand
        adjust_warehouse_stock(
            db,
            warehouse_id=stock.warehouse_id,
            batch=batch,
            quantity_delta=-quantity_to_remove,
        )
        db.add(
            StockTransaction(
                product_id=batch.product_id,
                batch_id=batch.id,
                warehouse_id=stock.warehouse_id,
                transaction_type=transaction_type,
                quantity=-quantity_to_remove,
                actor_user_id=actor_user_id,
                previous_quantity=previous_quantity,
                new_quantity=batch.quantity_on_hand,
                reference_type=reference_type,
                reference_id=batch.id,
            )
        )
        remaining -= quantity_to_remove
        if remaining == 0:
            return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Stock quantity cannot be reduced below reserved stock.",
    )


def _get_or_404(db: Session, model: type[ModelT], record_id: int) -> ModelT:
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return record


def _list_records(
    db: Session, model: type[ModelT], offset: int, limit: int
) -> list[ModelT]:
    return list(
        db.scalars(select(model).order_by(model.id).offset(offset).limit(limit)).all()
    )


def _create_record(
    db: Session, model: type[ModelT], payload: BaseModel
) -> ModelT:
    record = model(**payload.model_dump())
    db.add(record)
    _commit(db, duplicate_values=_safe_unique_values(payload.model_dump()))
    db.refresh(record)
    return record


def _update_record(
    db: Session, model: type[ModelT], record_id: int, payload: BaseModel
) -> ModelT:
    record = _get_or_404(db, model, record_id)
    values = payload.model_dump(exclude_unset=True)
    for field, value in values.items():
        setattr(record, field, value)
    _commit(db, duplicate_values=_safe_unique_values(values))
    db.refresh(record)
    return record


def _delete_record(db: Session, model: type[ModelT], record_id: int) -> None:
    record = _get_or_404(db, model, record_id)
    db.delete(record)
    _commit(db)


def _normalize_customer_phone(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = "".join(ch for ch in str(value).strip() if ch.isdigit())
    return cleaned or None


def _next_customer_code(db: Session) -> str:
    last_customer = db.scalar(
        select(Customer.customer_code)
        .where(Customer.customer_code.like("CUST-%"))
        .order_by(Customer.id.desc())
        .limit(1)
    )
    if not last_customer:
        return "CUST-0001"

    try:
        suffix = int(last_customer.split("-")[-1])
    except ValueError:
        suffix = 0
    return f"CUST-{suffix + 1:04d}"


def _sync_customer_aliases(record: Customer, data: dict) -> None:
    name = data.get("name")
    customer_name = data.get("customer_name")
    record.name = name if name is not None else record.name
    if customer_name is not None:
        record.customer_name = customer_name
    elif record.customer_name is None:
        record.customer_name = record.name

    phone = data.get("phone")
    mobile_number = data.get("mobile_number")
    if phone is not None:
        record.phone = phone
    if mobile_number is not None:
        record.mobile_number = mobile_number
    if record.phone is None and record.mobile_number is not None:
        record.phone = record.mobile_number
    if record.mobile_number is None and record.phone is not None:
        record.mobile_number = record.phone


def _validate_customer_record(
    db: Session,
    payload: dict,
    *,
    record_id: int | None = None,
) -> None:
    name = payload.get("name") or payload.get("customer_name")
    if not name:
        raise HTTPException(status_code=422, detail="Either name or customer_name is required.")

    payload["name"] = str(name).strip()
    if not payload["name"]:
        raise HTTPException(status_code=422, detail="Customer name cannot be blank.")
    payload.setdefault("customer_name", payload["name"])

    phone = _normalize_customer_phone(payload.get("phone") or payload.get("mobile_number"))
    if phone:
        payload["phone"] = phone
        payload["mobile_number"] = phone

    if payload.get("customer_code") is None:
        payload["customer_code"] = _next_customer_code(db)
    elif not str(payload["customer_code"]).strip():
        payload["customer_code"] = _next_customer_code(db)

    if payload.get("customer_code"):
        existing_code = db.scalar(
            select(Customer.id)
            .where(Customer.customer_code == payload["customer_code"])
            .where(Customer.id != record_id if record_id is not None else True)
            .limit(1)
        )
        if existing_code is not None:
            raise HTTPException(status_code=409, detail="Customer code is already in use.")

    if phone:
        existing_phone = db.scalar(
            select(Customer.id)
            .where(or_(Customer.phone == phone, Customer.mobile_number == phone))
            .where(Customer.id != record_id if record_id is not None else True)
            .limit(1)
        )
        if existing_phone is not None:
            raise HTTPException(
                status_code=409,
                detail="A customer with this mobile number already exists.",
            )


def _validate_product_references(
    db: Session, data: dict, *, require_active_fields: set[str] | None = None
) -> None:
    category_id = data.get("category_id")
    if category_id is not None and db.get(Category, category_id) is None:
        raise HTTPException(
            status_code=422, detail="Selected category does not exist.",
        )

    active_masters = (
        ("brand_id", Brand),
        ("generic_name_id", GenericName),
        ("manufacturer_id", Manufacturer),
        ("unit_id", Unit),
    )
    for field, model in active_masters:
        record_id = data.get(field)
        if record_id is None:
            continue
        record = db.get(model, record_id)
        if record is None:
            raise HTTPException(
                status_code=422,
                detail=f"Selected {field.removesuffix('_id').replace('_', ' ')} does not exist.",
            )
        if not record.is_active and (
            require_active_fields is None or field in require_active_fields
        ):
            raise HTTPException(
                status_code=422, detail=f"{field} {record_id} is inactive."
            )

    hsn_id = data.get("hsn_code_id")
    if hsn_id is not None:
        hsn = db.get(HsnCode, hsn_id)
        if hsn is None:
            raise HTTPException(
                status_code=422, detail="Selected HSN code does not exist."
            )
        if not hsn.is_active and (
            require_active_fields is None or "hsn_code_id" in require_active_fields
        ):
            raise HTTPException(
                status_code=422, detail=f"hsn_code_id {hsn_id} is inactive."
            )
        if data.get("gst_rate_id") not in (None, hsn.gst_rate_id):
            raise HTTPException(
                status_code=422,
                detail="gst_rate_id does not match the selected hsn_code_id.",
            )
        data["gst_rate_id"] = hsn.gst_rate_id
        data["gst_percentage"] = hsn.gst_rate.rate

    rate_id = data.get("gst_rate_id")
    if rate_id is not None:
        rate = db.get(GstRate, rate_id)
        if rate is None:
            raise HTTPException(
                status_code=422, detail="Selected GST rate does not exist."
            )
        if not rate.is_active and (
            require_active_fields is None or "gst_rate_id" in require_active_fields
        ):
            raise HTTPException(
                status_code=422, detail=f"gst_rate_id {rate_id} is inactive."
            )
        data["gst_percentage"] = rate.rate


def _commit_product(db: Session, *, duplicate_values: dict[str, str]) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(
            exc, db, safe_unique_values=duplicate_values
        ) from exc


def _barcode_symbology(barcode: str) -> str:
    if len(barcode) == 13 and barcode.isdigit():
        weighted_sum = sum(
            int(digit) * (3 if index % 2 else 1)
            for index, digit in enumerate(barcode[:12])
        )
        if (10 - weighted_sum % 10) % 10 != int(barcode[-1]):
            raise HTTPException(
                status_code=422,
                detail="EAN-13 barcode must contain a valid check digit.",
            )
        return "EAN13"
    if not barcode.isascii() or not barcode.isprintable():
        raise HTTPException(
            status_code=422, detail="Code 128 value must be printable ASCII."
        )
    return "CODE128"


def _create_product(db: Session, payload: ProductCreate) -> Product:
    data = payload.model_dump(exclude={"barcode"})
    if (
        not payload.hsn_code_id
        and not payload.gst_rate_id
        and payload.gst_percentage != 0
    ):
        raise HTTPException(
            status_code=422,
            detail="Select a configured HSN code or GST rate; tax percentages cannot be entered manually.",
        )
    _validate_product_references(db, data)
    if db.scalar(select(Product.id).where(Product.sku == payload.sku)):
        raise duplicate_field_http_exception("sku", payload.sku)
    barcode = payload.barcode
    if barcode:
        symbology = _barcode_symbology(barcode)
        if db.scalar(
            select(ProductBarcode.id).where(ProductBarcode.barcode == barcode)
        ):
            raise duplicate_field_http_exception("barcode", barcode)
    product = Product(**data)
    db.add(product)
    try:
        db.flush()
        if barcode:
            db.add(
                ProductBarcode(
                    product_id=product.id, barcode=barcode, symbology=symbology
                )
            )
    except IntegrityError as exc:
        raise integrity_error_http_exception(
            exc,
            db,
            safe_unique_values=_safe_unique_values(
                {"sku": payload.sku, "barcode": barcode}
            ),
        ) from exc
    _commit_product(
        db, duplicate_values=_safe_unique_values({"sku": payload.sku, "barcode": barcode})
    )
    db.refresh(product)
    return product


def _update_product(
    db: Session, record_id: int, payload: ProductUpdate
) -> Product:
    product = _get_or_404(db, Product, record_id)
    data = payload.model_dump(exclude_unset=True, exclude={"barcode"})
    if (
        "gst_percentage" in data
        and "hsn_code_id" not in data
        and "gst_rate_id" not in data
        and data["gst_percentage"] != product.gst_percentage
    ):
        raise HTTPException(
            status_code=422,
            detail="Select a configured HSN code or GST rate to change product tax.",
        )
    effective_hsn_id = data.get("hsn_code_id", product.hsn_code_id)
    effective_rate_id = data.get("gst_rate_id", product.gst_rate_id)
    if (
        "gst_percentage" in data
        and not effective_hsn_id
        and not effective_rate_id
        and data["gst_percentage"] != 0
    ):
        raise HTTPException(
            status_code=422,
            detail="Select a configured HSN code or GST rate; tax percentages cannot be entered manually.",
        )
    if "category_id" in data and data["category_id"] is None:
        raise HTTPException(status_code=422, detail="category_id cannot be null.")
    if "sku" in data and data["sku"] is not None:
        duplicate_sku = db.scalar(
            select(Product.id).where(
                Product.sku == data["sku"], Product.id != product.id
            )
        )
        if duplicate_sku is not None:
            raise duplicate_field_http_exception("sku", data["sku"])
    if "barcode" in payload.model_fields_set and payload.barcode is not None:
        _barcode_symbology(payload.barcode)
        duplicate_barcode = db.scalar(
            select(ProductBarcode.id).where(
                ProductBarcode.barcode == payload.barcode,
                ProductBarcode.product_id != product.id,
            )
        )
        if duplicate_barcode is not None:
            raise duplicate_field_http_exception("barcode", payload.barcode)
    effective_references = {
        "category_id": data.get("category_id", product.category_id),
        "brand_id": data.get("brand_id", product.brand_id),
        "generic_name_id": data.get(
            "generic_name_id", product.generic_name_id
        ),
        "manufacturer_id": data.get(
            "manufacturer_id", product.manufacturer_id
        ),
        "unit_id": data.get("unit_id", product.unit_id),
        "hsn_code_id": data.get("hsn_code_id", product.hsn_code_id),
        "gst_rate_id": data.get("gst_rate_id", product.gst_rate_id),
    }
    if "hsn_code_id" in data and data["hsn_code_id"] is None:
        effective_references["hsn_code_id"] = None
    elif "hsn_code_id" in data and "gst_rate_id" not in data:
        selected_hsn = db.get(HsnCode, data["hsn_code_id"])
        if selected_hsn is None:
            raise HTTPException(
                status_code=422,
                detail="Selected HSN code does not exist.",
            )
        effective_references["gst_rate_id"] = selected_hsn.gst_rate_id
    if "gst_rate_id" in data and data["gst_rate_id"] is None:
        effective_references["gst_rate_id"] = None
    active_fields = set(data) & {
        "brand_id",
        "generic_name_id",
        "manufacturer_id",
        "unit_id",
        "hsn_code_id",
        "gst_rate_id",
    }
    if "hsn_code_id" in data:
        active_fields.add("gst_rate_id")
    _validate_product_references(
        db, effective_references, require_active_fields=active_fields
    )
    if "hsn_code_id" in data or "gst_rate_id" in data:
        hsn_id = effective_references["hsn_code_id"]
        rate_id = effective_references["gst_rate_id"]
        if "hsn_code_id" in data and data["hsn_code_id"] is None:
            hsn_id = None
        if "gst_rate_id" in data and data["gst_rate_id"] is None:
            hsn_id = None
            rate_id = None
        if hsn_id is not None:
            hsn = db.get(HsnCode, hsn_id)
            rate_id = hsn.gst_rate_id
            data["hsn_code_id"] = hsn_id
            data["gst_rate_id"] = rate_id
            data["gst_percentage"] = hsn.gst_rate.rate
        elif rate_id is not None:
            data["gst_rate_id"] = rate_id
            data["gst_percentage"] = db.get(GstRate, rate_id).rate
            if "hsn_code_id" in data:
                data["hsn_code_id"] = None
        else:
            data["gst_rate_id"] = None
            data["hsn_code_id"] = None
            data["gst_percentage"] = Decimal("0")
    for field, value in data.items():
        setattr(product, field, value)
    if "barcode" in payload.model_fields_set:
        barcode = payload.barcode
        if barcode is None:
            if product.barcode_record:
                db.delete(product.barcode_record)
        else:
            symbology = _barcode_symbology(barcode)
            if product.barcode_record is None:
                product.barcode_record = ProductBarcode(
                    barcode=barcode, symbology=symbology
                )
            else:
                product.barcode_record.barcode = barcode
                product.barcode_record.symbology = symbology
    _commit_product(
        db,
        duplicate_values=_safe_unique_values(
            {
                "sku": product.sku,
                "barcode": (
                    product.barcode_record.barcode if product.barcode_record else None
                ),
            }
        ),
    )
    db.refresh(product)
    return product


def _delete_product(db: Session, record_id: int) -> None:
    product = _get_or_404(db, Product, record_id)
    image = db.scalar(
        select(ProductImage).where(ProductImage.product_id == record_id)
    )
    media_paths = (
        [image.image_path, image.thumbnail_path] if image is not None else []
    )
    if image is not None:
        db.delete(image)
    db.delete(product)
    _commit(db)
    root = Path(settings.media_directory).resolve()
    for relative_path in media_paths:
        path = (root / relative_path).resolve()
        if root in path.parents:
            path.unlink(missing_ok=True)


def _hash_password(password: str) -> str:
    return hash_password(password)


def _validate_user_fields(
    db: Session,
    *,
    role_id: int | None,
    username: str | None,
    email: str | None,
    exclude_user_id: int | None = None,
) -> None:
    if role_id is not None:
        role = db.get(Role, role_id)
        if role is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Selected role does not exist.",
            )
        if not role.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Selected role is inactive.",
            )

    for field, value in (("username", username), ("email", email)):
        if value is None:
            continue
        query = select(User.id).where(getattr(User, field) == value)
        if exclude_user_id is not None:
            query = query.where(User.id != exclude_user_id)
        if db.scalar(query) is not None:
            raise duplicate_field_http_exception(field, value)


def _insert_user(
    db: Session,
    payload: UserCreate | UserRegistrationCreate,
    *,
    role_id: int,
    is_active: bool,
) -> User:
    _validate_user_fields(
        db,
        role_id=role_id,
        username=payload.username,
        email=str(payload.email),
    )
    values = payload.model_dump(exclude={"password"})
    values["role_id"] = role_id
    values["is_active"] = is_active
    values["password_hash"] = _hash_password(payload.password)
    user = User(**values)
    db.add(user)
    _commit(
        db,
        duplicate_values=_safe_unique_values(
            {"username": user.username, "email": user.email}
        ),
    )
    db.refresh(user)
    return user


def _get_public_registration_role(db: Session, role_id: int) -> Role:
    role = db.get(Role, role_id)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Selected role does not exist.",
        )
    if role.name != _PUBLIC_REGISTRATION_ROLE_NAME:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration can only use the restricted registration role.",
        )
    if not role.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Selected role is inactive.",
        )
    if role.permissions:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Public registration is unavailable because its restricted role has permissions.",
        )
    return role


@router.get("/categories", response_model=list[CategoryRead])
def list_categories(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return _list_records(db, Category, offset, limit)


@router.post(
    "/categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED
)
def create_category(payload: CategoryCreate, db: Session = Depends(get_db)):
    return _create_record(db, Category, payload)


@router.get("/categories/{record_id}", response_model=CategoryRead)
def get_category(record_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Category, record_id)


@router.patch("/categories/{record_id}", response_model=CategoryRead)
def update_category(
    record_id: int, payload: CategoryUpdate, db: Session = Depends(get_db)
):
    return _update_record(db, Category, record_id, payload)


@router.delete("/categories/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(record_id: int, db: Session = Depends(get_db)):
    _delete_record(db, Category, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/products", response_model=list[ProductRead])
def list_products(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return _list_records(db, Product, offset, limit)


@router.post("/products", response_model=ProductRead, status_code=201)
def create_product(payload: ProductCreate, db: Session = Depends(get_db)):
    return _create_product(db, payload)


@router.get("/products/{record_id}", response_model=ProductRead)
def get_product(record_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Product, record_id)


@router.put("/products/{record_id}", response_model=ProductRead)
@router.patch("/products/{record_id}", response_model=ProductRead)
def update_product(
    record_id: int, payload: ProductUpdate, db: Session = Depends(get_db)
):
    return _update_product(db, record_id, payload)


@router.delete("/products/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(record_id: int, db: Session = Depends(get_db)):
    _delete_product(db, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/batches", response_model=list[MedicineBatchRead])
def list_batches(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return _list_records(db, MedicineBatch, offset, limit)


@router.post("/batches", response_model=MedicineBatchRead, status_code=201)
def create_batch(
    payload: MedicineBatchCreate,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    product = db.get(Product, payload.product_id)
    if product is None:
        raise HTTPException(
            status_code=422,
            detail=f"Product {payload.product_id} does not exist.",
        )
    validate_product_for_purchase(db, product)
    if payload.manufacture_date and payload.expiry_date <= payload.manufacture_date:
        raise HTTPException(
            status_code=422,
            detail="Expiry date must be later than manufacture date.",
        )
    existing_batch = db.scalar(
        select(MedicineBatch).where(
            MedicineBatch.product_id == payload.product_id,
            MedicineBatch.batch_number == payload.batch_number.strip(),
        )
    )
    if existing_batch is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Batch '{payload.batch_number}' already exists for this product.",
        )
    warehouse = (
        get_active_warehouse(db, payload.warehouse_id)
        if payload.warehouse_id is not None
        else get_default_warehouse(db)
    )
    batch = MedicineBatch(
        **{
            **payload.model_dump(exclude={"warehouse_id", "mrp"}),
            "batch_number": payload.batch_number.strip(),
            "quantity_on_hand": Decimal("0"),
            "mrp": payload.mrp if payload.mrp is not None else product.mrp,
        }
    )
    db.add(batch)
    db.flush()
    opening_quantity = payload.quantity_on_hand
    received_quantity = payload.quantity_received
    if opening_quantity == received_quantity:
        total_quantity = opening_quantity
    else:
        total_quantity = opening_quantity + received_quantity

    if opening_quantity > 0:
        adjust_warehouse_stock(
            db,
            warehouse_id=warehouse.id,
            batch=batch,
            quantity_delta=opening_quantity,
        )
    if received_quantity > 0 and opening_quantity != received_quantity:
        adjust_warehouse_stock(
            db,
            warehouse_id=warehouse.id,
            batch=batch,
            quantity_delta=received_quantity,
        )
    if total_quantity > 0:
        db.add(
            StockTransaction(
                product_id=batch.product_id,
                batch_id=batch.id,
                warehouse_id=warehouse.id,
                transaction_type="opening",
                quantity=total_quantity,
                actor_user_id=actor.id if actor else None,
                previous_quantity=Decimal("0"),
                new_quantity=batch.quantity_on_hand,
                reference_type="batch_creation",
                reference_id=batch.id,
            )
        )
    _commit(db)
    db.refresh(batch)
    return batch


@router.get("/batches/{record_id}", response_model=MedicineBatchRead)
def get_batch(record_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, MedicineBatch, record_id)


@router.patch("/batches/{record_id}", response_model=MedicineBatchRead)
def update_batch(
    record_id: int,
    payload: MedicineBatchUpdate,
    db: Session = Depends(get_db),
    actor: User | None = Depends(get_optional_current_user),
):
    batch = db.scalar(
        select(MedicineBatch)
        .where(MedicineBatch.id == record_id)
        .with_for_update()
    )
    if batch is None:
        raise HTTPException(status_code=404, detail=f"Batch {record_id} not found.")
    values = payload.model_dump(exclude_unset=True)
    target_quantity = values.pop("quantity_on_hand", None)
    target_received = values.pop("quantity_received", None)
    target_product_id = values.get("product_id", batch.product_id)
    product = db.get(Product, target_product_id)
    if product is None:
        raise HTTPException(
            status_code=422,
            detail=f"Product {target_product_id} does not exist.",
        )
    validate_product_for_purchase(db, product)
    target_manufacture_date = values.get("manufacture_date", batch.manufacture_date)
    target_expiry_date = values.get("expiry_date", batch.expiry_date)
    if target_manufacture_date and target_expiry_date <= target_manufacture_date:
        raise HTTPException(
            status_code=422,
            detail="Expiry date must be later than manufacture date.",
        )
    target_batch_number = values.get("batch_number", batch.batch_number)
    duplicate = db.scalar(
        select(MedicineBatch.id)
        .where(
            MedicineBatch.product_id == target_product_id,
            MedicineBatch.batch_number == target_batch_number,
            MedicineBatch.id != batch.id,
        )
        .limit(1)
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Batch '{target_batch_number}' already exists for this product.",
        )
    for field, value in values.items():
        setattr(batch, field, value)
    if target_received is not None:
        received_delta = target_received - batch.quantity_received
        _apply_batch_stock_delta(
            db,
            batch,
            received_delta,
            actor_user_id=actor.id if actor else None,
            reference_type="batch_received_update",
            transaction_type="purchase" if received_delta > 0 else "adjustment",
        )
        batch.quantity_received = target_received
    if target_quantity is not None:
        difference = target_quantity - batch.quantity_on_hand
        _apply_batch_stock_delta(
            db,
            batch,
            difference,
            actor_user_id=actor.id if actor else None,
            reference_type="batch_update",
        )
    _commit(db)
    db.refresh(batch)
    return batch


@router.delete("/batches/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_batch(record_id: int, db: Session = Depends(get_db)):
    _delete_record(db, MedicineBatch, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/suppliers", response_model=list[SupplierRead])
def list_suppliers(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return _list_records(db, Supplier, offset, limit)


@router.post("/suppliers", response_model=SupplierRead, status_code=201)
def create_supplier(payload: SupplierCreate, db: Session = Depends(get_db)):
    return _create_record(db, Supplier, payload)


@router.get("/suppliers/{record_id}", response_model=SupplierRead)
def get_supplier(record_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Supplier, record_id)


@router.patch("/suppliers/{record_id}", response_model=SupplierRead)
def update_supplier(
    record_id: int, payload: SupplierUpdate, db: Session = Depends(get_db)
):
    return _update_record(db, Supplier, record_id, payload)


@router.delete("/suppliers/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_supplier(record_id: int, db: Session = Depends(get_db)):
    _delete_record(db, Supplier, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/customers", response_model=list[CustomerRead])
def list_customers(
    search: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(Customer).order_by(Customer.id)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                Customer.name.ilike(term),
                Customer.customer_name.ilike(term),
                Customer.phone.ilike(term),
                Customer.mobile_number.ilike(term),
                Customer.customer_code.ilike(term),
            )
        )
    return list(db.scalars(query.offset(offset).limit(limit)).all())


@router.post("/customers", response_model=CustomerRead, status_code=201)
def create_customer(payload: CustomerCreate, db: Session = Depends(get_db)):
    data = payload.model_dump(exclude_unset=True)
    _validate_customer_record(db, data)
    customer = Customer(**data)
    db.add(customer)
    _commit(db)
    db.refresh(customer)
    return customer


@router.get("/customers/{record_id}", response_model=CustomerRead)
def get_customer(record_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Customer, record_id)


@router.patch("/customers/{record_id}", response_model=CustomerRead)
def update_customer(
    record_id: int, payload: CustomerUpdate, db: Session = Depends(get_db)
):
    record = _get_or_404(db, Customer, record_id)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return record
    _validate_customer_record(db, {**record.__dict__, **data}, record_id=record_id)
    _sync_customer_aliases(record, data)
    for field, value in data.items():
        setattr(record, field, value)
    _commit(db)
    db.refresh(record)
    return record


@router.delete("/customers/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_customer(record_id: int, db: Session = Depends(get_db)):
    _delete_record(db, Customer, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/roles", response_model=list[RoleRead])
def list_roles(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.view")),
):
    return _list_records(db, Role, offset, limit)


@router.post("/roles", response_model=RoleRead, status_code=201)
def create_role(
    payload: RoleCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    return _create_record(db, Role, payload)


@router.get("/roles/{record_id}", response_model=RoleRead)
def get_role(
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.view")),
):
    return _get_or_404(db, Role, record_id)


@router.patch("/roles/{record_id}", response_model=RoleRead)
def update_role(
    record_id: int,
    payload: RoleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    if "is_active" in payload.model_fields_set and payload.is_active is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="is_active cannot be null.",
        )
    return _update_record(db, Role, record_id, payload)


@router.delete("/roles/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    _delete_record(db, Role, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/users", response_model=list[UserRead])
def list_users(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.view")),
):
    return _list_records(db, User, offset, limit)


@router.post("/users", response_model=UserRead, status_code=201)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    return _insert_user(
        db,
        payload,
        role_id=payload.role_id,
        is_active=payload.is_active,
    )


@router.post("/users/admin", response_model=UserRead, status_code=201)
def create_admin_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    return _insert_user(
        db,
        payload,
        role_id=payload.role_id,
        is_active=payload.is_active,
    )


@router.post("/users/register", response_model=UserRead, status_code=201)
def register_user(payload: UserRegistrationCreate, db: Session = Depends(get_db)):
    role = _get_public_registration_role(db, payload.role_id)
    return _insert_user(
        db,
        payload,
        role_id=role.id,
        is_active=True,
    )


@router.get("/users/{record_id}", response_model=UserRead)
def get_user(
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.view")),
):
    return _get_or_404(db, User, record_id)


@router.patch("/users/{record_id}", response_model=UserRead)
def update_user(
    record_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    user = _get_or_404(db, User, record_id)
    values = payload.model_dump(exclude_unset=True, exclude={"password"})
    for field in ("role_id", "username", "email", "full_name", "is_active"):
        if field in values and values[field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field} cannot be null.",
            )
    _validate_user_fields(
        db,
        role_id=values.get("role_id"),
        username=values.get("username"),
        email=str(values["email"]) if values.get("email") is not None else None,
        exclude_user_id=user.id,
    )
    for field, value in values.items():
        setattr(user, field, value)
    if payload.password is not None:
        user.password_hash = _hash_password(payload.password)
    _commit(
        db,
        duplicate_values=_safe_unique_values(
            {"username": user.username, "email": user.email}
        ),
    )
    db.refresh(user)
    return user


@router.delete("/users/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
):
    _delete_record(db, User, record_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
