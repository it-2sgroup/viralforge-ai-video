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

/** Clock time of an epoch-seconds timestamp: "10:47" today, "24/11 10:47" on another day, "" when unknown. */
export function fmtClock(ts) {
  const t = Number(ts || 0);
  if (!t) return "";
  const d = new Date(t * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return d.toDateString() === new Date().toDateString() ? hm : `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${hm}`;
}

/** Full local date and time with seconds, for tooltips. */
export function fmtFull(ts) {
  const t = Number(ts || 0);
  return t ? new Date(t * 1000).toLocaleString("vi-VN") : "";
}

/** "2 giờ 5 phút", "7 phút 30 giây", "45 giây" from a number of seconds. */
export function fmtDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec || 0)));
  if (s < 60) return `${s} giây`;
  const m = Math.floor(s / 60);
  if (m < 60) return s % 60 ? `${m} phút ${s % 60} giây` : `${m} phút`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} giờ ${m % 60} phút` : `${h} giờ`;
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
