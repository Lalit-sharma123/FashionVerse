/**
 * HTTP client for the Python fit-engine (see fit_engine/API.md).
 *
 * The engine is internal: Express authenticates the shopper, validates input and then calls the
 * engine with the shared X-Fit-Token. Engine failures surface to routes as FitEngineError so they
 * can answer 503 (engine down / 5xx) or pass a 4xx message through.
 */

const DEFAULT_URL = 'http://127.0.0.1:8200';

export const FIT_ENGINE_UNAVAILABLE = 'Fit intelligence is temporarily unavailable.';

export class FitEngineError extends Error {
  /** HTTP status our route should answer with. */
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function baseUrl(): string {
  return (process.env.FIT_ENGINE_URL || DEFAULT_URL).replace(/\/+$/, '');
}

interface CallOptions {
  method?: 'GET' | 'POST';
  body?: unknown;
  /** Milliseconds before the call is abandoned. */
  timeoutMs?: number;
}

/** Calls the engine and returns its JSON body plus status. Throws FitEngineError on failure. */
export async function callFitEngine<T = Record<string, unknown>>(
  path: string,
  { method = 'GET', body, timeoutMs = 20_000 }: CallOptions = {},
): Promise<{ status: number; data: T }> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = process.env.FIT_ENGINE_TOKEN;
  if (token) headers['X-Fit-Token'] = token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  let res: Response;
  try {
    res = await fetch(`${baseUrl()}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    console.warn(`Fit engine ${method} ${path} failed:`, err instanceof Error ? err.message : err);
    throw new FitEngineError(503, FIT_ENGINE_UNAVAILABLE);
  }

  const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  if (res.status >= 500 || res.status === 401 || res.status === 403) {
    // 401/403 means our token is misconfigured; the shopper cannot fix that, so treat it as an outage.
    console.warn(`Fit engine ${method} ${path} answered ${res.status}`);
    throw new FitEngineError(503, FIT_ENGINE_UNAVAILABLE);
  }
  if (res.status >= 400) {
    const detail = data?.error ?? data?.detail;
    const message =
      typeof detail === 'string' && detail.trim() ? detail.slice(0, 300) : 'The fit engine rejected this request.';
    throw new FitEngineError(res.status, message);
  }
  if (!data || typeof data !== 'object') {
    throw new FitEngineError(503, FIT_ENGINE_UNAVAILABLE);
  }
  return { status: res.status, data: data as T };
}

export const PREDICT_TIMEOUT_MS = 5_000;
