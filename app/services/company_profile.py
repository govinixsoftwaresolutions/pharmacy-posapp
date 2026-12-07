import io
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppException, integrity_error_http_exception
from app.models import CompanyProfile
from app.schemas.company_profile import CompanyProfileCreate, CompanyProfilePatch

MAX_LOGO_SIZE = 5 * 1024 * 1024
ALLOWED_LOGO_TYPES = {
    ".png": ("image/png", "PNG"),
    ".jpg": ("image/jpeg", "JPEG"),
    ".jpeg": ("image/jpeg", "JPEG"),
    ".webp": ("image/webp", "WEBP"),
}


def get_company_profile(db: Session) -> CompanyProfile | None:
    return db.scalar(select(CompanyProfile).where(CompanyProfile.id == 1))


def create_company_profile(
    db: Session, payload: CompanyProfileCreate
) -> CompanyProfile:
    if get_company_profile(db) is not None:
        raise AppException(
            "Company profile already exists.", status_code=409, code="profile_exists"
        )
    profile = CompanyProfile(id=1, **payload.model_dump())
    db.add(profile)
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc
    db.refresh(profile)
    return profile


def update_company_profile(
    db: Session, payload: CompanyProfileCreate | CompanyProfilePatch, *, partial: bool
) -> CompanyProfile:
    profile = get_company_profile(db)
    if profile is None:
        raise AppException(
            "Company profile not found.", status_code=404, code="profile_not_found"
        )
    values = payload.model_dump(exclude_unset=partial)
    for field in ("company_name", "default_print_format"):
        if field in values and values[field] is None:
            raise AppException(
                f"{field} cannot be null.", status_code=422, code="invalid_profile"
            )
    for field, value in values.items():
        setattr(profile, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc
    db.refresh(profile)
    return profile


def _media_root() -> Path:
    root = Path(settings.media_directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def validate_logo(filename: str | None, content_type: str | None, data: bytes) -> str:
    extension = Path(filename or "").suffix.lower()
    expected = ALLOWED_LOGO_TYPES.get(extension)
    if expected is None or content_type not in {expected[0], "application/octet-stream"}:
        raise AppException(
            "Logo must be a PNG, JPG, JPEG, or WEBP image.",
            status_code=415,
            code="unsupported_logo_type",
        )
    if len(data) > MAX_LOGO_SIZE:
        raise AppException(
            "Logo must be 5 MB or smaller.",
            status_code=413,
            code="logo_too_large",
        )
    if not data:
        raise AppException("Logo file is empty.", status_code=422, code="empty_logo")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != expected[1]:
                raise AppException(
                    "Logo file content does not match its extension.",
                    status_code=415,
                    code="invalid_logo_content",
                )
            if image.width * image.height > 25_000_000:
                raise AppException(
                    "Logo dimensions are too large.",
                    status_code=422,
                    code="logo_dimensions_too_large",
                )
            image.verify()
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
    ) as exc:
        raise AppException(
            "Logo is not a valid image file.",
            status_code=422,
            code="invalid_logo_content",
        ) from exc
    return extension


def upload_company_logo(
    db: Session,
    profile: CompanyProfile,
    filename: str | None,
    content_type: str | None,
    data: bytes,
) -> CompanyProfile:
    extension = validate_logo(filename, content_type, data)
    relative_path = Path("company-logos") / f"{uuid.uuid4().hex}{extension}"
    root = _media_root()
    target = (root / relative_path).resolve()
    if root not in target.parents:
        raise AppException("Invalid logo path.", status_code=400, code="invalid_logo_path")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    previous_path = profile.company_logo
    profile.company_logo = relative_path.as_posix()
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        target.unlink(missing_ok=True)
        raise
    db.refresh(profile)
    _remove_logo_file(previous_path)
    return profile


def get_company_logo_path(profile: CompanyProfile) -> Path:
    if not profile.company_logo:
        raise AppException("Company logo not found.", status_code=404, code="logo_not_found")
    root = _media_root()
    path = (root / profile.company_logo).resolve()
    if root not in path.parents or not path.is_file():
        raise AppException("Company logo file not found.", status_code=404, code="logo_not_found")
    return path


def _remove_logo_file(relative_path: str | None) -> None:
    if not relative_path:
        return
    root = _media_root()
    path = (root / relative_path).resolve()
    if root in path.parents:
        path.unlink(missing_ok=True)


def delete_company_logo(db: Session, profile: CompanyProfile) -> None:
    previous_path = profile.company_logo
    if previous_path is None:
        return
    profile.company_logo = None
    db.commit()
    _remove_logo_file(previous_path)
