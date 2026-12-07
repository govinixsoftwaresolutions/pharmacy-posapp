import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE, api, imageUrl } from "./api.js";
import InvoicePrint from "./InvoicePrint.jsx";

const money = (value) => Number(value || 0).toFixed(2);

function unpaidBalance(invoice) {
  const total = Number(invoice?.total_amount);
  const paid = Number(invoice?.amount_paid ?? invoice?.paid_amount ?? 0);
  if (Number.isFinite(total) && Number.isFinite(paid)) {
    return Math.max(total - paid, 0);
  }
  const available = Number(invoice?.unpaid_balance ?? invoice?.balance_amount);
  return Number.isFinite(available) ? Math.max(available, 0) : 0;
}

function warehouseQuery(warehouseId) {
  if (warehouseId == null) return "";
  return `?warehouse_id=${encodeURIComponent(String(warehouseId))}`;
}

export default function BillingPage({ selectedWarehouseId }) {
  const [products, setProducts] = useState([]);
  const [search, setSearch] = useState("");
  const [scannerValue, setScannerValue] = useState("");
  const [selectedProduct, setSelectedProduct] = useState(null);
  const [batches, setBatches] = useState([]);
  const [cart, setCart] = useState([]);
  const [billDiscount, setBillDiscount] = useState("0");
  const [isInterstate, setIsInterstate] = useState(false);
  const [inclusive, setInclusive] = useState(false);
  const [amountReceived, setAmountReceived] = useState("");
  const [calculation, setCalculation] = useState(null);
  const [loadingProducts, setLoadingProducts] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [companyProfile, setCompanyProfile] = useState(null);
  const [customers, setCustomers] = useState([]);
  const [selectedCustomer, setSelectedCustomer] = useState(null);
  const [customerSearch, setCustomerSearch] = useState("");
  const [loyaltySettings, setLoyaltySettings] = useState(null);
  const [customerPoints, setCustomerPoints] = useState(0);
  const [redeemPoints, setRedeemPoints] = useState("0");
  const [paymentMode, setPaymentMode] = useState("CASH");
  const [patientName, setPatientName] = useState("");
  const [doctorName, setDoctorName] = useState("");
  const [prescriptionNumber, setPrescriptionNumber] = useState("");
  const [heldBills, setHeldBills] = useState([]);
  const [recentSales, setRecentSales] = useState([]);
  const [operationModal, setOperationModal] = useState(null);
  const [operationSearch, setOperationSearch] = useState("");
  const [operationSale, setOperationSale] = useState(null);
  const [redemptionPoints, setRedemptionPoints] = useState("");
  const [redemptionAvailablePoints, setRedemptionAvailablePoints] = useState(0);
  const [redemptionSettings, setRedemptionSettings] = useState(null);
  const [redemptionLoading, setRedemptionLoading] = useState(false);
  const [redemptionSaving, setRedemptionSaving] = useState(false);
  const [operationReason, setOperationReason] = useState("");
  const [returnQuantities, setReturnQuantities] = useState({});
  const [restockReturn, setRestockReturn] = useState(true);
  const [customerHistory, setCustomerHistory] = useState([]);
  const [historyCustomer, setHistoryCustomer] = useState(null);
  const scannerRef = useRef(null);
  const searchRef = useRef(null);
  const customerSearchRef = useRef(null);
  const paymentRef = useRef(null);
  const paymentModeRef = useRef(null);
  const discountRef = useRef(null);
  const keyboardHandlerRef = useRef(null);

  useEffect(() => {
    api("/products?limit=500")
      .then(setProducts)
      .catch((error) => setNotice({ type: "error", text: error.message }))
      .finally(() => setLoadingProducts(false));
    api("/customers?limit=100")
      .then(setCustomers)
      .catch((error) => setNotice({ type: "error", text: error.message }));
    api("/company-profile")
      .then(setCompanyProfile)
      .catch((error) => setNotice({ type: "error", text: error.message }));
    try {
      const saved = JSON.parse(localStorage.getItem("govinix-held-bills") || "[]");
      if (!Array.isArray(saved)) throw new Error("Saved held bills are invalid.");
      setHeldBills(saved);
    } catch (error) {
      setNotice({ type: "error", text: `Held bills could not be loaded: ${error.message}` });
    }
    scannerRef.current?.focus();
  }, []);

  useEffect(() => {
    let active = true;
    api(`/loyalty/settings${warehouseQuery(selectedWarehouseId)}`)
      .then((settings) => {
        if (active) setLoyaltySettings(settings);
      })
      .catch((error) => {
        if (active) setNotice({ type: "error", text: error.message });
      });
    return () => { active = false; };
  }, [selectedWarehouseId]);

  useEffect(() => {
    if (!selectedCustomer) {
      setCustomerPoints(0);
      return undefined;
    }
    let active = true;
    api(`/loyalty/customers/${selectedCustomer.id}/summary`)
      .then((summary) => {
        if (active) setCustomerPoints(summary.points_balance);
      })
      .catch((error) => {
        if (active) setNotice({ type: "error", text: error.message });
      });
    return () => { active = false; };
  }, [selectedCustomer]);

  const getBatches = useCallback(async (product) => {
    setNotice(null);
    try {
      const available = await api(
        `/billing/products/${product.id}/batches${warehouseQuery(selectedWarehouseId)}`,
      );
      setSelectedProduct(product);
      setBatches(available);
      if (!available.length) {
        setNotice({ type: "error", text: "No unexpired stock is available for this medicine." });
      }
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }, [selectedWarehouseId]);

  const addBatch = useCallback((batch, product = selectedProduct) => {
    if (!product || !batch) return;
    setCart((current) => {
      const existing = current.find((line) => line.batch_id === batch.id);
      if (existing) {
        if (Number(existing.quantity) + 1 > Number(batch.available_stock)) {
          setNotice({
            type: "error",
            text: `Only ${batch.available_stock} units are available in ${batch.batch_number}.`,
          });
          return current;
        }
        return current.map((line) =>
          line.batch_id === batch.id
            ? { ...line, quantity: String(Number(line.quantity) + 1) }
            : line,
        );
      }
      if (Number(batch.available_stock) < 1) {
        setNotice({ type: "error", text: `No stock remains in ${batch.batch_number}.` });
        return current;
      }
      return [
        ...current,
        {
          product_id: product.id,
          product_name: product.name,
          product_image_path: product.product_image_path,
          batch_id: batch.id,
          batch_number: batch.batch_number,
          expiry_date: batch.expiry_date,
          available_stock: batch.available_stock,
          mrp: batch.mrp,
          unit_price: batch.selling_price,
          quantity: "1",
          discount_percentage: "0",
        },
      ];
    });
    setNotice({ type: "success", text: `${product.name} added to this bill.` });
  }, [selectedProduct]);

  async function handleBarcode(event) {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const barcode = scannerValue.trim();
    if (!barcode) return;
    setScannerValue("");
    try {
      const result = await api(`/barcodes/${encodeURIComponent(barcode)}`);
      const branchBatches = await api(
        `/billing/products/${result.product_id}/batches${warehouseQuery(selectedWarehouseId)}`,
      );
      const product = products.find((item) => item.id === result.product_id) || {
        id: result.product_id,
        name: result.product_name,
        product_image_path: result.product_image_path,
      };
      const available = branchBatches.filter(
        (batch) =>
          Number(batch.available_stock) > 0 &&
          new Date(batch.expiry_date) > new Date(new Date().toDateString()),
      );
      const nextBatch = available.find((batch) => {
        const existing = cart.find((line) => line.batch_id === batch.id);
        return !existing || Number(existing.quantity) < Number(batch.available_stock);
      });
      if (!nextBatch) {
        setNotice({
          type: "error",
          text: available.length
            ? "Available stock for this barcode is already in the cart."
            : "No unexpired stock is available for this barcode.",
        });
        return;
      }
      setSelectedProduct(product);
      setBatches(available);
      addBatch(nextBatch, product);
      scannerRef.current?.focus();
    } catch (error) {
      setNotice({
        type: "error",
        text: error.message.includes("Unknown barcode")
          ? `Barcode “${barcode}” was not found.`
          : error.message,
      });
    }
  }

  useEffect(() => {
    if (!cart.length) {
      setCalculation(null);
      return undefined;
    }
    let active = true;
    const timeout = window.setTimeout(async () => {
      try {
        const result = await api("/billing/calculate", {
          method: "POST",
          body: JSON.stringify({
            items: cart.map((line) => ({
              batch_id: line.batch_id,
              quantity: line.quantity,
              unit_price: line.unit_price,
              discount_percentage: line.discount_percentage,
            })),
            bill_discount_amount: billDiscount || "0",
            is_interstate: isInterstate,
            prices_include_tax: inclusive,
            ...(selectedWarehouseId == null
              ? {}
              : { warehouse_id: selectedWarehouseId }),
            customer_id: selectedCustomer?.id || null,
            redeem_points: Number(redeemPoints || 0),
          }),
        });
        if (active) setCalculation(result);
      } catch (error) {
        if (active) {
          setCalculation(null);
          setNotice({ type: "error", text: error.message });
        }
      }
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timeout);
    };
  }, [
    cart,
    billDiscount,
    isInterstate,
    inclusive,
    selectedCustomer,
    redeemPoints,
    selectedWarehouseId,
  ]);

  function updateLine(batchId, field, value) {
    setCart((current) =>
      current.map((line) =>
        line.batch_id === batchId ? { ...line, [field]: value } : line,
      ),
    );
  }

  function removeLine(batchId) {
    setCart((current) => current.filter((line) => line.batch_id !== batchId));
  }

  function clearDraft() {
    setCart([]);
    setSelectedCustomer(null);
    setCustomerSearch("");
    setRedeemPoints("0");
    setBillDiscount("0");
    setAmountReceived("");
    setPaymentMode("CASH");
    setPatientName("");
    setDoctorName("");
    setPrescriptionNumber("");
    setSelectedProduct(null);
    setBatches([]);
  }

  function storeHeldBills(nextBills) {
    try {
      localStorage.setItem("govinix-held-bills", JSON.stringify(nextBills));
      setHeldBills(nextBills);
      return true;
    } catch (error) {
      setNotice({ type: "error", text: `Bill could not be held: ${error.message}` });
      return false;
    }
  }

  function holdCurrentBill() {
    if (!cart.length) {
      setNotice({ type: "error", text: "Add at least one medicine before holding a bill." });
      return;
    }
    const bill = {
      id: `${Date.now()}`,
      heldAt: new Date().toISOString(),
      cart,
      billDiscount,
      isInterstate,
      inclusive,
      amountReceived,
      paymentMode,
      customer: selectedCustomer,
      redeemPoints,
      patientName,
      doctorName,
      prescriptionNumber,
    };
    if (storeHeldBills([bill, ...heldBills])) {
      clearDraft();
      setNotice({ type: "success", text: "Bill held. Use F5 to recall it." });
    }
  }

  function recallHeldBill(bill) {
    if (cart.length && !window.confirm("Hold the current bill and recall this one?")) return;
    const remaining = heldBills.filter((item) => item.id !== bill.id);
    if (cart.length) {
      const currentBill = {
        id: `${Date.now()}`,
        heldAt: new Date().toISOString(),
        cart,
        billDiscount,
        isInterstate,
        inclusive,
        amountReceived,
        paymentMode,
        customer: selectedCustomer,
        redeemPoints,
        patientName,
        doctorName,
        prescriptionNumber,
      };
      remaining.unshift(currentBill);
    }
    if (!storeHeldBills(remaining)) return;
    setCart(bill.cart);
    setBillDiscount(bill.billDiscount || "0");
    setIsInterstate(Boolean(bill.isInterstate));
    setInclusive(Boolean(bill.inclusive));
    setAmountReceived(bill.amountReceived || "");
    setPaymentMode(bill.paymentMode || "CASH");
    setSelectedCustomer(bill.customer || null);
    setRedeemPoints(bill.redeemPoints || "0");
    setPatientName(bill.patientName || "");
    setDoctorName(bill.doctorName || "");
    setPrescriptionNumber(bill.prescriptionNumber || "");
    setOperationModal(null);
    setNotice({ type: "success", text: "Held bill recalled." });
  }

  async function loadRecentSales(kind) {
    setOperationSearch("");
    setOperationReason("");
    setOperationSale(null);
    setReturnQuantities({});
    setHistoryCustomer(null);
    setOperationModal(kind);
    try {
      setRecentSales(await api("/sales?limit=100"));
    } catch (error) {
      setNotice({ type: "error", text: error.message });
      setOperationModal(null);
    }
  }

  async function showCustomerHistory(customer) {
    if (!customer) return;
    setHistoryCustomer(customer);
    setOperationSearch("");
    try {
      setCustomerHistory(await api(`/customers/${customer.id}/sales?limit=100`));
      setOperationModal("history");
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  async function selectCustomerByMobile(mobileValue) {
    const mobile = mobileValue.trim();
    if (!mobile) return;
    try {
      const summary = await api(
        `/loyalty/customers/lookup?mobile_number=${encodeURIComponent(mobile)}`,
      );
      setSelectedCustomer({
        id: summary.customer_id,
        name: summary.customer_name,
        phone: summary.mobile_number,
        loyalty_points: summary.points_balance,
      });
      setCustomerPoints(summary.points_balance);
      setCustomerSearch("");
      setRedeemPoints("0");
      setNotice({ type: "success", text: `${summary.customer_name} selected.` });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  async function openInvoiceRedemption(sale) {
    setOperationSale(null);
    setRedemptionPoints("");
    setRedemptionAvailablePoints(0);
    setRedemptionSettings(null);
    setRedemptionLoading(true);
    setOperationModal("redeem");
    try {
      const invoice = await api(`/billing/sales/${sale.id}`);
      setOperationSale(invoice);
      if (invoice.status !== "completed" || !invoice.customer_id) return;
      const [summary, settings] = await Promise.all([
        api(`/loyalty/customers/${invoice.customer_id}/summary`),
        api(`/loyalty/settings${warehouseQuery(invoice.warehouse_id)}`),
      ]);
      setRedemptionAvailablePoints(Number(summary.points_balance ?? 0));
      setRedemptionSettings(settings);
    } catch (error) {
      setOperationModal(null);
      setOperationSale(null);
      setNotice({ type: "error", text: error.message });
    } finally {
      setRedemptionLoading(false);
    }
  }

  async function submitInvoiceRedemption() {
    if (!operationSale || redemptionSaving) return;
    const balance = unpaidBalance(operationSale);
    if (
      operationSale.status !== "completed"
      || !operationSale.customer_id
      || balance <= 0
      || !redemptionSettings?.is_enabled
    ) return;
    const points = Number(redemptionPoints);
    if (
      !Number.isInteger(points)
      || points <= 0
      || points > redemptionAvailablePoints
    ) return;

    setRedemptionSaving(true);
    try {
      const result = await api("/loyalty/redeem", {
        method: "POST",
        body: JSON.stringify({
          sale_id: operationSale.id,
          customer_id: operationSale.customer_id,
          warehouse_id: operationSale.warehouse_id,
          points,
        }),
      });
      const [invoice, sales] = await Promise.all([
        api(`/billing/sales/${operationSale.id}`),
        api("/sales?limit=100"),
      ]);
      setRecentSales(sales);
      setOperationSale(invoice);
      const availablePoints = Number(result.available_points ?? result.points_balance ?? 0);
      setRedemptionAvailablePoints(availablePoints);
      setCustomers((current) => current.map((customer) => (
        customer.id === operationSale.customer_id
          ? { ...customer, loyalty_points: availablePoints }
          : customer
      )));
      if (selectedCustomer?.id === operationSale.customer_id) {
        setCustomerPoints(availablePoints);
        setSelectedCustomer((current) => (
          current ? { ...current, loyalty_points: availablePoints } : current
        ));
      }
      setRedemptionPoints("");
      setOperationModal(null);
      setNotice({
        type: "success",
        text: `${result.points_redeemed} points redeemed for ₹${money(result.discount_amount ?? result.redemption_amount)}.`,
      });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setRedemptionSaving(false);
    }
  }

  async function cancelSelectedSale() {
    if (!operationSale || !operationReason.trim()) return;
    try {
      const cancelled = await api(`/billing/sales/${operationSale.id}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason: operationReason.trim() }),
      });
      setRecentSales((current) => current.map((sale) => sale.id === cancelled.id ? cancelled : sale));
      setOperationModal(null);
      setOperationSale(null);
      setNotice({ type: "success", text: `Sale ${cancelled.sale_number} cancelled and stock restored.` });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  async function submitSalesReturn() {
    if (!operationSale) return;
    const items = operationSale.items
      .filter((item) => Number(returnQuantities[item.id] || 0) > 0)
      .map((item) => ({ sale_item_id: item.id, quantity: returnQuantities[item.id] }));
    if (!items.length) {
      setNotice({ type: "error", text: "Enter a return quantity for at least one item." });
      return;
    }
    try {
      const returned = await api("/sales-returns", {
        method: "POST",
        body: JSON.stringify({
          sale_id: operationSale.id,
          reason: operationReason.trim() || null,
          restock: restockReturn,
          items,
        }),
      });
      setOperationModal(null);
      setOperationSale(null);
      setNotice({ type: "success", text: `Return recorded. Return value ₹${money(returned.total_amount)}.` });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  function openInvoice(sale) {
    setReceipt(sale);
    setOperationModal(null);
    window.setTimeout(() => window.print(), 0);
  }

  keyboardHandlerRef.current = (event) => {
    if (event.key === "Escape") {
      if (operationModal) {
        event.preventDefault();
        setOperationModal(null);
      } else if (selectedProduct) {
        event.preventDefault();
        setSelectedProduct(null);
        setBatches([]);
      } else if (search) {
        event.preventDefault();
        setSearch("");
      } else if (customerSearch) {
        event.preventDefault();
        setCustomerSearch("");
      }
      return;
    }
    if (event.ctrlKey && event.key === "Enter") {
      if (!operationModal && cart.length && !saving) {
        event.preventDefault();
        completeSale();
      }
      return;
    }
    if (event.altKey || event.ctrlKey || event.metaKey || !/^F([1-9]|1[01])$/.test(event.key)) return;
    event.preventDefault();
    if (operationModal) return;
    switch (event.key) {
      case "F1":
        if (!cart.length || window.confirm("Discard the current bill and start a new one?")) {
          clearDraft();
          scannerRef.current?.focus();
        }
        break;
      case "F2": searchRef.current?.focus(); break;
      case "F3": customerSearchRef.current?.focus(); break;
      case "F4": holdCurrentBill(); break;
      case "F5":
        setOperationModal("recall");
        break;
      case "F6":
        (paymentMode === "CREDIT" ? paymentModeRef.current : paymentRef.current)?.focus();
        break;
      case "F7": discountRef.current?.focus(); break;
      case "F8": completeSale(); break;
      case "F9":
        if (receipt) window.print();
        else loadRecentSales("history");
        break;
      case "F10": loadRecentSales("cancel"); break;
      case "F11": loadRecentSales("return"); break;
    }
  };

  useEffect(() => {
    function onKeyDown(event) {
      keyboardHandlerRef.current?.(event);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  async function completeSale() {
    if (!cart.length || !calculation || saving) return;
    if (paymentMode === "CREDIT" && !selectedCustomer) {
      setNotice({ type: "error", text: "Select a customer before completing a credit sale." });
      customerSearchRef.current?.focus();
      return;
    }
    setSaving(true);
    setNotice(null);
    try {
      const sale = await api("/billing/sales", {
        method: "POST",
        body: JSON.stringify({
          items: cart.map((line) => ({
            batch_id: line.batch_id,
            quantity: line.quantity,
            unit_price: line.unit_price,
            discount_percentage: line.discount_percentage,
          })),
          bill_discount_amount: billDiscount || "0",
          is_interstate: isInterstate,
          prices_include_tax: inclusive,
          ...(selectedWarehouseId == null
            ? {}
            : { warehouse_id: selectedWarehouseId }),
          customer_id: selectedCustomer?.id || null,
          redeem_points: Number(redeemPoints || 0),
          patient_name: patientName.trim() || null,
          doctor_name: doctorName.trim() || null,
          prescription_number: prescriptionNumber.trim() || null,
          payment_mode: paymentMode,
          amount_paid: paymentMode === "CREDIT" ? "0" : amountReceived || "0",
        }),
      });
      setReceipt(sale);
      clearDraft();
      setNotice({ type: "success", text: `Sale ${sale.sale_number} completed.` });
      if (selectedCustomer && sale.loyalty_redeemed_points > 0) {
        try {
          setCustomers(await api("/customers?limit=100"));
        } catch (error) {
          setNotice({
            type: "error",
            text: `Sale ${sale.sale_number} completed, but customer balances could not be refreshed: ${error.message}`,
          });
        }
      }
      const refreshed = await api("/products?limit=500");
      setProducts(refreshed);
      scannerRef.current?.focus();
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setSaving(false);
    }
  }

  const matchingProducts = products
    .filter((product) => product.is_active)
    .filter((product) =>
      `${product.name} ${product.generic_name || ""} ${product.sku}`
        .toLowerCase()
        .includes(search.toLowerCase()),
    )
    .slice(0, 7);
  const matchingCustomers = customers.filter((customer) =>
    `${customer.name} ${customer.phone || customer.mobile_number || ""}`.toLowerCase().includes(customerSearch.toLowerCase()),
  ).slice(0, 6);
  const matchingSales = recentSales.filter((sale) =>
    `${sale.sale_number} ${sale.customer_id || ""}`.toLowerCase().includes(operationSearch.toLowerCase()),
  );
  const invoiceRedemptionBalance = unpaidBalance(operationSale);
  const redemptionValuePerPoint = Number(redemptionSettings?.redemption_value ?? 0);
  const canRedeemInvoice = Boolean(
    operationSale?.status === "completed"
    && operationSale.customer_id
    && invoiceRedemptionBalance > 0
    && redemptionSettings?.is_enabled
    && redemptionAvailablePoints > 0
  );
  const selectedRedemptionPoints = Number(redemptionPoints);

  return (
    <>
    <section className="page-content pos-page">
      <div className="page-heading pos-heading">
        <div>
          <div className="eyebrow">SALES</div>
          <h1>Point of sale</h1>
          <p>Scan a medicine or search the catalogue to start a bill.</p>
        </div>
        <div className="pos-shortcuts">
          <span><kbd>F2</kbd> Medicine</span>
          <span><kbd>F3</kbd> Customer</span>
          <span><kbd>F4</kbd> Hold</span>
          <span><kbd>F5</kbd> Recall</span>
          <span><kbd>F6</kbd> Payment</span>
          <span><kbd>F7</kbd> Discount</span>
          <span><kbd>F8</kbd> Save</span>
          <button className="text-button" onClick={() => loadRecentSales("history")}>Sales history</button>
          <button className="text-button" onClick={() => loadRecentSales("return")}>Sales return</button>
        </div>
      </div>

      {notice && (
        <div className={`notice ${notice.type}`} role="status">
          <span>{notice.type === "success" ? "✓" : "!"}</span>
          {notice.text}
          <button onClick={() => setNotice(null)} aria-label="Dismiss">×</button>
        </div>
      )}
      {receipt && (
        <div className="receipt-banner">
          <div className="receipt-check">✓</div>
          <div>
            <strong>Sale completed · {receipt.sale_number}</strong>
            <span>Grand total ₹{money(receipt.total_amount)} · Balance ₹{money(unpaidBalance(receipt))}</span>
          </div>
          <a href={`${API_BASE}/billing/sales/${receipt.id}`} target="_blank" rel="noreferrer">Sale details ↗</a>
          <button className="button primary small-button" onClick={() => window.print()}>Print invoice</button>
          <button onClick={() => setReceipt(null)} aria-label="Close">×</button>
        </div>
      )}

      <div className="pos-grid">
        <div className="pos-left">
          <section className="panel scanner-panel">
            <div className="scanner-symbol">▥</div>
            <div className="scanner-content">
              <label htmlFor="barcode-scanner">Barcode scanner</label>
              <div className="scanner-input">
                <input
                  id="barcode-scanner"
                  ref={scannerRef}
                  value={scannerValue}
                  onChange={(event) => setScannerValue(event.target.value)}
                  onKeyDown={handleBarcode}
                  placeholder="Scan barcode or type and press Enter"
                />
                <kbd>ENTER</kbd>
              </div>
            </div>
            <span className="scanner-status"><i /> Ready</span>
          </section>

          <section className="panel customer-panel">
            <div className="customer-picker">
              <label className="field">
                <span>Customer {paymentMode === "CREDIT" && <i>*</i>}</span>
                <input
                  ref={customerSearchRef}
                  value={selectedCustomer ? `${selectedCustomer.name}${selectedCustomer.phone ? ` · ${selectedCustomer.phone}` : ""}` : customerSearch}
                  onFocus={(event) => event.currentTarget.select()}
                  onChange={(event) => {
                    setSelectedCustomer(null);
                    setRedeemPoints("0");
                    setCustomerSearch(event.target.value);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && /^[+\d\s()-]+$/.test(customerSearch.trim())) {
                      event.preventDefault();
                      selectCustomerByMobile(customerSearch);
                    }
                  }}
                  placeholder="Search by name or mobile; Enter mobile to look up"
                  aria-label="Search customer"
                />
              </label>
              {customerSearch && !selectedCustomer && (
                <div className="customer-results">
                  {matchingCustomers.map((customer) => (
                    <button key={customer.id} onClick={() => {
                      setSelectedCustomer(customer);
                      setRedeemPoints("0");
                      setCustomerSearch("");
                    }}>
                      <strong>{customer.name}</strong><small>{customer.phone || customer.mobile_number || customer.email || "No contact details"} · {customer.loyalty_points || 0} loyalty points</small>
                    </button>
                  ))}
                  {!matchingCustomers.length && <span>No matching customers.</span>}
                </div>
              )}
            </div>
            {selectedCustomer && (
              <div>
                <span className="customer-points">
                  {loyaltySettings?.is_enabled
                    ? `${customerPoints} loyalty points available`
                    : "Loyalty program is not enabled for this branch"}
                </span>
                <button className="text-button" onClick={() => showCustomerHistory(selectedCustomer)}>Purchase history</button>
              </div>
            )}
          </section>

          <section className="panel search-panel">
            <div className="panel-heading">
              <div>
                <h2>Find a medicine</h2>
                <p>Search products with available stock.</p>
              </div>
              <span className="result-count">{loadingProducts ? "…" : `${products.length} products`}</span>
            </div>
            <label className="product-search">
              <span>⌕</span>
              <input
                ref={searchRef}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search by medicine, generic name or SKU"
              />
              {search && <button onClick={() => setSearch("")} aria-label="Clear search">×</button>}
            </label>
            {search && (
              <div className="search-results">
                {matchingProducts.map((product) => (
                  <button
                    className={`search-result ${selectedProduct?.id === product.id ? "selected" : ""}`}
                    key={product.id}
                    onClick={() => getBatches(product)}
                  >
                    <div className="product-thumb">
                      {product.product_image_path && (
                        <img src={imageUrl(product.id, true)} alt="" onError={(e) => (e.currentTarget.style.display = "none")} />
                      )}
                      {!product.product_image_path && <span>Rx</span>}
                    </div>
                    <div>
                      <strong>{product.name}</strong>
                      <small>{product.generic_name || product.sku}</small>
                    </div>
                    <span className="result-price">₹{money(product.selling_price)}</span>
                    <span className="result-arrow">›</span>
                  </button>
                ))}
                {!matchingProducts.length && <div className="empty-search">No matching medicines found.</div>}
              </div>
            )}
          </section>

          {selectedProduct && (
            <section className="panel batch-panel">
              <div className="panel-heading">
                <div>
                  <h2>Select a batch</h2>
                  <p>{selectedProduct.name} · Earliest expiry shown first</p>
                </div>
                <button className="text-button" onClick={() => { setSelectedProduct(null); setBatches([]); }}>Close</button>
              </div>
              {!batches.length ? (
                <div className="empty-search">No saleable batches are available.</div>
              ) : (
                <div className="batch-list">
                  {batches.map((batch) => (
                    <div className="batch-row" key={batch.id}>
                      <div><strong>{batch.batch_number}</strong><small>Expires {batch.expiry_date}</small></div>
                      <div><strong>{batch.available_stock}</strong><small>in stock</small></div>
                      <div><strong>₹{money(batch.selling_price)}</strong><small>MRP ₹{money(batch.mrp)}</small></div>
                      <button className="button primary small-button" disabled={!Number(batch.available_stock)} onClick={() => addBatch(batch)}>Add</button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          <div className="pos-helper">
            <span className="helper-icon">⌨</span>
            <div><strong>Fast checkout tip</strong><small>USB barcode scanners work like a keyboard. Scan a code and press Enter to add the medicine.</small></div>
          </div>
        </div>

        <section className="panel cart-panel">
          <div className="cart-heading">
            <div>
              <h2>Current bill <span className="cart-count">{cart.length}</span></h2>
              <p>Items are checked against unexpired stock before sale.</p>
            </div>
            {cart.length > 0 && <button className="text-button danger-text" onClick={() => setCart([])}>Clear bill</button>}
          </div>
          <div className="cart-table-wrap">
            <table className="cart-table">
              <thead>
                <tr>
                  <th>MEDICINE / BATCH</th>
                  <th>QTY</th>
                  <th>MRP</th>
                  <th>PRICE</th>
                  <th>DISC %</th>
                  <th>GST</th>
                  <th>TAX</th>
                  <th>TOTAL</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {calculation?.items.map((item) => {
                  const line = cart.find((entry) => entry.batch_id === item.batch_id);
                  return (
                    <tr key={item.batch_id}>
                      <td>
                        <div className="cart-product">
                          <div className="product-thumb mini-thumb">
                            {item.product_image_path && <img src={imageUrl(item.product_id, true)} alt="" />}
                            {!item.product_image_path && <span>Rx</span>}
                          </div>
                          <div>
                            <strong>{item.product_name}</strong>
                            <small>{item.batch_number} · Exp {item.expiry_date}</small>
                            <small>{item.available_stock} available</small>
                          </div>
                        </div>
                      </td>
                      <td><input aria-label="Quantity" className="compact-input qty-input" type="number" min="0.001" step="0.001" max={item.available_stock} value={line?.quantity || ""} onChange={(e) => updateLine(item.batch_id, "quantity", e.target.value)} /></td>
                      <td>₹{money(item.mrp)}</td>
                      <td><input aria-label="Selling price" className="compact-input" type="number" min="0" step="0.01" value={line?.unit_price || ""} onChange={(e) => updateLine(item.batch_id, "unit_price", e.target.value)} /></td>
                      <td><input aria-label="Discount percentage" className="compact-input discount-input" type="number" min="0" max="100" step="0.01" value={line?.discount_percentage || ""} onChange={(e) => updateLine(item.batch_id, "discount_percentage", e.target.value)} /></td>
                      <td>{item.rate}%</td>
                      <td>₹{money(item.tax_amount)}</td>
                      <td><strong>₹{money(item.total_amount)}</strong></td>
                      <td><button className="remove-line" aria-label="Remove item" onClick={() => removeLine(item.batch_id)}>×</button></td>
                    </tr>
                  );
                })}
                {!cart.length && (
                  <tr><td className="cart-empty" colSpan="9"><div className="empty-cart-icon">▤</div><strong>Your bill is empty</strong><small>Scan a barcode or search for a medicine to get started.</small></td></tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="cart-options">
            <label className="field">
              <span>Payment mode</span>
              <select ref={paymentModeRef} value={paymentMode} onChange={(e) => {
                setPaymentMode(e.target.value);
                if (e.target.value === "CREDIT") setAmountReceived("0");
                else if (amountReceived === "0") setAmountReceived("");
              }}>
                <option value="CASH">Cash</option>
                <option value="UPI">UPI</option>
                <option value="CARD">Card</option>
                <option value="BANK_TRANSFER">Bank transfer</option>
                <option value="CREDIT">Customer credit</option>
              </select>
            </label>
            <label className="field">
              <span>Bill discount (₹)</span>
              <input ref={discountRef} type="number" min="0" step="0.01" value={billDiscount} onChange={(e) => setBillDiscount(e.target.value)} />
            </label>
            <label className="toggle-option">
              <input type="checkbox" checked={isInterstate} onChange={(e) => setIsInterstate(e.target.checked)} />
              <span><strong>Interstate</strong><small>Use IGST instead of CGST + SGST</small></span>
            </label>
            <label className="toggle-option">
              <input type="checkbox" checked={inclusive} onChange={(e) => setInclusive(e.target.checked)} />
              <span><strong>GST inclusive pricing</strong><small>Extract tax from listed price</small></span>
            </label>
            <label className="field">
              <span>Patient name</span>
              <input value={patientName} onChange={(e) => setPatientName(e.target.value)} maxLength="200" placeholder="Optional" />
            </label>
            <label className="field">
              <span>Doctor name</span>
              <input value={doctorName} onChange={(e) => setDoctorName(e.target.value)} maxLength="200" placeholder="Optional" />
            </label>
            <label className="field">
              <span>Prescription number</span>
              <input value={prescriptionNumber} onChange={(e) => setPrescriptionNumber(e.target.value)} maxLength="100" placeholder="Optional" />
            </label>
          </div>

          <div className="bill-summary">
            <div className="summary-heading"><strong>Bill summary</strong><span>Calculated by the server</span></div>
            <div className="summary-row"><span>Subtotal</span><strong>₹{money(calculation?.subtotal)}</strong></div>
            <div className="summary-row"><span>Total discount</span><strong className="discount-value">− ₹{money(calculation?.discount_amount)}</strong></div>
            <div className="summary-row"><span>Taxable amount</span><strong>₹{money(calculation?.taxable_amount)}</strong></div>
            <div className="summary-row tax-detail"><span>CGST / SGST</span><strong>₹{money(calculation?.cgst_amount)} / ₹{money(calculation?.sgst_amount)}</strong></div>
            <div className="summary-row tax-detail"><span>IGST</span><strong>₹{money(calculation?.igst_amount)}</strong></div>
            <div className="summary-row"><span>Total tax</span><strong>₹{money(calculation?.tax_amount)}</strong></div>
            <div className="summary-row"><span>Round off</span><strong>₹{money(calculation?.round_off)}</strong></div>
            <div className="grand-total"><span>Grand total</span><strong>₹{money(calculation?.total_amount)}</strong></div>
            <div className="payment-fields">
              <label className="field">
                <span>Amount received</span>
                <div className="input-prefix"><b>₹</b><input ref={paymentRef} type="number" min="0" step="0.01" value={paymentMode === "CREDIT" ? "0" : amountReceived} disabled={paymentMode === "CREDIT"} onChange={(e) => setAmountReceived(e.target.value)} placeholder="0.00" /></div>
              </label>
              <div className="balance-block"><span>Balance due</span><strong>₹{money(unpaidBalance({ total_amount: calculation?.total_amount, amount_paid: amountReceived }))}</strong></div>
            </div>
            {loyaltySettings?.is_enabled && selectedCustomer && (
              <div className="payment-fields loyalty-checkout">
                <label className="field">
                  <span>Redeem points ({customerPoints} available)</span>
                  <input
                    type="number"
                    min="0"
                    max={customerPoints}
                    step="1"
                    value={redeemPoints}
                    onChange={(event) => setRedeemPoints(event.target.value)}
                  />
                </label>
                <div className="balance-block">
                  <span>Points value / estimated earn</span>
                  <strong>− ₹{money(calculation?.redemption_amount)} / +{calculation?.points_earned || 0} pts</strong>
                </div>
              </div>
            )}
            <button className="button primary full-button checkout-button" disabled={!cart.length || !calculation || saving} onClick={completeSale}>
              {saving ? "Completing sale…" : "Save bill"} <span>F8</span>
            </button>
            <small className="stock-note">Stock and expiry are revalidated when the sale is saved.</small>
          </div>
        </section>
      </div>
    </section>
    {operationModal && (
      <div className="modal-backdrop" role="presentation" onMouseDown={(event) => {
        if (event.target === event.currentTarget) setOperationModal(null);
      }}>
        <section className="master-modal billing-modal" role="dialog" aria-modal="true" aria-labelledby="billing-modal-title">
          <div className="modal-heading">
            <div>
              <h2 id="billing-modal-title">
                {operationModal === "recall" ? "Recall held bill"
                  : operationModal === "cancel" ? "Cancel invoice"
                    : operationModal === "return" ? "Sales return"
                      : operationModal === "redeem" ? "Redeem loyalty points"
                      : "Customer purchase history"}
              </h2>
              <p>Press Esc to close this window.</p>
            </div>
            <button onClick={() => setOperationModal(null)} aria-label="Close">×</button>
          </div>

          {operationModal === "recall" ? (
            <div className="billing-operation-list">
              {!heldBills.length && <div className="empty-search">No bills are currently on hold.</div>}
              {heldBills.map((bill) => (
                <div className="billing-operation-row" key={bill.id}>
                  <div><strong>{bill.customer?.name || "Walk-in customer"}</strong><small>{bill.cart.length} item(s) · {new Date(bill.heldAt).toLocaleString()}</small></div>
                  <button className="button primary small-button" onClick={() => recallHeldBill(bill)}>Recall</button>
                </div>
              ))}
            </div>
          ) : operationModal === "redeem" ? (
            redemptionLoading || !operationSale ? (
              <div className="empty-search">Loading invoice balance…</div>
            ) : (
              <>
                <p className="billing-selected-sale">
                  Invoice <strong>{operationSale.sale_number}</strong>
                  {" · "}Total ₹{money(operationSale.total_amount)}
                  {" · "}Paid ₹{money(operationSale.amount_paid ?? operationSale.paid_amount ?? 0)}
                  {" · "}Unpaid ₹{money(invoiceRedemptionBalance)}
                </p>
                {operationSale.status !== "completed" ? (
                  <p className="loyalty-error" role="alert">Points can only be redeemed on a completed invoice.</p>
                ) : invoiceRedemptionBalance <= 0 ? (
                  <p className="loyalty-error" role="alert">This invoice has no unpaid balance available for points redemption.</p>
                ) : !operationSale.customer_id ? (
                  <p className="loyalty-error" role="alert">Select a customer on the invoice before redeeming points.</p>
                ) : !redemptionSettings?.is_enabled ? (
                  <p className="loyalty-error" role="alert">Loyalty points are not enabled for this branch.</p>
                ) : redemptionAvailablePoints <= 0 ? (
                  <p className="loyalty-error" role="alert">This customer has no available loyalty points.</p>
                ) : (
                  <>
                    <label className="field">
                      <span>Points to redeem ({redemptionAvailablePoints} available)</span>
                      <input
                        type="number"
                        min="1"
                        max={redemptionAvailablePoints}
                        step="1"
                        value={redemptionPoints}
                        onChange={(event) => setRedemptionPoints(event.target.value)}
                      />
                    </label>
                    <p className="billing-selected-sale">
                      Discount ₹{money(selectedRedemptionPoints * redemptionValuePerPoint)}
                    </p>
                    <div className="modal-actions">
                      <button className="button secondary" onClick={() => setOperationModal(null)}>Cancel</button>
                      <button
                        className="button primary"
                        disabled={!canRedeemInvoice || !Number.isInteger(selectedRedemptionPoints) || selectedRedemptionPoints <= 0 || selectedRedemptionPoints > redemptionAvailablePoints || redemptionSaving}
                        onClick={submitInvoiceRedemption}
                      >
                        {redemptionSaving ? "Redeeming…" : "Redeem points"}
                      </button>
                    </div>
                  </>
                )}
              </>
            )
          ) : operationModal === "return" && operationSale ? (
            <>
              <div className="billing-operation-list">
                {operationSale.items.map((item) => {
                  const product = products.find((entry) => entry.id === item.product_id);
                  const returnable = Number(item.quantity) - Number(item.returned_quantity || 0);
                  return (
                    <label className="billing-return-row" key={item.id}>
                      <span><strong>{product?.name || `Product ${item.product_id}`}</strong><small>Returnable {returnable} of {item.quantity} · ₹{money(item.unit_price)} each</small></span>
                      <input type="number" min="0" max={returnable} step="0.001" value={returnQuantities[item.id] || ""} disabled={returnable <= 0} aria-label={`Return quantity for ${product?.name || item.product_id}`} onChange={(event) => setReturnQuantities((current) => ({ ...current, [item.id]: event.target.value }))} />
                    </label>
                  );
                })}
              </div>
              <div className="billing-modal-fields">
                <label className="field"><span>Return reason</span><textarea value={operationReason} onChange={(event) => setOperationReason(event.target.value)} maxLength="2000" /></label>
                <label className="toggle-option"><input type="checkbox" checked={restockReturn} onChange={(event) => setRestockReturn(event.target.checked)} /><span><strong>Restock returned medicines</strong></span></label>
              </div>
              <div className="modal-actions">
                <button className="button secondary" onClick={() => setOperationSale(null)}>Back</button>
                <button className="button primary" onClick={submitSalesReturn}>Record return</button>
              </div>
            </>
          ) : operationModal === "return" ? (
            <>
              <label className="billing-history-search"><input value={operationSearch} onChange={(event) => setOperationSearch(event.target.value)} placeholder="Search invoice number" /></label>
              <div className="billing-operation-list">
                {matchingSales.filter((sale) => sale.status === "completed").map((sale) => (
                  <button className="billing-operation-row selectable" key={sale.id} onClick={() => setOperationSale(sale)}>
                    <span><strong>{sale.sale_number} · ₹{money(sale.total_amount)}</strong><small>{sale.sale_date} · {sale.payment_mode}</small></span>
                  </button>
                ))}
                {!matchingSales.filter((sale) => sale.status === "completed").length && <div className="empty-search">No completed invoices found.</div>}
              </div>
            </>
          ) : operationModal === "cancel" && operationSale ? (
            <>
              <p className="billing-selected-sale">Invoice <strong>{operationSale.sale_number}</strong> · ₹{money(operationSale.total_amount)}</p>
              <label className="field billing-reason"><span>Cancellation reason <i>*</i></span><textarea value={operationReason} onChange={(event) => setOperationReason(event.target.value)} maxLength="2000" required /></label>
              <div className="modal-actions">
                <button className="button secondary" onClick={() => setOperationSale(null)}>Back</button>
                <button className="button danger-button" disabled={!operationReason.trim()} onClick={cancelSelectedSale}>Cancel invoice</button>
              </div>
            </>
          ) : operationModal === "history" ? (
            <>
              {historyCustomer && <p className="billing-history-customer">{historyCustomer.name}{historyCustomer.phone ? ` · ${historyCustomer.phone}` : ""}</p>}
              <label className="billing-history-search"><input value={operationSearch} onChange={(event) => setOperationSearch(event.target.value)} placeholder="Search invoice number" /></label>
              <div className="billing-operation-list">
                {(historyCustomer ? customerHistory : matchingSales).filter((sale) =>
                  `${sale.sale_number} ${sale.status}`.toLowerCase().includes(operationSearch.toLowerCase()),
                ).map((sale) => (
                  <div className="billing-operation-row" key={sale.id}>
                    <div>
                      <strong>{sale.sale_number} · ₹{money(sale.total_amount)}</strong>
                      <small>{sale.sale_date} · {sale.status} · {sale.payment_mode} · Due ₹{money(unpaidBalance(sale))}</small>
                      <small>{sale.items.map((item) => products.find((entry) => entry.id === item.product_id)?.name || `Product ${item.product_id}`).join(", ")}</small>
                    </div>
                    <button className="button secondary small-button" onClick={() => openInvoice(sale)}>Print</button>
                    {sale.status === "completed" && (
                      <>
                        <button className="text-button" onClick={() => {
                          setOperationSale(sale);
                          setOperationModal("return");
                          setOperationReason("");
                          setReturnQuantities({});
                        }}>Return</button>
                        {sale.customer_id && (
                          <button className="text-button" onClick={() => openInvoiceRedemption(sale)}>Redeem points</button>
                        )}
                        <button className="text-button danger-text" onClick={() => {
                          setOperationSale(sale);
                          setOperationModal("cancel");
                          setOperationReason("");
                        }}>Cancel</button>
                      </>
                    )}
                  </div>
                ))}
                {!(historyCustomer ? customerHistory : matchingSales).length && <div className="empty-search">No sales found.</div>}
              </div>
            </>
          ) : (
            <>
              <label className="billing-history-search"><input value={operationSearch} onChange={(event) => {
                setOperationSearch(event.target.value);
                setOperationSale(null);
              }} placeholder="Search invoice number" /></label>
              <div className="billing-operation-list">
                {matchingSales.filter((sale) => sale.status === "completed").map((sale) => (
                  <button className={`billing-operation-row selectable ${operationSale?.id === sale.id ? "selected" : ""}`} key={sale.id} onClick={() => setOperationSale(sale)}>
                    <span><strong>{sale.sale_number} · ₹{money(sale.total_amount)}</strong><small>{sale.sale_date} · {sale.payment_mode}</small></span>
                  </button>
                ))}
                {!matchingSales.filter((sale) => sale.status === "completed").length && <div className="empty-search">No completed invoices found.</div>}
              </div>
              {operationSale && (
                <label className="field billing-reason"><span>Cancellation reason <i>*</i></span><textarea value={operationReason} onChange={(event) => setOperationReason(event.target.value)} maxLength="2000" required /></label>
              )}
              {operationSale && <div className="modal-actions"><button className="button danger-button" disabled={!operationReason.trim()} onClick={cancelSelectedSale}>Cancel invoice and restore stock</button></div>}
            </>
          )}
        </section>
      </div>
    )}
    <InvoicePrint sale={receipt} company={companyProfile} products={products} customers={customers} />
    </>
  );
}
