import { useEffect, useState } from "react";
import { API_BASE, api } from "./api.js";

const EMPTY_PROFILE = {
  company_name: "",
  company_display_name: "",
  address_line1: "",
  address_line2: "",
  city: "",
  district: "",
  state: "",
  country: "India",
  pincode: "",
  phone_number: "",
  mobile_number: "",
  email: "",
  website: "",
  gstin: "",
  pan_number: "",
  drug_license_number_1: "",
  drug_license_number_2: "",
  fssai_license_number: "",
  invoice_prefix: "",
  invoice_footer: "",
  terms_and_conditions: "",
  default_print_format: "A4",
};

const FIELDS = [
  ["company_name", "Legal company name", "text", true],
  ["company_display_name", "Display name", "text"],
  ["address_line1", "Address line 1", "text"],
  ["address_line2", "Address line 2", "text"],
  ["city", "City", "text"],
  ["district", "District", "text"],
  ["state", "State", "text"],
  ["country", "Country", "text"],
  ["pincode", "Pincode", "text"],
  ["phone_number", "Phone number", "tel"],
  ["mobile_number", "Mobile number", "tel"],
  ["email", "Email", "email"],
  ["website", "Website", "url"],
  ["gstin", "GSTIN", "text"],
  ["pan_number", "PAN number", "text"],
  ["drug_license_number_1", "Drug license number 1", "text"],
  ["drug_license_number_2", "Drug license number 2", "text"],
  ["fssai_license_number", "FSSAI license number", "text"],
  ["invoice_prefix", "Invoice prefix", "text"],
  ["invoice_footer", "Invoice footer", "textarea"],
  ["terms_and_conditions", "Terms and conditions", "textarea"],
];

function profileForm(profile) {
  return Object.fromEntries(
    Object.entries(EMPTY_PROFILE).map(([field, initial]) => [
      field,
      profile?.[field] ?? initial,
    ]),
  );
}

export default function CompanyProfilePage() {
  const [form, setForm] = useState(EMPTY_PROFILE);
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState(null);
  const [logoVersion, setLogoVersion] = useState(0);

  useEffect(() => {
    api("/company-profile")
      .then((result) => {
        setProfile(result);
        if (result) setForm(profileForm(result));
      })
      .catch((error) => setNotice({ type: "error", text: error.message }))
      .finally(() => setLoading(false));
  }, []);

  async function saveProfile(event) {
    event.preventDefault();
    setSaving(true);
    setNotice(null);
    const payload = Object.fromEntries(
      Object.entries(form).map(([key, value]) => [
        key,
        key === "company_name" || key === "default_print_format"
          ? value
          : value.trim() || null,
      ]),
    );
    try {
      const saved = await api("/company-profile", {
        method: profile ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      setProfile(saved);
      setForm(profileForm(saved));
      setNotice({ type: "success", text: "Company profile saved." });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setSaving(false);
    }
  }

  async function uploadLogo(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      setNotice({ type: "error", text: "Logo must be 5 MB or smaller." });
      return;
    }
    setUploading(true);
    setNotice(null);
    const body = new FormData();
    body.append("file", file);
    try {
      const saved = await api("/company-profile/logo", {
        method: "POST",
        body,
      });
      setProfile(saved);
      setLogoVersion((version) => version + 1);
      setNotice({ type: "success", text: "Company logo uploaded." });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    } finally {
      setUploading(false);
    }
  }

  async function removeLogo() {
    try {
      await api("/company-profile/logo", { method: "DELETE" });
      setProfile((current) => ({ ...current, company_logo: null }));
      setNotice({ type: "success", text: "Company logo removed." });
    } catch (error) {
      setNotice({ type: "error", text: error.message });
    }
  }

  return (
    <section className="page-content company-profile-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">CONFIGURATION</div>
          <h1>Company profile</h1>
          <p>Business identity, licenses and default invoice printing settings.</p>
        </div>
      </div>
      {notice && (
        <div className={`notice ${notice.type}`} role="status">
          <span>{notice.type === "success" ? "✓" : "!"}</span>
          {notice.text}
          <button onClick={() => setNotice(null)} aria-label="Dismiss">×</button>
        </div>
      )}
      {loading ? (
        <div className="loading-line">Loading company profile…</div>
      ) : (
        <form className="panel company-profile-panel" onSubmit={saveProfile}>
          <div className="panel-heading">
            <div>
              <h2>Business details</h2>
              <p>{profile ? "Changes will be used on new printed invoices." : "Create the single company profile for this pharmacy."}</p>
            </div>
            <span className="required-hint">* Required</span>
          </div>
          <div className="company-logo-row">
            <div className="company-logo-preview">
              {profile?.company_logo ? (
                <img
                  src={`${API_BASE}/company-profile/logo/image?v=${logoVersion}`}
                  alt="Company logo"
                />
              ) : (
                <span>Logo</span>
              )}
            </div>
            <div className="company-logo-actions">
              <strong>Invoice logo</strong>
              <small>PNG, JPG, JPEG or WEBP · Maximum 5 MB</small>
              <div>
                <label className="button secondary small-button">
                  {uploading ? "Uploading…" : "Upload logo"}
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp"
                    disabled={!profile || uploading}
                    onChange={uploadLogo}
                    hidden
                  />
                </label>
                {profile?.company_logo && (
                  <button type="button" className="text-button danger-text" onClick={removeLogo}>
                    Remove
                  </button>
                )}
              </div>
              {!profile && <small>Save the company profile before uploading a logo.</small>}
            </div>
          </div>
          <div className="form-grid company-profile-grid">
            {FIELDS.map(([name, label, type, required]) => (
              <label className={`field ${type === "textarea" ? "span-2" : ""}`} key={name}>
                <span>{label}{required && <i>*</i>}</span>
                {type === "textarea" ? (
                  <textarea
                    rows={3}
                    value={form[name]}
                    onChange={(event) => setForm({ ...form, [name]: event.target.value })}
                  />
                ) : (
                  <input
                    type={type}
                    required={required}
                    value={form[name]}
                    onChange={(event) => setForm({ ...form, [name]: event.target.value })}
                  />
                )}
              </label>
            ))}
            <label className="field">
              <span>Default print format</span>
              <select
                value={form.default_print_format}
                onChange={(event) => setForm({ ...form, default_print_format: event.target.value })}
              >
                {["A4", "A5", "80mm", "58mm"].map((format) => (
                  <option key={format} value={format}>{format}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="company-profile-footer">
            <small>Only one company profile is allowed. API access follows the existing application access policy.</small>
            <button className="button primary" type="submit" disabled={saving}>
              {saving ? "Saving…" : profile ? "Save changes" : "Create company profile"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
