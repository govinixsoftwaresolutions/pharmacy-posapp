# Govinix Pharmacy Backend

## Product catalogue, tax, barcode and POS

The existing FastAPI catalog, medicine batches, purchase workflow, and sales
tables are extended by the product-management module. It adds configurable GST
and HSN masters, category/manufacturer/brand/generic/unit dropdown endpoints,
optional product barcode and image storage, and a Decimal-based billing API.
Completed billing sales persist the tax percentages and amounts on each sale
item, so later master-rate changes do not change invoice history. Barcode
generation uses Code 128 for internal identifiers; EAN-13 values are only
accepted when their check digit is valid.

Apply the schema migration before starting the updated backend:

```powershell
python -m alembic upgrade head
uvicorn app.main:app --reload
```

The migration extends the existing `products`, `sales`, and `sale_items`
tables and adds HSN/GST, product image/barcode, and sale-tax snapshot tables.
Existing `medicine_batches` remain the source of batch number, expiry, cost,
price, and stock. Uploaded images and optimized thumbnails are stored under
`MEDIA_DIRECTORY` (default `media`); the database stores relative media paths.

Important endpoints are documented in Swagger at `/docs`. In addition to
existing catalog and purchasing routes:

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/api/v1/hsn` | List and create HSN classifications |
| PATCH | `/api/v1/hsn/{hsn_id}` | Update or activate/deactivate HSN |
| GET/POST | `/api/v1/gst-rates` | List and configure tax rates |
| PATCH | `/api/v1/gst-rates/{rate_id}` | Update or activate/deactivate a tax rate |
| GET/POST | `/api/v1/categories`, `/api/v1/manufacturers`, `/api/v1/brands`, `/api/v1/generic-names`, `/api/v1/units` | Searchable master data sources |
| POST/GET | `/api/v1/products/{product_id}/image` | Upload or serve product image (GET also supports `?thumbnail=true`) |
| DELETE | `/api/v1/products/{product_id}/image` | Remove a product image |
| POST | `/api/v1/barcodes/generate` | Assign a unique Code 128 or validated EAN-13 |
| POST | `/api/v1/barcodes/validate` | Validate a barcode and EAN-13 check digit |
| GET | `/api/v1/barcodes/{barcode}` | Resolve product and batch inventory by barcode |
| GET | `/api/v1/barcodes/{barcode}/image` | Download barcode PNG |
| GET | `/api/v1/barcodes/{barcode}/print` | Printable PDF label; accepts label dimensions and optional batch |
| POST | `/api/v1/billing/calculate` | Calculate item/bill discounts, FEFO batch allocation, and inclusive/exclusive GST |
| POST | `/api/v1/billing/sales` | Complete sale with locked stock deduction, payment transactions, and tax snapshots |
| GET | `/api/v1/billing/sales/{sale_id}` | Retrieve a saved invoice without creating a sale |
| POST | `/api/v1/billing/sales/{sale_id}/cancel` | Cancel a sale, preserving history and restoring unreturned units |
| GET | `/api/v1/billing/products/{product_id}/batches` | List FEFO batches with availability and expiry filters |
| GET | `/api/v1/purchase-orders/import/template` | Download the Excel import template |
| POST | `/api/v1/purchase-orders/import/preview` | Validate a `.xlsx`, `.xls`, or `.csv` without saving |
| POST | `/api/v1/purchase-orders/import/confirm` | Revalidate, import, and receive the purchase order |

## Authentication and token renewal

`POST /api/v1/auth/login` retains its existing bearer-token JSON response and
also sets a `refresh_token` HttpOnly cookie. Access tokens default to 30 minutes;
the frontend API client exchanges an expired access token through
`POST /api/v1/auth/refresh` and retries that request once. Refresh tokens rotate
on use, are stored as hashes in `auth_sessions`, and are revoked by
`POST /api/v1/auth/logout`. Access tokens issued by these endpoints are tied to
their refresh session, so rotation and logout invalidate their existing access
tokens as well. Refresh sessions have no idle or server-side expiration and stay
valid until explicitly revoked or the account is disabled. The refresh cookie is
persistent across browser restarts; the frontend restores the user through
`GET /api/v1/auth/me` and provides an explicit Logout action that revokes the
refresh session.

Refresh cookies use `SameSite=Lax` and are Secure by default in production. Set
`REFRESH_TOKEN_COOKIE_SECURE` explicitly when the deployment needs a different
HTTPS-cookie setting. CORS must include the exact frontend origin and allow
credentials. Apply the auth-session migration with
`python -m alembic upgrade head`. Existing clients may continue sending bearer
access tokens as before. Requests already accepted by the API are not canceled
or replayed if their processing takes longer than the access-token lifetime.

## Warehouse and inventory management

The inventory API is backend-only and requires bearer-token authentication plus
the corresponding `inventory.view`, `inventory.manage`, `inventory.approve`, or
`inventory.access.manage` role permission. Users require an explicit
warehouse-level access grant; the `inventory.access.manage` permission bypasses
warehouse assignments for administrators. The migration creates the
`MAIN` warehouse and backfills each existing batch's current quantity into it;
the legacy batch quantity remains the aggregate across warehouses.

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/api/v1/inventory/warehouses` | List or create warehouses |
| GET/PATCH | `/api/v1/inventory/warehouses/{warehouse_id}` | Read or update a warehouse |
| GET/PUT/DELETE | `/api/v1/inventory/warehouses/{warehouse_id}/access/{user_id}` | Grant/update or revoke warehouse access |
| GET/POST/PATCH | `/api/v1/inventory/racks`, `/api/v1/inventory/shelves` | Manage warehouse racks and shelves |
| GET | `/api/v1/inventory/stock` | Filter stock by warehouse, product, or text |
| GET/POST | `/api/v1/inventory/stock/locations` | List stock locations or assign unlocated stock to a shelf |
| POST | `/api/v1/inventory/stock/locations/{location_id}/move` | Move quantities between a shelf and unassigned stock |
| GET/POST | `/api/v1/inventory/transfers` | List or create inter-warehouse transfers |
| POST | `/api/v1/inventory/transfers/{transfer_id}/approve`, `/dispatch`, `/receipts` | Approve, dispatch, and record partial receipts |
| GET/POST | `/api/v1/inventory/audits` | List or create stock audit snapshots |
| POST | `/api/v1/inventory/audits/{audit_id}/submit`, `/approve`, `/cancel` | Submit, approve, or cancel audits; approval rejects stale snapshots |
| GET/POST | `/api/v1/inventory/damaged-stock` | List or record damaged stock |
| POST | `/api/v1/inventory/damaged-stock/{damage_id}/approve`, `/reject` | Approve write-off or reject a damage report |
| POST/GET | `/api/v1/inventory/damaged-stock/items/{item_id}/image` | Upload or retrieve a validated damage image (maximum 5 MB) |
| GET/POST | `/api/v1/inventory/supplier-returns` | List or initiate expired-stock supplier returns |
| POST | `/api/v1/inventory/supplier-returns/{return_id}/approve`, `/dispatch`, `/complete` | Approve, dispatch, and complete returns |
| GET/PUT | `/api/v1/inventory/expiry-alert-settings` | Configure expiry-alert windows |
| POST/GET | `/api/v1/inventory/expiry-alerts/refresh`, `/expiry-alerts` | Generate and view daily expiry alerts |
| GET/POST/PATCH | `/api/v1/inventory/reorder-settings` | Configure warehouse/product reorder rules |
| POST/GET/PATCH | `/api/v1/inventory/reorder-suggestions/generate`, `/reorder-suggestions` | Generate, review, and update saved reorder suggestions |
| POST/GET | `/api/v1/inventory/forecasts/generate`, `/forecasts` | Persist and retrieve rule-based demand forecasts |
| GET | `/api/v1/inventory/dashboard` | Inventory totals, expiry, damage, transfer, audit, and movement indicators |
| GET | `/api/v1/inventory/stock/export.csv`, `/stock/print.pdf` | Export or print a warehouse stock report |

Transfers reserve stock on approval, remove it from the source at dispatch,
and add only the good quantities received at the destination. Receipts may be
split across multiple API calls and must account for each dispatched unit as
received, damaged, or missing. Audit approvals compare the saved quantity
snapshot with current stock before posting any adjustments. Forecasts use a
30-day moving-average demand estimate and are persisted with their method and
metrics; they are deterministic, not machine-learning confidence claims.

The migration adds inventory permissions to roles already holding
`system.identity.manage`. When bootstrapping the first administrator, the
existing `scripts/bootstrap_hrms_admin.py` command now also grants inventory
permissions. For an existing role, permissions can be granted explicitly after
migration, for example:

```powershell
python -m scripts.grant_role_permissions --role system_admin `
  --permission inventory.view --permission inventory.manage `
  --permission inventory.approve --permission inventory.access.manage
```

User and role administration uses `system.identity.view` for reads and
`system.identity.manage` for create, update, and delete operations. These are
the two registered identity permissions; the API does not expose a separate
permission-assignment endpoint or per-action identity permission codes. Grant
them only to a role intended to administer users and roles:

```powershell
python -m scripts.grant_role_permissions --role system_admin `
  --permission system.identity.view --permission system.identity.manage
```

The migration seeds configurable GST rates at 0%, 5%, 12%, 18% and 28%.
Administrators can add, edit or deactivate rates and create HSN classifications
without changing application code. HSN selection resolves the current GST
rate; invoice tax snapshots preserve the rate used at sale time.
The billing API uses `Decimal`, validates client price overrides against the
configured batch selling price, applies line and proportional bill discounts
before tax, rejects expired/insufficient batches, supports interstate IGST,
and returns a separate round-off amount. Product-only billing lines allocate
across available batches in FEFO order. Checkout accepts multiple payment
transactions and an optional `Idempotency-Key` header; repeating the same key
and request returns the saved invoice. The React POS calls the calculation API
and the sale endpoint rather than maintaining a second calculation rule.

The import preview and confirmation endpoints accept multipart form fields
`file`, `supplier_id`, and ISO-formatted `purchase_date`. Confirmation also
accepts `invoice_number`, `tax_amount`, and `notes`; submitting an invoice
number replaces its existing draft purchase order for that supplier. Confirmed
imports use the existing receive workflow to create or increment compatible
batches and record stock transactions. Uploads are limited to 10 MB.

The React interface is in `frontend`. Start it separately with:

```powershell
cd frontend
npm install
npm run dev
```

Set `VITE_API_BASE` if the API is not at `http://127.0.0.1:8000/api/v1`.
Product and tax-master pages use dynamic GET APIs; the POS supports keyboard
barcode input, batch selection, discounts, tax mode, amount received, and
server-validated checkout.

## Company profile and invoice printing

Apply the company profile migration with `python -m alembic upgrade head`.
The single profile is stored in PostgreSQL; logo files (up to 5 MB, PNG/JPG/
JPEG/WEBP) are validated and stored under `MEDIA_DIRECTORY`, with their
relative paths persisted in the profile row. Use the Company profile page in
the React frontend to maintain business details, licenses, invoice footer,
terms, invoice prefix, and the default print format. A completed POS sale can
be printed in A4, A5, 80 mm, or 58 mm layouts; the print view uses the saved
company details and logo. The profile endpoints are `GET`, `POST`, `PUT`, and
`PATCH /api/v1/company-profile`, plus `POST /api/v1/company-profile/logo` and
`DELETE /api/v1/company-profile/logo`. A missing profile is returned as `null` from
GET, and duplicate creation returns HTTP 409.

Sales created through `/api/v1/sales` or `/api/v1/billing/sales` accept
`payment_mode` (`CASH`, `UPI`, `CARD`, `BANK_TRANSFER`, or `CREDIT`) and
either `paid_amount` or the legacy `amount_paid` field. The total is calculated
from the sale items; an optional `total_amount` is checked against that
calculation. Responses include the stored payment mode, paid and outstanding
amounts, and `payment_status` (`PAID`, `PARTIAL`, or `UNPAID`) in create,
history, and invoice responses. Positive amounts received are stored as records
in the existing `payments` table. CREDIT sales must have zero received amount.
An overpayment is retained as `change_due`, consistent with the existing
cash-change behavior. Supplying the same `sale_number` on a retry prevents a
second sale/payment record through the existing unique sale-number constraint.

The inventory endpoints above use RBAC and warehouse-level access checks.
Existing catalog, master-data, and POS endpoints do not uniformly enforce
authentication/authorization or tenant isolation. Consequently, access controls
for management and tenant boundaries outside the inventory module are not
enforced by this update; deploy the API only in a trusted network until those
cross-cutting controls are applied consistently.

## POS bill operations

The POS supports customer-linked sales, credit sales (a customer is required
and the received amount is zero), doctor and prescription details, and customer
purchase history. Doctor and prescription values are stored on each sale and
printed on the invoice. Completed invoices can be reprinted from sales history.
Sales returns accept per-item quantities and an optional restock choice; the
API rejects quantities above the remaining sold quantity. Completed sales can
be cancelled with a required reason. Cancellation marks the sale voided,
records its reason and timestamp, records stock-restoration transactions, and
restores only quantities not already returned. Existing payment records are
preserved; when an invoice has payments its refund status is set to `pending`,
but cancellation does not issue a refund. Returns likewise record their value
but do not initiate a payment refund; settle that amount separately.

The inventory module enforces its own permissions, but the broader application
still does not apply authentication consistently. Cancellation permissions,
administrator-only access to `include_expired` batch listings, and authenticated
employee attribution therefore cannot be enforced on these older POS routes.
Do not expose these APIs outside a trusted network until those controls exist.

Held bills are saved in the current browser's local storage and can be recalled
from that browser. They are not shared across browsers or workstations.

POS keyboard shortcuts work while focus is in any input:

| Key | Action |
|---|---|
| F1 | Start a new bill |
| F2 | Focus medicine search |
| F3 | Focus customer search |
| F4 | Hold current bill |
| F5 | Recall a held bill |
| F6 | Focus payment entry |
| F7 | Focus bill discount |
| F8 | Save bill |
| F9 | Print current invoice or open invoice history |
| F10 | Cancel a completed invoice with a reason |
| F11 | Open sales return |
| Esc | Close the active popup |

These shortcuts only handle function keys; ordinary character input is not
intercepted.

## AI intelligence module

The deterministic AI endpoints are implemented in `app/ai`, `app/services/ai`,
and `app/api/v1/ai.py`. They query the existing SQLAlchemy models; no duplicate
business tables, migrations, external LLM calls, or new Python dependencies are
used. The endpoints are included in FastAPI's OpenAPI document and Swagger UI
at `/docs`.

### Analytics methods

- **Stock and sales forecasts:** completed sale quantities are aggregated by
  product and date for the configured history window. Restocked sales returns
  are subtracted. Products with fewer than the configured number of active
  sales days return `insufficient_data`, not a fabricated forecast. A 28-day
  moving average is used for shorter/sparser series; a simple exponential
  smoothing estimate is blended with it for longer, denser series. Product
  demand growth compares recent and prior 14-day averages with a 10% threshold.
  Stock-out dates assume the estimated daily demand remains constant.
  Confidence is a heuristic based on demand variability and active sales days,
  not a calibrated probability. Month-of-year seasonality is reported only when
  at least 18 of the trailing 24 calendar months have recorded sales. Available
  stock excludes expired/today-expiring batches.
- **Expiry risk:** batch expiry dates are compared with the current date. A
  batch expiring today is treated as expired, consistent with the sales API.
  At-risk stock value uses the batch's recorded purchase price. This analysis
  never changes inventory or recommends selling expired stock.
- **Purchase suggestions:** reorder quantity is
  `max(0, daily demand * (target coverage days + safety days) - usable stock -
  draft purchase quantity)`, increased when the product's configured reorder
  level is higher. Supplier suggestions are based on the most recent received
  purchase for that product. Draft orders are only counted as pending; no order
  is created and each suggestion has `approval_required: true`.
- **Slow movement:** products with stock and zero sales in the observation
  window are non-moving/dead stock; products sold on few days are slow-moving.
  Stock value uses batch purchase costs; potential expiry loss uses stock in
  batches expiring within 90 days (including expired batches).
- **Business assistant:** question routing uses deterministic keyword
  interpretation and the same SQL/Python services. Sales totals are
  deterministic sums of `sales.total_amount` for completed sales. These are
  stored gross sale totals (not net of sales returns). Unsupported questions
  get a bounded description of supported topics. No LLM is configured or
  required, and no generated SQL is executed.

### Endpoints

All paths are under `/api/v1/ai`:

| Method | Path | Purpose |
|---|---|---|
| GET | `/dashboard` | Stock, expiry, recommendation, and completed-sales summary |
| GET | `/stock-forecast` | Product stock forecasts |
| GET | `/expiry-risk` | Batch expiry status and value |
| GET | `/purchase-recommendations` | User-approved reorder suggestions |
| GET | `/sales-forecast` | Product forecasts and monthly unit-sales trend |
| GET | `/slow-moving` | Movement and stock-holding risk |
| POST | `/business-assistant` | Deterministic business question response |

List endpoints accept `offset` (default `0`, minimum `0`), `limit` (default
`50`, maximum `100`), and a positive `product_id` filter where applicable.
`/expiry-risk` also accepts `risk=expired|high|medium|low|none`.
The assistant body is `{"question": "Which medicines are low in stock?"}`.
Forecast output contains `status`, forecast horizons, stockout estimate, trend,
confidence, and method; all sales forecasts are in units, not revenue.

Paginated list responses use `{items, total, offset, limit}`. Expiry risk wraps
that page with a `summary`; sales forecast wraps it as `page` alongside a
12-month quantity trend (`growth_percent`) and per-product seasonality fields.
The assistant returns `{question, intent, answer, data}`. Its low-stock and
stock-out lists include a match count and a truncation flag when more than 20
products match. Swagger's generated OpenAPI schema contains the complete
Pydantic field definitions for every endpoint.

### Configuration

The following optional environment variables tune deterministic thresholds:

| Variable | Default | Description |
|---|---:|---|
| `AI_HISTORY_DAYS` | `90` | Historical observation window |
| `AI_MIN_ACTIVE_SALES_DAYS` | `3` | Minimum distinct selling days before forecasting |
| `AI_SAFETY_STOCK_DAYS` | `7` | Additional reorder buffer |
| `AI_TARGET_COVERAGE_DAYS` | `30` | Target stock coverage |
| `AI_SLOW_MOVING_DAYS` | `90` | Minimum observation window for non-movers |
| `AI_SLOW_SALES_DAYS` | `5` | Maximum selling days for slow-moving classification |

Install the project's existing dependencies and start the backend with:

```powershell
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The AI module adds no dependencies.

### Security and data boundaries

The inspected backend has no authentication dependency, token-validation
implementation, tenant identifier/relationship, or role authorization on its
existing routers. The AI routes follow that existing single-database API
pattern and do not claim tenant isolation or authenticated access. Consequently,
these endpoints must only be exposed inside the same trusted environment as the
current backend until authentication, role checks, and tenant data ownership
are implemented across the application. This module does not accept tenant IDs
from clients or execute arbitrary SQL. AI request audit logs record endpoint,
method, and client address; assistant logs also record the interpreted intent.
They do not record the question or returned business data.

### Tests and API documentation

Run the backend tests with:

```powershell
python -m pytest -q
```

Run the server using the project's existing startup process, then open
`http://127.0.0.1:8000/docs`. No Alembic migration is required because the
module uses existing tables and adds no schema.
