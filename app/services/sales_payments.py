from contextlib import contextmanager
from collections.abc import Iterator

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import integrity_error_http_exception
from app.models import Payment, Sale
from app.schemas.payment import PaymentMode


@contextmanager
def sale_transaction(db: Session) -> Iterator[None]:
    try:
        yield
        db.commit()
    except IntegrityError as exc:
        raise integrity_error_http_exception(exc, db) from exc
    except SQLAlchemyError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def add_sale_payment(
    db: Session,
    sale: Sale,
    payment_mode: PaymentMode,
    reference_number: str | None,
    notes: str | None,
) -> None:
    if sale.paid_amount <= 0:
        return
    db.add(
        Payment(
            sale_id=sale.id,
            amount=sale.paid_amount,
            payment_method=payment_mode.value.lower(),
            reference_number=reference_number,
            notes=notes,
        )
    )
