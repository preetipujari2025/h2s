const BASE = import.meta.env.VITE_API_URL || "/api";

export async function apiGet(path) {
  const response = await fetch(`${BASE}${path}`);
  if (!response.ok) {
    throw new Error(`Request failed (${response.status}) for ${path}`);
  }
  return response.json();
}

export async function apiSend(path, { method = "POST", role, body } = {}) {
  const headers = {};
  if (role) headers["X-Role"] = role;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  const response = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status}) for ${path}`;
    try {
      const payload = await response.json();
      if (payload?.detail) detail = payload.detail;
    } catch {
      // keep the status-based message
    }
    throw new Error(detail);
  }
  return response.json();
}

const listeners = new Set();

export function onDataChanged(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function notifyDataChanged() {
  listeners.forEach((listener) => listener());
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function fmtInt(value) {
  return new Intl.NumberFormat("en-IN").format(value ?? 0);
}

export function fmtCurrency(value) {
  const amount = Number(value ?? 0);
  const formatted = new Intl.NumberFormat("en-IN", {
    maximumFractionDigits: 0,
  }).format(Math.abs(amount));
  return `${amount < 0 ? "-" : ""}₹${formatted}`;
}

export function fmtDate(isoDate) {
  if (!isoDate) return "—";
  const [year, month, day] = isoDate.split("-");
  return `${Number(day)} ${MONTHS[Number(month) - 1]} ${year}`;
}

export function fmtShortDate(isoDate) {
  const [, month, day] = isoDate.split("-");
  return `${Number(day)} ${MONTHS[Number(month) - 1]}`;
}

export function fmtDateTime(isoDateTime) {
  if (!isoDateTime) return "—";
  const [datePart, timePart = ""] = isoDateTime.split("T");
  const [year, month, day] = datePart.split("-");
  return `${Number(day)} ${MONTHS[Number(month) - 1]} ${year} · ${timePart.slice(0, 5)} UTC`;
}

export function fmtDecimal(value, places = 1) {
  if (value === null || value === undefined) return "—";
  return Number(value).toFixed(places);
}
