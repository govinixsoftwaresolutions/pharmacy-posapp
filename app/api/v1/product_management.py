import io
import re
import uuid
from decimal import Decimal
from pathlib import Path

from barcode import EAN13, Code128
from barcode.writer import ImageWriter
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.master_data import _commit
from app.core.config import settings
from app.core.database import get_db
from app.models import (
    Brand,
    GenericName,
    GstRate,
    HsnCode,
    Manufacturer,
    MedicineBatch,
    Product,
    ProductBarcode,
    ProductImage,
    Unit,
)
from app.schemas.product_management import (
    BarcodeGenerate,
    BarcodeRead,
    BarcodeValidate,
    GstRateCreate,
    GstRateRead,
    HsnCreate,
    HsnRead,
    HsnUpdate,
    NameCreate,
    NameRead,
    GstRateUpdate,
)

router = APIRouter(tags=["Product management"])
IMAGE_FORMATS = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
}


def _media_root() -> Path:
    root = Path(settings.media_directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _valid_ean13(value: str) -> bool:
    if not re.fullmatch(r"\d{13}", value):
        return False
    weighted_sum = sum(
        int(digit) * (3 if index % 2 else 1)
        for index, digit in enumerate(value[:12])
    )
    return (10 - weighted_sum % 10) % 10 == int(value[-1])


def _validate_barcode(value: str, symbology: str) -> None:
    if symbology == "EAN13" and not _valid_ean13(value):
        raise HTTPException(
            status_code=422,
            detail="EAN-13 must contain 13 digits and a valid check digit.",
        )
    if symbology == "CODE128" and (
        not value or len(value) > 64 or not value.isascii() or not value.isprintable()
    ):
        raise HTTPException(
            status_code=422, detail="Code 128 value must be printable ASCII."
        )


def _barcode_image(value: str, symbology: str) -> bytes:
    barcode_type = EAN13 if symbology == "EAN13" else Code128
    content = value[:12] if symbology == "EAN13" else value
    output = io.BytesIO()
    barcode_type(content, writer=ImageWriter()).write(
        output, options={"write_text": True, "quiet_zone": 2}
    )
    return output.getvalue()


def _listed(model: type, db: Session, offset: int, limit: int):
    return list(
        db.scalars(
            select(model)
            .where(model.is_active.is_(True))
            .order_by(model.name)
            .offset(offset)
            .limit(limit)
        ).all()
    )


def _create_name(model: type, payload: NameCreate, db: Session):
    record = model(**payload.model_dump())
    db.add(record)
    _commit(db)
    db.refresh(record)
    return record


@router.get("/manufacturers", response_model=list[NameRead])
def list_manufacturers(offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    return _listed(Manufacturer, db, offset, limit)


@router.post("/manufacturers", response_model=NameRead, status_code=201)
def create_manufacturer(payload: NameCreate, db: Session = Depends(get_db)):
    return _create_name(Manufacturer, payload, db)


@router.get("/brands", response_model=list[NameRead])
def list_brands(offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    return _listed(Brand, db, offset, limit)


@router.post("/brands", response_model=NameRead, status_code=201)
def create_brand(payload: NameCreate, db: Session = Depends(get_db)):
    return _create_name(Brand, payload, db)


@router.get("/generic-names", response_model=list[NameRead])
def list_generic_names(offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    return _listed(GenericName, db, offset, limit)


@router.post("/generic-names", response_model=NameRead, status_code=201)
def create_generic_name(payload: NameCreate, db: Session = Depends(get_db)):
    return _create_name(GenericName, payload, db)


@router.get("/units", response_model=list[NameRead])
def list_units(offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    return _listed(Unit, db, offset, limit)


@router.post("/units", response_model=NameRead, status_code=201)
def create_unit(payload: NameCreate, db: Session = Depends(get_db)):
    if len(payload.name) > 32:
        raise HTTPException(
            status_code=422, detail="Unit name must be 32 characters or fewer."
        )
    return _create_name(Unit, payload, db)


@router.get("/gst-rates", response_model=list[GstRateRead])
def list_gst_rates(
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    include_inactive: bool = False,
    db: Session = Depends(get_db),
):
    query = select(GstRate).order_by(GstRate.rate)
    if not include_inactive:
        query = query.where(GstRate.is_active.is_(True))
    return list(db.scalars(query.offset(offset).limit(limit)).all())


@router.patch("/gst-rates/{rate_id}", response_model=GstRateRead)
def update_gst_rate(
    rate_id: int,
    payload: GstRateUpdate,
    db: Session = Depends(get_db),
):
    rate = db.get(GstRate, rate_id)
    if rate is None:
        raise HTTPException(status_code=404, detail="GST rate not found.")
    data = payload.model_dump(exclude_unset=True)
    if "rate" in data:
        rate.rate = data["rate"]
        rate.cgst_percentage = data["rate"] / 2
        rate.sgst_percentage = data["rate"] / 2
        rate.igst_percentage = data["rate"]
        for hsn in db.scalars(
            select(HsnCode).where(HsnCode.gst_rate_id == rate_id)
        ).all():
            hsn.cgst_percentage = rate.cgst_percentage
            hsn.sgst_percentage = rate.sgst_percentage
            hsn.igst_percentage = rate.igst_percentage
        for product in db.scalars(
            select(Product).where(Product.gst_rate_id == rate_id)
        ).all():
            product.gst_percentage = rate.rate
    if "is_active" in data:
        rate.is_active = data["is_active"]
    _commit(db)
    db.refresh(rate)
    return rate


@router.post("/gst-rates", response_model=GstRateRead, status_code=201)
def create_gst_rate(payload: GstRateCreate, db: Session = Depends(get_db)):
    half_rate = payload.rate / 2
    record = GstRate(
        rate=payload.rate,
        cgst_percentage=half_rate,
        sgst_percentage=half_rate,
        igst_percentage=payload.rate,
        is_active=payload.is_active,
    )
    db.add(record)
    _commit(db)
    db.refresh(record)
    return record


@router.get("/hsn", response_model=list[HsnRead])
def list_hsn(
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    include_inactive: bool = False,
    db: Session = Depends(get_db),
):
    query = select(HsnCode).join(HsnCode.gst_rate).order_by(HsnCode.code)
    if not include_inactive:
        query = query.where(
            HsnCode.is_active.is_(True), GstRate.is_active.is_(True)
        )
    return list(db.scalars(query.offset(offset).limit(limit)).all())


@router.post("/hsn", response_model=HsnRead, status_code=201)
def create_hsn(payload: HsnCreate, db: Session = Depends(get_db)):
    rate = db.get(GstRate, payload.gst_rate_id)
    if rate is None or not rate.is_active:
        raise HTTPException(status_code=404, detail="Active GST rate not found.")
    if (
        payload.igst_percentage != rate.igst_percentage
        or payload.cgst_percentage + payload.sgst_percentage != payload.igst_percentage
    ):
        raise HTTPException(
            status_code=422,
            detail="HSN tax percentages must match its GST rate and split.",
        )
    record = HsnCode(**payload.model_dump())
    db.add(record)
    _commit(db)
    db.refresh(record)
    return record


@router.patch("/hsn/{hsn_id}", response_model=HsnRead)
def update_hsn(
    hsn_id: int,
    payload: HsnUpdate,
    db: Session = Depends(get_db),
):
    hsn = db.get(HsnCode, hsn_id)
    if hsn is None:
        raise HTTPException(status_code=404, detail="HSN code not found.")
    data = payload.model_dump(exclude_unset=True)
    rate = db.get(GstRate, data.get("gst_rate_id", hsn.gst_rate_id))
    if rate is None:
        raise HTTPException(status_code=404, detail="GST rate not found.")
    if data.get("is_active") is True and not rate.is_active:
        raise HTTPException(
            status_code=422, detail="An HSN code cannot be activated with an inactive GST rate."
        )
    rate_id_changed = data.get("gst_rate_id", hsn.gst_rate_id) != hsn.gst_rate_id
    if rate_id_changed or not any(
        key in data for key in ("cgst_percentage", "sgst_percentage", "igst_percentage")
    ):
        data.update(
            cgst_percentage=rate.cgst_percentage,
            sgst_percentage=rate.sgst_percentage,
            igst_percentage=rate.igst_percentage,
        )
    cgst = data.get("cgst_percentage", hsn.cgst_percentage)
    sgst = data.get("sgst_percentage", hsn.sgst_percentage)
    igst = data.get("igst_percentage", hsn.igst_percentage)
    if igst != rate.igst_percentage or cgst + sgst != igst:
        raise HTTPException(
            status_code=422,
            detail="HSN tax percentages must match its GST rate and split.",
        )
    for field, value in data.items():
        setattr(hsn, field, value)
    for product in db.scalars(
        select(Product).where(Product.hsn_code_id == hsn.id)
    ).all():
        product.gst_rate_id = rate.id
        product.gst_percentage = rate.rate
    _commit(db)
    db.refresh(hsn)
    return hsn


@router.post("/barcodes/validate")
def validate_barcode(payload: BarcodeValidate):
    try:
        _validate_barcode(payload.barcode, payload.symbology)
    except HTTPException as exc:
        return {"valid": False, "detail": exc.detail}
    return {"valid": True, "symbology": payload.symbology}


@router.post("/barcodes/generate", response_model=BarcodeRead)
def generate_barcode(payload: BarcodeGenerate, db: Session = Depends(get_db)):
    product = db.scalar(
        select(Product)
        .options(selectinload(Product.barcode_record))
        .where(Product.id == payload.product_id)
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    current = product.barcode_record
    if current and not payload.replace:
        raise HTTPException(
            status_code=409,
            detail="Product already has a barcode; set replace=true to regenerate it.",
        )
    if payload.symbology == "EAN13":
        value = payload.barcode or product.sku
        _validate_barcode(value, payload.symbology)
    else:
        value = payload.barcode or f"GVN-{uuid.uuid4().hex[:20].upper()}"
        _validate_barcode(value, payload.symbology)
    duplicate = db.scalar(
        select(ProductBarcode).where(
            ProductBarcode.barcode == value,
            ProductBarcode.product_id != product.id,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="Barcode is already assigned.")
    if current:
        db.delete(current)
        db.flush()
    record = ProductBarcode(
        product_id=product.id, barcode=value, symbology=payload.symbology
    )
    db.add(record)
    try:
        _commit(db)
    except HTTPException:
        raise
    return BarcodeRead(
        product_id=product.id,
        barcode=value,
        symbology=payload.symbology,
        product_name=product.name,
    )


@router.get("/barcodes/{barcode}")
def get_barcode(barcode: str, db: Session = Depends(get_db)):
    record = db.scalar(
        select(ProductBarcode)
        .options(selectinload(ProductBarcode.product))
        .where(ProductBarcode.barcode == barcode)
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown barcode.")
    batches = list(
        db.scalars(
            select(MedicineBatch)
            .where(MedicineBatch.product_id == record.product_id)
            .order_by(MedicineBatch.expiry_date, MedicineBatch.id)
        ).all()
    )
    product = record.product
    generic_name = (
        db.get(GenericName, product.generic_name_id)
        if product.generic_name_id is not None
        else None
    )
    manufacturer = (
        db.get(Manufacturer, product.manufacturer_id)
        if product.manufacturer_id is not None
        else None
    )
    unit = db.get(Unit, product.unit_id) if product.unit_id is not None else None
    available_stock = sum(
        (batch.quantity_on_hand for batch in batches), start=Decimal("0")
    )
    return {
        "product_id": record.product_id,
        "product_name": product.name,
        "name": product.name,
        "barcode": record.barcode,
        "symbology": record.symbology,
        "product_image_path": product.product_image_path,
        "sku": product.sku,
        "generic_name": (
            product.generic_name
            or (generic_name.name if generic_name is not None else None)
        ),
        "manufacturer": (
            manufacturer.name if manufacturer is not None else product.manufacturer
        ),
        "unit_id": product.unit_id,
        "unit": unit.name if unit is not None else product.unit,
        "unit_name": unit.name if unit is not None else product.unit,
        "mrp": product.mrp,
        "selling_price": product.selling_price,
        "available_stock": available_stock,
        "batches": [
            {
                "id": batch.id,
                "product_id": batch.product_id,
                "batch_number": batch.batch_number,
                "expiry_date": batch.expiry_date,
                "available_stock": batch.quantity_on_hand,
                "available_quantity": batch.quantity_on_hand,
                "quantity_on_hand": batch.quantity_on_hand,
                "quantity_received": batch.quantity_received,
                "purchase_price": batch.purchase_price,
                "mrp": batch.mrp,
                "selling_price": batch.selling_price,
            }
            for batch in batches
        ],
    }


@router.get("/barcodes/{barcode}/image")
def download_barcode_image(barcode: str, db: Session = Depends(get_db)):
    record = db.scalar(
        select(ProductBarcode).where(ProductBarcode.barcode == barcode)
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown barcode.")
    return Response(
        content=_barcode_image(record.barcode, record.symbology),
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="{record.barcode}.png"'},
    )


@router.get("/barcodes/{barcode}/print")
def print_barcode(
    barcode: str,
    batch_id: int | None = Query(default=None, gt=0),
    label_width_mm: int = Query(default=50, ge=25, le=100),
    label_height_mm: int = Query(default=30, ge=15, le=100),
    db: Session = Depends(get_db),
):
    record = db.scalar(
        select(ProductBarcode)
        .options(selectinload(ProductBarcode.product))
        .where(ProductBarcode.barcode == barcode)
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown barcode.")
    batch = None
    if batch_id is not None:
        batch = db.get(MedicineBatch, batch_id)
        if batch is None or batch.product_id != record.product_id:
            raise HTTPException(status_code=404, detail="Product batch not found.")
    width, height = label_width_mm * mm, label_height_mm * mm
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(width, height))
    pdf.setFont("Helvetica", 8)
    pdf.drawString(3 * mm, height - 5 * mm, record.product.name[:45])
    pdf.drawString(3 * mm, height - 10 * mm, f"MRP: Rs. {record.product.mrp:.2f}")
    barcode_buffer = ImageReader(
        io.BytesIO(_barcode_image(record.barcode, record.symbology))
    )
    pdf.drawImage(
        barcode_buffer,
        3 * mm,
        7 * mm,
        width=width - 6 * mm,
        height=height - 20 * mm,
        preserveAspectRatio=True,
        anchor="c",
    )
    pdf.setFont("Helvetica", 7)
    pdf.drawCentredString(width / 2, 4 * mm, record.barcode)
    if batch is not None:
        pdf.drawString(3 * mm, 1 * mm, f"Batch: {batch.batch_number}  Exp: {batch.expiry_date}")
    pdf.showPage()
    pdf.save()
    return Response(
        content=output.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{record.barcode}.pdf"'},
    )


@router.post("/products/{product_id}/image", status_code=200)
def upload_product_image(
    product_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    content = file.file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Product image exceeds 5 MB.")
    try:
        image = Image.open(io.BytesIO(content))
        image.verify()
        image = Image.open(io.BytesIO(content))
        image_format = image.format or ""
        if image.width > 10000 or image.height > 10000 or image.width * image.height > 40_000_000:
            raise HTTPException(
                status_code=413, detail="Product image dimensions are too large."
            )
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=422, detail="Invalid product image.") from exc
    if image_format not in IMAGE_FORMATS:
        raise HTTPException(status_code=415, detail="Image must be JPG, PNG, or WebP.")
    content_type, extension = IMAGE_FORMATS[image_format]
    root = _media_root()
    image_dir = root / "product-images"
    image_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{extension}"
    image_path = image_dir / filename
    thumbnail_path = image_dir / f"{Path(filename).stem}-thumb.webp"
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
    image.save(image_path, format=image_format, optimize=True)
    image.thumbnail((320, 320))
    image.save(thumbnail_path, format="WEBP", quality=82, method=6)
    previous = db.scalar(
        select(ProductImage).where(ProductImage.product_id == product_id)
    )
    old_paths = []
    if previous:
        old_paths.extend([previous.image_path, previous.thumbnail_path])
        db.delete(previous)
        db.flush()
    stored_path = image_path.relative_to(root).as_posix()
    stored_thumbnail = thumbnail_path.relative_to(root).as_posix()
    db.add(
        ProductImage(
            product_id=product_id,
            image_path=stored_path,
            thumbnail_path=stored_thumbnail,
            content_type=content_type,
        )
    )
    product.product_image_path = stored_path
    try:
        _commit(db)
    except HTTPException:
        image_path.unlink(missing_ok=True)
        thumbnail_path.unlink(missing_ok=True)
        raise
    for old_path in old_paths:
        (root / old_path).unlink(missing_ok=True)
    return {
        "product_id": product_id,
        "image_url": f"/api/v1/products/{product_id}/image",
        "thumbnail_url": f"/api/v1/products/{product_id}/image?thumbnail=true",
        "content_type": content_type,
    }


@router.get("/products/{product_id}/image")
def get_product_image(
    product_id: int,
    thumbnail: bool = False,
    db: Session = Depends(get_db),
):
    image = db.scalar(
        select(ProductImage).where(ProductImage.product_id == product_id)
    )
    if image is None:
        raise HTTPException(status_code=404, detail="Product image not found.")
    relative = image.thumbnail_path if thumbnail else image.image_path
    path = (_media_root() / relative).resolve()
    if _media_root() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Product image file not found.")
    media_type = "image/webp" if thumbnail else image.content_type
    return FileResponse(path, media_type=media_type)


@router.delete("/products/{product_id}/image", status_code=204)
def delete_product_image(product_id: int, db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    image = db.scalar(
        select(ProductImage).where(ProductImage.product_id == product_id)
    )
    if image is None:
        return Response(status_code=204)
    root = _media_root()
    paths = [root / image.image_path, root / image.thumbnail_path]
    db.delete(image)
    product.product_image_path = None
    _commit(db)
    for path in paths:
        path.unlink(missing_ok=True)
    return Response(status_code=204)
