from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import integrity_error_http_exception
from app.core.security import get_current_user
from app.models import (
    Customer,
    Doctor,
    MedicineBatch,
    Prescription,
    PrescriptionAuditLog,
    PrescriptionDispensingRecord,
    PrescriptionDocument,
    PrescriptionItem,
    PrescriptionRepeatRecord,
    PrescriptionStatusHistory,
    Product,
)
from app.schemas.prescriptions import (
    DoctorCreate,
    DoctorRead,
    DoctorUpdate,
    PrescriptionCreate,
    PrescriptionDispenseIn,
    PrescriptionRead,
    PrescriptionUpdate,
    PrescriptionVerifyIn,
)

prescriptions_router = APIRouter(
    prefix="/prescriptions",
    tags=["Prescriptions"],
    dependencies=[Depends(get_current_user)],
)
doctors_router = APIRouter(
    prefix="/doctors",
    tags=["Doctors"],
    dependencies=[Depends(get_current_user)],
)

_ALLOWED_DOCUMENT_EXTENSIONS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".pdf": "application/pdf",
}
_MAX_PRESCRIPTION_DOCUMENT_BYTES = 5 * 1024 * 1024


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc


def _get_or_404(db: Session, model, record_id: int):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return record


def _load_prescription(db: Session, prescription_id: int) -> Prescription:
    statement = (
        select(Prescription)
        .where(Prescription.id == prescription_id)
        .options(
            selectinload(Prescription.items),
            selectinload(Prescription.documents),
            selectinload(Prescription.status_history),
            selectinload(Prescription.dispensing_records),
            selectinload(Prescription.repeat_records),
            selectinload(Prescription.audit_logs),
        )
    )
    prescription = db.scalar(statement)
    if prescription is None:
        raise HTTPException(status_code=404, detail="Prescription not found")
    return prescription


def _generate_doctor_code(db: Session) -> str:
    last = db.scalar(
        select(Doctor.doctor_code)
        .where(Doctor.doctor_code.like("DOC-%"))
        .order_by(Doctor.id.desc())
        .limit(1)
    )
    if not last:
        return "DOC-0001"
    try:
        suffix = int(str(last).split("-")[-1])
    except ValueError:
        suffix = 0
    return f"DOC-{suffix + 1:04d}"


def _generate_prescription_number(db: Session) -> str:
    today = date.today().strftime("%Y%m%d")
    last = db.scalar(
        select(Prescription.prescription_number)
        .where(Prescription.prescription_number.like(f"RX-{today}-%"))
        .order_by(Prescription.id.desc())
        .limit(1)
    )
    if not last:
        return f"RX-{today}-0001"
    try:
        suffix = int(str(last).split("-")[-1])
    except ValueError:
        suffix = 0
    return f"RX-{today}-{suffix + 1:04d}"


def _record_status_history(
    db: Session,
    prescription: Prescription,
    *,
    previous_status: str | None,
    new_status: str,
    changed_by: int | None = None,
    reason: str | None = None,
) -> None:
    history = PrescriptionStatusHistory(
        prescription_id=prescription.id,
        previous_status=previous_status,
        new_status=new_status,
        changed_by=changed_by,
        reason=reason,
    )
    db.add(history)


def _record_audit_log(
    db: Session,
    prescription: Prescription,
    *,
    user_id: int | None,
    action: str,
    field_name: str | None = None,
    previous_value: str | None = None,
    new_value: str | None = None,
    notes: str | None = None,
) -> None:
    log = PrescriptionAuditLog(
        prescription_id=prescription.id,
        user_id=user_id,
        action=action,
        field_name=field_name,
        previous_value=previous_value,
        new_value=new_value,
        notes=notes,
    )
    db.add(log)


def _media_root() -> Path:
    root = Path(settings.media_directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _validate_document(file_name: str | None, content_type: str | None, data: bytes) -> str:
    extension = Path(file_name or "").suffix.lower()
    allowed = _ALLOWED_DOCUMENT_EXTENSIONS.get(extension)
    if allowed is None:
        raise HTTPException(status_code=415, detail="Only JPG, JPEG, PNG, and PDF uploads are allowed.")
    if content_type and content_type not in {allowed, "application/octet-stream"}:
        raise HTTPException(status_code=415, detail="Unsupported document MIME type.")
    if len(data) > _MAX_PRESCRIPTION_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Prescription document is too large. Maximum size is 5 MB.")
    if not data:
        raise HTTPException(status_code=422, detail="Uploaded document is empty.")
    return extension


@doctors_router.get("", response_model=list[DoctorRead])
def list_doctors(db: Session = Depends(get_db)):
    return db.scalars(select(Doctor).order_by(Doctor.id)).all()


@doctors_router.post("", response_model=DoctorRead, status_code=status.HTTP_201_CREATED)
def create_doctor(payload: DoctorCreate, db: Session = Depends(get_db)):
    data = payload.model_dump(exclude_unset=True)
    if data.get("doctor_code") is None:
        data["doctor_code"] = _generate_doctor_code(db)
    if data.get("registration_number"):
        registration_number = str(data["registration_number"]).strip()
        if db.scalar(
            select(Doctor.id).where(Doctor.registration_number == registration_number).limit(1)
        ):
            raise HTTPException(status_code=409, detail="Doctor registration number already exists.")
        data["registration_number"] = registration_number
    if data.get("phone_number"):
        data["phone_number"] = str(data["phone_number"]).strip()
    doctor = Doctor(**data)
    db.add(doctor)
    _commit(db)
    db.refresh(doctor)
    return doctor


@doctors_router.get("/{doctor_id}", response_model=DoctorRead)
def get_doctor(doctor_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Doctor, doctor_id)


@doctors_router.put("/{doctor_id}", response_model=DoctorRead)
def update_doctor(doctor_id: int, payload: DoctorUpdate, db: Session = Depends(get_db)):
    doctor = _get_or_404(db, Doctor, doctor_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(doctor, field, value)
    _commit(db)
    db.refresh(doctor)
    return doctor


@prescriptions_router.get("", response_model=list[PrescriptionRead])
def list_prescriptions(
    patient_id: int | None = Query(default=None),
    doctor_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    query = select(Prescription).options(
        selectinload(Prescription.items),
        selectinload(Prescription.documents),
        selectinload(Prescription.status_history),
        selectinload(Prescription.dispensing_records),
        selectinload(Prescription.repeat_records),
        selectinload(Prescription.audit_logs),
    )
    if patient_id is not None:
        query = query.where(Prescription.customer_id == patient_id)
    if doctor_id is not None:
        query = query.where(Prescription.doctor_id == doctor_id)
    if status is not None:
        query = query.where(Prescription.status == status)
    if search:
        query = query.where(
            or_(
                Prescription.prescription_number.ilike(f"%{search}%"),
                Prescription.notes.ilike(f"%{search}%"),
            )
        )
    query = query.order_by(Prescription.issue_date.desc(), Prescription.id.desc())
    return db.scalars(query).all()


@prescriptions_router.post("", response_model=PrescriptionRead, status_code=status.HTTP_201_CREATED)
def create_prescription(payload: PrescriptionCreate, db: Session = Depends(get_db)):
    patient = _get_or_404(db, Customer, payload.patient_id)
    doctor = _get_or_404(db, Doctor, payload.doctor_id)
    if not patient.is_active:
        raise HTTPException(status_code=422, detail="Patient is inactive.")
    if not doctor.is_active:
        raise HTTPException(status_code=422, detail="Doctor is inactive.")
    if payload.issue_date > (payload.expiry_date or payload.issue_date):
        raise HTTPException(status_code=422, detail="Prescription expiry date cannot be earlier than issue date.")
    data = payload.model_dump(exclude={"items", "patient_id"})
    data["customer_id"] = patient.id
    data["doctor_id"] = doctor.id
    if not data.get("prescription_number"):
        data["prescription_number"] = _generate_prescription_number(db)
    data["status"] = payload.status or "Uploaded"
    prescription = Prescription(**data)
    db.add(prescription)
    db.flush()
    for item_payload in payload.items:
        product = None
        if item_payload.product_id is not None:
            product = _get_or_404(db, Product, item_payload.product_id)
        if item_payload.batch_id is not None:
            _get_or_404(db, MedicineBatch, item_payload.batch_id)
        prescription_item = PrescriptionItem(
            prescription_id=prescription.id,
            product_id=item_payload.product_id,
            batch_id=item_payload.batch_id,
            medicine_name=item_payload.medicine_name,
            strength=item_payload.strength,
            dosage=item_payload.dosage,
            frequency=item_payload.frequency,
            duration_days=item_payload.duration_days,
            quantity_prescribed=item_payload.quantity_prescribed,
            quantity_dispensed=item_payload.quantity_dispensed,
            instructions=item_payload.instructions,
            notes=item_payload.notes,
        )
        db.add(prescription_item)
    _record_status_history(db, prescription, previous_status=None, new_status=prescription.status)
    _record_audit_log(db, prescription, user_id=None, action="created", field_name="prescription")
    _commit(db)
    db.refresh(prescription)
    return _load_prescription(db, prescription.id)


@prescriptions_router.get("/{prescription_id}", response_model=PrescriptionRead)
def get_prescription(prescription_id: int, db: Session = Depends(get_db)):
    return _load_prescription(db, prescription_id)


@prescriptions_router.put("/{prescription_id}", response_model=PrescriptionRead)
def update_prescription(
    prescription_id: int,
    payload: PrescriptionUpdate,
    db: Session = Depends(get_db),
):
    prescription = _load_prescription(db, prescription_id)
    update_fields = payload.model_dump(exclude_unset=True)
    previous_status = prescription.status
    for field, value in update_fields.items():
        setattr(prescription, field, value)
    if "status" in update_fields and update_fields["status"] != previous_status:
        _record_status_history(db, prescription, previous_status=previous_status, new_status=update_fields["status"]) 
    _record_audit_log(db, prescription, user_id=None, action="updated", field_name="prescription")
    _commit(db)
    db.refresh(prescription)
    return _load_prescription(db, prescription.id)


@prescriptions_router.delete("/{prescription_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_prescription(prescription_id: int, db: Session = Depends(get_db)):
    prescription = _load_prescription(db, prescription_id)
    db.delete(prescription)
    _commit(db)


@prescriptions_router.post("/{prescription_id}/documents", response_model=dict, status_code=status.HTTP_201_CREATED)
async def upload_prescription_document(
    prescription_id: int,
    file: UploadFile = File(...),
    uploaded_by: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    prescription = _load_prescription(db, prescription_id)
    data = await file.read()
    extension = _validate_document(file.filename, file.content_type, data)
    relative_dir = Path("prescriptions")
    file_name = f"{uuid.uuid4().hex}{extension}"
    root = _media_root()
    target_dir = (root / relative_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = (target_dir / file_name).resolve()
    if root not in target_path.parents:
        raise HTTPException(status_code=400, detail="Invalid document storage path.")
    target_path.write_bytes(data)
    checksum = hashlib.sha256(data).hexdigest()
    document = PrescriptionDocument(
        prescription_id=prescription.id,
        file_name=file.filename or file_name,
        stored_path=(relative_dir / file_name).as_posix(),
        mime_type=_ALLOWED_DOCUMENT_EXTENSIONS[extension],
        file_size_bytes=len(data),
        checksum=checksum,
        uploaded_by=uploaded_by,
    )
    db.add(document)
    _record_audit_log(db, prescription, user_id=uploaded_by, action="document_uploaded", field_name="document")
    _commit(db)
    db.refresh(document)
    return {"id": document.id, "file_name": document.file_name, "stored_path": document.stored_path}


@prescriptions_router.get("/{prescription_id}/documents", response_model=list[dict])
def list_prescription_documents(prescription_id: int, db: Session = Depends(get_db)):
    prescription = _load_prescription(db, prescription_id)
    return [
        {
            "id": doc.id,
            "prescription_id": doc.prescription_id,
            "file_name": doc.file_name,
            "stored_path": doc.stored_path,
            "mime_type": doc.mime_type,
            "file_size_bytes": doc.file_size_bytes,
            "checksum": doc.checksum,
            "uploaded_by": doc.uploaded_by,
            "is_active": doc.is_active,
            "created_at": doc.created_at,
        }
        for doc in prescription.documents
    ]


@prescriptions_router.get("/documents/{document_id}/download")
def download_document(document_id: int, db: Session = Depends(get_db)):
    document = db.get(PrescriptionDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Prescription document not found.")
    root = _media_root()
    target = (root / document.stored_path).resolve()
    if root not in target.parents and target != root:
        raise HTTPException(status_code=400, detail="Invalid storage path.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Prescription document file not found.")
    return FileResponse(path=target, filename=document.file_name, media_type=document.mime_type)


@prescriptions_router.post("/{prescription_id}/verify", response_model=PrescriptionRead)
def verify_prescription(
    prescription_id: int,
    payload: PrescriptionVerifyIn,
    db: Session = Depends(get_db),
):
    prescription = _load_prescription(db, prescription_id)
    if prescription.status in {"Cancelled", "Rejected"}:
        raise HTTPException(status_code=409, detail="Cancelled or rejected prescriptions cannot be verified.")
    previous_status = prescription.status
    prescription.status = "Verified"
    prescription.verified_by = payload.verified_by or prescription.verified_by
    prescription.verified_at = datetime.now(timezone.utc)
    _record_status_history(db, prescription, previous_status=previous_status, new_status="Verified", changed_by=payload.verified_by, reason=payload.reason)
    _record_audit_log(db, prescription, user_id=payload.verified_by, action="verified", field_name="status", previous_value=previous_status, new_value="Verified")
    _commit(db)
    db.refresh(prescription)
    return _load_prescription(db, prescription.id)


@prescriptions_router.post("/{prescription_id}/dispense", response_model=PrescriptionRead)
def dispense_prescription(
    prescription_id: int,
    payload: PrescriptionDispenseIn,
    db: Session = Depends(get_db),
):
    prescription = _load_prescription(db, prescription_id)
    if prescription.status == "Cancelled":
        raise HTTPException(status_code=409, detail="Cancelled prescription cannot be dispensed.")
    if not payload.items:
        payload.items = [
            {
                "medicine_name": item.medicine_name,
                "product_id": item.product_id,
                "quantity_dispensed": item.quantity_prescribed,
            }
            for item in prescription.items
        ]
    if not payload.items:
        raise HTTPException(status_code=422, detail="At least one dispensed item is required.")
    for item_payload in payload.items:
        if item_payload.get("medicine_name") is None and item_payload.get("product_id") is None:
            raise HTTPException(status_code=422, detail="Each dispense item must specify the medicine or product.")
    for item in prescription.items:
        related = next(
            (
                dispensed for dispensed in payload.items
                if (dispensed.get("medicine_name") and dispensed.get("medicine_name") == item.medicine_name)
                or (dispensed.get("product_id") is not None and dispensed.get("product_id") == item.product_id)
            ),
            None,
        )
        if related is None:
            continue
        qty = Decimal(str(related.get("quantity_dispensed") or "0"))
        if qty > item.quantity_prescribed and not payload.override_used:
            raise HTTPException(status_code=422, detail=f"Dispensed quantity cannot exceed prescribed quantity for '{item.medicine_name}'.")
        item.quantity_dispensed = item.quantity_dispensed + qty
        db.add(
            PrescriptionDispensingRecord(
                prescription_id=prescription.id,
                sale_id=payload.sale_id,
                product_id=item.product_id,
                batch_id=item.batch_id,
                quantity_dispensed=qty,
                quantity_prescribed=item.quantity_prescribed,
                dispensed_by=payload.dispensed_by,
                override_used=payload.override_used,
                override_reason=payload.override_reason,
            )
        )
    total_prescribed = sum((item.quantity_prescribed for item in prescription.items), Decimal("0.00"))
    total_dispensed = sum((item.quantity_dispensed for item in prescription.items), Decimal("0.00"))
    previous_status = prescription.status
    if total_dispensed >= total_prescribed:
        prescription.status = "Fully Dispensed"
    else:
        prescription.status = "Partially Dispensed"
    _record_status_history(db, prescription, previous_status=previous_status, new_status=prescription.status, changed_by=payload.dispensed_by)
    _record_audit_log(db, prescription, user_id=payload.dispensed_by, action="dispensed", field_name="status", previous_value=previous_status, new_value=prescription.status)
    _commit(db)
    db.refresh(prescription)
    return _load_prescription(db, prescription.id)


@prescriptions_router.post("/{prescription_id}/repeat", response_model=dict)
def create_repeat_record(
    prescription_id: int,
    db: Session = Depends(get_db),
    pharmacist_verified_by: int | None = Query(default=None),
    notes: str | None = Query(default=None),
):
    prescription = _load_prescription(db, prescription_id)
    record = PrescriptionRepeatRecord(
        prescription_id=prescription.id,
        original_prescription_id=prescription.id,
        repeat_request_date=date.today(),
        authorization_status="Pending" if pharmacist_verified_by is None else "Authorized",
        pharmacist_verified_by=pharmacist_verified_by,
        notes=notes,
    )
    db.add(record)
    _record_audit_log(db, prescription, user_id=pharmacist_verified_by, action="repeat_record_created", field_name="repeat")
    _commit(db)
    db.refresh(record)
    return {"id": record.id, "authorization_status": record.authorization_status, "prescription_id": record.prescription_id}


@prescriptions_router.get("/{prescription_id}/history", response_model=dict)
def get_prescription_history(prescription_id: int, db: Session = Depends(get_db)):
    prescription = _load_prescription(db, prescription_id)
    return {
        "status_history": prescription.status_history,
        "audit_logs": prescription.audit_logs,
        "dispensing_records": prescription.dispensing_records,
    }


@prescriptions_router.get("/reports", response_model=dict)
def prescription_reports(db: Session = Depends(get_db)):
    rows = db.execute(select(Prescription.status, select(Prescription.id).where(Prescription.status == Prescription.status).label("count"))).all()
    # SQLite compatible count by status
    counts = {status: 0 for status in [
        "Uploaded",
        "Pending Verification",
        "Verified",
        "Rejected",
        "Partially Dispensed",
        "Fully Dispensed",
        "Expired",
        "Cancelled",
    ]}
    for status_name, _count in db.execute(
        select(Prescription.status, select(Prescription.id).where(Prescription.status == Prescription.status).label("count"))
    ).all():
        counts[status_name] = counts.get(status_name, 0) + 1
    return {"status_counts": counts}


@prescriptions_router.get("/patients/{patient_id}", response_model=list[PrescriptionRead])
def patient_prescriptions(patient_id: int, db: Session = Depends(get_db)):
    return db.scalars(
        select(Prescription)
        .where(Prescription.customer_id == patient_id)
        .order_by(Prescription.issue_date.desc(), Prescription.id.desc())
        .options(
            selectinload(Prescription.items),
            selectinload(Prescription.documents),
            selectinload(Prescription.status_history),
            selectinload(Prescription.dispensing_records),
            selectinload(Prescription.repeat_records),
            selectinload(Prescription.audit_logs),
        )
    ).all()


@prescriptions_router.get("/doctors/{doctor_id}", response_model=list[PrescriptionRead])
def doctor_prescriptions(doctor_id: int, db: Session = Depends(get_db)):
    return db.scalars(
        select(Prescription)
        .where(Prescription.doctor_id == doctor_id)
        .order_by(Prescription.issue_date.desc(), Prescription.id.desc())
        .options(
            selectinload(Prescription.items),
            selectinload(Prescription.documents),
            selectinload(Prescription.status_history),
            selectinload(Prescription.dispensing_records),
            selectinload(Prescription.repeat_records),
            selectinload(Prescription.audit_logs),
        )
    ).all()
