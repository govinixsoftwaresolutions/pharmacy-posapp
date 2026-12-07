from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from typing import Annotated, Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.database import get_db
from app.models.accounts import AuthSession, Permission, Role, RolePermission, User

bearer_scheme = HTTPBearer(auto_error=False)
_DEV_INVENTORY_ROLE = "inventory-development-only"
_DEV_INVENTORY_USERNAME = "inventory-development"
_DEV_INVENTORY_EMAIL = "inventory-development@localhost.invalid"


def _is_public_inventory_read(
    request: Request,
    permission_code: str,
    credentials: HTTPAuthorizationCredentials | None,
) -> bool:
    return (
        permission_code.startswith("inventory.")
        and request.method == "GET"
        and settings.inventory_public_dev_mode
        and _is_local_unauthenticated_inventory_request(request, credentials)
    )


def _is_public_inventory_write(
    request: Request,
    permission_code: str,
    credentials: HTTPAuthorizationCredentials | None,
) -> bool:
    return (
        permission_code.startswith("inventory.")
        and request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and settings.inventory_public_dev_mode
        and settings.inventory_public_dev_write_mode
        and _is_local_unauthenticated_inventory_request(request, credentials)
    )


def _is_local_unauthenticated_inventory_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> bool:
    inventory_prefix = f"{settings.api_v1_prefix.rstrip('/')}/inventory"
    client_host = request.client.host if request.client else ""
    try:
        is_loopback = ip_address(client_host).is_loopback
    except ValueError:
        is_loopback = False
    return (
        request.url.path.startswith(f"{inventory_prefix}/")
        and settings.app_env.lower() == "development"
        and credentials is None
        and "authorization" not in request.headers
        and is_loopback
    )


def _get_development_inventory_user(db: Session) -> User:
    role = db.scalar(select(Role).where(Role.name == _DEV_INVENTORY_ROLE))
    if role is None:
        role = Role(
            name=_DEV_INVENTORY_ROLE,
            description="Local development Inventory API actor; not for authentication.",
        )
        db.add(role)
        db.flush()
    elif role.permissions:
        raise RuntimeError(
            "The local Inventory development role must not have permissions assigned."
        )

    user = db.scalar(
        select(User)
        .options(selectinload(User.role))
        .where(User.username == _DEV_INVENTORY_USERNAME)
    )
    if user is None:
        user = User(
            role_id=role.id,
            username=_DEV_INVENTORY_USERNAME,
            email=_DEV_INVENTORY_EMAIL,
            full_name="Inventory Development (local only)",
            password_hash=hash_password(secrets.token_urlsafe(32)),
        )
        db.add(user)
        db.flush()
    elif user.role_id != role.id or not user.is_active:
        raise RuntimeError(
            "The reserved local Inventory development user has an unexpected role or is inactive."
        )

    user._inventory_dev_context = True
    return user


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=64
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, salt_hex, digest_hex = stored_hash.split("$", 2)
        if algorithm != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=2**14,
            r=8,
            p=1,
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_access_token(user_id: int, session_id: str | None = None) -> str:
    return _create_token(
        user_id,
        "access",
        datetime.now(timezone.utc)
        + timedelta(minutes=settings.access_token_expire_minutes),
        session_hash=hash_refresh_token_id(session_id) if session_id else None,
    )


def create_refresh_token(user_id: int) -> tuple[str, str]:
    token_id = secrets.token_urlsafe(32)
    return _create_token(user_id, "refresh", None, token_id), token_id


def _create_token(
    user_id: int,
    token_type: str,
    expires_at: datetime | None,
    token_id: str | None = None,
    session_hash: str | None = None,
) -> str:
    if settings.app_env.lower() == "production" and (
        len(settings.secret_key) < 32 or settings.secret_key == "change-me"
    ):
        raise RuntimeError("A strong SECRET_KEY must be configured in production.")
    now = datetime.now(timezone.utc)
    payload: dict[str, int | str] = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "jti": token_id or secrets.token_urlsafe(16),
        "token_type": token_type,
    }
    if expires_at is not None:
        payload["exp"] = int(expires_at.timestamp())
    if session_hash:
        payload["sid"] = session_hash
    header = {"alg": "HS256", "typ": "JWT"}
    signing_input = f"{_b64encode(json.dumps(header, separators=(',', ':')).encode())}.{_b64encode(json.dumps(payload, separators=(',', ':')).encode())}"
    signature = hmac.new(
        settings.secret_key.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_b64encode(signature)}"


def _decode_token(token: str, expected_type: str) -> tuple[int, str, str | None]:
    try:
        if len(token) > 8192:
            raise ValueError("Token is too large.")
        header_part, payload_part, signature_part = token.split(".")
        header = json.loads(_b64decode(header_part))
        payload = json.loads(_b64decode(payload_part))
        if not isinstance(header, dict) or not isinstance(payload, dict):
            raise ValueError("Invalid token payload.")
        if header.get("alg") != "HS256" or header.get("typ") != "JWT":
            raise ValueError("Unsupported token header.")
        signing_input = f"{header_part}.{payload_part}"
        expected = hmac.new(
            settings.secret_key.encode("utf-8"),
            signing_input.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(expected, _b64decode(signature_part)):
            raise ValueError("Invalid token signature.")
        if "exp" not in payload:
            if expected_type != "refresh":
                raise ValueError("Token expiration is required.")
        else:
            expires_at = payload["exp"]
            if isinstance(expires_at, bool) or not isinstance(expires_at, int):
                raise ValueError("Invalid token expiration.")
            if expires_at <= int(datetime.now(timezone.utc).timestamp()):
                raise ValueError("Expired token.")
        if payload.get("token_type", "access") != expected_type:
            raise ValueError("Invalid token type.")
        user_id = int(payload["sub"])
        token_id = payload["jti"]
        if user_id <= 0 or not isinstance(token_id, str) or not token_id:
            raise ValueError("Invalid token claims.")
        session_hash = payload.get("sid")
        if session_hash is not None and (
            not isinstance(session_hash, str) or len(session_hash) != 64
        ):
            raise ValueError("Invalid token session.")
        return user_id, token_id, session_hash
    except (
        binascii.Error,
        UnicodeDecodeError,
        ValueError,
        TypeError,
        KeyError,
        json.JSONDecodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _decode_access_token(token: str) -> int:
    return _decode_token(token, "access")[0]


def decode_refresh_token(token: str) -> tuple[int, str]:
    user_id, token_id, _ = _decode_token(token, "refresh")
    return user_id, token_id


def hash_refresh_token_id(token_id: str) -> str:
    return hashlib.sha256(token_id.encode("utf-8")).hexdigest()


def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id, _, session_hash = _decode_token(credentials.credentials, "access")
    if session_hash is not None:
        now = datetime.now(timezone.utc)
        active_session = db.scalar(
            select(AuthSession.id).where(
                AuthSession.user_id == user_id,
                AuthSession.refresh_token_hash == session_hash,
                AuthSession.revoked_at.is_(None),
                (AuthSession.expires_at.is_(None) | (AuthSession.expires_at > now)),
            )
        )
        if active_session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="The user session is unavailable.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    user = db.scalar(
        select(User).options(selectinload(User.role)).where(User.id == user_id)
    )
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The user is unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
    db: Session = Depends(get_db),
) -> User | None:
    if credentials is None:
        return None
    return get_current_user(credentials, db)


def require_permission(permission_code: str) -> Callable:
    def permission_dependency(
        request: Request,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
        ],
        db: Session = Depends(get_db),
    ) -> User | None:
        if _is_public_inventory_read(request, permission_code, credentials):
            return None
        if _is_public_inventory_write(request, permission_code, credentials):
            return _get_development_inventory_user(db)
        user = get_current_user(credentials, db)
        permitted = db.scalar(
            select(Permission.id)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(
                RolePermission.role_id == user.role_id,
                Permission.code == permission_code,
            )
            .limit(1)
        )
        if permitted is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return user

    return permission_dependency
