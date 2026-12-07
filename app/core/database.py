import logging
from collections.abc import Generator

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger("govinix.database")

# pool_pre_ping: detects dead connections before using them
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    echo=settings.debug,
    hide_parameters=True,
)

SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)


class Base(DeclarativeBase):
    """Base class for all ORM models (used from Phase 2)."""


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency: one DB session per request, always closed."""
    db = SessionLocal()
    request.state.db = db
    try:
        yield db
    except Exception:
        try:
            db.rollback()
        except SQLAlchemyError as rollback_error:
            logger.exception(
                "Database session rollback failed "
                "(request_id=%s exception_type=%s method=%s path=%s operation=ROLLBACK)",
                getattr(request.state, "request_id", "unknown"),
                type(rollback_error).__name__,
                request.method,
                request.url.path,
            )
        raise
    finally:
        db.close()
