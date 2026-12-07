/**
 * JARVIS X — typed API client.
 *
 * - Sends bearer access token from localStorage
 * - Transparently refreshes on 401 (single-flight)
 * - All responses are parsed as problem+json on error
 */
export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export class ApiError extends Error {
  status: number;
  type: string;
  detail: string;
  extra: Record<string, unknown>;
  constructor(status: number, body: Record<string, unknown>) {
    super(String(body.detail ?? body.title ?? "Request failed"));
    this.status = status;
    this.type = String(body.type ?? "error");
    this.detail = String(body.detail ?? this.message);
    this.extra = body;
  }
}

type TokenBundle = {
  access_token: string;
  refresh_token: string;
  token_type?: string;
};

const ACCESS_KEY = "jx_access";
const REFRESH_KEY = "jx_refresh";

export const tokens = {
  get access() {
    if (typeof window === "undefined") return null;
    return localStorage.getItem(ACCESS_KEY);
  },
  get refresh() {
    if (typeof window === "undefined") return null;
    return localStorage.getItem(REFRESH_KEY);
  },
  save(t: TokenBundle) {
    localStorage.setItem(ACCESS_KEY, t.access_token);
    localStorage.setItem(REFRESH_KEY, t.refresh_token);
  },
  clear() {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
  has() {
    return Boolean(typeof window !== "undefined" && localStorage.getItem(ACCESS_KEY));
  },
};

let refreshing: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      const rt = tokens.refresh;
      if (!rt) return false;
      try {
        const res = await fetch(`${API_BASE}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: rt }),
        });
        if (!res.ok) {
          tokens.clear();
          return false;
        }
        const data = (await res.json()) as TokenBundle;
        tokens.save(data);
        return true;
      } catch {
        return false;
      } finally {
        refreshing = null;
      }
    })();
  }
  return refreshing;
}

export async function api<T = unknown>(
  path: string,
  options: RequestInit & { json?: unknown } = {},
): Promise<T> {
  const doFetch = async (): Promise<Response> => {
    const headers = new Headers(options.headers);
    if (options.json !== undefined) {
      headers.set("Content-Type", "application/json");
    }
    const access = tokens.access;
    if (access) headers.set("Authorization", `Bearer ${access}`);
    const { json, ...rest } = options;
    return fetch(`${API_BASE}${path}`, {
      ...rest,
      headers,
      body: json !== undefined ? JSON.stringify(json) : (options.body as BodyInit | undefined),
      cache: "no-store",
    });
  };

  let res = await doFetch();
  if (res.status === 401 && tokens.refresh) {
    const ok = await tryRefresh();
    if (ok) res = await doFetch();
  }
  if (res.status === 204) return undefined as T;

  const text = await res.text();
  let body: Record<string, unknown> = {};
  if (text) {
    try {
      body = JSON.parse(text) as Record<string, unknown>;
    } catch {
      body = { detail: text.slice(0, 300) };
    }
  }
  if (!res.ok) {
    if (res.status === 401) tokens.clear();
    throw new ApiError(res.status, body);
  }
  return body as T;
}

/** Multipart/form-data helper (uploads). */
export async function apiForm<T = unknown>(path: string, form: FormData): Promise<T> {
  const headers = new Headers();
  const access = tokens.access;
  if (access) headers.set("Authorization", `Bearer ${access}`);
  let res = await fetch(`${API_BASE}${path}`, { method: "POST", headers, body: form });
  if (res.status === 401 && tokens.refresh) {
    const ok = await tryRefresh();
    if (ok) {
      const h2 = new Headers();
      const a2 = tokens.access;
      if (a2) h2.set("Authorization", `Bearer ${a2}`);
      res = await fetch(`${API_BASE}${path}`, { method: "POST", headers: h2, body: form });
    }
  }
  const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
}
