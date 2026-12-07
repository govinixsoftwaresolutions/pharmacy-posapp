import { useEffect, useState } from "react";
import { api } from "./api.js";

export default function TaxMastersPage() {
  const [rates, setRates] = useState([]);
  const [hsnCodes, setHsnCodes] = useState([]);
  const [rateValue, setRateValue] = useState("");
  const [hsnForm, setHsnForm] = useState({
    code: "",
    description: "",
    gst_rate_id: "",
  });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);

  async function loadMasters() {
    setLoading(true);
    try {
      const [gstRates, hsn] = await Promise.all([
        api("/gst-rates?limit=500&include_inactive=true"),
        api("/hsn?limit=500&include_inactive=true"),
      ]);
      setRates(gstRates);
      setHsnCodes(hsn);
      setNotice(null);
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadMasters();
  }, []);

  async function createRate(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await api("/gst-rates", {
        method: "POST",
        body: JSON.stringify({ rate: rateValue, is_active: true }),
      });
      setRateValue("");
      await loadMasters();
      setNotice({ type: "success", text: "GST rate added." });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function createHsn(event) {
    event.preventDefault();
    const rate = rates.find(
      (item) => String(item.id) === String(hsnForm.gst_rate_id),
    );
    if (!rate) {
      setNotice({ type: "error", text: "Select an active configured GST rate." });
      return;
    }
    setBusy(true);
    try {
      await api("/hsn", {
        method: "POST",
        body: JSON.stringify({
          ...hsnForm,
          gst_rate_id: Number(hsnForm.gst_rate_id),
          cgst_percentage: rate.cgst_percentage,
          sgst_percentage: rate.sgst_percentage,
          igst_percentage: rate.igst_percentage,
          is_active: true,
        }),
      });
      setHsnForm({ code: "", description: "", gst_rate_id: "" });
      await loadMasters();
      setNotice({ type: "success", text: "HSN code added." });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setBusy(false);
    }
  }

  async function toggleRate(rate) {
    try {
      await api(`/gst-rates/${rate.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !rate.is_active }),
      });
      await loadMasters();
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  async function toggleHsn(hsn) {
    try {
      await api(`/hsn/${hsn.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !hsn.is_active }),
      });
      await loadMasters();
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  const availableRates = rates.filter((rate) => rate.is_active);

  return (
    <section className="page-content">
      <div className="page-heading">
        <div>
          <div className="eyebrow">CONFIGURATION</div>
          <h1>HSN & GST masters</h1>
          <p>Maintain configurable tax rates and HSN classifications used by products and invoices.</p>
        </div>
        <div className="tax-master-counts">
          <span><strong>{rates.filter((item) => item.is_active).length}</strong> active rates</span>
          <span><strong>{hsnCodes.filter((item) => item.is_active).length}</strong> active HSN</span>
        </div>
      </div>
      {notice && (
        <div className={`notice ${notice.type}`} role="status">
          <span>{notice.type === "success" ? "✓" : "!"}</span>
          {notice.text}
          <button onClick={() => setNotice(null)} aria-label="Dismiss">×</button>
        </div>
      )}
      <div className="tax-master-grid">
        <section className="panel tax-master-panel">
          <div className="panel-heading">
            <div>
              <h2>GST rate configuration</h2>
              <p>CGST and SGST are split evenly; IGST uses the full configured rate.</p>
            </div>
            <span className="tax-chip">GST</span>
          </div>
          <form className="master-create-form" onSubmit={createRate}>
            <label className="field">
              <span>GST percentage <i>*</i></span>
              <div className="input-suffix">
                <input type="number" min="0" max="100" step="0.01" value={rateValue} onChange={(e) => setRateValue(e.target.value)} placeholder="e.g. 12" required />
                <b>%</b>
              </div>
            </label>
            <button type="submit" className="button primary" disabled={busy}>Add rate</button>
          </form>
          <div className="table-wrap">
            <table>
              <thead><tr><th>RATE</th><th>CGST</th><th>SGST</th><th>IGST</th><th>STATUS</th><th /></tr></thead>
              <tbody>
                {rates.map((rate) => (
                  <tr key={rate.id}>
                    <td><strong>{rate.rate}%</strong></td>
                    <td>{rate.cgst_percentage}%</td>
                    <td>{rate.sgst_percentage}%</td>
                    <td>{rate.igst_percentage}%</td>
                    <td><span className={`status-pill ${rate.is_active ? "enabled" : "disabled"}`}>{rate.is_active ? "Active" : "Inactive"}</span></td>
                    <td><button className="text-button" onClick={() => toggleRate(rate)}>{rate.is_active ? "Deactivate" : "Activate"}</button></td>
                  </tr>
                ))}
                {!rates.length && <tr><td className="empty-row" colSpan="6">No GST rates have been configured.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>

        <section className="panel tax-master-panel">
          <div className="panel-heading">
            <div>
              <h2>HSN classification</h2>
              <p>Configure valid 2, 4, 6 or 8 digit HSN codes against a tax rate.</p>
            </div>
            <span className="tax-chip">HSN</span>
          </div>
          <form className="hsn-create-form" onSubmit={createHsn}>
            <div className="form-grid">
              <label className="field">
                <span>HSN code <i>*</i></span>
                <input value={hsnForm.code} onChange={(e) => setHsnForm({ ...hsnForm, code: e.target.value })} pattern="\d{2}(\d{2}){0,3}" minLength="2" maxLength="8" placeholder="3004" required />
              </label>
              <label className="field">
                <span>Applicable GST rate <i>*</i></span>
                <select value={hsnForm.gst_rate_id} onChange={(e) => setHsnForm({ ...hsnForm, gst_rate_id: e.target.value })} required>
                  <option value="">Select configured rate</option>
                  {availableRates.map((rate) => <option value={rate.id} key={rate.id}>{rate.rate}% · CGST {rate.cgst_percentage}% / SGST {rate.sgst_percentage}%</option>)}
                </select>
              </label>
              <label className="field span-2">
                <span>Description <i>*</i></span>
                <input value={hsnForm.description} onChange={(e) => setHsnForm({ ...hsnForm, description: e.target.value })} placeholder="Classification description" required />
              </label>
            </div>
            <div className="hsn-submit-row">
              <span>Tax split is populated from the selected GST master.</span>
              <button type="submit" className="button primary" disabled={busy || !availableRates.length}>Add HSN code</button>
            </div>
          </form>
          <div className="table-wrap">
            <table>
              <thead><tr><th>HSN CODE</th><th>DESCRIPTION</th><th>GST</th><th>STATUS</th><th /></tr></thead>
              <tbody>
                {hsnCodes.map((hsn) => (
                  <tr key={hsn.id}>
                    <td><strong>{hsn.code}</strong></td>
                    <td className="hsn-description">{hsn.description}</td>
                    <td>{hsn.igst_percentage}%</td>
                    <td><span className={`status-pill ${hsn.is_active ? "enabled" : "disabled"}`}>{hsn.is_active ? "Active" : "Inactive"}</span></td>
                    <td><button className="text-button" onClick={() => toggleHsn(hsn)}>{hsn.is_active ? "Deactivate" : "Activate"}</button></td>
                  </tr>
                ))}
                {!hsnCodes.length && <tr><td className="empty-row" colSpan="5">No HSN codes have been configured.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      </div>
      {loading && <div className="loading-line">Loading tax masters…</div>}
      <p className="tax-master-footnote">Changing configured rates affects future billing. Completed invoices retain their original tax snapshot.</p>
    </section>
  );
}
