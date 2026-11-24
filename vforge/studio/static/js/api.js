/**
 * Clean HTTP API Client, Session Token Store & XSS-safe Toast Helpers.
 * Zero external dependencies — native ES Module.
 */

const TOKEN_STORAGE_KEY = "flow_studio_token";

export function getAuthToken() {
  return localStorage.getItem(TOKEN_STORAGE_KEY) || "";
}

export function setAuthToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function escHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

export function escAttr(str) {
  return escHtml(str).replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

/** Inline SVG icon referencing the sprite defined in index.html. */
export function icon(name, extraClass = "") {
  return `<svg class="ic ${extraClass}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

export function showToast(message, kind = "info", durationMs = 3600) {
  const stack = document.getElementById("toastStack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  window.setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.2s";
    window.setTimeout(() => el.remove(), 220);
  }, durationMs);
}

export async function apiCall(path, method = "GET", body = null, { silentError = false } = {}) {
  const headers = {};
  const token = getAuthToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }

  let res;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: body ? (body instanceof FormData ? body : JSON.stringify(body)) : null,
    });
  } catch (err) {
    if (!silentError) {
      showToast(`Mất kết nối tới máy chủ Web Studio: ${err.message || err}`, "error");
    }
    return { ok: false, networkError: true };
  }

  if (res.status === 401) {
    return { ok: false, unauthorized: true, status: 401 };
  }

  let data = {};
  try {
    data = await res.json();
  } catch {
    data = { ok: res.ok };
  }

  if (!res.ok) {
    const detail = data.detail || data.error || `Lỗi HTTP ${res.status}`;
    if (!silentError) {
      showToast(detail, res.status === 409 ? "warning" : "error");
    }
    return { ...data, ok: false, status: res.status, detail };
  }

  return data;
}
