const API = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export function getToken(): string {
  if (typeof window === "undefined") return "";
  return sessionStorage.getItem("exbot_token") || "";
}

export function setToken(token: string) {
  sessionStorage.setItem("exbot_token", token);
}

export function clearToken() {
  sessionStorage.removeItem("exbot_token");
}

export class ApiError extends Error {}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const auth = getToken();
  if (auth) headers.set("Authorization", `Bearer ${auth}`);
  const response = await fetch(`${API}${path}`, { ...init, headers, cache: "no-store" });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail = data?.detail;
    throw new ApiError(typeof detail === "string" ? detail : "Request failed");
  }
  return data as T;
}

export const apiBase = API;
