// Verified-purchase tracking for Advanced Fit & Size Intelligence.
// A signed-in shopper's click-out to a brand store carries a random fv_ref code; the brand later
// reports which codes became orders or returns, which marks that shopper's fit feedback as verified.

import { getToken } from './auth.ts';

const REF_ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789';

/** 16 random characters from [a-z0-9] (crypto.getRandomValues, rejection-sampled so it stays uniform). */
export function newFitRef(length = 16): string {
  const out: string[] = [];
  const limit = 256 - (256 % REF_ALPHABET.length);
  while (out.length < length) {
    const bytes = crypto.getRandomValues(new Uint8Array(length * 2));
    for (const b of bytes) {
      if (b < limit && out.length < length) out.push(REF_ALPHABET[b % REF_ALPHABET.length]);
    }
  }
  return out.join('');
}

/** Appends fv_ref to a merchant URL (keeps its existing query string and hash). */
export function withFitRef(url: string, ref: string): string {
  try {
    const u = new URL(url);
    u.searchParams.set('fv_ref', ref);
    return u.href;
  } catch {
    return url;
  }
}

/**
 * Opens the brand store in a new tab. Call this synchronously inside the click handler so pop-up
 * blockers allow it. Signed-in shoppers get an fv_ref and a purchase intent is recorded in the
 * background; signed-out shoppers get the plain link, as before. The click counter is always bumped.
 */
export function openMerchantStore(productId: number, safeUrl: string, opts: { size?: string } = {}): void {
  const token = getToken();
  const ref = token ? newFitRef() : null;
  window.open(ref ? withFitRef(safeUrl, ref) : safeUrl, '_blank', 'noopener,noreferrer');
  void fetch(`/api/v1/products/${productId}/click`, { method: 'POST', keepalive: true }).catch(() => undefined);
  if (token && ref) {
    void fetch(`/api/v1/products/${productId}/purchase-intent`, {
      method: 'POST',
      keepalive: true,
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify(opts.size ? { ref, size: opts.size } : { ref }),
    }).catch(() => undefined);
  }
}
