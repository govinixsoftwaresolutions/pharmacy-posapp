const API_BASE =
  import.meta.env.VITE_API_BASE || "http://127.0.0.1:8000/api/v1";

export function imageUrl(productId, thumbnail = false) {
  return `${API_BASE}/products/${productId}/image${thumbnail ? "?thumbnail=true" : ""}`;
}

export function barcodeImageUrl(barcode) {
  return `${API_BASE}/barcodes/${encodeURIComponent(barcode)}/image`;
}

let refreshPromise;

function clearAccessToken() {
  window.localStorage.removeItem("access_token");
  window.dispatchEvent(new Event("auth:session-expired"));
}

async function refreshAccessToken() {
  if (!refreshPromise) {
    refreshPromise = fetch(`${API_BASE}/auth/refresh`, {
      method: "POST",
      credentials: "include",
    })
      .then(async (response) => {
        if (response.status === 401) {
          clearAccessToken();
          return null;
        }
        if (!response.ok) {
          throw new Error(`Token refresh failed (${response.status})`);
        }
        const body = await response.json();
        if (typeof body.access_token !== "string" || !body.access_token) {
          throw new Error("Token refresh returned an invalid access token.");
        }
        window.localStorage.setItem("access_token", body.access_token);
        return body.access_token;
      })
      .finally(() => {
        refreshPromise = undefined;
      });
  }
  return refreshPromise;
}

function request(path, options, token) {
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) headers.set("Authorization", `Bearer ${token}`);

  return fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers,
  });
}

export async function api(path, options = {}) {
  let token =
    typeof window !== "undefined"
      ? window.localStorage.getItem("access_token")
      : null;
  let response = await request(path, options, token);
  if (
    response.status === 401 &&
    !["/auth/login", "/auth/refresh", "/auth/logout"].includes(path)
  ) {
    const currentToken = window.localStorage.getItem("access_token");
    token =
      currentToken !== token ? currentToken : await refreshAccessToken();
    if (token) response = await request(path, options, token);
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      detail = Array.isArray(body.detail)
        ? body.detail.map((item) => item.msg).join(", ")
        : body.detail || detail;
    } catch {
      detail = response.statusText || detail;
    }
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  if (response.status === 204) return null;
  return response.json();
}

export async function logout() {
  try {
    await api("/auth/logout", { method: "POST" });
  } finally {
    window.localStorage.removeItem("access_token");
  }
}

export { API_BASE };
