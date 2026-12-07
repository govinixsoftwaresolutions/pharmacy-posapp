import { useEffect, useState } from "react";
import { api } from "./api.js";

const money = (value) => Number(value || 0).toFixed(2);

function unpaidBalance(invoice) {
  const total = Number(invoice?.total_amount);
  const paid = Number(invoice?.amount_paid ?? invoice?.paid_amount ?? 0);
  if (Number.isFinite(total) && Number.isFinite(paid)) {
    return Math.max(total - paid, 0);
  }
  const unpaid = Number(invoice?.unpaid_balance ?? invoice?.balance_amount);
  return Number.isFinite(unpaid) ? Math.max(unpaid, 0) : 0;
}

function roundMoney(value) {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

export default function LoyaltyRedemptionForm({ warehouseId }) {
  const [mobileNumber, setMobileNumber] = useState("");
  const [customer, setCustomer] = useState(null);
  const [customerLoading, setCustomerLoading] = useState(false);
  const [saleId, setSaleId] = useState("");
  const [invoice, setInvoice] = useState(null);
  const [invoiceLoading, setInvoiceLoading] = useState(false);
  const [invoiceSettings, setInvoiceSettings] = useState(null);
  const [invoiceSettingsLoading, setInvoiceSettingsLoading] = useState(false);
  const [invoiceSettingsError, setInvoiceSettingsError] = useState(false);
  const [points, setPoints] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    setMobileNumber("");
    setCustomer(null);
    setSaleId("");
    setInvoice(null);
    setInvoiceSettings(null);
    setInvoiceSettingsError(false);
    setPoints("");
    setDescription("");
    setError("");
    setNotice("");
  }, [warehouseId]);

  async function findCustomer(event) {
    event.preventDefault();
    if (!mobileNumber.trim() || customerLoading) return;
    setCustomerLoading(true);
    setError("");
    setNotice("");
    setCustomer(null);
    setInvoice(null);
    setInvoiceSettings(null);
    setInvoiceSettingsError(false);
    setPoints("");
    try {
      const params = new URLSearchParams({ mobile_number: mobileNumber.trim() });
      if (warehouseId != null) params.set("warehouse_id", String(warehouseId));
      const result = await api(`/loyalty/customers/lookup?${params.toString()}`);
      setCustomer({
        customer_id: result.customer_id,
        customer_name: result.customer_name,
        mobile_number: result.mobile_number,
        points_balance: Number(result.points_balance ?? 0),
        transactions: result.transactions ?? [],
      });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setCustomerLoading(false);
    }
  }

  async function loadInvoice(event) {
    event.preventDefault();
    const parsedSaleId = Number(saleId);
    if (!Number.isSafeInteger(parsedSaleId) || parsedSaleId <= 0) {
      setError("Enter a valid numeric invoice ID (sale_id).");
      return;
    }
    if (!customer) {
      setError("Find a customer before loading an invoice.");
      return;
    }
    setInvoiceLoading(true);
    setError("");
    setNotice("");
    setInvoice(null);
    setInvoiceSettings(null);
    setInvoiceSettingsError(false);
    setInvoiceSettingsLoading(true);
    setPoints("");
    try {
      const result = await api(`/billing/sales/${parsedSaleId}`);
      if (result.id !== parsedSaleId) {
        throw new Error("The invoice response does not match the requested sale_id.");
      }
      setInvoice(result);
      const settingsQuery = new URLSearchParams({
        warehouse_id: String(result.warehouse_id),
      });
      try {
        setInvoiceSettings(
          await api(`/loyalty/settings?${settingsQuery.toString()}`),
        );
      } catch (settingsError) {
        setInvoiceSettingsError(true);
        throw settingsError;
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setInvoiceLoading(false);
      setInvoiceSettingsLoading(false);
    }
  }

  const balance = unpaidBalance(invoice);
  const redemptionValue = Number(invoiceSettings?.redemption_value ?? 0);
  const pointsToRedeem = Number(points);
  const discountAmount = Number.isInteger(pointsToRedeem) && pointsToRedeem > 0
    ? roundMoney(pointsToRedeem * redemptionValue)
    : 0;
  const remainingBalance = balance - discountAmount;
  const customerMatchesInvoice = Boolean(
    customer && invoice?.customer_id === customer.customer_id,
  );
  const invoiceStatusIsValid = invoice?.status === "completed";
  const invoiceHasBalance = balance > 0;
  const validInvoice = Boolean(
    invoice
    && invoiceStatusIsValid
    && invoiceHasBalance
    && customerMatchesInvoice
    && invoiceSettings?.is_enabled,
  );
  const canRedeem = Boolean(
    validInvoice
    && Number.isInteger(pointsToRedeem)
    && pointsToRedeem > 0
    && pointsToRedeem <= (customer?.points_balance ?? 0)
    && discountAmount <= balance,
  );

  async function redeemPoints(event) {
    event.preventDefault();
    if (!canRedeem || !invoice || !customer || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/loyalty/redeem", {
        method: "POST",
        body: JSON.stringify({
          sale_id: invoice.id,
          customer_id: customer.customer_id,
          warehouse_id: invoice.warehouse_id,
          points: pointsToRedeem,
          description: description.trim() || null,
        }),
      });
      const updatedPoints = Number(
        result.available_points ?? result.points_balance ?? 0,
      );
      setCustomer((current) => current && ({
        ...current,
        points_balance: updatedPoints,
      }));
      setInvoice((current) => current && ({
        ...current,
        total_amount: result.invoice_total,
        balance_amount: result.unpaid_balance,
        unpaid_balance: result.unpaid_balance,
        loyalty_redeemed_points: result.points_redeemed,
      }));
      setPoints("");
      setNotice(
        `${result.points_redeemed} points redeemed. Discount ₹${money(
          result.discount_amount ?? result.redemption_amount,
        )}; remaining invoice balance ₹${money(
          result.remaining_invoice_balance ?? result.unpaid_balance,
        )}; available points ${updatedPoints}.`,
      );

      try {
        const [customerSummary, refreshedInvoice] = await Promise.all([
          api(
            `/loyalty/customers/${customer.customer_id}/summary?warehouse_id=${invoice.warehouse_id}`,
          ),
          api(`/billing/sales/${invoice.id}`),
        ]);
        setCustomer((current) => current && ({
          ...current,
          points_balance: Number(customerSummary.points_balance ?? 0),
          transactions: customerSummary.transactions ?? [],
        }));
        setInvoice(refreshedInvoice);
      } catch (refreshError) {
        setError(
          `Redemption succeeded, but refreshed details could not be loaded: ${refreshError.message}`,
        );
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  }

  const invoiceError = invoice
    ? !invoiceStatusIsValid
      ? "Points can only be redeemed on a completed invoice."
      : !invoiceHasBalance
        ? "This invoice has no unpaid balance available for points redemption."
        : !customerMatchesInvoice
          ? "Invoice customer does not match the selected customer."
          : invoiceSettingsLoading || invoiceSettingsError
            ? ""
            : !invoiceSettings?.is_enabled
              ? "Loyalty points are not enabled for this branch."
              : ""
    : "";
  const redemptionHistory = customer?.transactions
    ?.filter((transaction) => transaction.transaction_type === "REDEEM")
    .slice(0, 5) ?? [];

  return (
    <section className="panel loyalty-settings-panel loyalty-redemption-panel">
      <div className="panel-heading">
        <div>
          <h2>Redeem loyalty points</h2>
          <p>Apply customer points to the unpaid balance of a completed invoice.</p>
        </div>
      </div>

      {error && <p className="loyalty-error loyalty-form-message" role="alert">{error}</p>}
      {notice && <p className="loyalty-success loyalty-form-message" role="status">{notice}</p>}

      <form onSubmit={findCustomer}>
        <div className="form-grid loyalty-form-grid">
          <label className="field">
            <span>Customer mobile number</span>
            <input
              type="tel"
              maxLength="32"
              value={mobileNumber}
              onChange={(event) => setMobileNumber(event.target.value)}
              placeholder="Search by mobile number"
              required
            />
          </label>
          <div className="loyalty-action-field">
            <button className="button secondary" type="submit" disabled={customerLoading}>
              {customerLoading ? "Finding…" : "Find customer"}
            </button>
          </div>
        </div>
      </form>

      {customer && (
        <div className="loyalty-redemption-customer" aria-live="polite">
          <strong>Customer mobile (loaded)</strong>
          <span>{customer.mobile_number || "—"}</span>
          <strong>Customer name</strong>
          <span>{customer.customer_name}</span>
          <strong>Available points</strong>
          <span>{customer.points_balance}</span>
        </div>
      )}

      <form onSubmit={loadInvoice}>
        <div className="form-grid loyalty-form-grid">
          <label className="field">
            <span>Invoice ID (API sale_id)</span>
            <input
              type="number"
              min="1"
              step="1"
              value={saleId}
              onChange={(event) => setSaleId(event.target.value)}
              placeholder="Enter numeric sale_id"
              required
            />
          </label>
          <div className="loyalty-action-field">
            <button
              className="button secondary"
              type="submit"
              disabled={!customer || invoiceLoading}
            >
              {invoiceLoading ? "Loading…" : "Load invoice"}
            </button>
          </div>
        </div>
      </form>

      {invoice && (
        <form className="loyalty-redemption-form" onSubmit={redeemPoints}>
          <div className="loyalty-redemption-invoice" aria-live="polite">
            <strong>Invoice Number</strong><span>{invoice.invoice_number || invoice.sale_number}</span>
            <strong>Invoice Total</strong><span>₹{money(invoice.total_amount)}</span>
            <strong>Paid Amount</strong><span>₹{money(invoice.amount_paid ?? invoice.paid_amount ?? 0)}</span>
            <strong>Unpaid Balance</strong><span>₹{money(balance)}</span>
            <strong>Customer Name (invoice)</strong><span>{invoice.customer_name || "—"}</span>
          </div>

          {invoiceError && <p className="loyalty-error loyalty-form-message" role="alert">{invoiceError}</p>}

          {validInvoice && (
            <>
              <div className="form-grid loyalty-form-grid">
                <label className="field">
                  <span>Points to redeem</span>
                  <input
                    type="number"
                    min="1"
                    max={customer.points_balance}
                    step="1"
                    value={points}
                    onChange={(event) => setPoints(event.target.value)}
                    required
                  />
                </label>
                <label className="field">
                  <span>Redemption value per point</span>
                  <input type="text" value={`₹${money(redemptionValue)}`} readOnly />
                </label>
                <label className="field">
                  <span>Discount amount (estimated)</span>
                  <input type="text" value={`₹${money(discountAmount)}`} readOnly />
                </label>
                <label className="field">
                  <span>Remaining invoice balance (estimated)</span>
                  <input type="text" value={`₹${money(remainingBalance)}`} readOnly />
                </label>
                <label className="field loyalty-description-field">
                  <span>Description (optional)</span>
                  <input
                    type="text"
                    maxLength="500"
                    value={description}
                    onChange={(event) => setDescription(event.target.value)}
                  />
                </label>
              </div>
              {discountAmount > balance && (
                <p className="loyalty-error loyalty-form-message" role="alert">
                  Discount cannot exceed the unpaid invoice balance.
                </p>
              )}
              {pointsToRedeem > (customer?.points_balance ?? 0) && (
                <p className="loyalty-error loyalty-form-message" role="alert">
                  Redeemed points cannot exceed the available points balance.
                </p>
              )}
              <div className="form-footer loyalty-form-footer">
                <button className="button primary" type="submit" disabled={!canRedeem || saving}>
                  {saving ? "Redeeming…" : "Redeem points"}
                </button>
              </div>
            </>
          )}
        </form>
      )}

      {customer && (
        <div className="loyalty-redemption-history">
          <h3>Recent redemption history</h3>
          {redemptionHistory.length ? (
            <ul>
              {redemptionHistory.map((transaction) => (
                <li key={transaction.id}>
                  <span>Sale {transaction.sale_id} · {transaction.points} points</span>
                  <small>{transaction.description || transaction.transaction_date}</small>
                </li>
              ))}
            </ul>
          ) : (
            <p>No redemption transactions found for this customer.</p>
          )}
        </div>
      )}
    </section>
  );
}
