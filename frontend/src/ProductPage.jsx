import { useEffect, useMemo, useState } from "react";
import { API_BASE, api, barcodeImageUrl, imageUrl } from "./api.js";
import SearchDropdown from "./SearchDropdown.jsx";

const emptyForm = {
  id: null,
  category_id: "",
  sku: "",
  name: "",
  generic_name: "",
  generic_name_id: "",
  brand_id: "",
  manufacturer: "",
  manufacturer_id: "",
  dosage_form: "",
  strength: "",
  hsn_code_id: "",
  gst_rate_id: "",
  gst_percentage: "0",
  unit: "",
  unit_id: "",
  mrp: "0",
  purchase_price: "0",
  selling_price: "0",
  minimum_stock: "0",
  reorder_level: "0",
  barcode: "",
  description: "",
  is_active: true,
};

const masterPaths = {
  categories: "/categories",
  manufacturers: "/manufacturers",
  brands: "/brands",
  genericNames: "/generic-names",
  hsn: "/hsn",
  gstRates: "/gst-rates",
  units: "/units",
};

function optionLabel(option) {
  return option.code
    ? `${option.code} — ${option.description}`
    : `${option.name}${option.rate !== undefined ? ` (${option.rate}%)` : ""}`;
}

export default function ProductPage() {
  const [form, setForm] = useState(emptyForm);
  const [products, setProducts] = useState([]);
  const [masters, setMasters] = useState({});
  const [query, setQuery] = useState("");
  const [imageFile, setImageFile] = useState(null);
  const [imagePreview, setImagePreview] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState(null);
  const [masterDialog, setMasterDialog] = useState(null);
  const [masterName, setMasterName] = useState("");

  async function loadPage() {
    setLoading(true);
    try {
      const [productRows, ...masterRows] = await Promise.all([
        api("/products?limit=100"),
        ...Object.values(masterPaths).map((path) => api(`${path}?limit=500`)),
      ]);
      setProducts(productRows);
      setMasters(
        Object.fromEntries(
          Object.keys(masterPaths).map((key, index) => [key, masterRows[index]]),
        ),
      );
      if (!form.id && !form.hsn_code_id && !form.gst_rate_id) {
        const zeroRate = (masterRows[5] || []).find(
          (rate) => Number(rate.rate) === 0,
        );
        if (zeroRate) {
          setForm((current) => ({
            ...current,
            gst_rate_id: String(zeroRate.id),
            gst_percentage: String(zeroRate.rate),
          }));
        }
      }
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

  useEffect(
    () => () => {
      if (imagePreview.startsWith("blob:")) URL.revokeObjectURL(imagePreview);
    },
    [imagePreview],
  );

  function setField(key, value) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function saveMaster(event) {
    event.preventDefault();
    if (!masterDialog || !masterName.trim()) return;
    setBusy(true);
    try {
      const record = await api(masterPaths[masterDialog.key], {
        method: "POST",
        body: JSON.stringify({ name: masterName.trim(), is_active: true }),
      });
      setField(masterDialog.field, String(record.id));
      if (masterDialog.field === "generic_name_id") setField("generic_name", record.name);
      if (masterDialog.field === "manufacturer_id") setField("manufacturer", record.name);
      setMasterDialog(null);
      setMasterName("");
      await loadPage();
      setNotice({ type: "success", text: `${masterDialog.label} added.` });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  function showMasterDialog(key, label, field) {
    setMasterName("");
    setMasterDialog({ key, label, field });
  }

  const filteredProducts = useMemo(() => {
    const text = query.trim().toLowerCase();
    return products.filter(
      (product) =>
        !text ||
        [product.name, product.sku, product.generic_name, product.manufacturer, product.barcode]
          .filter(Boolean)
          .some((value) => value.toLowerCase().includes(text)),
    );
  }, [products, query]);

  function editProduct(product) {
    setForm({
      ...emptyForm,
      ...product,
      id: product.id,
      category_id: String(product.category_id),
      generic_name_id: product.generic_name_id ? String(product.generic_name_id) : "",
      brand_id: product.brand_id ? String(product.brand_id) : "",
      manufacturer_id: product.manufacturer_id ? String(product.manufacturer_id) : "",
      unit_id: product.unit_id ? String(product.unit_id) : "",
      hsn_code_id: product.hsn_code_id ? String(product.hsn_code_id) : "",
      gst_rate_id: product.gst_rate_id ? String(product.gst_rate_id) : "",
      is_active: product.is_active,
    });
    setImageFile(null);
    setImagePreview(product.product_image_path ? imageUrl(product.id) : "");
    setNotice(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function cancelEdit() {
    setForm(emptyForm);
    setImageFile(null);
    setImagePreview("");
  }

  async function submitProduct(event) {
    event.preventDefault();
    const categoryExists = (masters.categories || []).some(
      (item) => String(item.id) === String(form.category_id),
    );
    if (!categoryExists) {
      setNotice({ type: "error", text: "Select a valid product category." });
      return;
    }
    const selectedHsn = (masters.hsn || []).find(
      (item) => String(item.id) === String(form.hsn_code_id),
    );
    const selectedRate = (masters.gstRates || []).find(
      (item) => String(item.id) === String(form.gst_rate_id),
    );
    if (form.hsn_code_id && !selectedHsn) {
      setNotice({ type: "error", text: "Select a valid HSN code." });
      return;
    }
    if (form.gst_rate_id && !selectedRate) {
      setNotice({ type: "error", text: "Select a valid GST rate." });
      return;
    }
    if (selectedHsn && selectedRate && selectedHsn.gst_rate_id !== selectedRate.id) {
      setNotice({
        type: "error",
        text: "The selected GST rate does not match the HSN code.",
      });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const payload = {
        ...form,
        sku: form.sku.trim() || `MED-${Date.now()}`,
        unit: form.unit || "unit",
        category_id: Number(form.category_id),
        brand_id: form.brand_id ? Number(form.brand_id) : null,
        generic_name_id: form.generic_name_id ? Number(form.generic_name_id) : null,
        manufacturer_id: form.manufacturer_id ? Number(form.manufacturer_id) : null,
        unit_id: form.unit_id ? Number(form.unit_id) : null,
        hsn_code_id: form.hsn_code_id ? Number(form.hsn_code_id) : null,
        gst_rate_id: form.gst_rate_id ? Number(form.gst_rate_id) : null,
        barcode: form.barcode.trim() || null,
      };
      delete payload.id;
      const saved = await api(
        form.id ? `/products/${form.id}` : "/products",
        {
          method: form.id ? "PATCH" : "POST",
          body: JSON.stringify(payload),
        },
      );
      if (imageFile) {
        const upload = new FormData();
        upload.append("file", imageFile);
        await api(`/products/${saved.id}/image`, {
          method: "POST",
          body: upload,
        });
      }
      setForm({
        ...emptyForm,
        ...saved,
        id: saved.id,
        category_id: String(saved.category_id),
        brand_id: saved.brand_id ? String(saved.brand_id) : "",
        generic_name_id: saved.generic_name_id ? String(saved.generic_name_id) : "",
        manufacturer_id: saved.manufacturer_id ? String(saved.manufacturer_id) : "",
        unit_id: saved.unit_id ? String(saved.unit_id) : "",
        hsn_code_id: saved.hsn_code_id ? String(saved.hsn_code_id) : "",
        gst_rate_id: saved.gst_rate_id ? String(saved.gst_rate_id) : "",
      });
      setImageFile(null);
      setImagePreview(saved.product_image_path ? imageUrl(saved.id) : "");
      await loadPage();
      setNotice({ type: "success", text: `${saved.name} saved successfully.` });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function createBarcode() {
    if (!form.id) {
      setNotice({ type: "error", text: "Save the product before generating a barcode." });
      return;
    }
    const replacing = Boolean(form.barcode);
    if (replacing && !window.confirm("Replace this product's existing barcode?")) return;
    setBusy(true);
    try {
      const result = await api("/barcodes/generate", {
        method: "POST",
        body: JSON.stringify({
          product_id: form.id,
          symbology: "CODE128",
          replace: replacing,
        }),
      });
      setField("barcode", result.barcode);
      await loadPage();
      setNotice({ type: "success", text: "Barcode generated." });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function removeImage() {
    if (!form.id || !form.product_image_path) {
      setImageFile(null);
      setImagePreview("");
      return;
    }
    try {
      await api(`/products/${form.id}/image`, { method: "DELETE" });
      setForm((current) => ({ ...current, product_image_path: null }));
      setImageFile(null);
      setImagePreview("");
      await loadPage();
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  const hsnOptions = masters.hsn || [];
  const gstOptions = masters.gstRates || [];
  const selectedBarcodeUrl = form.barcode ? barcodeImageUrl(form.barcode) : "";

  return (
    <section className="page-content">
      <div className="page-heading">
        <div>
          <div className="eyebrow">CATALOGUE</div>
          <h1>Medicine products</h1>
          <p>Manage product details, classification, pricing and barcodes.</p>
        </div>
        <div className="heading-stats">
          <span className="stat-number">{products.length}</span>
          <span>products</span>
        </div>
      </div>

      {notice && (
        <div className={`notice ${notice.type}`} role="status">
          <span>{notice.type === "success" ? "✓" : "!"}</span>
          {notice.text}
          <button onClick={() => setNotice(null)} aria-label="Dismiss">
            ×
          </button>
        </div>
      )}

      <form className="product-layout" onSubmit={submitProduct}>
        <div className="product-main-column">
          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>Product information</h2>
                <p>Core details used across purchasing and billing.</p>
              </div>
              <span className="required-hint"><i>*</i> Required</span>
            </div>
            {loading ? (
              <div className="loading-line">Loading product masters…</div>
            ) : (
              <div className="form-grid">
                <label className="field span-2">
                  <span>Product name <i>*</i></span>
                  <input
                    value={form.name}
                    onChange={(event) => setField("name", event.target.value)}
                    required
                    maxLength={200}
                    placeholder="e.g. Paracetamol 500 mg"
                  />
                </label>
                <SearchDropdown
                  label="Category"
                  required
                  items={masters.categories || []}
                  value={form.category_id}
                  valueOf={(item) => item.id}
                  labelOf={(item) => item.name}
                  onChange={(value) => setField("category_id", String(value))}
                  onCreate={() => showMasterDialog("categories", "Category", "category_id")}
                />
                <label className="field">
                  <span>SKU <small>Auto-created if blank</small></span>
                  <input value={form.sku} onChange={(e) => setField("sku", e.target.value)} />
                </label>
                <SearchDropdown
                  label="Generic name"
                  items={masters.genericNames || []}
                  value={form.generic_name_id}
                  valueOf={(item) => item.id}
                  labelOf={(item) => item.name}
                  onChange={(value) => {
                    const selected = (masters.genericNames || []).find(
                      (item) => String(item.id) === String(value),
                    );
                    setForm((current) => ({
                      ...current,
                      generic_name_id: String(value),
                      generic_name: selected?.name || current.generic_name,
                    }));
                  }}
                  onCreate={() => showMasterDialog("genericNames", "Generic name", "generic_name_id")}
                />
                <SearchDropdown
                  label="Brand"
                  items={masters.brands || []}
                  value={form.brand_id}
                  valueOf={(item) => item.id}
                  labelOf={(item) => item.name}
                  onChange={(value) => setField("brand_id", String(value))}
                  onCreate={() => showMasterDialog("brands", "Brand", "brand_id")}
                />
                <SearchDropdown
                  label="Manufacturer"
                  items={masters.manufacturers || []}
                  value={form.manufacturer_id}
                  valueOf={(item) => item.id}
                  labelOf={(item) => item.name}
                  onChange={(value) => {
                    const selected = (masters.manufacturers || []).find(
                      (item) => String(item.id) === String(value),
                    );
                    setForm((current) => ({
                      ...current,
                      manufacturer_id: String(value),
                      manufacturer: selected?.name || current.manufacturer,
                    }));
                  }}
                  onCreate={() => showMasterDialog("manufacturers", "Manufacturer", "manufacturer_id")}
                />
                <label className="field">
                  <span>Dosage form</span>
                  <input
                    value={form.dosage_form || ""}
                    onChange={(e) => setField("dosage_form", e.target.value)}
                    placeholder="Tablet, syrup…"
                  />
                </label>
                <label className="field">
                  <span>Strength</span>
                  <input
                    value={form.strength || ""}
                    onChange={(e) => setField("strength", e.target.value)}
                    placeholder="500 mg"
                  />
                </label>
                <SearchDropdown
                  label="Unit"
                  items={masters.units || []}
                  value={form.unit_id}
                  valueOf={(item) => item.id}
                  labelOf={(item) => item.name}
                  onChange={(value) => {
                    const selected = (masters.units || []).find(
                      (item) => String(item.id) === String(value),
                    );
                    setForm((current) => ({
                      ...current,
                      unit_id: String(value),
                      unit: selected?.name || current.unit,
                    }));
                  }}
                  placeholder="Search unit"
                  onCreate={() => showMasterDialog("units", "Unit", "unit_id")}
                />
              </div>
            )}
          </section>

          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>HSN & tax configuration</h2>
                <p>Tax rates are loaded from configured GST masters.</p>
              </div>
              <span className="tax-chip">GST</span>
            </div>
            <div className="form-grid">
              <SearchDropdown
                label="HSN code"
                items={hsnOptions}
                value={form.hsn_code_id}
                valueOf={(item) => item.id}
                labelOf={optionLabel}
                onChange={(value) => {
                  const hsn = hsnOptions.find((item) => String(item.id) === String(value));
                  setForm((current) => ({
                    ...current,
                    hsn_code_id: String(value),
                    gst_rate_id: hsn ? String(hsn.gst_rate_id) : current.gst_rate_id,
                    gst_percentage: hsn
                      ? String(hsn.igst_percentage)
                      : current.gst_percentage,
                  }));
                }}
              />
              <SearchDropdown
                label="GST rate"
                required={!form.hsn_code_id}
                items={gstOptions}
                value={form.gst_rate_id}
                valueOf={(item) => item.id}
                labelOf={optionLabel}
                onChange={(value) => {
                  const rate = gstOptions.find((item) => String(item.id) === String(value));
                  setForm((current) => ({
                    ...current,
                    gst_rate_id: String(value),
                    hsn_code_id: "",
                    gst_percentage: rate ? String(rate.rate) : current.gst_percentage,
                  }));
                }}
              />
              <label className="field">
                <span>GST percentage</span>
                <div className="input-suffix">
                  <input value={form.gst_percentage} readOnly />
                  <b>%</b>
                </div>
              </label>
              {form.hsn_code_id && (
                <div className="tax-breakdown">
                  HSN split: CGST {hsnOptions.find((h) => String(h.id) === form.hsn_code_id)?.cgst_percentage ?? "—"}%
                  <span> · </span>
                  SGST {hsnOptions.find((h) => String(h.id) === form.hsn_code_id)?.sgst_percentage ?? "—"}%
                </div>
              )}
            </div>
          </section>

          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>Pricing & stock thresholds</h2>
                <p>Batch-level purchase and sale prices remain on stock batches.</p>
              </div>
            </div>
            <div className="form-grid four-columns">
              {[
                ["mrp", "MRP", "₹"],
                ["purchase_price", "Default purchase price", "₹"],
                ["selling_price", "Default selling price", "₹"],
                ["minimum_stock", "Minimum stock", ""],
                ["reorder_level", "Reorder level", ""],
              ].map(([key, label, prefix]) => (
                <label className="field" key={key}>
                  <span>{label}</span>
                  <div className={prefix ? "input-prefix" : ""}>
                    {prefix && <b>{prefix}</b>}
                    <input
                      type="number"
                      step={key.includes("stock") || key === "reorder_level" ? "0.001" : "0.01"}
                      min="0"
                      value={form[key] ?? "0"}
                      onChange={(e) => setField(key, e.target.value)}
                    />
                  </div>
                </label>
              ))}
            </div>
            <label className="field description-field">
              <span>Product description</span>
              <textarea
                rows="3"
                value={form.description || ""}
                onChange={(e) => setField("description", e.target.value)}
                placeholder="Add product notes or usage details"
              />
            </label>
          </section>
        </div>

        <aside className="product-aside">
          <section className="panel image-panel">
            <div className="panel-heading">
              <div>
                <h2>Product image</h2>
                <p>JPG, PNG or WebP · Up to 5 MB</p>
              </div>
            </div>
            <div className="image-drop">
              {imagePreview ? (
                <img src={imagePreview} alt="Product preview" />
              ) : (
                <div className="image-placeholder">
                  <span>＋</span>
                  <strong>Add a product photo</strong>
                  <small>Square images look best</small>
                </div>
              )}
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) {
                    setImageFile(file);
                    setImagePreview(URL.createObjectURL(file));
                  }
                }}
                aria-label="Upload product image"
              />
            </div>
            <div className="image-actions">
              <label className="button secondary small-button">
                {imagePreview ? "Replace image" : "Upload image"}
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    if (file) {
                      setImageFile(file);
                      setImagePreview(URL.createObjectURL(file));
                    }
                  }}
                  hidden
                />
              </label>
              {imagePreview && (
                <button type="button" className="text-button danger-text" onClick={removeImage}>
                  Remove
                </button>
              )}
            </div>
          </section>

          <section className="panel barcode-panel">
            <div className="panel-heading">
              <div>
                <h2>Barcode</h2>
                <p>Optional · Internal identifiers use Code 128</p>
              </div>
              <span className="barcode-icon">▥</span>
            </div>
            <label className="field">
              <span>Product barcode</span>
              <input
                value={form.barcode || ""}
                onChange={(e) => setField("barcode", e.target.value)}
                placeholder="Leave blank or enter a code"
              />
            </label>
            {selectedBarcodeUrl && (
              <div className="barcode-preview">
                <img src={selectedBarcodeUrl} alt={`Barcode ${form.barcode}`} />
                <code>{form.barcode}</code>
              </div>
            )}
            <button type="button" className="button secondary full-button" onClick={createBarcode} disabled={busy}>
              {form.barcode ? "↻  Regenerate barcode" : "＋  Generate barcode"}
            </button>
            {form.barcode && (
              <div className="barcode-links">
                <a href={selectedBarcodeUrl} download={`${form.barcode}.png`}>Download PNG</a>
                <a href={`${API_BASE}/barcodes/${encodeURIComponent(form.barcode)}/print`} target="_blank" rel="noreferrer">Print / PDF</a>
              </div>
            )}
            <p className="helper-text">
              EAN-13 is accepted only with a valid check digit. Generated internal codes are never fabricated EANs.
            </p>
          </section>

          <section className="panel status-panel">
            <div>
              <h2>Product status</h2>
              <p>Availability in search and billing</p>
            </div>
            <label className="switch-row">
              <span>{form.is_active ? "Active" : "Inactive"}</span>
              <input
                type="checkbox"
                checked={Boolean(form.is_active)}
                onChange={(e) => setField("is_active", e.target.checked)}
              />
            </label>
          </section>
        </aside>

        <div className="form-footer">
          <span>{form.id ? `Editing product #${form.id}` : "New product"}</span>
          <div>
            {form.id && (
              <button type="button" className="button secondary" onClick={cancelEdit}>
                Cancel
              </button>
            )}
            <button type="submit" className="button primary" disabled={busy}>
              {busy ? "Saving…" : form.id ? "Save changes" : "Save product"}
            </button>
          </div>
        </div>
      </form>

      <section className="panel product-table-panel">
        <div className="panel-heading table-heading">
          <div>
            <h2>Product catalogue</h2>
            <p>{filteredProducts.length} medicines</p>
          </div>
          <label className="table-search">
            <span>⌕</span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search product, SKU or barcode"
            />
          </label>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>PRODUCT</th>
                <th>HSN / GST</th>
                <th>SELLING PRICE</th>
                <th>STOCK ALERT</th>
                <th>STATUS</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {filteredProducts.map((product) => (
                <tr key={product.id}>
                  <td>
                    <div className="product-cell">
                      <div className="product-thumb">
                        {product.product_image_path && (
                          <img
                            src={imageUrl(product.id, true)}
                            alt=""
                            onError={(event) => (event.currentTarget.style.display = "none")}
                          />
                        )}
                        {!product.product_image_path && <span>Rx</span>}
                      </div>
                      <div>
                        <strong>{product.name}</strong>
                        <small>{product.sku} · {product.generic_name || "Generic not set"}</small>
                      </div>
                    </div>
                  </td>
                  <td>{(masters.hsn || []).find((hsn) => hsn.id === product.hsn_code_id)?.code || "—"} <small className="sub-cell">{product.gst_percentage}% GST</small></td>
                  <td>₹{Number(product.selling_price || 0).toFixed(2)}</td>
                  <td>{Number(product.minimum_stock || product.reorder_level || 0).toFixed(0)} units</td>
                  <td><span className={`status-pill ${product.is_active ? "enabled" : "disabled"}`}>{product.is_active ? "Active" : "Inactive"}</span></td>
                  <td><button className="text-button" onClick={() => editProduct(product)}>Edit</button></td>
                </tr>
              ))}
              {!filteredProducts.length && (
                <tr><td colSpan="6" className="empty-row">No products match your search.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      {masterDialog && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setMasterDialog(null);
        }}>
          <form className="master-modal" onSubmit={saveMaster}>
            <div className="modal-heading">
              <div><h2>Add {masterDialog.label.toLowerCase()}</h2><p>New values are immediately available in product forms.</p></div>
              <button type="button" onClick={() => setMasterDialog(null)} aria-label="Close">×</button>
            </div>
            <label className="field">
              <span>{masterDialog.label} name <i>*</i></span>
              <input autoFocus value={masterName} onChange={(event) => setMasterName(event.target.value)} maxLength="200" required />
            </label>
            <div className="modal-actions">
              <button type="button" className="button secondary" onClick={() => setMasterDialog(null)}>Cancel</button>
              <button type="submit" className="button primary" disabled={busy}>{busy ? "Adding…" : "Add value"}</button>
            </div>
          </form>
        </div>
      )}
    </section>
  );
}
