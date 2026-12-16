// API client: JSON in/out, CSRF header, readable Hungarian errors.
"use strict";

export class ApiError extends Error {
  constructor(message, status, data = {}) {
    super(message);
    this.status = status;          // 0 = network error
    this.data = data || {};
    this.errors = this.data.errors || [];
    this.errorId = this.data.error_id || null;
  }
}

const FALLBACK = {
  0: "Nem sikerült kapcsolódni a szerverhez. Ellenőrizd a hálózatot, vagy hogy fut-e az alkalmazás.",
  400: "Hibás kérés.",
  401: "A munkameneted lejárt, kérlek jelentkezz be újra.",
  403: "Nincs jogosultságod ehhez a művelethez.",
  404: "A kért elem nem található – lehet, hogy közben törölték.",
  409: "A művelet ütközik a jelenlegi állapottal.",
  422: "Hibás adatok.",
  500: "Váratlan szerverhiba történt.",
  503: "A szolgáltatás átmenetileg nem érhető el.",
};

let csrf = null;
let unauthorizedHandler = () => {};
export const setCsrf = (token) => { csrf = token; };
export const onUnauthorized = (fn) => { unauthorizedHandler = fn; };

export async function api(path, { method = "GET", body } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (csrf && method !== "GET") headers["X-CSRF-Token"] = csrf;
  let response;
  try {
    response = await fetch("/api" + path, {
      method, headers, credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(FALLBACK[0], 0);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const message = typeof data?.detail === "string" ? data.detail : (FALLBACK[response.status] || `A kérés sikertelen (${response.status}).`);
    const error = new ApiError(message, response.status, data);
    if (response.status === 401 && path !== "/login" && path !== "/session") unauthorizedHandler(error);
    throw error;
  }
  return data;
}

export const get = (path) => api(path);
export const post = (path, body) => api(path, { method: "POST", body });
export const put = (path, body) => api(path, { method: "PUT", body });
export const del = (path) => api(path, { method: "DELETE" });
export const patch = (path, body) => api(path, { method: "PATCH", body });
