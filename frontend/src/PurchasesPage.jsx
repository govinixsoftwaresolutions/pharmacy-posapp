import { useEffect, useMemo, useState } from "react";
import { api, imageUrl } from "./api.js";

const today = new Date().toISOString().slice(0, 10);
const emptyDraft = {
  supplier_id: "",
  invoice_number: "",
  purchase_date: today,
  notes: "",
};

export default function PurchasesPage() {
  const [products, setProducts] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [orders, setOrders] = useState([]);
  const [draft, setDraft] = useState(emptyDraft);
  const [selectedProduct, setSelectedProduct] = useState("");
  const [batchForm, setBatchForm] = useState({
    batch_number: "",
    expiry_date: "",
    quantity: "1",
    unit_cost: "0",
    selling_price: "0",
  });
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [search, setSearch] = useState("");
  const [supplierDraft, setSupplierDraft] = useState(null);

  async function loadPage() {
    setLoading(true);
    try {
      const [productRows, supplierRows, orderRows] = await Promise.all([
        api("/products?limit=500"),
        api("/suppliers?limit=500"),
        api("/purchase-orders?limit=100"),
      ]);
      setProducts(productRows);
      setSuppliers(supplierRows.filter((supplier) => supplier.is_active));
      setOrders(orderRows);
      setNotice(null);
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadPage();
  }, []);

  const currentProduct = products.find(
    (product) => String(product.id) === String(selectedProduct),
  );
  const matches = useMemo(
    () =>
      products
        .filter((product) => product.is_active)
        .filter((product) =>
          `${product.name} ${product.generic_name || ""} ${product.sku}`
            .toLowerCase()
            .includes(search.toLowerCase()),
        )
        .slice(0, 6),
    [products, search],
  );

  function addItem(event) {
    event.preventDefault();
    if (!currentProduct) return;
    if (
      !batchForm.batch_number.trim() ||
      !batchForm.expiry_date ||
      batchForm.expiry_date <= today ||
      Number(batchForm.quantity) <= 0 ||
      Number(batchForm.unit_cost) < 0 ||
      Number(batchForm.selling_price) < 0
    ) {
      setNotice({ type: "error", text: "Enter a batch number, future expiry, quantity and valid prices." });
      return;
    }
    setItems((current) => [
      ...current,
      {
        key: `${Date.now()}-${Math.random()}`,
        product_id: currentProduct.id,
        product_name: currentProduct.name,
        product_image_path: currentProduct.product_image_path,
        ...batchForm,
      },
    ]);
    setBatchForm({
      batch_number: "",
      expiry_date: "",
      quantity: "1",
      unit_cost: String(currentProduct.purchase_price || "0"),
      selling_price: String(currentProduct.selling_price || "0"),
    });
    setSelectedProduct("");
    setSearch("");
  }

  async function createSupplier() {
    if (!supplierDraft?.name.trim()) return;
    setBusy(true);
    try {
      const supplier = await api("/suppliers", {
        method: "POST",
        body: JSON.stringify({
          name: supplierDraft.name.trim(),
          phone: supplierDraft.phone.trim() || null,
        }),
      });
      setSupplierDraft(null);
      await loadPage();
      setDraft((current) => ({ ...current, supplier_id: String(supplier.id) }));
      setNotice({ type: "success", text: `${supplier.name} added as a supplier.` });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function createOrder(event) {
    event.preventDefault();
    if (!items.length) {
      setNotice({ type: "error", text: "Add at least one product batch to this purchase." });
      return;
    }
    setBusy(true);
    try {
      const order = await api("/purchase-orders", {
        method: "POST",
        body: JSON.stringify({
          ...draft,
          supplier_id: Number(draft.supplier_id),
          items: items.map(({ product_id, batch_number, expiry_date, quantity, unit_cost, selling_price }) => ({
            product_id,
            batch_number,
            expiry_date,
            quantity,
            unit_cost,
            selling_price,
          })),
        }),
      });
      setDraft(emptyDraft);
      setItems([]);
      await loadPage();
      setNotice({
        type: "success",
        text: `Purchase order ${order.id} created. Receive it to add stock.`,
      });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function receiveOrder(orderId) {
    setBusy(true);
    try {
      const order = await api(`/purchase-orders/${orderId}/receive`, {
        method: "POST",
      });
      setOrders((current) =>
        current.map((entry) => (entry.id === order.id ? order : entry)),
      );
      setNotice({
        type: "success",
        text: `Purchase order ${order.id} received. Batch stock is now available for billing.`,
      });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function cancelOrder(orderId) {
    setBusy(true);
    try {
      const order = await api(`/purchase-orders/${orderId}/cancel`, {
        method: "POST",
      });
      setOrders((current) =>
        current.map((entry) => (entry.id === order.id ? order : entry)),
      );
      setNotice({
        type: "success",
        text: `Purchase order ${order.id} cancelled.`,
      });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="page-content">
      <div className="page-heading">
        <div>
          <div className="eyebrow">INVENTORY IN</div>
          <h1>Purchases & batch stock</h1>
          <p>Receive supplier purchases into dated, expiry-tracked medicine batches.</p>
        </div>
        <div className="heading-stats"><span className="stat-number">{orders.filter((order) => order.status === "draft").length}</span><span>awaiting receipt</span></div>
      </div>
      {notice && (
        <div className={`notice ${notice.type}`} role="status">
          <span>{notice.type === "success" ? "✓" : "!"}</span>
          {notice.text}
          <button onClick={() => setNotice(null)} aria-label="Dismiss">×</button>
        </div>
      )}

      <form className="panel purchase-form" onSubmit={createOrder}>
        <div className="panel-heading">
          <div><h2>New purchase order</h2><p>Each line creates a separate batch when received.</p></div>
          <span className="tax-chip">PO</span>
        </div>
        <div className="form-grid purchase-header-grid">
          <label className="field">
            <span>Supplier <i>*</i></span>
            <select value={draft.supplier_id} onChange={(e) => setDraft({ ...draft, supplier_id: e.target.value })} required>
              <option value="">Select a supplier</option>
              {suppliers.map((supplier) => <option value={supplier.id} key={supplier.id}>{supplier.name}</option>)}
            </select>
            <button type="button" className="dropdown-create" onClick={() => setSupplierDraft({ name: "", phone: "" })}>+ Add supplier</button>
          </label>
          <label className="field"><span>Supplier invoice</span><input value={draft.invoice_number} onChange={(e) => setDraft({ ...draft, invoice_number: e.target.value })} /></label>
          <label className="field"><span>Purchase date <i>*</i></span><input type="date" value={draft.purchase_date} onChange={(e) => setDraft({ ...draft, purchase_date: e.target.value })} required /></label>
          <label className="field span-2"><span>Notes</span><input value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} placeholder="Optional notes" /></label>
        </div>
        {supplierDraft && (
          <div className="supplier-quick-create">
            <div className="quick-create-heading"><strong>New supplier</strong><button type="button" onClick={() => setSupplierDraft(null)}>×</button></div>
            <div className="quick-create-fields">
              <label className="field"><span>Supplier name <i>*</i></span><input autoFocus value={supplierDraft.name} onChange={(e) => setSupplierDraft({ ...supplierDraft, name: e.target.value })} required /></label>
              <label className="field"><span>Phone</span><input value={supplierDraft.phone} onChange={(e) => setSupplierDraft({ ...supplierDraft, phone: e.target.value })} /></label>
              <button type="button" className="button primary small-button" disabled={busy || !supplierDraft.name.trim()} onClick={createSupplier}>Save supplier</button>
            </div>
          </div>
        )}

        <div className="purchase-line-builder">
          <div className="purchase-product-picker">
            <label className="field">
              <span>Search product <i>*</i></span>
              <input value={search} onChange={(e) => { setSearch(e.target.value); setSelectedProduct(""); }} placeholder="Search catalogue by product, generic or SKU" />
            </label>
            {search && !selectedProduct && (
              <div className="purchase-product-results">
                {matches.map((product) => (
                  <button type="button" key={product.id} onClick={() => {
                    setSelectedProduct(String(product.id));
                    setBatchForm((current) => ({
                      ...current,
                      unit_cost: String(product.purchase_price || "0"),
                      selling_price: String(product.selling_price || "0"),
                    }));
                  }}>
                    <span className="product-thumb">
                      {product.product_image_path ? <img src={imageUrl(product.id, true)} alt="" /> : "Rx"}
                    </span>
                    <span><strong>{product.name}</strong><small>{product.generic_name || product.sku}</small></span>
                    <b>₹{Number(product.purchase_price || 0).toFixed(2)}</b>
                  </button>
                ))}
                {!matches.length && <div className="empty-search">No products found.</div>}
              </div>
            )}
            {currentProduct && (
              <div className="selected-purchase-product">
                <span className="product-thumb">
                  {currentProduct.product_image_path ? <img src={imageUrl(currentProduct.id, true)} alt="" /> : "Rx"}
                </span>
                <span><strong>{currentProduct.name}</strong><small>{currentProduct.generic_name || currentProduct.sku}</small></span>
                <button type="button" className="text-button" onClick={() => { setSelectedProduct(""); setSearch(""); }}>Change</button>
              </div>
            )}
          </div>
          <div className="form-grid purchase-batch-grid">
            <label className="field"><span>Batch number <i>*</i></span><input value={batchForm.batch_number} onChange={(e) => setBatchForm({ ...batchForm, batch_number: e.target.value })} /></label>
            <label className="field"><span>Expiry date <i>*</i></span><input type="date" value={batchForm.expiry_date} onChange={(e) => setBatchForm({ ...batchForm, expiry_date: e.target.value })} /></label>
            <label className="field"><span>Quantity <i>*</i></span><input type="number" min="0.001" step="0.001" value={batchForm.quantity} onChange={(e) => setBatchForm({ ...batchForm, quantity: e.target.value })} /></label>
            <label className="field"><span>Unit cost <i>*</i></span><input type="number" min="0" step="0.01" value={batchForm.unit_cost} onChange={(e) => setBatchForm({ ...batchForm, unit_cost: e.target.value })} /></label>
            <label className="field"><span>Selling price <i>*</i></span><input type="number" min="0" step="0.01" value={batchForm.selling_price} onChange={(e) => setBatchForm({ ...batchForm, selling_price: e.target.value })} /></label>
            <button type="button" className="button secondary add-purchase-line" onClick={addItem} disabled={!currentProduct}>Add batch line</button>
          </div>
        </div>

        {!!items.length && (
          <div className="purchase-draft-lines">
            <div className="purchase-draft-title"><strong>Order lines</strong><span>{items.length} batches</span></div>
            {items.map((item) => (
              <div className="purchase-draft-row" key={item.key}>
                <span className="product-thumb">
                  {item.product_image_path ? <img src={imageUrl(item.product_id, true)} alt="" /> : "Rx"}
                </span>
                <span><strong>{item.product_name}</strong><small>{item.batch_number} · Expires {item.expiry_date}</small></span>
                <span>{item.quantity} units</span>
                <strong>₹{(Number(item.quantity) * Number(item.unit_cost)).toFixed(2)}</strong>
                <button type="button" className="remove-line" aria-label="Remove batch" onClick={() => setItems((current) => current.filter((line) => line.key !== item.key))}>×</button>
              </div>
            ))}
          </div>
        )}
        <div className="purchase-form-footer">
          {!suppliers.length && <span className="danger-text">Add an active supplier before creating an order.</span>}
          <button className="button primary" type="submit" disabled={busy || !suppliers.length}>{busy ? "Saving…" : "Create purchase order"}</button>
        </div>
      </form>

      <section className="panel purchase-orders-panel">
        <div className="panel-heading">
          <div><h2>Purchase orders</h2><p>Receive draft orders to add stock to batch inventory.</p></div>
          <span className="result-count">{orders.length} orders</span>
        </div>
        {loading ? <div className="loading-line">Loading purchases…</div> : (
          <div className="purchase-order-list">
            {orders.map((order) => (
              <article className="purchase-order-card" key={order.id}>
                <div className="purchase-order-top">
                  <div><strong>PO-{String(order.id).padStart(5, "0")}</strong><small>{order.invoice_number || "No supplier invoice"} · {order.purchase_date}</small></div>
                  <span className={`status-pill ${order.status === "received" ? "enabled" : "disabled"}`}>{order.status}</span>
                </div>
                <div className="purchase-order-items">
                  {order.items.map((item) => {
                    const product = products.find((entry) => entry.id === item.product_id);
                    return (
                      <div className="purchase-order-item" key={item.id}>
                        <span className="product-thumb">
                          {product?.product_image_path ? <img src={imageUrl(product.id, true)} alt="" /> : "Rx"}
                        </span>
                        <span><strong>{product?.name || `Product #${item.product_id}`}</strong><small>{item.batch_number || `Batch pending`} · {item.quantity} units</small></span>
                        <span>{item.expiry_date || "—"}</span>
                      </div>
                    );
                  })}
                </div>
                <div className="purchase-order-bottom">
                  <strong>Total ₹{Number(order.total_amount || 0).toFixed(2)}</strong>
                  {order.status === "draft" && <button className="button primary small-button" disabled={busy} onClick={() => receiveOrder(order.id)}>Receive stock</button>}
                  {order.status === "received" && <span className="received-label">Stock received</span>}
                  {order.status !== "cancelled" ? <button className="button secondary small-button" disabled={busy} onClick={() => cancelOrder(order.id)}>Cancel purchase</button> : <span className="received-label">Purchase cancelled</span>}
                </div>
              </article>
            ))}
            {!orders.length && <div className="empty-search">No purchase orders yet.</div>}
          </div>
        )}
      </section>
    </section>
  );
}
