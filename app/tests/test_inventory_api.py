from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.core.config import Settings, settings
from app.core.database import Base, get_db
from app.core.security import (
    _is_public_inventory_read,
    _is_public_inventory_write,
    hash_password,
)
from app.main import app
from app.models import (
    MedicineBatch,
    Permission,
    Role,
    RolePermission,
    StockAudit,
    StockTransaction,
    User,
    Warehouse,
    WarehouseShelf,
    WarehouseStock,
)
from app.services.warehouse_stock import adjust_warehouse_stock

LEGACY_INVENTORY_PERMISSION_EXPANSIONS = {
    "inventory.view": {
        "inventory.warehouse.view",
        "inventory.location.view",
        "inventory.stock.view",
        "inventory.transfer.view",
        "inventory.audit.view",
        "inventory.damage.view",
        "inventory.expiry.view",
        "inventory.reorder.view",
        "inventory.supplier_return.view",
    },
    "inventory.manage": {
        "inventory.warehouse.create",
        "inventory.warehouse.update",
        "inventory.warehouse.delete",
        "inventory.location.create",
        "inventory.location.update",
        "inventory.location.delete",
        "inventory.stock.create",
        "inventory.stock.update",
        "inventory.stock.delete",
        "inventory.transfer.create",
        "inventory.transfer.update",
        "inventory.audit.create",
        "inventory.audit.update",
        "inventory.damage.create",
        "inventory.expiry.create",
        "inventory.expiry.update",
        "inventory.reorder.update",
        "inventory.supplier_return.create",
        "inventory.supplier_return.update",
    },
    "inventory.approve": {
        "inventory.transfer.approve",
        "inventory.audit.approve",
        "inventory.damage.approve",
        "inventory.supplier_return.approve",
    },
}


@pytest.fixture
def inventory_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, client=("127.0.0.1", 8000)) as client:
        yield client, test_session
    app.dependency_overrides.clear()
    engine.dispose()


def create_inventory_user(client, test_session, permissions):
    username = f"inventory-{uuid4().hex[:8]}"
    permission_codes = set(permissions)
    for code in permissions:
        permission_codes.update(LEGACY_INVENTORY_PERMISSION_EXPANSIONS.get(code, ()))
    with test_session() as db:
        role = Role(name=f"{username}-role")
        db.add(role)
        db.flush()
        user = User(
            role_id=role.id,
            username=username,
            email=f"{username}@example.com",
            full_name="Inventory Admin",
            password_hash=hash_password("test-password-long-enough"),
        )
        db.add(user)
        db.flush()
        for code in permission_codes:
            permission = db.scalar(select(Permission).where(Permission.code == code))
            if permission is None:
                permission = Permission(code=code, description=code)
                db.add(permission)
                db.flush()
            db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        db.commit()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "test-password-long-enough"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_authenticated_inventory_user_can_manage_warehouses_without_permissions(
    inventory_client,
):
    client, test_session = inventory_client
    assert client.get("/api/v1/inventory/warehouses").status_code == 401

    user_headers = create_inventory_user(client, test_session, [])
    created = client.post(
        "/api/v1/inventory/warehouses",
        json={"code": "NO-PERMISSION", "name": "No permission role"},
        headers=user_headers,
    )
    assert created.status_code == 201, created.text
    updated = client.patch(
        f"/api/v1/inventory/warehouses/{created.json()['id']}",
        json={"name": "Updated warehouse"},
        headers=user_headers,
    )
    assert updated.status_code == 200, updated.text
    assert client.get(
        f"/api/v1/inventory/warehouses/{created.json()['id']}",
        headers=user_headers,
    ).status_code == 200

    user_id = client.get("/api/v1/auth/me", headers=user_headers).json()["id"]
    access = client.put(
        f"/api/v1/inventory/warehouses/{created.json()['id']}/access/{user_id}",
        json={"can_view": False, "can_manage": False},
        headers=user_headers,
    )
    assert access.status_code == 200, access.text
    assert [
        warehouse["id"]
        for warehouse in client.get(
            "/api/v1/inventory/warehouses", headers=user_headers
        ).json()
    ] == [created.json()["id"]]
    assert client.get(
        f"/api/v1/inventory/warehouses/{created.json()['id']}",
        headers=user_headers,
    ).status_code == 200
    assert client.delete(
        f"/api/v1/inventory/warehouses/{created.json()['id']}/access/{user_id}",
        headers=user_headers,
    ).status_code == 204
    missing_audit = client.post(
        "/api/v1/inventory/audits/1/approve", headers=user_headers
    )
    assert missing_audit.status_code == 404


def create_stock(client):
    category = client.post("/api/v1/categories", json={"name": "Inventory test"})
    assert category.status_code == 201, category.text
    unit = client.post("/api/v1/units", json={"name": "tablet"})
    assert unit.status_code == 201, unit.text
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": "INV-001",
            "name": "Inventory test product",
        },
    )
    assert product.status_code == 201, product.text
    batch = client.post(
        "/api/v1/batches",
        json={
            "product_id": product.json()["id"],
            "batch_number": "INV-BATCH-1",
            "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
            "quantity_received": "20",
            "quantity_on_hand": "20",
            "purchase_price": "10",
            "selling_price": "15",
        },
    )
    assert batch.status_code == 201, batch.text
    return product.json(), batch.json()


def test_batch_movement_history_requires_stock_view_permission(inventory_client, monkeypatch):
    client, test_session = inventory_client
    monkeypatch.setattr(settings, "inventory_public_dev_mode", False)
    _, batch = create_stock(client)
    endpoint = f"/api/v1/inventory/batches/{batch['id']}/movements"

    assert client.get(endpoint).status_code == 401
    no_permission_headers = create_inventory_user(client, test_session, [])
    assert client.get(endpoint, headers=no_permission_headers).status_code == 403

    view_headers = create_inventory_user(
        client, test_session, ["inventory.stock.view"]
    )
    response = client.get(endpoint, headers=view_headers)
    assert response.status_code == 200, response.text
    movements = response.json()
    assert len(movements) == 1
    assert movements[0]["transaction_type"] == "opening"
    assert movements[0]["quantity"] == "20.000"
    assert movements[0]["previous_quantity"] == "0.000"
    assert movements[0]["new_quantity"] == "20.000"


def test_purchase_receive_updates_selected_warehouse_stock_once(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    create_stock(client)
    warehouse = client.post(
        "/api/v1/inventory/warehouses",
        json={"code": "PURCHASE-INWARD", "name": "Purchase Inward Warehouse"},
        headers=headers,
    )
    assert warehouse.status_code == 201, warehouse.text

    category = client.post("/api/v1/categories", json={"name": "Purchase inward"})
    assert category.status_code == 201, category.text
    unit = client.post("/api/v1/units", json={"name": "bottle"})
    assert unit.status_code == 201, unit.text
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": "PURCHASE-INWARD-001",
            "name": "Purchase inward product",
        },
    )
    assert product.status_code == 201, product.text
    supplier = client.post(
        "/api/v1/suppliers", json={"name": "Purchase inward supplier"}
    )
    assert supplier.status_code == 201, supplier.text

    order = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "warehouse_id": warehouse.json()["id"],
            "items": [
                {
                    "product_id": product.json()["id"],
                    "batch_number": "PURCHASE-INWARD-BATCH",
                    "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                    "quantity": "7",
                    "unit_cost": "2.00",
                    "selling_price": "4.00",
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    assert order.json()["status"] == "draft"
    assert order.json()["items"][0]["batch_id"] is None
    assert client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse.json()['id']}"
        f"&product_id={product.json()['id']}",
        headers=headers,
    ).json() == []
    with test_session() as db:
        assert db.scalar(
            select(func.count(StockTransaction.id)).where(
                StockTransaction.reference_type == "purchase",
                StockTransaction.reference_id == order.json()["id"],
            )
        ) == 0

    received = client.post(
        f"/api/v1/purchase-orders/{order.json()['id']}/receive",
        headers=headers,
    )
    assert received.status_code == 200, received.text
    assert received.json()["status"] == "received"
    batch_id = received.json()["items"][0]["batch_id"]
    assert batch_id is not None
    stock_rows = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse.json()['id']}"
        f"&product_id={product.json()['id']}",
        headers=headers,
    ).json()
    assert len(stock_rows) == 1
    assert stock_rows[0]["warehouse_id"] == warehouse.json()["id"]
    assert stock_rows[0]["product_id"] == product.json()["id"]
    assert stock_rows[0]["batch_id"] == batch_id
    assert stock_rows[0]["quantity_on_hand"] == "7.000"
    assert stock_rows[0]["available_quantity"] == "7.000"

    with test_session() as db:
        stock = db.scalar(
            select(WarehouseStock).where(
                WarehouseStock.warehouse_id == warehouse.json()["id"],
                WarehouseStock.batch_id == batch_id,
            )
        )
        transactions = db.scalars(
            select(StockTransaction).where(
                StockTransaction.reference_type == "purchase",
                StockTransaction.reference_id == order.json()["id"],
            )
        ).all()
    assert stock is not None
    assert stock.quantity_on_hand == Decimal("7")
    assert stock.quantity_reserved == Decimal("0")
    assert len(transactions) == 1
    assert transactions[0].warehouse_id == warehouse.json()["id"]
    assert transactions[0].product_id == product.json()["id"]
    assert transactions[0].batch_id == batch_id
    assert transactions[0].quantity == Decimal("7")
    assert transactions[0].actor_user_id == client.get(
        "/api/v1/auth/me", headers=headers
    ).json()["id"]
    assert transactions[0].previous_quantity == Decimal("0")
    assert transactions[0].new_quantity == Decimal("7")

    repeated_receive = client.post(
        f"/api/v1/purchase-orders/{order.json()['id']}/receive"
    )
    assert repeated_receive.status_code == 409
    assert client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse.json()['id']}"
        f"&product_id={product.json()['id']}",
        headers=headers,
    ).json()[0]["quantity_on_hand"] == "7.000"
    with test_session() as db:
        assert db.scalar(
            select(func.count(StockTransaction.id)).where(
                StockTransaction.reference_type == "purchase",
                StockTransaction.reference_id == order.json()["id"],
            )
        ) == 1


def test_opening_batch_stock_updates_warehouse_stock_and_ledger(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    product, batch = create_stock(client)
    warehouse = next(
        row
        for row in client.get(
            "/api/v1/inventory/warehouses", headers=headers
        ).json()
        if row["is_default"]
    )

    stock_rows = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}"
        f"&product_id={product['id']}",
        headers=headers,
    ).json()
    assert len(stock_rows) == 1
    assert stock_rows[0]["warehouse_stock_id"] > 0
    assert stock_rows[0]["batch_id"] == batch["id"]
    assert stock_rows[0]["quantity_on_hand"] == "20.000"
    assert stock_rows[0]["available_quantity"] == "20.000"

    with test_session() as db:
        stock = db.scalar(
            select(WarehouseStock).where(
                WarehouseStock.warehouse_id == warehouse["id"],
                WarehouseStock.batch_id == batch["id"],
            )
        )
        opening_transactions = db.scalars(
            select(StockTransaction).where(
                StockTransaction.transaction_type == "opening",
                StockTransaction.reference_type == "batch_creation",
                StockTransaction.reference_id == batch["id"],
            )
        ).all()
    assert stock is not None
    assert stock.product_id == product["id"]
    assert stock.quantity_on_hand == Decimal("20")
    assert len(opening_transactions) == 1
    assert opening_transactions[0].warehouse_id == warehouse["id"]
    assert opening_transactions[0].product_id == product["id"]
    assert opening_transactions[0].batch_id == batch["id"]
    assert opening_transactions[0].quantity == Decimal("20")


def test_batch_quantity_update_records_total_stock_audit(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    product, batch = create_stock(client)

    with test_session() as db:
        default_warehouse_id = db.scalar(
            select(Warehouse.id).where(Warehouse.is_default.is_(True))
        )
        secondary = Warehouse(
            code="BATCH-AUDIT-SECONDARY",
            name="Batch audit secondary",
            is_default=False,
            is_active=True,
        )
        db.add(secondary)
        db.flush()
        adjust_warehouse_stock(
            db,
            warehouse_id=secondary.id,
            batch=db.get(MedicineBatch, batch["id"]),
            quantity_delta=Decimal("3"),
        )
        secondary_warehouse_id = secondary.id
        db.commit()

    actor_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    updated = client.patch(
        f"/api/v1/batches/{batch['id']}",
        json={"quantity_on_hand": "2"},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["quantity_on_hand"] == "2.000"

    with test_session() as db:
        stocks = db.scalars(
            select(WarehouseStock).where(
                WarehouseStock.batch_id == batch["id"]
            )
        ).all()
        transactions = db.scalars(
            select(StockTransaction).where(
                StockTransaction.reference_type == "batch_update",
                StockTransaction.reference_id == batch["id"],
            ).order_by(StockTransaction.id)
        ).all()
    assert sum((stock.quantity_on_hand for stock in stocks), Decimal("0")) == Decimal("2")
    assert next(stock.quantity_on_hand for stock in stocks if stock.warehouse_id == default_warehouse_id) == Decimal("0")
    assert next(stock.quantity_on_hand for stock in stocks if stock.warehouse_id == secondary_warehouse_id) == Decimal("2")
    assert len(transactions) == 2
    assert all(transaction.product_id == product["id"] for transaction in transactions)
    assert all(transaction.actor_user_id == actor_id for transaction in transactions)
    assert [transaction.quantity for transaction in transactions] == [Decimal("-20"), Decimal("-1")]
    assert [transaction.previous_quantity for transaction in transactions] == [Decimal("23"), Decimal("3")]
    assert [transaction.new_quantity for transaction in transactions] == [Decimal("3"), Decimal("2")]


def test_received_quantity_updates_batch_stock_and_cannot_overdraw(inventory_client):
    client, test_session = inventory_client
    _, batch = create_stock(client)

    increased = client.patch(
        f"/api/v1/batches/{batch['id']}",
        json={"quantity_received": "23"},
    )
    assert increased.status_code == 200, increased.text
    assert increased.json()["quantity_received"] == "23.000"
    assert increased.json()["quantity_on_hand"] == "23.000"
    with test_session() as db:
        received_movement = db.scalar(
            select(StockTransaction).where(
                StockTransaction.reference_type == "batch_received_update",
                StockTransaction.reference_id == batch["id"],
            )
        )
    assert received_movement is not None
    assert received_movement.quantity == Decimal("3")
    assert received_movement.previous_quantity == Decimal("20")
    assert received_movement.new_quantity == Decimal("23")

    adjusted = client.patch(
        f"/api/v1/batches/{batch['id']}",
        json={"quantity_on_hand": "2"},
    )
    assert adjusted.status_code == 200, adjusted.text
    rejected = client.patch(
        f"/api/v1/batches/{batch['id']}",
        json={"quantity_received": "0"},
    )
    assert rejected.status_code == 409
    current = client.get(f"/api/v1/batches/{batch['id']}")
    assert current.json()["quantity_received"] == "23.000"
    assert current.json()["quantity_on_hand"] == "2.000"

    stock_entry = client.post(
        "/api/v1/batches",
        json={
            "product_id": batch["product_id"],
            "batch_number": "MANUAL-RECEIPT-1",
            "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
            "quantity_received": "4",
            "purchase_price": "1",
            "selling_price": "2",
        },
    )
    assert stock_entry.status_code == 201, stock_entry.text
    assert stock_entry.json()["quantity_received"] == "4.000"
    assert stock_entry.json()["quantity_on_hand"] == "4.000"
    with test_session() as db:
        opening_movement = db.scalar(
            select(StockTransaction).where(
                StockTransaction.batch_id == stock_entry.json()["id"],
                StockTransaction.reference_type == "batch_creation",
            )
        )
    assert opening_movement is not None
    assert opening_movement.quantity == Decimal("4")
    assert opening_movement.previous_quantity == Decimal("0")
    assert opening_movement.new_quantity == Decimal("4")


def test_transfer_partial_receipt_keeps_stock_balanced(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    _, batch = create_stock(client)
    source_id = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]["id"]
    destination = client.post(
        "/api/v1/inventory/warehouses",
        json={"code": "SECONDARY", "name": "Secondary Warehouse"},
        headers=headers,
    )
    assert destination.status_code == 201, destination.text
    reader_headers = create_inventory_user(client, test_session, [])
    reader_id = client.get("/api/v1/auth/me", headers=reader_headers).json()["id"]
    access = client.put(
        f"/api/v1/inventory/warehouses/{source_id}/access/{reader_id}",
        json={"can_view": True, "can_manage": False},
        headers=headers,
    )
    assert access.status_code == 200, access.text
    assert [
        row["id"]
        for row in client.get(
            "/api/v1/inventory/warehouses", headers=reader_headers
        ).json()
    ] == [source_id, destination.json()["id"]]
    destination_stocks = client.get(
        f"/api/v1/inventory/stock?warehouse_id={destination.json()['id']}",
        headers=reader_headers,
    )
    assert destination_stocks.status_code == 200, destination_stocks.text
    assert destination_stocks.json() == []
    removed_access = client.delete(
        f"/api/v1/inventory/warehouses/{source_id}/access/{reader_id}",
        headers=headers,
    )
    assert removed_access.status_code == 204, removed_access.text
    assert [
        warehouse["id"]
        for warehouse in client.get(
            "/api/v1/inventory/warehouses", headers=reader_headers
        ).json()
    ] == [source_id, destination.json()["id"]]
    source_stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={source_id}", headers=headers
    ).json()[0]
    transfer = client.post(
        "/api/v1/inventory/transfers",
        json={
            "source_warehouse_id": source_id,
            "destination_warehouse_id": destination.json()["id"],
            "items": [
                {"warehouse_stock_id": source_stock["warehouse_stock_id"], "quantity": "8"}
            ],
        },
        headers=headers,
    )
    assert transfer.status_code == 201, transfer.text
    transfer_history = client.get(
        f"/api/v1/inventory/transfers?warehouse_id={source_id}", headers=headers
    )
    assert transfer_history.status_code == 200
    assert transfer_history.json()[0]["transfer_number"] == transfer.json()["transfer_number"]
    transfer_id = transfer.json()["id"]
    assert client.post(
        f"/api/v1/inventory/transfers/{transfer_id}/approve", headers=headers
    ).status_code == 200
    assert client.post(
        f"/api/v1/inventory/transfers/{transfer_id}/dispatch", headers=headers
    ).status_code == 200
    received = client.post(
        f"/api/v1/inventory/transfers/{transfer_id}/receipts",
        json={
            "items": [
                {
                    "transfer_item_id": transfer.json()["items"][0]["id"],
                    "quantity_received": "5",
                    "quantity_damaged": "1",
                    "quantity_missing": "0",
                }
            ]
        },
        headers=headers,
    )
    assert received.status_code == 201, received.text
    assert received.json()["status"] == "dispatched"
    assert Decimal(received.json()["items"][0]["quantity_in_transit"]) == Decimal("2")
    source_after = client.get(
        f"/api/v1/inventory/stock?warehouse_id={source_id}", headers=headers
    ).json()[0]
    destination_after = client.get(
        f"/api/v1/inventory/stock?warehouse_id={destination.json()['id']}",
        headers=headers,
    ).json()[0]
    assert source_after["quantity_on_hand"] == "12.000"
    assert destination_after["quantity_on_hand"] == "5.000"
    batch_after = client.get(f"/api/v1/batches/{batch['id']}").json()
    assert batch_after["quantity_on_hand"] == "17.000"
    assert Decimal(source_after["quantity_on_hand"]) + Decimal(
        destination_after["quantity_on_hand"]
    ) == Decimal(batch_after["quantity_on_hand"])
    completed = client.post(
        f"/api/v1/inventory/transfers/{transfer_id}/receipts",
        json={
            "items": [
                {
                    "transfer_item_id": transfer.json()["items"][0]["id"],
                    "quantity_received": "0",
                    "quantity_damaged": "0",
                    "quantity_missing": "2",
                }
            ]
        },
        headers=headers,
    )
    assert completed.status_code == 201, completed.text
    assert completed.json()["status"] == "received"
    assert Decimal(completed.json()["items"][0]["quantity_in_transit"]) == 0


def test_stock_location_assignment_and_move(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    create_stock(client)
    warehouse = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]
    rack = client.post(
        "/api/v1/inventory/racks",
        json={"warehouse_id": warehouse["id"], "code": "LOC-RACK"},
        headers=headers,
    )
    assert rack.status_code == 201, rack.text
    shelf = client.post(
        "/api/v1/inventory/shelves",
        json={
            "warehouse_id": warehouse["id"],
            "rack_id": rack.json()["id"],
            "code": "LOC-SHELF",
        },
        headers=headers,
    )
    assert shelf.status_code == 201, shelf.text

    assigned = client.post(
        "/api/v1/inventory/stock/locations",
        json={
            "warehouse_stock_id": stock["warehouse_stock_id"],
            "shelf_id": shelf.json()["id"],
            "quantity": "6",
        },
        headers=headers,
    )
    assert assigned.status_code == 201, assigned.text
    assert Decimal(assigned.json()["quantity"]) == Decimal("6")

    moved = client.post(
        f"/api/v1/inventory/stock/locations/{assigned.json()['id']}/move",
        json={"quantity": "2", "destination_shelf_id": None},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert Decimal(moved.json()["quantity_moved"]) == Decimal("2")

    locations = client.get(
        f"/api/v1/inventory/stock/locations?warehouse_id={warehouse['id']}",
        headers=headers,
    )
    assert locations.status_code == 200, locations.text
    by_shelf = {row["shelf_id"]: Decimal(row["quantity"]) for row in locations.json()}
    assert by_shelf[shelf.json()["id"]] == Decimal("4")
    assert by_shelf[None] == Decimal("16")


def test_inventory_permissions_and_audit_stale_snapshot(inventory_client):
    client, test_session = inventory_client
    no_permission = create_inventory_user(client, test_session, [])
    accessible = client.get("/api/v1/inventory/warehouses", headers=no_permission)
    assert accessible.status_code == 200

    headers = create_inventory_user(client, test_session, [])
    _, batch = create_stock(client)
    warehouse_id = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]["id"]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse_id}", headers=headers
    ).json()[0]
    audit = client.post(
        "/api/v1/inventory/audits",
        json={
            "warehouse_id": warehouse_id,
            "items": [
                {
                    "warehouse_stock_id": stock["warehouse_stock_id"],
                    "physical_quantity": "18",
                }
            ],
        },
        headers=headers,
    )
    assert audit.status_code == 201, audit.text
    audit_id = audit.json()["id"]
    assert client.post(
        f"/api/v1/inventory/audits/{audit_id}/submit", headers=headers
    ).status_code == 200
    changed = client.post(
        "/api/v1/billing/sales",
        json={"items": [{"batch_id": batch["id"], "quantity": "1"}]},
    )
    assert changed.status_code == 201, changed.text
    stale = client.post(
        f"/api/v1/inventory/audits/{audit_id}/approve", headers=headers
    )
    assert stale.status_code == 409
    assert "Stock changed after audit snapshot" in stale.json()["detail"]


def test_stock_audit_shelf_relationship_validation(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    create_stock(client)
    warehouse = client.get(
        "/api/v1/inventory/warehouses", headers=headers
    ).json()[0]
    warehouse_id = warehouse["id"]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse_id}",
        headers=headers,
    ).json()[0]

    def create_rack(target_warehouse_id, code, is_active=True):
        response = client.post(
            "/api/v1/inventory/racks",
            json={
                "warehouse_id": target_warehouse_id,
                "code": code,
                "is_active": is_active,
            },
            headers=headers,
        )
        assert response.status_code == 201, response.text
        return response.json()

    def create_shelf(target_warehouse_id, target_rack_id, code, is_active=True):
        response = client.post(
            "/api/v1/inventory/shelves",
            json={
                "warehouse_id": target_warehouse_id,
                "rack_id": target_rack_id,
                "code": code,
                "is_active": is_active,
            },
            headers=headers,
        )
        assert response.status_code == 201, response.text
        return response.json()

    rack_one = create_rack(warehouse_id, f"AUDIT-R1-{uuid4().hex[:6]}")
    rack_two = create_rack(warehouse_id, f"AUDIT-R2-{uuid4().hex[:6]}")
    inactive_rack = create_rack(
        warehouse_id, f"AUDIT-R3-{uuid4().hex[:6]}", is_active=False
    )
    shelf_one = create_shelf(
        warehouse_id, rack_one["id"], f"AUDIT-S1-{uuid4().hex[:6]}"
    )
    shelf_two = create_shelf(
        warehouse_id, rack_two["id"], f"AUDIT-S2-{uuid4().hex[:6]}"
    )
    inactive_shelf = create_shelf(
        warehouse_id,
        rack_one["id"],
        f"AUDIT-S3-{uuid4().hex[:6]}",
        is_active=False,
    )
    other_warehouse = client.post(
        "/api/v1/inventory/warehouses",
        json={"code": f"AUDIT-{uuid4().hex[:6]}", "name": "Audit test warehouse"},
        headers=headers,
    )
    assert other_warehouse.status_code == 201, other_warehouse.text
    other_rack = create_rack(other_warehouse.json()["id"], f"AUDIT-R4-{uuid4().hex[:6]}")
    other_shelf = create_shelf(
        other_warehouse.json()["id"],
        other_rack["id"],
        f"AUDIT-S4-{uuid4().hex[:6]}",
    )

    assigned = client.post(
        "/api/v1/inventory/stock/locations",
        json={
            "warehouse_stock_id": stock["warehouse_stock_id"],
            "shelf_id": shelf_one["id"],
            "quantity": "1",
        },
        headers=headers,
    )
    assert assigned.status_code == 201, assigned.text
    audit_item = {
        "warehouse_stock_id": stock["warehouse_stock_id"],
        "stock_location_id": assigned.json()["id"],
        "physical_quantity": "1",
    }

    def create_audit_payload(**scope):
        return {
            "warehouse_id": warehouse_id,
            **scope,
            "items": [audit_item],
        }

    valid = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(rack_id=rack_one["id"], shelf_id=shelf_one["id"]),
        headers=headers,
    )
    assert valid.status_code == 201, valid.text

    inactive_rack_audit = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(rack_id=inactive_rack["id"]),
        headers=headers,
    )
    assert inactive_rack_audit.status_code == 422

    wrong_rack = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(rack_id=rack_one["id"], shelf_id=shelf_two["id"]),
        headers=headers,
    )
    assert wrong_rack.status_code == 422

    wrong_warehouse = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(rack_id=rack_one["id"], shelf_id=other_shelf["id"]),
        headers=headers,
    )
    assert wrong_warehouse.status_code == 422

    with test_session() as db:
        nonexistent_shelf_id = (
            db.scalar(select(func.max(WarehouseShelf.id))) or 0
        ) + 1
    nonexistent = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(
            rack_id=rack_one["id"], shelf_id=nonexistent_shelf_id
        ),
        headers=headers,
    )
    assert nonexistent.status_code == 422

    inactive = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(
            rack_id=rack_one["id"], shelf_id=inactive_shelf["id"]
        ),
        headers=headers,
    )
    assert inactive.status_code == 422

    shelf_without_rack = client.post(
        "/api/v1/inventory/audits",
        json=create_audit_payload(shelf_id=shelf_one["id"]),
        headers=headers,
    )
    assert shelf_without_rack.status_code == 422

    unscoped_item = {
        "warehouse_stock_id": stock["warehouse_stock_id"],
        "physical_quantity": stock["quantity_on_hand"],
    }
    no_shelf = client.post(
        "/api/v1/inventory/audits",
        json={"warehouse_id": warehouse_id, "items": [unscoped_item]},
        headers=headers,
    )
    assert no_shelf.status_code == 201, no_shelf.text


def test_damage_alert_reorder_forecast_and_reports(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    product, batch = create_stock(client)
    warehouse = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]

    damage = client.post(
        "/api/v1/inventory/damaged-stock",
        json={
            "warehouse_id": warehouse["id"],
            "damage_date": date.today().isoformat(),
            "remarks": "Damaged during inspection",
            "items": [
                {
                    "warehouse_stock_id": stock["warehouse_stock_id"],
                    "quantity": "2",
                    "reason": "Packaging damaged",
                    "notes": "Outer carton was crushed",
                }
            ],
        },
        headers=headers,
    )
    assert damage.status_code == 201, damage.text
    assert damage.json()["remarks"] == "Damaged during inspection"
    assert damage.json()["items"][0]["notes"] == "Outer carton was crushed"
    assert client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]["quantity_on_hand"] == "20.000"
    approved = client.post(
        f"/api/v1/inventory/damaged-stock/{damage.json()['id']}/approve",
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "written_off"
    stock_after_approval = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]
    assert stock_after_approval["quantity_on_hand"] == "18.000"
    with test_session() as db:
        damage_transaction_count = db.scalar(
            select(func.count(StockTransaction.id)).where(
                StockTransaction.reference_type == "damage",
                StockTransaction.reference_id == damage.json()["id"],
            )
        )
    assert damage_transaction_count == 1
    repeated_approval = client.post(
        f"/api/v1/inventory/damaged-stock/{damage.json()['id']}/approve",
        headers=headers,
    )
    assert repeated_approval.status_code == 409
    assert client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]["quantity_on_hand"] == "18.000"

    setting = client.put(
        "/api/v1/inventory/expiry-alert-settings",
        json={"days_before_expiry": 365, "is_active": True},
        headers=headers,
    )
    assert setting.status_code == 200, setting.text
    refreshed = client.post(
        f"/api/v1/inventory/expiry-alerts/refresh?warehouse_id={warehouse['id']}",
        headers=headers,
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["created_alerts"] == 1
    assert len(
        client.get(
            f"/api/v1/inventory/expiry-alerts?warehouse_id={warehouse['id']}",
            headers=headers,
        ).json()
    ) == 1

    reorder = client.post(
        "/api/v1/inventory/reorder-settings",
        json={
            "warehouse_id": warehouse["id"],
            "product_id": product["id"],
            "maximum_stock": "25",
            "safety_stock": "3",
            "lead_time_days": 7,
        },
        headers=headers,
    )
    assert reorder.status_code == 201, reorder.text
    generated = client.post(
        f"/api/v1/inventory/reorder-suggestions/generate?warehouse_id={warehouse['id']}",
        headers=headers,
    )
    assert generated.status_code == 200, generated.text
    suggestions = client.get(
        f"/api/v1/inventory/reorder-suggestions?warehouse_id={warehouse['id']}",
        headers=headers,
    )
    assert suggestions.status_code == 200, suggestions.text
    assert Decimal(suggestions.json()[0]["suggested_quantity"]) == Decimal("7")
    forecast = client.post(
        f"/api/v1/inventory/forecasts/generate?warehouse_id={warehouse['id']}",
        headers=headers,
    )
    assert forecast.status_code == 200, forecast.text
    dashboard = client.get(
        f"/api/v1/inventory/dashboard?warehouse_id={warehouse['id']}",
        headers=headers,
    )
    assert dashboard.status_code == 200, dashboard.text
    assert Decimal(dashboard.json()["total_stock_quantity"]) == Decimal("18")
    assert Decimal(dashboard.json()["damaged_stock_value"]) == Decimal("20")
    assert client.get(
        f"/api/v1/inventory/stock/export.csv?warehouse_id={warehouse['id']}",
        headers=headers,
    ).headers["content-type"].startswith("text/csv")
    assert client.get(
        f"/api/v1/inventory/stock/print.pdf?warehouse_id={warehouse['id']}",
        headers=headers,
    ).headers["content-type"] == "application/pdf"


def test_damaged_stock_rejects_wrong_warehouse_and_zero_available_stock(
    inventory_client,
):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    _, batch = create_stock(client)
    warehouse = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]
    other_warehouse = client.post(
        "/api/v1/inventory/warehouses",
        json={"code": "DAMAGE-OTHER", "name": "Damage Other Warehouse"},
        headers=headers,
    )
    assert other_warehouse.status_code == 201, other_warehouse.text

    wrong_warehouse = client.post(
        "/api/v1/inventory/damaged-stock",
        json={
            "warehouse_id": other_warehouse.json()["id"],
            "items": [
                {
                    "warehouse_stock_id": stock["warehouse_stock_id"],
                    "quantity": "1",
                    "reason": "Wrong warehouse",
                }
            ],
        },
        headers=headers,
    )
    assert wrong_warehouse.status_code == 422

    zero_batch = client.patch(
        f"/api/v1/batches/{batch['id']}",
        json={"quantity_on_hand": "0"},
    )
    assert zero_batch.status_code == 200, zero_batch.text
    insufficient = client.post(
        "/api/v1/inventory/damaged-stock",
        json={
            "warehouse_id": warehouse["id"],
            "items": [
                {
                    "warehouse_stock_id": stock["warehouse_stock_id"],
                    "quantity": "1",
                    "reason": "No stock available",
                }
            ],
        },
        headers=headers,
    )
    assert insufficient.status_code == 409
    assert insufficient.json()["detail"] == "Damaged quantity exceeds available stock."
    assert client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]["available_quantity"] == "0.000"


def test_damaged_stock_rejects_stock_with_mismatched_batch_product(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    _, _batch = create_stock(client)
    category = client.post("/api/v1/categories", json={"name": "Other damage product"})
    assert category.status_code == 201, category.text
    other_product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "sku": "DAMAGE-OTHER-001",
            "name": "Other damage product",
        },
    )
    assert other_product.status_code == 201, other_product.text
    warehouse = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}", headers=headers
    ).json()[0]
    with test_session() as db:
        warehouse_stock = db.get(WarehouseStock, stock["warehouse_stock_id"])
        warehouse_stock.product_id = other_product.json()["id"]
        db.commit()

    response = client.post(
        "/api/v1/inventory/damaged-stock",
        json={
            "warehouse_id": warehouse["id"],
            "items": [
                {
                    "warehouse_stock_id": stock["warehouse_stock_id"],
                    "quantity": "1",
                    "reason": "Inconsistent stock identity",
                }
            ],
        },
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Warehouse stock product does not match its batch."


def test_expired_supplier_return_is_approved_and_dispatched(inventory_client):
    client, test_session = inventory_client
    headers = create_inventory_user(client, test_session, [])
    category = client.post("/api/v1/categories", json={"name": "Expired stock"})
    unit = client.post("/api/v1/units", json={"name": "box"})
    assert unit.status_code == 201, unit.text
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": "EXP-001",
            "name": "Expired test product",
        },
    )
    batch = client.post(
        "/api/v1/batches",
        json={
            "product_id": product.json()["id"],
            "batch_number": "EXP-BATCH",
            "expiry_date": (date.today() - timedelta(days=1)).isoformat(),
            "quantity_received": "4",
            "quantity_on_hand": "4",
            "purchase_price": "5",
            "selling_price": "8",
        },
    )
    supplier = client.post("/api/v1/suppliers", json={"name": "Expired supplier"})
    assert batch.status_code == 201, batch.text
    assert supplier.status_code == 201, supplier.text
    warehouse = client.get("/api/v1/inventory/warehouses", headers=headers).json()[0]
    stock = client.get(
        f"/api/v1/inventory/stock?warehouse_id={warehouse['id']}&include_expired=true",
        headers=headers,
    ).json()[0]
    returned = client.post(
        "/api/v1/inventory/supplier-returns",
        json={
            "supplier_id": supplier.json()["id"],
            "warehouse_id": warehouse["id"],
            "reason": "Expired batch",
            "items": [
                {"warehouse_stock_id": stock["warehouse_stock_id"], "quantity": "4"}
            ],
        },
        headers=headers,
    )
    assert returned.status_code == 201, returned.text
    return_id = returned.json()["id"]
    approved = client.post(
        f"/api/v1/inventory/supplier-returns/{return_id}/approve",
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    dispatched = client.post(
        f"/api/v1/inventory/supplier-returns/{return_id}/dispatch",
        headers=headers,
    )
    assert dispatched.status_code == 200, dispatched.text
    assert dispatched.json()["status"] == "dispatched"
    completed = client.post(
        f"/api/v1/inventory/supplier-returns/{return_id}/complete",
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"
    assert client.get(
        f"/api/v1/batches/{batch.json()['id']}"
    ).json()["quantity_on_hand"] == "0.000"


def test_public_inventory_mode_is_loopback_read_only(inventory_client, monkeypatch):
    client, _ = inventory_client
    monkeypatch.setattr(settings, "inventory_public_dev_mode", True)
    monkeypatch.setattr(settings, "inventory_public_dev_write_mode", False)
    monkeypatch.setattr(settings, "app_env", "development")

    assert client.get("/api/v1/inventory/warehouses").status_code == 401
    assert client.get("/api/v1/inventory/transfers").status_code == 401
    assert client.post(
        "/api/v1/inventory/warehouses",
        json={"code": "PUBLIC", "name": "Public write"},
    ).status_code == 401

    def request(method, path, host="127.0.0.1", headers=()):
        return Request({
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "query_string": b"",
            "headers": headers,
            "client": (host, 8000),
            "server": ("testserver", 80),
        })

    assert _is_public_inventory_read(
        request("GET", "/api/v1/inventory/stock"), "inventory.view", None
    )
    assert _is_public_inventory_read(
        request("GET", "/api/v1/inventory/warehouses"),
        "inventory.warehouse.view",
        None,
    )
    assert _is_public_inventory_read(
        request("GET", "/api/v1/inventory/warehouses/1/access"),
        "inventory.access.manage",
        None,
    )
    assert not _is_public_inventory_read(
        request("GET", "/api/v1/inventory/stock", "198.51.100.10"),
        "inventory.view",
        None,
    )
    assert not _is_public_inventory_read(
        request("POST", "/api/v1/inventory/stock"), "inventory.view", None
    )
    assert not _is_public_inventory_read(
        request("GET", "/api/v1/products"), "inventory.view", None
    )
    assert not _is_public_inventory_read(
        request("GET", "/api/v1/inventory/stock", headers=[(b"authorization", b"Basic xyz")]),
        "inventory.view",
        None,
    )
    monkeypatch.setattr(settings, "app_env", "production")
    assert client.get("/api/v1/inventory/warehouses").status_code == 401


def test_public_inventory_write_methods_are_limited_to_local_development(
    inventory_client, monkeypatch
):
    client, _ = inventory_client
    monkeypatch.setattr(settings, "inventory_public_dev_mode", True)
    monkeypatch.setattr(settings, "inventory_public_dev_write_mode", True)
    monkeypatch.setattr(settings, "app_env", "development")

    def request(method, host="127.0.0.1"):
        return Request({
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": "/api/v1/inventory/test",
            "query_string": b"",
            "headers": [],
            "client": (host, 8000),
            "server": ("testserver", 80),
        })

    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert _is_public_inventory_write(
            request(method), "inventory.manage", None
        )
    assert not _is_public_inventory_write(
        request("POST", "198.51.100.10"), "inventory.manage", None
    )
    monkeypatch.setattr(settings, "app_env", "production")
    assert not _is_public_inventory_write(
        request("POST"), "inventory.manage", None
    )


def test_inventory_development_settings_load_from_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DATABASE_URL=sqlite://\n"
        "INVENTORY_PUBLIC_DEV_MODE=true\n"
        "INVENTORY_PUBLIC_DEV_WRITE_MODE=true\n",
        encoding="utf-8",
    )

    loaded = Settings(_env_file=env_file)

    assert loaded.inventory_public_dev_mode is True
    assert loaded.inventory_public_dev_write_mode is True


def test_public_inventory_development_mode_still_requires_authentication(
    inventory_client, monkeypatch
):
    client, test_session = inventory_client
    monkeypatch.setattr(settings, "inventory_public_dev_mode", True)
    monkeypatch.setattr(settings, "inventory_public_dev_write_mode", True)
    monkeypatch.setattr(settings, "app_env", "development")
    assert client.get("/api/v1/inventory/warehouses").status_code == 401
    assert client.get("/api/v1/inventory/stock", params={"warehouse_id": 1}).status_code == 401
    assert client.post(
        "/api/v1/inventory/audits",
        json={"warehouse_id": 1, "items": []},
    ).status_code == 401

    with test_session() as db:
        assert db.scalar(select(User.id).where(User.username == "inventory-development")) is None
        assert db.scalar(select(StockAudit.id)) is None


def test_production_ignores_inventory_development_flags(
    inventory_client, monkeypatch
):
    client, test_session = inventory_client
    monkeypatch.setattr(settings, "inventory_public_dev_mode", True)
    monkeypatch.setattr(settings, "inventory_public_dev_write_mode", True)
    monkeypatch.setattr(settings, "app_env", "production")

    paths = [
        (
            "post",
            "/api/v1/inventory/audits",
            {
                "json": {
                    "warehouse_id": 1,
                    "items": [
                        {"warehouse_stock_id": 1, "physical_quantity": 1}
                    ],
                }
            },
        ),
        ("get", "/api/v1/inventory/audits", {"params": {"warehouse_id": 1}}),
        ("get", "/api/v1/inventory/audits/1", {}),
        ("post", "/api/v1/inventory/audits/1/submit", {}),
        ("post", "/api/v1/inventory/audits/1/approve", {}),
        ("post", "/api/v1/inventory/audits/1/cancel", {}),
    ]

    for method, path, kwargs in paths:
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, response.text

    with test_session() as db:
        assert db.scalar(select(StockAudit.id)) is None
