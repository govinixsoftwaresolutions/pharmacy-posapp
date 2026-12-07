from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("")
def liveness() -> dict:
    """Is the API process running? (does not touch the database)"""
    return {"status": "ok", "service": settings.app_name, "env": settings.app_env}


@router.get("/db")
def database_health(db: Session = Depends(get_db)) -> dict:
    """Can the API reach PostgreSQL?"""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}
