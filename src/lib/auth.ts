// Browser side of the self-hosted email + password sign-in.
// The session token is kept in localStorage and sent as a Bearer token to /api/v1.

const STORAGE_KEY = 'fv_session';
type Listener = (signedIn: boolean) => void;
const listeners = new Set<Listener>();

export function getToken(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function setToken(token: string | null): void {
  if (token) localStorage.setItem(STORAGE_KEY, token);
  else localStorage.removeItem(STORAGE_KEY);
  listeners.forEach((l) => l(Boolean(token)));
}

/** Called whenever the user signs in or out (including when the server rejects an expired session). */
export function onSessionChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

// Another tab signed in or out.
if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => {
    if (e.key === STORAGE_KEY) listeners.forEach((l) => l(Boolean(e.newValue)));
  });
}

async function postJson(url: string, body: unknown): Promise<Record<string, unknown>> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data as { error?: string }).error || 'Something went wrong. Please try again.');
  return data;
}

export async function signIn(email: string, password: string): Promise<void> {
  const data = await postJson('/api/v1/auth/login', { email, password });
  setToken(String(data.token));
}

export async function signUp(displayName: string, email: string, password: string): Promise<void> {
  const data = await postJson('/api/v1/auth/register', { displayName, email, password });
  setToken(String(data.token));
}

export async function logOut(): Promise<void> {
  setToken(null);
}

function withAuth(init: RequestInit, token: string | null): RequestInit {
  const headers = new Headers(init.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (typeof init.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  return { ...init, headers };
}

/** fetch() as the signed-in user. Throws if nobody is signed in. */
export async function authFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const token = getToken();
  if (!token) throw new Error('Please sign in to continue.');
  const res = await fetch(input, withAuth(init, token));
  // The session expired or was revoked (password change, "sign out everywhere").
  if (res.status === 401 && getToken() === token) setToken(null);
  return res;
}

/** fetch() that adds the session when there is one; for pages that also work signed out. */
export async function optionalAuthFetch(input: string, init: RequestInit = {}): Promise<Response> {
  return fetch(input, withAuth(init, getToken()));
}
