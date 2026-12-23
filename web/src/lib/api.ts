// Typed fetch wrapper for the SlotGuard API.
//
// * Bearer token from localStorage.
// * Idempotency keys: a write gets ONE key per user intent, reused across automatic
//   retries, so a retried "Book" can never create a second booking.
// * 429 TOO_BUSY: honour Retry-After and retry (bounded).
// * 403 ADMISSION_REQUIRED: hand over to the waiting room, then retry with the token.

export class ApiError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;
  requestId?: string;
  retryAfter?: number;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}, requestId?: string, retryAfter?: number) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
}

export type Meta = { ms: number; status: number; requestId?: string; strategy?: string; table?: string; replayed: boolean; idemKey?: string; attempts: number };

type Options = {
  method?: string;
  body?: unknown;
  idem?: string | boolean;
  headers?: Record<string, string>;
  retry429?: number;
  signal?: AbortSignal;
};

const TOKEN_KEY = 'sg.token';
let token: string | null = typeof localStorage !== 'undefined' ? localStorage.getItem(TOKEN_KEY) : null;
let onUnauthorized: (() => void) | null = null;
let onAdmission: (() => Promise<string>) | null = null;

export const getToken = () => token;
export function setToken(t: string | null) {
  token = t;
  if (t) localStorage.setItem(TOKEN_KEY, t);
  else localStorage.removeItem(TOKEN_KEY);
}
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn;
}
export function setAdmissionHandler(fn: (() => Promise<string>) | null): void {
  onAdmission = fn;
}

export function newIdemKey(prefix = 'ui'): string {
  const rnd = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36);
  return `${prefix}-${rnd}`;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function request<T>(path: string, opts: Options = {}): Promise<{ data: T; meta: Meta }> {
  const method = opts.method ?? (opts.body !== undefined ? 'POST' : 'GET');
  const idemKey = opts.idem === true ? newIdemKey() : typeof opts.idem === 'string' ? opts.idem : undefined;
  const headers: Record<string, string> = { Accept: 'application/json', ...(opts.headers ?? {}) };
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;
  if (idemKey) headers['Idempotency-Key'] = idemKey;

  let attempts = 0;
  const maxRetry = opts.retry429 ?? (idemKey ? 2 : 0);
  let admissionTried = false;
  const t0 = performance.now();

  for (;;) {
    attempts += 1;
    const res = await fetch(path, { method, headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined, signal: opts.signal });
    const requestId = res.headers.get('X-Request-ID') ?? undefined;
    const ct = res.headers.get('content-type') ?? '';
    const payload = ct.includes('application/json') ? await res.json().catch(() => null) : await res.text();

    if (res.ok) {
      return {
        data: payload as T,
        meta: {
          ms: Math.round(performance.now() - t0),
          status: res.status,
          requestId,
          strategy: res.headers.get('X-Strategy') ?? undefined,
          table: res.headers.get('X-Booking-Table') ?? undefined,
          replayed: res.headers.get('Idempotent-Replayed') === 'true',
          idemKey,
          attempts,
        },
      };
    }

    const err = (payload && typeof payload === 'object' && 'error' in payload ? (payload as { error: { code: string; message: string; details?: Record<string, unknown> } }).error : null);
    const retryAfter = Number(res.headers.get('Retry-After') ?? '') || undefined;
    const apiErr = new ApiError(res.status, err?.code ?? `HTTP_${res.status}`, err?.message ?? (typeof payload === 'string' && payload ? payload : res.statusText), err?.details ?? {}, requestId, retryAfter);

    if (res.status === 429 && attempts <= maxRetry) {
      await sleep(Math.min(5, retryAfter ?? 1) * 1000);
      continue; // same Idempotency-Key: safe to replay
    }
    if (res.status === 403 && apiErr.code === 'ADMISSION_REQUIRED' && onAdmission && !admissionTried) {
      admissionTried = true;
      headers['X-Admission-Token'] = await onAdmission();
      continue;
    }
    if (res.status === 401 && token && onUnauthorized && !path.startsWith('/api/v1/auth/login')) onUnauthorized();
    throw apiErr;
  }
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  return (await request<T>(path, opts)).data;
}

export async function download(path: string, filename: string) {
  const res = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) throw new ApiError(res.status, 'DOWNLOAD_FAILED', 'download failed');
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : '';
};
