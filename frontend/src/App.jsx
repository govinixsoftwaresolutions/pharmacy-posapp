import { useEffect, useState } from "react";
import ProductPage from "./ProductPage.jsx";
import BillingPage from "./BillingPage.jsx";
import TaxMastersPage from "./TaxMastersPage.jsx";
import PurchasesPage from "./PurchasesPage.jsx";
import CompanyProfilePage from "./CompanyProfilePage.jsx";
import CustomerLoyaltySettingsPage from "./CustomerLoyaltySettingsPage.jsx";
import { api, logout } from "./api.js";

export default function App() {
  const [authUser, setAuthUser] = useState(null);
  const [authStatus, setAuthStatus] = useState("checking");
  const [authError, setAuthError] = useState("");
  const [page, setPage] = useState("billing");
  const [warehouses, setWarehouses] = useState([]);
  const [selectedWarehouseId, setSelectedWarehouseId] = useState(null);
  const [warehouseLoading, setWarehouseLoading] = useState(true);
  const [warehouseError, setWarehouseError] = useState("");

  useEffect(() => {
    let active = true;
    function handleSessionExpired() {
      if (!active) return;
      setAuthUser(null);
      setAuthStatus("signed-out");
      setAuthError("Your session is no longer valid. Please sign in again.");
    }

    window.addEventListener("auth:session-expired", handleSessionExpired);
    api("/auth/me")
      .then((user) => {
        if (!active) return;
        setAuthUser(user);
        setAuthStatus("signed-in");
        setAuthError("");
      })
      .catch((error) => {
        if (!active) return;
        setAuthUser(null);
        if (error.status === 401) {
          setAuthStatus("signed-out");
        } else {
          setAuthStatus("unavailable");
          setAuthError(`Unable to verify your session: ${error.message}`);
        }
      });
    return () => {
      active = false;
      window.removeEventListener("auth:session-expired", handleSessionExpired);
    };
  }, []);

  useEffect(() => {
    if (!authUser) {
      setWarehouseLoading(false);
      return undefined;
    }

    let active = true;
    setWarehouseLoading(true);
    api("/inventory/warehouses")
      .then((records) => {
        if (!Array.isArray(records)) {
          throw new Error("The warehouse API returned an invalid response.");
        }
        if (!active) return;
        const available = records.filter((warehouse) => warehouse.is_active);
        setWarehouses(available);
        const storedId = Number(window.localStorage.getItem("govinix-selected-warehouse-id"));
        const selected =
          available.find((warehouse) => warehouse.id === storedId) ||
          available.find((warehouse) => warehouse.is_default) ||
          available[0];
        setSelectedWarehouseId(selected?.id ?? null);
      })
      .catch((error) => {
        if (active) setWarehouseError(error.message);
      })
      .finally(() => {
        if (active) setWarehouseLoading(false);
      });
    return () => { active = false; };
  }, [authUser?.id]);

  async function signIn(username, password) {
    setAuthError("");
    try {
      const tokens = await api("/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      window.localStorage.setItem("access_token", tokens.access_token);
      const user = await api("/auth/me");
      setAuthUser(user);
      setAuthStatus("signed-in");
      setAuthError("");
    } catch (error) {
      setAuthError(error.message);
    }
  }

  async function retrySessionVerification() {
    setAuthStatus("checking");
    setAuthError("");
    try {
      const user = await api("/auth/me");
      setAuthUser(user);
      setAuthStatus("signed-in");
    } catch (error) {
      if (error.status === 401) {
        setAuthUser(null);
        setAuthStatus("signed-out");
      } else {
        setAuthStatus("unavailable");
        setAuthError(`Unable to verify your session: ${error.message}`);
      }
    }
  }

  async function signOut() {
    try {
      await logout();
    } catch (error) {
      setAuthError(`Logout could not be confirmed by the server: ${error.message}`);
    } finally {
      setAuthUser(null);
      setAuthStatus("signed-out");
    }
  }

  function changeWarehouse(event) {
    const value = event.target.value;
    const warehouseId = value ? Number(value) : null;
    setSelectedWarehouseId(warehouseId);
    if (warehouseId == null) {
      window.localStorage.removeItem("govinix-selected-warehouse-id");
    } else {
      window.localStorage.setItem("govinix-selected-warehouse-id", String(warehouseId));
    }
  }

  const selectedWarehouse = warehouses.find(
    (warehouse) => warehouse.id === selectedWarehouseId,
  );

  if (authStatus === "checking") {
    return <div className="auth-loading" role="status">Checking your session…</div>;
  }
  if (authStatus === "unavailable") {
    return (
      <main className="auth-screen">
        <section className="auth-card" aria-labelledby="session-error-title">
          <h1 id="session-error-title">Session verification unavailable</h1>
          <p>{authError}</p>
          <button className="button primary auth-submit" onClick={retrySessionVerification}>
            Retry
          </button>
        </section>
      </main>
    );
  }
  if (!authUser) {
    return <LoginScreen onLogin={signIn} error={authError} />;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark">G</div>
          <div>
            <strong>govinix</strong>
            <span>PHARMACY</span>
          </div>
        </div>
        <div className="nav-caption">WORKSPACE</div>
        <button
          className={`nav-item ${page === "billing" ? "active" : ""}`}
          onClick={() => setPage("billing")}
        >
          <span className="nav-icon">▦</span> Point of sale
          <kbd>F1</kbd>
        </button>
        <button
          className={`nav-item ${page === "products" ? "active" : ""}`}
          onClick={() => setPage("products")}
        >
          <span className="nav-icon">▣</span> Products
        </button>
        <button
          className={`nav-item ${page === "purchases" ? "active" : ""}`}
          onClick={() => setPage("purchases")}
        >
          <span className="nav-icon">⇣</span> Purchases
        </button>
        <button
          className={`nav-item ${page === "tax" ? "active" : ""}`}
          onClick={() => setPage("tax")}
        >
          <span className="nav-icon">%</span> HSN & GST
        </button>
        <button
          className={`nav-item ${page === "company" ? "active" : ""}`}
          onClick={() => setPage("company")}
        >
          <span className="nav-icon">⌂</span> Company profile
        </button>
        <button
          className={`nav-item ${page === "loyalty" ? "active" : ""}`}
          onClick={() => setPage("loyalty")}
        >
          <span className="nav-icon">★</span> Loyalty settings
        </button>
        <div className="sidebar-footer">
          <span className="status-dot" />
          API workspace
          <small>{selectedWarehouse?.name || "Warehouse not selected"}</small>
        </div>
      </aside>
      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            Workspace <span>/</span>{" "}
            <strong>
              {page === "billing"
                ? "Point of sale"
                : page === "company"
                  ? "Company profile"
                : page === "tax"
                  ? "HSN & GST masters"
                  : page === "purchases"
                    ? "Purchases"
                    : page === "loyalty"
                      ? "Customer loyalty settings"
                  : "Products"}
            </strong>
          </div>
          <div className="topbar-right">
            <label className="warehouse-select">
              <span>Warehouse</span>
              <select
                aria-label="Selected warehouse"
                value={selectedWarehouseId ?? ""}
                onChange={changeWarehouse}
                disabled={warehouseLoading || warehouses.length === 0}
              >
                {warehouses.length === 0 ? (
                  <option value="">
                    {warehouseLoading ? "Loading…" : "No active warehouses"}
                  </option>
                ) : (
                  warehouses.map((warehouse) => (
                    <option key={warehouse.id} value={warehouse.id}>
                      {warehouse.name}{warehouse.is_default ? " (Default)" : ""}
                    </option>
                  ))
                )}
              </select>
            </label>
            <span className="today-label">
              {new Intl.DateTimeFormat("en-IN", {
                weekday: "short",
                day: "2-digit",
                month: "short",
                year: "numeric",
              }).format(new Date())}
            </span>
            <div className="avatar" title={authUser.full_name}>
              {authUser.full_name
                .split(/\s+/)
                .slice(0, 2)
                .map((part) => part[0])
                .join("")
                .toUpperCase()}
            </div>
            <button className="button secondary small-button" onClick={signOut}>
              Logout
            </button>
          </div>
          {warehouseError && (
            <div className="warehouse-load-error" role="alert">
              {warehouseError}
            </div>
          )}
        </header>
        {page === "billing" ? (
          <BillingPage selectedWarehouseId={selectedWarehouseId} />
        ) : page === "company" ? (
          <CompanyProfilePage />
        ) : page === "loyalty" ? (
          <CustomerLoyaltySettingsPage
            warehouseId={selectedWarehouseId}
            warehouseName={selectedWarehouse?.name}
            warehouseLoading={warehouseLoading}
          />
        ) : page === "tax" ? (
          <TaxMastersPage />
        ) : page === "purchases" ? (
          <PurchasesPage />
        ) : (
          <ProductPage />
        )}
      </main>
    </div>
  );
}

function LoginScreen({ onLogin, error }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setSubmitting(true);
    try {
      await onLogin(username, password);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-screen">
      <form className="auth-card" onSubmit={submit}>
        <div className="brand-lockup auth-brand">
          <div className="brand-mark">G</div>
          <div>
            <strong>govinix</strong>
            <span>PHARMACY</span>
          </div>
        </div>
        <h1>Sign in</h1>
        <p>Sign in to continue to your pharmacy workspace.</p>
        {error && <div className="auth-error" role="alert">{error}</div>}
        <label className="field">
          <span>Username</span>
          <input
            autoComplete="username"
            autoFocus
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </label>
        <label className="field">
          <span>Password</span>
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        <button className="button primary auth-submit" disabled={submitting}>
          {submitting ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </main>
  );
}
