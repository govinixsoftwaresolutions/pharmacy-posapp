from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import AppException
from app.models import CompanyProfile
from app.schemas.company_profile import (
    CompanyProfileCreate,
    CompanyProfilePatch,
    CompanyProfileRead,
)
from app.services.company_profile import (
    MAX_LOGO_SIZE,
    create_company_profile,
    delete_company_logo,
    get_company_logo_path,
    get_company_profile,
    update_company_profile,
    upload_company_logo,
)

router = APIRouter(prefix="/company-profile", tags=["Company profile"])


@router.get("", response_model=CompanyProfileRead | None)
def read_company_profile(db: Session = Depends(get_db)):
    return get_company_profile(db)


@router.post("", response_model=CompanyProfileRead, status_code=201)
def create_profile(
    payload: CompanyProfileCreate, db: Session = Depends(get_db)
):
    return create_company_profile(db, payload)


@router.put("", response_model=CompanyProfileRead)
def replace_profile(
    payload: CompanyProfileCreate, db: Session = Depends(get_db)
):
    return update_company_profile(db, payload, partial=False)


@router.patch("", response_model=CompanyProfileRead)
def patch_profile(
    payload: CompanyProfilePatch, db: Session = Depends(get_db)
):
    if not payload.model_fields_set:
        raise AppException(
            "At least one field must be provided.",
            status_code=422,
            code="empty_patch",
        )
    return update_company_profile(db, payload, partial=True)


@router.post("/logo", response_model=CompanyProfileRead)
async def upload_logo(
    file: UploadFile = File(...), db: Session = Depends(get_db)
):
    profile = get_company_profile(db)
    if profile is None:
        raise AppException(
            "Create the company profile before uploading a logo.",
            status_code=404,
            code="profile_not_found",
        )
    data = await file.read(MAX_LOGO_SIZE + 1)
    return upload_company_logo(
        db, profile, file.filename, file.content_type, data
    )


@router.get("/logo/image", include_in_schema=False)
def read_logo(db: Session = Depends(get_db)):
    profile = get_company_profile(db)
    if profile is None:
        raise AppException(
            "Company profile not found.", status_code=404, code="profile_not_found"
        )
    path = get_company_logo_path(profile)
    content_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(Path(path).suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=content_type)


@router.delete("/logo", status_code=204)
def remove_logo(db: Session = Depends(get_db)):
    profile = get_company_profile(db)
    if profile is None:
        raise AppException(
            "Company profile not found.", status_code=404, code="profile_not_found"
        )
    delete_company_logo(db, profile)
