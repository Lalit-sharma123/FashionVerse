import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  AlertCircle,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Filter,
  Heart,
  Loader2,
  RotateCcw,
  ShoppingBag,
  Sparkles,
  Star,
  TriangleAlert,
  X,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import { openMerchantStore } from '../lib/fitTracking.ts';
import type { UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

// ---------- types (mirror src/services/shoppingAssistantService.ts) ----------

interface PickProduct {
  id: number;
  name: string;
  brandName: string;
  brandVerified: boolean;
  category: string;
  description: string;
  priceInr: number;
  discountPct: number;
  finalPriceInr: number;
  imageUrl: string;
  merchantUrl: string;
  colors: string[];
  sizes: string[];
  rating: number | null;
  reviewCount: number;
  inWishlist: boolean;
}

interface Pick {
  product: PickProduct;
  matchScore: number;
  reason: string;
  matched: string[];
  tradeoffs: string[];
}

interface AssistantResult {
  reply: string;
  need: unknown;
  understood: Array<{ key: string; label: string }>;
  funnel: { total: number; steps: Array<{ label: string; remaining: number }>; shortlisted: number };
  picks: Pick[];
  more: Pick[];
  relaxed: string[];
  followUp: { field: string; question: string; options: string[] } | null;
  source: 'ai' | 'rules';
}

type Turn =
  | { id: string; role: 'user'; text: string }
  | { id: string; role: 'assistant'; result: AssistantResult };

interface Props {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
}

const STORAGE_KEY = 'fv_shop_assistant_v1';
const MAX_TURNS = 30;
const MAX_LEN = 500;

const STARTERS = [
  'A breathable outfit for a summer office, under ₹5,000',
  'Something to wear to my cousin’s sangeet, size M, under 30k',
  'A work bag that fits my laptop',
  'A gift for my sister, budget ₹2,000',
  'Warm jacket for a Manali trip',
  'White sneakers, UK 7',
];

const inr = (n: number) => `₹${n.toLocaleString('en-IN')}`;
const newId = () => Math.random().toString(36).slice(2, 10);

/** Only open real web links from catalogue data (never javascript: or other schemes). */
function safeHttpUrl(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.href : null;
  } catch {
    return null;
  }
}

function loadSaved(): { turns: Turn[]; need: unknown } {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return { turns: [], need: null };
    const parsed = JSON.parse(raw) as { turns?: Turn[]; need?: unknown };
    return { turns: Array.isArray(parsed.turns) ? parsed.turns.slice(-MAX_TURNS) : [], need: parsed.need ?? null };
  } catch {
    return { turns: [], need: null };
  }
}

// ---------- component ----------

export function ShoppingAssistantView({ currentUser, onRequireSignIn }: Props) {
  const [turns, setTurns] = useState<Turn[]>(() => loadSaved().turns);
  const [need, setNeed] = useState<unknown>(() => loadSaved().need);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [lastRequest, setLastRequest] = useState<{ message: string; remove?: string } | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [wishBusy, setWishBusy] = useState<number | null>(null);
  const [notice, setNotice] = useState('');
  const latestRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const lastAssistant = [...turns].reverse().find((t): t is Extract<Turn, { role: 'assistant' }> => t.role === 'assistant');

  useEffect(() => {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ turns: turns.slice(-MAX_TURNS), need }));
    } catch {
      /* storage full or disabled: the conversation just won't survive a reload */
    }
  }, [turns, need]);

  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(''), 2500);
    return () => clearTimeout(t);
  }, [notice]);

  const scrollToLatest = () =>
    requestAnimationFrame(() => latestRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));

  const ask = async (message: string, remove?: string) => {
    const text = message.trim().slice(0, MAX_LEN);
    if (loading || (!text && !remove && turns.length > 0)) return;
    setError('');
    setLoading(true);
    setLastRequest({ message: text, remove });
    const history = turns
      .slice(-6)
      .map((t) => (t.role === 'user' ? `Shopper: ${t.text}` : `Assistant: ${t.result.reply}`));
    if (text) setTurns((prev): Turn[] => [...prev, { id: newId(), role: 'user' as const, text }].slice(-MAX_TURNS));
    scrollToLatest();
    try {
      const res = await optionalAuthFetch('/api/v1/assistant/shop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, need, remove, history }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error((data as { error?: string }).error || 'The assistant could not search right now.');
      const result = data as AssistantResult;
      setNeed(result.need);
      setTurns((prev) => [...prev, { id: newId(), role: 'assistant' as const, result }].slice(-MAX_TURNS));
      setLastRequest(null);
      scrollToLatest();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const retry = () => {
    if (!lastRequest) return;
    // The shopper's message is already in the thread; resend without duplicating it.
    if (lastRequest.message) setTurns((prev) => (prev.length && prev[prev.length - 1].role === 'user' ? prev.slice(0, -1) : prev));
    void ask(lastRequest.message, lastRequest.remove);
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!input.trim()) return;
    const text = input;
    setInput('');
    void ask(text);
  };

  const startOver = () => {
    setTurns([]);
    setNeed(null);
    setError('');
    setExpanded({});
    setLastRequest(null);
    inputRef.current?.focus();
  };

  const toggleWishlist = async (productId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setWishBusy(productId);
    try {
      const res = await authFetch(`/api/v1/products/${productId}/wishlist`, { method: 'POST' });
      const data = (await res.json().catch(() => ({}))) as { inWishlist?: boolean; error?: string };
      if (!res.ok || typeof data.inWishlist !== 'boolean') throw new Error(data.error || 'Could not update your wishlist.');
      const value = data.inWishlist;
      const patch = (p: Pick) => (p.product.id === productId ? { ...p, product: { ...p.product, inWishlist: value } } : p);
      setTurns((prev) =>
        prev.map((t) => (t.role === 'assistant' ? { ...t, result: { ...t.result, picks: t.result.picks.map(patch), more: t.result.more.map(patch) } } : t)),
      );
      setNotice(value ? 'Saved to your wishlist' : 'Removed from your wishlist');
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Could not update your wishlist.');
    } finally {
      setWishBusy(null);
    }
  };

  const shop = (p: PickProduct) => {
    const url = safeHttpUrl(p.merchantUrl);
    if (!url) {
      setNotice('This product has no store link yet.');
      return;
    }
    // Signed-in shoppers get an fv_ref so the brand can confirm the order (verified fit feedback).
    openMerchantStore(p.id, url);
  };

  const empty = turns.length === 0;

  return (
    <div className="max-w-[760px] mx-auto">
      {/* Header */}
      <div className="flex items-start justify-between gap-3 mb-5">
        <div className="flex items-start gap-3 min-w-0">
          <span className="shrink-0 w-11 h-11 rounded-2xl bg-gradient-to-br from-violet-500 via-fuchsia-500 to-amber-400 text-white flex items-center justify-center">
            <ShoppingBag className="w-5 h-5" strokeWidth={2} />
          </span>
          <div className="min-w-0">
            <h1 className="text-xl font-semibold leading-tight">Shopping Assistant</h1>
            <p className="text-sm text-neutral-500 dark:text-neutral-400">
              Tell me what you need. I'll check the whole catalogue and show only the few pieces that fit.
            </p>
          </div>
        </div>
        {!empty && (
          <button
            type="button"
            onClick={startOver}
            className="shrink-0 inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg border border-neutral-200 dark:border-neutral-800 hover:bg-neutral-50 dark:hover:bg-neutral-900"
          >
            <RotateCcw className="w-3.5 h-3.5" /> Start over
          </button>
        )}
      </div>

      {/* Empty state */}
      {empty && (
        <section className="rounded-2xl border border-neutral-200 dark:border-neutral-800 p-5 sm:p-6 mb-4">
          <p className="font-medium mb-1">What are you shopping for?</p>
          <p className="text-sm text-neutral-500 dark:text-neutral-400 mb-4">
            Describe it in your own words: the occasion, your budget, size, colours you like or avoid, anything that matters to you.
          </p>
          <div className="flex flex-wrap gap-2">
            {STARTERS.map((s) => (
              <button
                key={s}
                type="button"
                disabled={loading}
                onClick={() => void ask(s)}
                className="text-sm text-left px-3 py-2 rounded-xl bg-neutral-100 dark:bg-neutral-900 hover:bg-neutral-200 dark:hover:bg-neutral-800 disabled:opacity-50"
              >
                {s}
              </button>
            ))}
          </div>
          <button
            type="button"
            disabled={loading}
            onClick={() => void ask('')}
            className="mt-4 text-sm font-medium text-violet-600 dark:text-violet-400 hover:underline disabled:opacity-50"
          >
            Not sure yet? Help me narrow it down
          </button>
        </section>
      )}

      {/* Thread */}
      <div className="space-y-5">
        {turns.map((t, i) => {
          const isLatest = i === turns.length - 1;
          if (t.role === 'user') {
            return (
              <div key={t.id} ref={isLatest ? latestRef : undefined} className="flex justify-end scroll-mt-20">
                <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-violet-600 text-white px-4 py-2.5 text-sm">
                  {t.text}
                </p>
              </div>
            );
          }
          const r = t.result;
          const isCurrent = t === lastAssistant;
          return (
            <div key={t.id} ref={isLatest ? latestRef : undefined} className="space-y-3 scroll-mt-20">
              <div className="flex gap-2.5">
                <span className="shrink-0 mt-0.5 w-7 h-7 rounded-full bg-gradient-to-br from-violet-500 to-fuchsia-500 text-white flex items-center justify-center">
                  <Sparkles className="w-3.5 h-3.5" />
                </span>
                <div className="min-w-0 space-y-2">
                  <p className="text-sm leading-relaxed">{r.reply}</p>
                  <Funnel funnel={r.funnel} />
                  {r.relaxed.map((note) => (
                    <p key={note} className="flex gap-1.5 text-xs text-amber-700 dark:text-amber-400">
                      <TriangleAlert className="w-3.5 h-3.5 shrink-0 mt-px" /> {note}
                    </p>
                  ))}
                </div>
              </div>

              {r.picks.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  {r.picks.map((p, idx) => (
                    <PickCard
                      key={p.product.id}
                      pick={p}
                      rank={idx + 1}
                      wishBusy={wishBusy === p.product.id}
                      onWish={() => void toggleWishlist(p.product.id)}
                      onShop={() => shop(p.product)}
                    />
                  ))}
                </div>
              )}

              {r.more.length > 0 && (
                <div>
                  <button
                    type="button"
                    onClick={() => setExpanded((e) => ({ ...e, [t.id]: !e[t.id] }))}
                    className="inline-flex items-center gap-1 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white"
                  >
                    {expanded[t.id] ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                    {expanded[t.id] ? 'Hide other options' : `${r.more.length} other option${r.more.length === 1 ? '' : 's'}`}
                  </button>
                  {expanded[t.id] && (
                    <ul className="mt-2 divide-y divide-neutral-200 dark:divide-neutral-800 rounded-xl border border-neutral-200 dark:border-neutral-800">
                      {r.more.map((p) => (
                        <CompactRow
                          key={p.product.id}
                          pick={p}
                          wishBusy={wishBusy === p.product.id}
                          onWish={() => void toggleWishlist(p.product.id)}
                          onShop={() => shop(p.product)}
                        />
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {isCurrent && r.followUp && !loading && (
                <div className="rounded-xl bg-neutral-50 dark:bg-neutral-900/60 p-3">
                  <p className="text-sm font-medium mb-2">{r.followUp.question}</p>
                  <div className="flex flex-wrap gap-2">
                    {r.followUp.options.map((o) => (
                      <button
                        key={o}
                        type="button"
                        onClick={() => void ask(o)}
                        className="text-sm px-3 py-1.5 rounded-full border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-black hover:border-violet-500 hover:text-violet-700 dark:hover:text-violet-300"
                      >
                        {o}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          );
        })}

        {loading && (
          <div className="flex items-center gap-2 text-sm text-neutral-500">
            <Loader2 className="w-4 h-4 animate-spin" /> Checking the catalogue…
          </div>
        )}

        {error && (
          <div className="flex items-start gap-2 rounded-xl border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 p-3 text-sm text-red-700 dark:text-red-300">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span className="flex-1">{error}</span>
            {lastRequest && (
              <button type="button" onClick={retry} className="font-medium underline">
                Try again
              </button>
            )}
          </div>
        )}
      </div>

      {/* Composer */}
      <div className="sticky bottom-14 md:bottom-0 z-10 mt-6 -mx-4 sm:mx-0 px-4 sm:px-0 pt-2.5 pb-2.5 md:pb-5 bg-white/95 dark:bg-black/95 backdrop-blur border-t border-neutral-200 dark:border-neutral-800 sm:border-t-0">
        {lastAssistant && lastAssistant.result.understood.length > 0 && (
          <div className="flex items-center gap-1.5 overflow-x-auto pb-2 [scrollbar-width:none]">
            <span className="shrink-0 inline-flex items-center gap-1 text-xs text-neutral-500 pr-1">
              <Filter className="w-3 h-3" /> Looking for
            </span>
            {lastAssistant.result.understood.map((c) => (
              <span
                key={c.key}
                className="shrink-0 inline-flex items-center gap-1 text-xs pl-2.5 pr-1 py-1 rounded-full bg-violet-50 dark:bg-violet-950/50 text-violet-800 dark:text-violet-200 border border-violet-200 dark:border-violet-900"
              >
                {c.label}
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void ask('', c.key)}
                  aria-label={`Remove ${c.label}`}
                  title="Remove this filter"
                  className="p-0.5 rounded-full hover:bg-violet-200/70 dark:hover:bg-violet-800/60 disabled:opacity-40"
                >
                  <X className="w-3 h-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        <form onSubmit={onSubmit} className="flex items-end gap-2 rounded-2xl border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-950 p-2 shadow-sm focus-within:border-violet-500">
          <label htmlFor="shop-assistant-input" className="sr-only">
            Describe what you need
          </label>
          <textarea
            id="shop-assistant-input"
            ref={inputRef}
            rows={1}
            value={input}
            maxLength={MAX_LEN}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                onSubmit(e);
              }
            }}
            placeholder={empty ? 'e.g. a festive kurta under ₹4,000, size L, no yellow' : 'Refine: change the budget, size, colour, occasion…'}
            className="flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none max-h-32"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            aria-label="Send"
            className="shrink-0 w-9 h-9 rounded-xl bg-violet-600 text-white flex items-center justify-center disabled:opacity-40 hover:bg-violet-700"
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowUp className="w-4 h-4" />}
          </button>
        </form>
        {lastAssistant && (
          <p className="mt-1.5 text-[11px] text-neutral-400">
            {lastAssistant.result.source === 'ai' ? 'Ranked by FashionVerse AI' : 'Ranked by catalogue match'} · prices and sizes come straight from the store listing
          </p>
        )}
      </div>

      {notice && (
        <div role="status" className="fixed bottom-20 md:bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-full bg-neutral-900 text-white text-sm shadow-lg">
          {notice}
        </div>
      )}
    </div>
  );
}

// ---------- pieces ----------

function Funnel({ funnel }: { funnel: AssistantResult['funnel'] }) {
  const steps = funnel.steps.filter((s, i) => i > 0 || s.remaining !== funnel.total);
  if (!steps.length) return <p className="text-xs text-neutral-500">Checked {funnel.total} products</p>;
  return (
    <p className="text-xs text-neutral-500 dark:text-neutral-400 flex flex-wrap items-center gap-x-1 gap-y-0.5">
      <span>{funnel.total} products</span>
      {steps.map((s) => (
        <span key={s.label} className="inline-flex items-center gap-1">
          <span aria-hidden>→</span>
          <span>
            <span className="font-medium text-neutral-700 dark:text-neutral-200">{s.remaining}</span> {s.label}
          </span>
        </span>
      ))}
    </p>
  );
}

function Price({ p }: { p: PickProduct }) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span className="font-semibold">{inr(p.finalPriceInr)}</span>
      {p.discountPct > 0 && (
        <>
          <span className="text-xs text-neutral-400 line-through">{inr(p.priceInr)}</span>
          <span className="text-xs font-medium text-emerald-600 dark:text-emerald-400">{p.discountPct}% off</span>
        </>
      )}
    </span>
  );
}

function WishButton({ active, busy, onClick, className = '' }: { active: boolean; busy: boolean; onClick: () => void; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      aria-pressed={active}
      aria-label={active ? 'Remove from wishlist' : 'Save to wishlist'}
      title={active ? 'Saved' : 'Save'}
      className={`flex items-center justify-center rounded-full disabled:opacity-50 ${className}`}
    >
      <Heart className={`w-4 h-4 ${active ? 'fill-rose-500 text-rose-500' : ''}`} />
    </button>
  );
}

function PickCard({ pick, rank, wishBusy, onWish, onShop }: { pick: Pick; rank: number; wishBusy: boolean; onWish: () => void; onShop: () => void }) {
  const p = pick.product;
  return (
    <article className="flex flex-col rounded-2xl border border-neutral-200 dark:border-neutral-800 overflow-hidden bg-white dark:bg-neutral-950">
      <div className="relative">
        <MediaImage src={p.imageUrl} alt={p.name} fallbackLabel={p.category} className="w-full aspect-[4/5] object-cover bg-neutral-100 dark:bg-neutral-900" />
        <span className="absolute top-2 left-2 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-black/70 text-white">
          {rank === 1 ? 'Best match' : `#${rank}`} · {pick.matchScore}%
        </span>
        <WishButton
          active={p.inWishlist}
          busy={wishBusy}
          onClick={onWish}
          className="absolute top-2 right-2 w-8 h-8 bg-white/90 dark:bg-black/70 text-neutral-800 dark:text-neutral-100"
        />
      </div>
      <div className="flex-1 flex flex-col p-3 gap-2">
        <div>
          <p className="text-[11px] text-neutral-500 truncate">
            {p.brandName}
            {p.brandVerified && <Check className="inline w-3 h-3 ml-0.5 text-sky-500" aria-label="Verified brand" />}
          </p>
          <h3 className="text-sm font-semibold leading-snug line-clamp-2">{p.name}</h3>
          <div className="mt-0.5 flex items-center justify-between gap-2">
            <Price p={p} />
            {p.rating !== null && p.reviewCount > 0 && (
              <span className="inline-flex items-center gap-0.5 text-xs text-neutral-500">
                <Star className="w-3 h-3 fill-amber-400 text-amber-400" /> {p.rating.toFixed(1)}
              </span>
            )}
          </div>
        </div>
        <p className="text-xs text-neutral-600 dark:text-neutral-300 leading-relaxed">{pick.reason}</p>
        {(pick.matched.length > 0 || pick.tradeoffs.length > 0) && (
          <ul className="space-y-0.5 text-[11px]">
            {pick.matched.slice(0, 4).map((m) => (
              <li key={m} className="flex gap-1 text-emerald-700 dark:text-emerald-400">
                <Check className="w-3 h-3 shrink-0 mt-px" /> {m}
              </li>
            ))}
            {pick.tradeoffs.slice(0, 2).map((m) => (
              <li key={m} className="flex gap-1 text-amber-700 dark:text-amber-400">
                <TriangleAlert className="w-3 h-3 shrink-0 mt-px" /> {m}
              </li>
            ))}
          </ul>
        )}
        <p className="text-[11px] text-neutral-400 truncate" title={p.sizes.join(', ')}>
          {p.colors.join(' · ')} {p.sizes.length > 0 && `· ${p.sizes.join(', ')}`}
        </p>
        <button
          type="button"
          onClick={onShop}
          className="mt-auto inline-flex items-center justify-center gap-1.5 w-full text-sm font-medium py-2 rounded-xl bg-neutral-900 text-white dark:bg-white dark:text-black hover:opacity-90"
        >
          Shop at store <ExternalLink className="w-3.5 h-3.5" />
        </button>
      </div>
    </article>
  );
}

function CompactRow({ pick, wishBusy, onWish, onShop }: { pick: Pick; wishBusy: boolean; onWish: () => void; onShop: () => void }) {
  const p = pick.product;
  return (
    <li className="flex items-center gap-3 p-2.5">
      <MediaImage src={p.imageUrl} alt={p.name} fallbackLabel={p.category} className="w-12 h-14 shrink-0 rounded-lg object-cover bg-neutral-100 dark:bg-neutral-900 text-[9px] [&:not(img)]:!p-1" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium truncate">{p.name}</p>
        <p className="text-xs text-neutral-500 truncate">
          <Price p={p} /> · {pick.matchScore}% match
          {pick.tradeoffs[0] ? ` · ${pick.tradeoffs[0]}` : ''}
        </p>
      </div>
      <WishButton active={p.inWishlist} busy={wishBusy} onClick={onWish} className="w-8 h-8 hover:bg-neutral-100 dark:hover:bg-neutral-900" />
      <button type="button" onClick={onShop} aria-label={`Shop ${p.name}`} className="w-8 h-8 flex items-center justify-center rounded-full hover:bg-neutral-100 dark:hover:bg-neutral-900">
        <ExternalLink className="w-4 h-4" />
      </button>
    </li>
  );
}
