from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.database import get_db
from app.models import Account, CashTransaction, FinancialAccount, JournalEntry, JournalEntryLine
from app.schemas.accounting import (
    AccountCreate,
    AccountRead,
    AccountUpdate,
    CashTransactionRead,
    FinancialAccountCreate,
    FinancialAccountRead,
    JournalEntryCreate,
    JournalEntryLineRead,
    JournalEntryRead,
)

router = APIRouter(prefix="/accounts", tags=["Accounting"])

DEFAULT_ACCOUNTS = [
    ("1001", "Cash in Hand", "ASSET", "DEBIT"),
    ("1002", "Bank Account", "ASSET", "DEBIT"),
    ("1003", "UPI Clearing", "ASSET", "DEBIT"),
    ("1101", "Customer Receivables", "ASSET", "DEBIT"),
    ("1201", "Inventory", "ASSET", "DEBIT"),
    ("2001", "Supplier Payables", "LIABILITY", "CREDIT"),
    ("2002", "GST Payable", "LIABILITY", "CREDIT"),
    ("2003", "Other Liabilities", "LIABILITY", "CREDIT"),
    ("3001", "Owner Capital", "EQUITY", "CREDIT"),
    ("3002", "Retained Earnings", "EQUITY", "CREDIT"),
    ("4001", "Medicine Sales", "INCOME", "CREDIT"),
    ("4002", "Other Sales", "INCOME", "CREDIT"),
    ("4003", "Sales Discounts", "INCOME", "DEBIT"),
    ("5001", "Purchase Expenses", "EXPENSE", "DEBIT"),
    ("5002", "Rent", "EXPENSE", "DEBIT"),
    ("5003", "Electricity", "EXPENSE", "DEBIT"),
    ("5004", "Salary", "EXPENSE", "DEBIT"),
    ("5005", "Transport", "EXPENSE", "DEBIT"),
    ("5006", "Internet", "EXPENSE", "DEBIT"),
    ("5007", "Maintenance", "EXPENSE", "DEBIT"),
    ("5008", "Other Expenses", "EXPENSE", "DEBIT"),
]

NORMAL_BALANCE_BY_TYPE = {
    "ASSET": "DEBIT",
    "LIABILITY": "CREDIT",
    "EQUITY": "CREDIT",
    "INCOME": "CREDIT",
    "EXPENSE": "DEBIT",
}


def _money(value: Decimal | str | int) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _get_or_404(db: Session, model, record_id: int):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} {record_id} not found.")
    return record


def _ensure_account_code_available(
    db: Session, account_code: str, *, exclude_id: int | None = None
) -> None:
    query = select(Account.id).where(Account.account_code == account_code)
    if exclude_id is not None:
        query = query.where(Account.id != exclude_id)
    if db.scalar(query.limit(1)) is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Account code '{account_code}' is already in use.",
            headers={"X-Error-Code": "account_code_conflict"},
        )


def _validate_account_classification(
    account_type: str,
    normal_balance: str,
    account_code: str | None = None,
) -> None:
    if (
        account_code == "4003"
        and account_type == "INCOME"
        and normal_balance == "DEBIT"
    ):
        return
    expected_balance = NORMAL_BALANCE_BY_TYPE.get(account_type)
    if expected_balance is None or expected_balance != normal_balance:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Account type '{account_type}' requires a "
                f"{expected_balance or 'valid'} normal balance."
            ),
        )


def _commit_account(db: Session, account: Account) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.scalar(
            select(Account.id)
            .where(Account.account_code == account.account_code)
            .limit(1)
        ) is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Account code '{account.account_code}' is already in use.",
                headers={"X-Error-Code": "account_code_conflict"},
            )
        raise


def _create_opening_balance_entry(
    db: Session, account: Account, balance_change: Decimal
) -> None:
    if balance_change == 0:
        return

    offset_code = "3001" if account.account_code in {"3001", "3002"} else "3002"
    offset_account = db.scalar(
        select(Account).where(Account.account_code == offset_code).limit(1)
    )
    if offset_account is None:
        raise AppException(
            "The chart of accounts must be seeded before posting an opening balance.",
            status_code=409,
            code="opening_balance_account_missing",
        )

    amount = abs(balance_change)
    account_is_debited = (
        account.normal_balance == "DEBIT" and balance_change > 0
    ) or (account.normal_balance == "CREDIT" and balance_change < 0)
    journal_number = _next_journal_number(db)
    account_line = JournalEntryLine(
        account=account,
        debit_amount=amount if account_is_debited else Decimal("0.00"),
        credit_amount=Decimal("0.00") if account_is_debited else amount,
        description="Opening balance",
    )
    offset_line = JournalEntryLine(
        account=offset_account,
        debit_amount=Decimal("0.00") if account_is_debited else amount,
        credit_amount=amount if account_is_debited else Decimal("0.00"),
        description="Opening balance offset",
    )
    journal = JournalEntry(
        journal_number=journal_number,
        transaction_date=date.today(),
        reference_type="account_opening_balance",
        reference_id=account.id,
        description=f"Opening balance for {account.account_name}",
        status="posted",
        total_debit=amount,
        total_credit=amount,
        lines=[account_line, offset_line],
    )
    db.add(journal)
    db.flush()
    _register_cash_book_rows(db, journal)


def _next_journal_number(db: Session) -> str:
    last_value = db.scalar(
        select(JournalEntry.journal_number)
        .where(JournalEntry.journal_number.like("JE-%"))
        .order_by(JournalEntry.id.desc())
        .limit(1)
    )
    if not last_value:
        return "JE-0001"
    try:
        suffix = int(last_value.split("-")[-1])
    except ValueError:
        suffix = 0
    return f"JE-{suffix + 1:04d}"


def _ensure_default_accounts(db: Session) -> None:
    for code, name, account_type, normal_balance in DEFAULT_ACCOUNTS:
        exists = db.scalar(select(Account.id).where(Account.account_code == code).limit(1))
        if exists is None:
            db.add(
                Account(
                    account_code=code,
                    account_name=name,
                    account_type=account_type,
                    normal_balance=normal_balance,
                    opening_balance=Decimal("0.00"),
                    is_system_account=True,
                    is_active=True,
                )
            )
    db.commit()


def _validate_journal_lines(db: Session, lines: list[dict]) -> None:
    if not lines:
        raise HTTPException(status_code=422, detail="A journal entry requires at least one line.")

    for line in lines:
        if line["account_id"] is None:
            raise HTTPException(status_code=422, detail="Each line requires an account_id.")
        _get_or_404(db, Account, line["account_id"])
        if line["debit_amount"] == 0 and line["credit_amount"] == 0:
            raise HTTPException(status_code=422, detail="Each line must have either a debit or credit amount.")
        if line["debit_amount"] > 0 and line["credit_amount"] > 0:
            raise HTTPException(status_code=422, detail="A journal line cannot contain both debit and credit amounts.")

    total_debit = sum((Decimal(str(line["debit_amount"])) for line in lines), Decimal("0.00"))
    total_credit = sum((Decimal(str(line["credit_amount"])) for line in lines), Decimal("0.00"))
    if total_debit != total_credit:
        raise HTTPException(
            status_code=422,
            detail=f"Journal entry is unbalanced: debits {total_debit} and credits {total_credit} do not match.",
        )


def _register_cash_book_rows(db: Session, journal: JournalEntry) -> None:
    for line in journal.lines:
        account = line.account
        if account.account_name not in {"Cash in Hand", "Bank Account", "UPI Clearing"}:
            continue
        last_balance = db.scalar(
            select(CashTransaction.balance_after)
            .where(CashTransaction.account_id == account.id)
            .order_by(CashTransaction.id.desc())
            .limit(1)
        )
        if last_balance is None:
            last_balance = Decimal("0.00")
        next_balance = last_balance + line.debit_amount - line.credit_amount
        payment_method = {
            "Cash in Hand": "cash",
            "Bank Account": "bank_transfer",
            "UPI Clearing": "upi",
        }.get(account.account_name)
        db.add(
            CashTransaction(
                transaction_number=f"CT-{journal.journal_number}",
                transaction_date=journal.transaction_date,
                transaction_type="journal",
                account_id=account.id,
                reference_type=journal.reference_type,
                reference_id=journal.reference_id,
                description=journal.description or line.description,
                debit_amount=line.debit_amount,
                credit_amount=line.credit_amount,
                balance_after=next_balance,
                payment_method=payment_method,
                created_by=journal.created_by,
            )
        )


@router.get("", response_model=list[AccountRead])
def list_accounts(
    db: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
):
    _ensure_default_accounts(db)
    return list(
        db.scalars(
            select(Account).order_by(Account.account_code).offset(offset).limit(limit)
        ).all()
    )


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, db: Session = Depends(get_db)):
    try:
        _ensure_account_code_available(db, payload.account_code)
        _validate_account_classification(payload.account_type, payload.normal_balance)
        if payload.parent_account_id is not None:
            _get_or_404(db, Account, payload.parent_account_id)
        account = Account(**payload.model_dump())
        db.add(account)
        db.flush()
        _create_opening_balance_entry(db, account, account.opening_balance)
        _commit_account(db, account)
        db.refresh(account)
        return account
    except (HTTPException, AppException):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise


@router.post("/seed-defaults")
def seed_default_accounts(db: Session = Depends(get_db)):
    _ensure_default_accounts(db)
    return {"message": "Default chart of accounts is available."}


@router.get("/cash-book", response_model=list[CashTransactionRead])
def list_cash_book(
    db: Session = Depends(get_db),
    account_id: int | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
):
    query = select(CashTransaction).order_by(CashTransaction.transaction_date.desc(), CashTransaction.id.desc())
    if account_id is not None:
        query = query.where(CashTransaction.account_id == account_id)
    return list(db.scalars(query.offset(offset).limit(limit)).all())


@router.get("/journal-entries", response_model=list[JournalEntryRead])
def list_journal_entries(
    db: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
):
    return list(
        db.scalars(
            select(JournalEntry)
            .order_by(JournalEntry.transaction_date.desc(), JournalEntry.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )


@router.post("/journal-entries", response_model=JournalEntryRead, status_code=status.HTTP_201_CREATED)
def create_journal_entry(payload: JournalEntryCreate, db: Session = Depends(get_db)):
    _ensure_default_accounts(db)
    _validate_journal_lines(db, [line.model_dump() for line in payload.lines])

    journal = JournalEntry(
        journal_number=payload.journal_number or _next_journal_number(db),
        transaction_date=payload.transaction_date,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id,
        description=payload.description,
        status=payload.status,
        total_debit=sum((Decimal(str(line.debit_amount)) for line in payload.lines), Decimal("0.00")),
        total_credit=sum((Decimal(str(line.credit_amount)) for line in payload.lines), Decimal("0.00")),
        created_by=1,
    )
    db.add(journal)
    db.flush()

    for line in payload.lines:
        db.add(
            JournalEntryLine(
                journal_entry_id=journal.id,
                account_id=line.account_id,
                debit_amount=line.debit_amount,
                credit_amount=line.credit_amount,
                description=line.description,
                customer_id=line.customer_id,
                supplier_id=line.supplier_id,
            )
        )

    if payload.status == "posted":
        journal.status = "posted"
        _register_cash_book_rows(db, journal)

    db.commit()
    db.refresh(journal)
    return journal


@router.get("/journal-entries/{journal_id}", response_model=JournalEntryRead)
def get_journal_entry(journal_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, JournalEntry, journal_id)


@router.post("/journal-entries/{journal_id}/post", response_model=JournalEntryRead)
def post_journal_entry(journal_id: int, db: Session = Depends(get_db)):
    journal = _get_or_404(db, JournalEntry, journal_id)
    if journal.status == "posted":
        return journal
    _validate_journal_lines(
        db,
        [
            {
                "account_id": line.account_id,
                "debit_amount": line.debit_amount,
                "credit_amount": line.credit_amount,
            }
            for line in journal.lines
        ],
    )
    journal.status = "posted"
    journal.total_debit = sum((line.debit_amount for line in journal.lines), Decimal("0.00"))
    journal.total_credit = sum((line.credit_amount for line in journal.lines), Decimal("0.00"))
    _register_cash_book_rows(db, journal)
    db.commit()
    db.refresh(journal)
    return journal


@router.get("/{account_id:int}", response_model=AccountRead)
def get_account(account_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, Account, account_id)


@router.patch("/{account_id:int}", response_model=AccountRead)
def update_account(account_id: int, payload: AccountUpdate, db: Session = Depends(get_db)):
    account = _get_or_404(db, Account, account_id)
    updates = payload.model_dump(exclude_unset=True)
    try:
        if updates.get("account_code") is not None:
            _ensure_account_code_available(
                db, updates["account_code"], exclude_id=account.id
            )
        account_type = updates.get("account_type", account.account_type)
        normal_balance = updates.get("normal_balance", account.normal_balance)
        _validate_account_classification(
            account_type, normal_balance, account.account_code
        )
        previous_opening_balance = account.opening_balance
        if (
            ("account_type" in updates or "normal_balance" in updates)
            and db.scalar(
                select(JournalEntryLine.id)
                .where(JournalEntryLine.account_id == account.id)
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(
                status_code=409,
                detail="Account type and normal balance cannot change after ledger activity.",
            )
        for field, value in updates.items():
            setattr(account, field, value)
        if "opening_balance" in updates:
            _create_opening_balance_entry(
                db, account, account.opening_balance - previous_opening_balance
            )
        _commit_account(db, account)
        db.refresh(account)
        return account
    except (HTTPException, AppException):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise


@router.get("/{account_id:int}/ledger", response_model=list[JournalEntryLineRead])
def get_account_ledger(account_id: int, db: Session = Depends(get_db)):
    _get_or_404(db, Account, account_id)
    entries = db.scalars(
        select(JournalEntryLine)
        .where(JournalEntryLine.account_id == account_id)
        .order_by(JournalEntryLine.id.desc())
    ).all()
    return entries


@router.get("/financial-accounts", response_model=list[FinancialAccountRead])
def list_financial_accounts(
    db: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
):
    return list(
        db.scalars(
            select(FinancialAccount)
            .order_by(FinancialAccount.account_name)
            .offset(offset)
            .limit(limit)
        ).all()
    )


@router.post("/financial-accounts", response_model=FinancialAccountRead, status_code=status.HTTP_201_CREATED)
def create_financial_account(payload: FinancialAccountCreate, db: Session = Depends(get_db)):
    record = FinancialAccount(**payload.model_dump())
    db.add(record)
    db.commit()
    db.refresh(record)
    return record
