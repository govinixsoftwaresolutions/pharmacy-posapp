from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    get_current_user,
    hash_refresh_token_id,
    require_permission,
    verify_password,
)
from app.models.accounts import AuthSession, Permission, RolePermission, User
from app.schemas.auth import (
    AuthenticatedUserRead,
    AuthSessionRead,
    LoginRequest,
    TokenResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
_REFRESH_COOKIE = "refresh_token"
_REFRESH_COOKIE_PATH = f"{settings.api_v1_prefix.rstrip('/')}/auth"
_REFRESH_COOKIE_MAX_AGE = 60 * 60 * 24 * 365 * 10


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=_REFRESH_COOKIE,
        value=token,
        httponly=True,
        secure=settings.secure_refresh_token_cookie,
        samesite="lax",
        path=_REFRESH_COOKIE_PATH,
        max_age=_REFRESH_COOKIE_MAX_AGE,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=_REFRESH_COOKIE,
        httponly=True,
        secure=settings.secure_refresh_token_cookie,
        samesite="lax",
        path=_REFRESH_COOKIE_PATH,
    )


def _unauthorized(response: Response) -> HTTPException:
    _clear_refresh_cookie(response)
    headers = {
        "WWW-Authenticate": "Bearer",
        "Set-Cookie": response.headers["set-cookie"],
    }
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token.",
        headers=headers,
    )


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.username == payload.username))
    if user is None or not user.is_active or not verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    refresh_token, token_id = create_refresh_token(user.id)
    access_token = create_access_token(user.id, token_id)
    db.add(
        AuthSession(
            user_id=user.id,
            refresh_token_hash=hash_refresh_token_id(token_id),
        )
    )
    db.commit()
    _set_refresh_cookie(response, refresh_token)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60,
    }


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    refresh_token = request.cookies.get(_REFRESH_COOKIE)
    if not refresh_token:
        raise _unauthorized(response)

    try:
        user_id, token_id = decode_refresh_token(refresh_token)
    except HTTPException as exc:
        raise _unauthorized(response) from exc

    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise _unauthorized(response)

    now = datetime.now(timezone.utc)
    consumed = db.execute(
        update(AuthSession)
        .where(
            AuthSession.user_id == user_id,
            AuthSession.refresh_token_hash == hash_refresh_token_id(token_id),
            AuthSession.revoked_at.is_(None),
            or_(AuthSession.expires_at.is_(None), AuthSession.expires_at > now),
        )
        .values(revoked_at=now, last_used_at=now)
    )
    if consumed.rowcount != 1:
        db.rollback()
        raise _unauthorized(response)

    next_refresh_token, next_token_id = create_refresh_token(user_id)
    access_token = create_access_token(user_id, next_token_id)
    db.add(
        AuthSession(
            user_id=user_id,
            refresh_token_hash=hash_refresh_token_id(next_token_id),
        )
    )
    db.commit()
    _set_refresh_cookie(response, next_refresh_token)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60,
    }


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> None:
    refresh_token = request.cookies.get(_REFRESH_COOKIE)
    if refresh_token:
        try:
            user_id, token_id = decode_refresh_token(refresh_token)
        except HTTPException:
            pass
        else:
            db.execute(
                update(AuthSession)
                .where(
                    AuthSession.user_id == user_id,
                    AuthSession.refresh_token_hash == hash_refresh_token_id(token_id),
                    AuthSession.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(timezone.utc))
            )
            db.commit()
    _clear_refresh_cookie(response)


@router.get("/me", response_model=AuthenticatedUserRead)
def authenticated_user(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    permissions = db.scalars(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == user.role_id)
        .order_by(Permission.code)
    ).all()
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.name,
        "permissions": permissions,
    }


@router.get(
    "/users/{user_id}/sessions",
    response_model=list[AuthSessionRead],
)
def list_user_sessions(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.view")),
):
    if db.scalar(select(User.id).where(User.id == user_id)) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    return db.scalars(
        select(AuthSession)
        .where(AuthSession.user_id == user_id)
        .order_by(AuthSession.created_at.desc(), AuthSession.id.desc())
    ).all()


@router.delete(
    "/users/{user_id}/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_user_session(
    user_id: int,
    session_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.identity.manage")),
) -> Response:
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.id == session_id,
            AuthSession.user_id == user_id,
        )
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    if session.revoked_at is None:
        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
