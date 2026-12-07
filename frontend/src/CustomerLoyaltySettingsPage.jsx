import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import LoyaltyRedemptionForm from "./LoyaltyRedemptionForm.jsx";

function settingsPath(warehouseId) {
  if (warehouseId == null) return "/loyalty/settings";
  const parsedId = Number(warehouseId);
  if (!Number.isInteger(parsedId) || parsedId <= 0) {
    throw new Error("Select a valid warehouse.");
  }
  const params = new URLSearchParams({ warehouse_id: String(parsedId) });
  return `/loyalty/settings?${params.toString()}`;
}

function mapSettings(response) {
  if (
    !response ||
    typeof response.is_enabled !== "boolean" ||
    response.points_per_currency == null ||
    response.redemption_value == null
  ) {
    throw new Error("The loyalty settings response is incomplete.");
  }
  return {
    warehouse_id: response.warehouse_id,
    is_enabled: response.is_enabled,
    points_per_currency: String(response.points_per_currency),
    redemption_value: String(response.redemption_value),
    updated_at: response.updated_at,
  };
}

export default function CustomerLoyaltySettingsPage({
  warehouseId,
  warehouseName,
  warehouseLoading,
}) {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const loadGeneration = useRef(0);
  const currentWarehouseId = useRef(warehouseId);
  currentWarehouseId.current = warehouseId;

  async function loadSettings() {
    const generation = ++loadGeneration.current;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const response = await api(settingsPath(warehouseId));
      const mapped = mapSettings(response);
      if (generation === loadGeneration.current) {
        setSettings(mapped);
        setForm({
          is_enabled: mapped.is_enabled,
          points_per_currency: mapped.points_per_currency,
          redemption_value: mapped.redemption_value,
        });
      }
    } catch (requestError) {
      if (generation === loadGeneration.current) {
        setSettings(null);
        setForm(null);
        setError(requestError.message);
      }
    } finally {
      if (generation === loadGeneration.current) setLoading(false);
    }
  }

  useEffect(() => {
    if (warehouseLoading) return;
    loadSettings();
    return () => { loadGeneration.current += 1; };
  }, [warehouseId, warehouseLoading]);

  async function saveSettings(event) {
    event.preventDefault();
    if (!form || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    const savingWarehouseId = warehouseId;
    try {
      const response = await api(settingsPath(warehouseId), {
        method: "PUT",
        body: JSON.stringify({
          is_enabled: form.is_enabled,
          points_per_currency: form.points_per_currency,
          redemption_value: form.redemption_value,
        }),
      });
      const mapped = mapSettings(response);
      if (currentWarehouseId.current === savingWarehouseId) {
        setSettings(mapped);
        setForm({
          is_enabled: mapped.is_enabled,
          points_per_currency: mapped.points_per_currency,
          redemption_value: mapped.redemption_value,
        });
        setNotice("Loyalty settings saved.");
      }
    } catch (requestError) {
      if (currentWarehouseId.current === savingWarehouseId) {
        setError(requestError.message);
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="page-content loyalty-settings-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">CUSTOMER PROGRAM</div>
          <h1>Customer loyalty settings</h1>
          <p>
            Configure earning and redemption rules
            {warehouseName ? ` for ${warehouseName}` : " for the selected warehouse"}.
          </p>
        </div>
      </div>

      <section className="panel loyalty-settings-panel" aria-live="polite">
        <div className="panel-heading">
          <div>
            <h2>Program rules</h2>
            <p>
              {settings?.warehouse_id
                ? `Warehouse ID ${settings.warehouse_id}`
                : "Settings apply to the backend-selected default warehouse."}
            </p>
          </div>
        </div>

        {warehouseLoading || loading ? (
          <div className="loyalty-state" role="status">Loading loyalty settings…</div>
        ) : error ? (
          <div className="loyalty-state loyalty-error" role="alert">
            <span>{error}</span>
            <button className="button secondary" onClick={loadSettings}>Retry</button>
          </div>
        ) : !settings || !form ? (
          <div className="loyalty-state">
            No loyalty settings were returned for this warehouse.
            <button className="button secondary" onClick={loadSettings}>Retry</button>
          </div>
        ) : (
          <form onSubmit={saveSettings}>
            {settings.updated_at == null && (
              <p className="loyalty-default-note">
                No saved configuration was found. These are the backend defaults.
              </p>
            )}
            {notice && <p className="loyalty-success" role="status">{notice}</p>}
            {error && <p className="loyalty-error" role="alert">{error}</p>}
            <div className="form-grid loyalty-form-grid">
              <label className="toggle-option loyalty-enabled-toggle">
                <input
                  type="checkbox"
                  checked={form.is_enabled}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      is_enabled: event.target.checked,
                    }))
                  }
                />
                <span>
                  <strong>Enable loyalty program</strong>
                  <small>Allow customers to earn and redeem points at this warehouse.</small>
                </span>
              </label>
              <label className="field">
                <span>Points per currency unit</span>
                <input
                  type="number"
                  min="0.0001"
                  max="10000"
                  step="0.0001"
                  required
                  value={form.points_per_currency}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      points_per_currency: event.target.value,
                    }))
                  }
                />
                <small>Backend field: points_per_currency</small>
              </label>
              <label className="field">
                <span>Currency per point</span>
                <input
                  type="number"
                  min="0.0001"
                  max="10000"
                  step="0.0001"
                  required
                  value={form.redemption_value}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      redemption_value: event.target.value,
                    }))
                  }
                />
                <small>Backend field: redemption_value</small>
              </label>
            </div>
            <div className="form-footer loyalty-form-footer">
              <button className="button primary" type="submit" disabled={saving}>
                {saving ? "Saving…" : "Save settings"}
              </button>
            </div>
          </form>
        )}
      </section>
      <LoyaltyRedemptionForm warehouseId={warehouseId} />
    </section>
  );
}
