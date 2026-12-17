import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertCircle, ExternalLink, RefreshCw, ShoppingBag, Sparkles, Tag, Type, X } from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

export interface ShopLookProduct {
  id: number;
  name: string;
  brandName: string;
  priceInr: number;
  discountPct: number;
  imageUrl: string;
  merchantUrl: string;
  inStock: boolean;
}

export interface ShopLookItem {
  label: string;
  category: string;
  color: string;
  x: number;
  y: number;
  products: ShopLookProduct[];
}

interface LookData {
  postId: number;
  source: 'ai' | 'tags' | 'text';
  items: ShopLookItem[];
  lookForLess: ShopLookProduct[];
}

interface ShopTheLookProps {
  /** authorId is optional; when given, the author sees a "Re-scan" action. */
  post: { id: number; imageUrl: string; title: string; authorId?: number };
  currentUser: UserProfile | null;
  onClose: () => void;
  onOpenProduct?: (productId: number) => void;
}

const SOURCE_NOTE: Record<LookData['source'], { icon: typeof Tag; text: string }> = {
  tags: { icon: Tag, text: 'From the products the creator tagged' },
  ai: { icon: Sparkles, text: 'Spotted by AI in the photo. Matches may not be exact.' },
  text: { icon: Type, text: 'Matched from the post description. Matches may not be exact.' },
};

const inr = (n: number) => `₹${n.toLocaleString('en-IN')}`;
const salePrice = (p: ShopLookProduct) => (p.discountPct > 0 ? Math.round(p.priceInr * (1 - p.discountPct / 100)) : p.priceInr);

function safeHttpUrl(url: string): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.toString() : null;
  } catch {
    return null;
  }
}

/** Open the merchant page (must run synchronously inside the click) and count the click. */
function shopProduct(p: ShopLookProduct) {
  const url = safeHttpUrl(p.merchantUrl);
  if (!url) return;
  window.open(url, '_blank', 'noopener,noreferrer');
  void fetch(`/api/v1/products/${p.id}/click`, { method: 'POST', keepalive: true }).catch(() => {
    // Click tracking must never block shopping.
  });
}

function Price({ p }: { p: ShopLookProduct }) {
  return (
    <span className="flex flex-wrap items-baseline gap-x-1.5 tabular-nums whitespace-nowrap">
      <span className="text-sm font-semibold">{inr(salePrice(p))}</span>
      {p.discountPct > 0 && (
        <>
          <span className="text-xs text-neutral-400 line-through">{inr(p.priceInr)}</span>
          <span className="text-xs font-medium text-emerald-600 dark:text-emerald-400">{p.discountPct}% off</span>
        </>
      )}
    </span>
  );
}

function ShopButton({ p, compact = false }: { p: ShopLookProduct; compact?: boolean }) {
  const url = safeHttpUrl(p.merchantUrl);
  const disabled = !url || !p.inStock;
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => shopProduct(p)}
      className={`inline-flex items-center justify-center gap-1 rounded-lg font-semibold text-xs transition-colors shrink-0 ${
        compact ? 'w-full py-1.5' : 'px-3 py-1.5'
      } ${
        disabled
          ? 'bg-neutral-100 text-neutral-400 dark:bg-neutral-900 dark:text-neutral-600 cursor-not-allowed'
          : 'bg-violet-600 text-white hover:bg-violet-700'
      }`}
      aria-label={disabled ? `${p.name} is unavailable` : `Shop ${p.name} at ${p.brandName} (opens in a new tab)`}
    >
      {!p.inStock ? 'Sold out' : !url ? 'Unavailable' : (
        <>
          Shop <ExternalLink className="w-3 h-3" />
        </>
      )}
    </button>
  );
}

export function ShopTheLook({ post, currentUser, onClose, onOpenProduct }: ShopTheLookProps) {
  const [data, setData] = useState<LookData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [active, setActive] = useState<number | null>(null);
  const [rescanning, setRescanning] = useState(false);
  const itemRefs = useRef<Array<HTMLLIElement | null>>([]);
  const dialogRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await optionalAuthFetch(`/api/v1/posts/${post.id}/look`);
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || 'Could not load the shoppable pieces for this look.');
      setData(body as LookData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the shoppable pieces for this look.');
    } finally {
      setLoading(false);
    }
  }, [post.id]);

  useEffect(() => {
    void load();
  }, [load]);

  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCloseRef.current();
    };
    window.addEventListener('keydown', onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialogRef.current?.focus();
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
    };
  }, []);

  const canRescan =
    !!currentUser && (currentUser.id === post.authorId || currentUser.role === 'admin' || currentUser.role === 'moderator');

  const rescan = async () => {
    setRescanning(true);
    setError('');
    try {
      const res = await authFetch(`/api/v1/posts/${post.id}/look/refresh`, { method: 'POST' });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || 'Could not re-scan this look.');
      setData(body as LookData);
      setActive(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not re-scan this look.');
    } finally {
      setRescanning(false);
    }
  };

  const selectItem = (i: number) => {
    setActive(i);
    itemRefs.current[i]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };

  const items = data?.items ?? [];
  const hasShoppable = items.some((it) => it.products.length > 0) || (data?.lookForLess.length ?? 0) > 0;
  const note = data ? SOURCE_NOTE[data.source] : null;

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/60 flex items-end md:items-center justify-center md:p-6"
      onClick={onClose}
      role="presentation"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="shop-look-title"
        onClick={(e) => e.stopPropagation()}
        className="w-full md:max-w-4xl max-h-[90vh] md:max-h-[85vh] flex flex-col bg-white dark:bg-black text-neutral-900 dark:text-neutral-100 rounded-t-2xl md:rounded-xl outline-none border border-neutral-200 dark:border-neutral-800 shadow-xl overflow-hidden"
      >
        {/* Grabber (phone) */}
        <div className="md:hidden flex justify-center pt-2">
          <span className="w-10 h-1 rounded-full bg-neutral-300 dark:bg-neutral-700" />
        </div>

        {/* Header */}
        <div className="flex items-center gap-3 px-4 py-3 border-b border-neutral-200 dark:border-neutral-800">
          <ShoppingBag className="w-5 h-5 text-violet-600" />
          <div className="min-w-0 flex-1">
            <h2 id="shop-look-title" className="text-base font-semibold leading-tight">Shop the look</h2>
            <p className="text-xs text-neutral-500 truncate">{post.title}</p>
          </div>
          {canRescan && data && (
            <button
              type="button"
              onClick={rescan}
              disabled={rescanning}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg border border-neutral-200 dark:border-neutral-800 hover:bg-neutral-50 dark:hover:bg-neutral-900 disabled:opacity-50"
              title="Find the pieces again (for example after you tag products)"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${rescanning ? 'animate-spin' : ''}`} />
              Re-scan
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="w-8 h-8 rounded-full flex items-center justify-center hover:bg-neutral-100 dark:hover:bg-neutral-900"
            aria-label="Close"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto md:overflow-hidden md:flex">
          {/* Image with hotspots */}
          <div className="p-4 md:p-5 md:w-[45%] md:shrink-0 md:border-r border-neutral-200 dark:border-neutral-800 md:overflow-y-auto">
            <div className="relative mx-auto w-full max-w-[260px] md:max-w-none aspect-[4/5] rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900">
              <MediaImage src={post.imageUrl} alt={post.title} className="w-full h-full object-cover" />
              {!loading &&
                items.map((it, i) => (
                  <button
                    key={`${it.label}-${i}`}
                    type="button"
                    onClick={() => selectItem(i)}
                    style={{ left: `${it.x * 100}%`, top: `${it.y * 100}%` }}
                    className={`absolute -translate-x-1/2 -translate-y-1/2 w-7 h-7 rounded-full text-xs font-bold flex items-center justify-center shadow-md ring-2 transition-transform ${
                      active === i
                        ? 'bg-violet-600 text-white ring-white scale-110'
                        : 'bg-white/90 text-neutral-900 ring-white/60 hover:scale-110'
                    }`}
                    aria-label={`Item ${i + 1}: ${it.label}`}
                    aria-pressed={active === i}
                  >
                    {i + 1}
                  </button>
                ))}
            </div>
            {note && !loading && items.length > 0 && (
              <p className="mt-3 flex items-center justify-center md:justify-start gap-1.5 text-xs text-neutral-500">
                <note.icon className="w-3.5 h-3.5 shrink-0" />
                {note.text}
              </p>
            )}
          </div>

          {/* List */}
          <div className="flex-1 min-w-0 px-4 pb-6 md:p-5 md:overflow-y-auto">
            {loading ? (
              <div className="space-y-5" aria-busy="true" aria-label="Loading shoppable pieces">
                {[0, 1, 2].map((k) => (
                  <div key={k} className="animate-pulse">
                    <div className="h-4 w-40 rounded bg-neutral-200 dark:bg-neutral-800" />
                    <div className="mt-3 flex gap-3">
                      <div className="w-14 h-14 rounded-lg bg-neutral-200 dark:bg-neutral-800" />
                      <div className="flex-1 space-y-2 pt-1">
                        <div className="h-3 w-24 rounded bg-neutral-200 dark:bg-neutral-800" />
                        <div className="h-3 w-48 rounded bg-neutral-200 dark:bg-neutral-800" />
                        <div className="h-3 w-16 rounded bg-neutral-200 dark:bg-neutral-800" />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : error && !data ? (
              <div className="py-10 text-center">
                <AlertCircle className="w-8 h-8 mx-auto text-rose-500" strokeWidth={1.6} />
                <p className="mt-3 text-sm font-medium">{error}</p>
                <button
                  type="button"
                  onClick={() => void load()}
                  className="mt-4 px-4 py-2 text-sm font-semibold rounded-lg bg-violet-600 text-white hover:bg-violet-700"
                >
                  Try again
                </button>
              </div>
            ) : !hasShoppable ? (
              <div className="py-10 text-center">
                <ShoppingBag className="w-8 h-8 mx-auto text-neutral-400" strokeWidth={1.5} />
                <p className="mt-3 text-sm font-semibold">We couldn't spot shoppable pieces in this look</p>
                <p className="mt-1 text-xs text-neutral-500 max-w-xs mx-auto">
                  The creator hasn't tagged products, and nothing in our catalog matches this outfit yet.
                </p>
                {error && <p className="mt-3 text-xs text-rose-600">{error}</p>}
              </div>
            ) : (
              <>
                {error && (
                  <p className="mb-3 px-3 py-2 text-xs rounded-lg bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300">{error}</p>
                )}
                <ol className="space-y-3">
                  {items.map((it, i) => (
                    <li
                      key={`${it.label}-${i}`}
                      ref={(el) => {
                        itemRefs.current[i] = el;
                      }}
                      onClick={() => setActive(i)}
                      className={`rounded-xl border p-3 transition-colors ${
                        active === i
                          ? 'border-violet-500 bg-violet-50/60 dark:bg-violet-950/30'
                          : 'border-neutral-200 dark:border-neutral-800'
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <span
                          className={`w-6 h-6 rounded-full text-xs font-bold flex items-center justify-center shrink-0 ${
                            active === i ? 'bg-violet-600 text-white' : 'bg-neutral-900 text-white dark:bg-white dark:text-black'
                          }`}
                        >
                          {i + 1}
                        </span>
                        <div className="min-w-0">
                          <p className="text-sm font-semibold truncate">{it.label}</p>
                          <p className="text-xs text-neutral-500 truncate">
                            {[it.category, it.color].filter(Boolean).join(' · ')}
                          </p>
                        </div>
                      </div>
                      {it.products.length === 0 ? (
                        <p className="mt-2 text-xs text-neutral-500">No close match in our catalog yet.</p>
                      ) : (
                        <ul className="mt-3 space-y-2.5">
                          {it.products.map((p) => (
                            <li key={p.id} className="flex items-center gap-3">
                              <button
                                type="button"
                                onClick={() => onOpenProduct?.(p.id)}
                                disabled={!onOpenProduct}
                                className="flex items-center gap-3 min-w-0 flex-1 text-left disabled:cursor-default"
                              >
                                <span className="w-14 h-14 rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900 shrink-0">
                                  <MediaImage src={p.imageUrl} alt={p.name} className="w-full h-full object-cover" />
                                </span>
                                <span className="min-w-0">
                                  <span className="block text-xs text-neutral-500 truncate">{p.brandName}</span>
                                  <span className="block text-sm font-medium truncate">{p.name}</span>
                                  <Price p={p} />
                                </span>
                              </button>
                              <ShopButton p={p} />
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ol>

                {data && data.lookForLess.length > 0 && (
                  <section className="mt-6">
                    <h3 className="text-sm font-semibold">Get the look for less</h3>
                    <p className="text-xs text-neutral-500">Similar pieces at a lower price</p>
                    <div className="mt-3 flex gap-3 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                      {data.lookForLess.map((p) => (
                        <div key={p.id} className="w-36 shrink-0">
                          <button
                            type="button"
                            onClick={() => onOpenProduct?.(p.id)}
                            disabled={!onOpenProduct}
                            className="block w-full text-left disabled:cursor-default"
                          >
                            <span className="block aspect-square rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900">
                              <MediaImage src={p.imageUrl} alt={p.name} className="w-full h-full object-cover" />
                            </span>
                            <span className="mt-1.5 block text-xs text-neutral-500 truncate">{p.brandName}</span>
                            <span className="block text-xs font-medium truncate">{p.name}</span>
                            <Price p={p} />
                          </button>
                          <div className="mt-1.5">
                            <ShopButton p={p} compact />
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
