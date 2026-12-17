import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertOctagon,
  AlertTriangle,
  Check,
  ImagePlus,
  Lightbulb,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Undo2,
  Wand2,
  X,
} from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import {
  ATTRIBUTE_KEYS,
  ATTRIBUTE_LABELS,
  STANDARD_CATEGORIES,
  applySuggestions,
  auditListing,
  type AttributeKey,
  type Attributes,
  type ChartRow,
  type ListingAudit,
  type ListingInput,
  type ListingIssue,
  type ListingSuggestions,
  type Severity,
} from '../lib/listingQuality.ts';
import type { BrandItem, Product } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';
import { SizeChartEditor } from './BrandFitDashboard.tsx';

// ---------------------------------------------------------------------------
// API types (src/routes/listingRoutes.ts)
// ---------------------------------------------------------------------------

interface HealthItem {
  id: number;
  name: string;
  category: string;
  imageUrl: string;
  priceInr: number;
  inStock: boolean;
  score: number;
  grade: ListingAudit['grade'];
  breakdown: ListingAudit['breakdown'];
  issues: ListingIssue[];
}

interface Health {
  brandId: number;
  brandName: string;
  summary: {
    products: number;
    averageScore: number;
    needsWork: number;
    critical: number;
    missingSizeCharts: number;
    inconsistentSizeCharts: number;
    missingFabric: number;
    missingTags: number;
    weakDescriptions: number;
  };
  products: HealthItem[];
}

interface CurrentFields {
  name: string;
  description: string;
  category: string;
  colors: string[];
  sizes: string[];
  tags: string[];
  attributes: Attributes;
  fitSpec: ListingInput['fitSpec'];
  sizeChart: Record<string, ChartRow> | null;
  imageUrl: string;
  priceInr: number;
  discountPct: number;
}

interface SuggestionResponse {
  productId?: number;
  brandId?: number;
  imageUrl?: string;
  current: CurrentFields;
  hasSizeChart: boolean;
  source: 'model' | 'rules';
  suggestions: ListingSuggestions;
  before: ListingAudit;
  after: ListingAudit;
  photoIssues: ListingIssue[];
  notes: string[];
}

type FieldKey = 'name' | 'description' | 'category' | 'colors' | 'sizes' | 'tags' | 'attributes';

// ---------------------------------------------------------------------------
// Shared styles and small pieces
// ---------------------------------------------------------------------------

const CARD = 'bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg';
const MUTED = 'text-[#6E6963] dark:text-zinc-400';
const INPUT =
  'w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900 focus:outline-none focus:ring-2 focus:ring-violet-600/40';
const PRIMARY = 'inline-flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-semibold rounded-md bg-violet-700 hover:bg-violet-800 disabled:opacity-50 text-white';
const SECONDARY =
  'inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-md border border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#F6F3EE] dark:hover:bg-zinc-900 disabled:opacity-50';

function scoreTone(score: number) {
  if (score >= 85) return { text: 'text-emerald-700 dark:text-emerald-400', bg: 'bg-emerald-50 dark:bg-emerald-950/40', stroke: '#059669' };
  if (score >= 70) return { text: 'text-sky-700 dark:text-sky-400', bg: 'bg-sky-50 dark:bg-sky-950/40', stroke: '#0284c7' };
  if (score >= 50) return { text: 'text-amber-700 dark:text-amber-400', bg: 'bg-amber-50 dark:bg-amber-950/40', stroke: '#d97706' };
  return { text: 'text-red-700 dark:text-red-400', bg: 'bg-red-50 dark:bg-red-950/40', stroke: '#dc2626' };
}

function ScoreRing({ score, size = 64, label }: { score: number; size?: number; label?: string }) {
  const r = size / 2 - 5;
  const c = 2 * Math.PI * r;
  const tone = scoreTone(score);
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} role="img" aria-label={`${label ?? 'Listing score'} ${score} out of 100`}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth="6" className="stroke-[#EFEAE2] dark:stroke-zinc-800" />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth="6" stroke={tone.stroke} strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - score / 100)} style={{ transition: 'stroke-dashoffset .4s ease' }} />
      </svg>
      <span className={`absolute inset-0 flex items-center justify-center font-semibold tabular-nums ${tone.text}`} style={{ fontSize: size / 3.6 }}>
        {score}
      </span>
    </div>
  );
}

function ScorePill({ score }: { score: number }) {
  const tone = scoreTone(score);
  return <span className={`inline-flex items-center justify-center min-w-[2.5rem] px-2 py-0.5 rounded-full text-xs font-semibold tabular-nums ${tone.bg} ${tone.text}`}>{score}</span>;
}

const SEVERITY_ICON: Record<Severity, React.ReactNode> = {
  critical: <AlertOctagon className="w-3.5 h-3.5 text-red-600 dark:text-red-400 shrink-0 mt-0.5" />,
  warning: <AlertTriangle className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />,
  tip: <Lightbulb className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400 shrink-0 mt-0.5" />,
};

function IssueList({ issues, limit = 4 }: { issues: ListingIssue[]; limit?: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? issues : issues.slice(0, limit);
  if (!issues.length) return <p className={`text-xs ${MUTED}`}>No problems found.</p>;
  return (
    <div className="space-y-1.5">
      <ul className="space-y-1.5">
        {shown.map((i) => (
          <li key={i.code + i.message} className="flex items-start gap-2 text-xs">
            {SEVERITY_ICON[i.severity]}
            <span>{i.message}</span>
          </li>
        ))}
      </ul>
      {issues.length > limit && (
        <button type="button" onClick={() => setAll((v) => !v)} className="text-xs font-semibold text-violet-700 dark:text-violet-400" aria-expanded={all}>
          {all ? 'Show fewer' : `Show ${issues.length - limit} more`}
        </button>
      )}
    </div>
  );
}

function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  const ref = useRef(onClose);
  ref.current = onClose;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && ref.current();
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = prev;
    };
  }, []);
  return createPortal(
    <div className="fixed inset-0 z-[60] bg-black/60 flex items-end sm:items-center justify-center sm:p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
        className={`w-full ${wide ? 'sm:max-w-4xl' : 'sm:max-w-xl'} max-h-[94dvh] flex flex-col bg-white dark:bg-[#141418] text-[#141312] dark:text-zinc-100 rounded-t-2xl sm:rounded-lg border border-[#E7E2DA] dark:border-zinc-800`}
      >
        <div className="flex items-center justify-between gap-3 px-5 h-14 shrink-0 border-b border-[#E7E2DA] dark:border-zinc-800">
          <h3 className="font-editorial text-lg font-semibold truncate">{title}</h3>
          <button type="button" onClick={onClose} className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800" aria-label="Close">
            <X className="w-4 h-4" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

// ---------------------------------------------------------------------------
// Main panel
// ---------------------------------------------------------------------------

export function ListingAssistant({ brands, onCatalogChanged }: { brands: BrandItem[]; onCatalogChanged?: () => void }) {
  const [brandId, setBrandId] = useState<number | null>(brands[0]?.id ?? null);
  const [health, setHealth] = useState<Health | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<'all' | 'needs' | 'critical'>('needs');
  const [query, setQuery] = useState('');
  const [reviewId, setReviewId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!brandId && brands[0]) setBrandId(brands[0].id);
  }, [brands, brandId]);

  useEffect(() => {
    if (!brandId) return;
    let cancelled = false;
    setLoading(true);
    setError('');
    authFetch(`/api/v1/brands/${brandId}/listing-health`)
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'Could not check your listings.');
        if (!cancelled) setHealth(data as Health);
      })
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : 'Could not check your listings.'))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [brandId, tick]);

  const refresh = () => {
    setTick((n) => n + 1);
    onCatalogChanged?.();
  };

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (health?.products ?? []).filter((p) => {
      if (filter === 'needs' && p.score >= 70) return false;
      if (filter === 'critical' && !p.issues.some((i) => i.severity === 'critical')) return false;
      return !q || p.name.toLowerCase().includes(q) || p.category.toLowerCase().includes(q);
    });
  }, [health, filter, query]);

  const s = health?.summary;
  const stats = s
    ? [
        { label: 'Need work', value: s.needsWork, hint: 'score under 70' },
        { label: 'Critical problems', value: s.critical, hint: 'blocking issues' },
        { label: 'No size chart', value: s.missingSizeCharts, hint: 'clothing items' },
        { label: 'Size chart errors', value: s.inconsistentSizeCharts, hint: 'inconsistent values' },
        { label: 'Missing fabric', value: s.missingFabric, hint: 'top searched detail' },
        { label: 'Weak descriptions', value: s.weakDescriptions, hint: 'missing or short' },
      ]
    : [];

  return (
    <section className={`${CARD} p-5 space-y-5`} aria-labelledby="listing-assistant-title" data-testid="listing-assistant">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3 min-w-0">
          <span className="w-10 h-10 shrink-0 rounded-full bg-violet-700/10 text-violet-700 dark:text-violet-300 flex items-center justify-center">
            <Wand2 className="w-5 h-5" />
          </span>
          <div className="min-w-0">
            <h3 id="listing-assistant-title" className="font-editorial text-2xl font-semibold">
              Listing Assistant
            </h3>
            <p className={`text-sm ${MUTED} max-w-xl`}>
              Checks every product for missing details, weak copy and size chart mistakes, then writes better titles, descriptions, tags and attributes. You approve every change before it goes live.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {brands.length > 1 && (
            <select value={brandId ?? ''} onChange={(e) => setBrandId(Number(e.target.value))} className={`${INPUT} !w-auto !py-1.5 text-xs`} aria-label="Brand">
              {brands.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          )}
          <button type="button" onClick={() => setCreating(true)} className={PRIMARY} disabled={!brandId}>
            <Plus className="w-3.5 h-3.5" /> New listing with AI
          </button>
        </div>
      </div>

      {error && (
        <p className="text-xs text-red-600" role="alert">
          {error}{' '}
          <button type="button" className="font-semibold underline" onClick={() => setTick((n) => n + 1)}>
            Retry
          </button>
        </p>
      )}

      {loading && !health && (
        <div className={`flex items-center gap-2 text-xs ${MUTED}`}>
          <Loader2 className="w-4 h-4 animate-spin" /> Checking your listings…
        </div>
      )}

      {s && (
        <div className="grid grid-cols-1 lg:grid-cols-[auto_1fr] gap-4 items-stretch">
          <div className="flex items-center gap-4 rounded-lg bg-[#FBF9F6] dark:bg-zinc-900/50 border border-[#EFEAE2] dark:border-zinc-800 p-4">
            <ScoreRing score={s.averageScore} size={76} label="Average listing score" />
            <div>
              <p className="text-sm font-semibold">Catalogue health</p>
              <p className={`text-xs ${MUTED}`}>
                Average score across {s.products} product{s.products === 1 ? '' : 's'}
              </p>
            </div>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {stats.map((st) => (
              <div key={st.label} className="rounded-lg border border-[#EFEAE2] dark:border-zinc-800 px-3 py-2">
                <p className={`text-lg font-semibold tabular-nums ${st.value ? '' : 'text-emerald-700 dark:text-emerald-400'}`}>{st.value}</p>
                <p className="text-xs font-medium">{st.label}</p>
                <p className={`text-[11px] ${MUTED}`}>{st.hint}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {health && health.products.length > 0 && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex p-0.5 rounded-md bg-[#EFEAE2] dark:bg-zinc-900" role="radiogroup" aria-label="Show">
              {(
                [
                  ['needs', `Needs work (${s?.needsWork ?? 0})`],
                  ['critical', `Critical (${s?.critical ?? 0})`],
                  ['all', `All (${s?.products ?? 0})`],
                ] as const
              ).map(([v, label]) => (
                <button
                  key={v}
                  type="button"
                  role="radio"
                  aria-checked={filter === v}
                  onClick={() => setFilter(v)}
                  className={`px-3 py-1 text-xs rounded ${filter === v ? 'bg-white dark:bg-zinc-800 shadow-sm font-semibold' : MUTED}`}
                >
                  {label}
                </button>
              ))}
            </div>
            <label className="relative flex-1 min-w-[180px]">
              <Search className={`w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 ${MUTED}`} />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search your products" className={`${INPUT} !pl-8 !py-1.5 text-xs`} aria-label="Search your products" />
            </label>
            <button type="button" onClick={() => setTick((n) => n + 1)} className={SECONDARY} aria-label="Re-check listings">
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>

          {items.length === 0 ? (
            <p className={`text-sm ${MUTED} py-6 text-center`}>
              {filter === 'all' ? 'No products match your search.' : 'Nothing here. Every listing in this view is in good shape.'}
            </p>
          ) : (
            <ul className="divide-y divide-[#EFEAE2] dark:divide-zinc-800 border border-[#EFEAE2] dark:border-zinc-800 rounded-lg">
              {items.map((p) => {
                const top = p.issues[0];
                return (
                  <li key={p.id} className="flex items-center gap-3 p-3">
                    <div className="w-12 h-14 shrink-0 rounded overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900">
                      <MediaImage src={p.imageUrl} alt="" className="w-full h-full object-cover" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-semibold truncate">{p.name}</p>
                      <p className={`text-xs ${MUTED} truncate`}>
                        {p.category} · ₹{p.priceInr.toLocaleString('en-IN')} · {p.issues.length} issue{p.issues.length === 1 ? '' : 's'}
                      </p>
                      {top && (
                        <p className="hidden sm:flex items-start gap-1.5 text-xs mt-0.5">
                          {SEVERITY_ICON[top.severity]}
                          <span className="truncate">{top.message}</span>
                        </p>
                      )}
                    </div>
                    <ScorePill score={p.score} />
                    <button type="button" onClick={() => setReviewId(p.id)} className={`${SECONDARY} shrink-0`}>
                      <Sparkles className="w-3.5 h-3.5 text-violet-700 dark:text-violet-400" />
                      <span className="hidden sm:inline">Improve</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}

      {health && health.products.length === 0 && (
        <div className="text-center py-8 space-y-2">
          <p className="text-sm font-semibold">No products yet</p>
          <p className={`text-xs ${MUTED}`}>Upload a photo and a few details, and the assistant drafts the full listing for you to approve.</p>
          <button type="button" onClick={() => setCreating(true)} className={PRIMARY}>
            <Plus className="w-3.5 h-3.5" /> New listing with AI
          </button>
        </div>
      )}

      {reviewId !== null && <ExistingReview productId={reviewId} onClose={() => setReviewId(null)} onPublished={refresh} />}
      {creating && brandId && <NewListing brandId={brandId} onClose={() => setCreating(false)} onPublished={refresh} />}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Improve an existing product
// ---------------------------------------------------------------------------

function ExistingReview({ productId, onClose, onPublished }: { productId: number; onClose: () => void; onPublished: () => void }) {
  const [result, setResult] = useState<SuggestionResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [published, setPublished] = useState<{ before: number; after: number } | null>(null);
  const [undoing, setUndoing] = useState(false);
  const [notes, setNotes] = useState('');
  const [chartOpen, setChartOpen] = useState(false);

  const analyse = async (extra = '') => {
    setLoading(true);
    setError('');
    try {
      const res = await authFetch(`/api/v1/products/${productId}/listing-suggestions`, { method: 'POST', body: JSON.stringify({ notes: extra }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not analyse this listing.');
      setResult(data as SuggestionResponse);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not analyse this listing.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void analyse();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [productId]);

  const publish = async (changes: Partial<Record<FieldKey, unknown>>, source: string) => {
    const res = await authFetch(`/api/v1/products/${productId}/listing-apply`, { method: 'POST', body: JSON.stringify({ changes, source }) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || 'Could not publish the changes.');
    setPublished({ before: data.scoreBefore, after: data.scoreAfter });
    onPublished();
  };

  const undo = async () => {
    setUndoing(true);
    try {
      const res = await authFetch(`/api/v1/products/${productId}/listing-undo`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not undo.');
      setPublished(null);
      onPublished();
      await analyse();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not undo.');
    } finally {
      setUndoing(false);
    }
  };

  return (
    <Modal title={result ? `Improve: ${result.current.name}` : 'Improve listing'} onClose={onClose} wide>
      {published ? (
        <div className="p-8 text-center space-y-4" role="status">
          <div className="flex items-center justify-center gap-4">
            <ScoreRing score={published.before} size={64} label="Score before" />
            <span className={`text-xl ${MUTED}`}>→</span>
            <ScoreRing score={published.after} size={84} label="Score after" />
          </div>
          <div>
            <p className="font-semibold">Your listing is updated</p>
            <p className={`text-sm ${MUTED}`}>Shoppers see the new version now. Search, the Shopping Assistant and size advice use it straight away.</p>
          </div>
          <div className="flex justify-center gap-2">
            <button type="button" onClick={undo} disabled={undoing} className={SECONDARY}>
              {undoing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Undo2 className="w-3.5 h-3.5" />} Undo
            </button>
            <button type="button" onClick={onClose} className={PRIMARY}>
              Done
            </button>
          </div>
          {error && <p className="text-xs text-red-600">{error}</p>}
        </div>
      ) : loading ? (
        <AnalysingState />
      ) : error || !result ? (
        <div className="p-8 text-center space-y-3">
          <p className="text-sm text-red-600" role="alert">
            {error || 'Could not analyse this listing.'}
          </p>
          <button type="button" onClick={() => analyse(notes)} className={SECONDARY}>
            Try again
          </button>
        </div>
      ) : (
        <ReviewPanel
          key={`${result.source}-${result.suggestions.name}`}
          result={result}
          mode="existing"
          notes={notes}
          onNotesChange={setNotes}
          onRegenerate={() => analyse(notes)}
          onPublish={publish}
          extra={
            result.before.issues.some((i) => i.field === 'sizeChart') && result.current.sizes.length > 0 ? (
              <div className="rounded-lg border border-[#E7E2DA] dark:border-zinc-800">
                <button type="button" onClick={() => setChartOpen((v) => !v)} className="w-full flex items-center justify-between px-3 py-2 text-xs font-semibold" aria-expanded={chartOpen}>
                  <span>{result.hasSizeChart ? 'Fix the size chart' : 'Add a size chart'}</span>
                  <span className={MUTED}>{chartOpen ? 'Hide' : 'Open'}</span>
                </button>
                {chartOpen && (
                  <div className="px-3 pb-3">
                    <SizeChartEditor
                      product={{ id: productId, name: result.current.name, category: result.current.category, sizes: result.current.sizes } as Product}
                      onSaved={() => {
                        onPublished();
                        void analyse(notes);
                      }}
                    />
                  </div>
                )}
              </div>
            ) : null
          }
        />
      )}
    </Modal>
  );
}

function AnalysingState() {
  const steps = ['Reading the title and description', 'Checking attributes and colours', 'Checking sizes and the size chart', 'Writing suggestions'];
  const [step, setStep] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setStep((n) => Math.min(steps.length - 1, n + 1)), 900);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className="p-10 flex flex-col items-center gap-4" aria-busy="true">
      <Loader2 className="w-6 h-6 animate-spin text-violet-700" />
      <ul className="space-y-1.5 text-sm">
        {steps.map((s, i) => (
          <li key={s} className={`flex items-center gap-2 ${i > step ? 'opacity-40' : ''}`}>
            {i < step ? <Check className="w-4 h-4 text-emerald-600" /> : <span className="w-4 h-4 inline-flex items-center justify-center">{i === step ? '•' : ''}</span>}
            {s}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Review: current vs suggested, field by field
// ---------------------------------------------------------------------------

interface Draft {
  name: string;
  description: string;
  category: string;
  colors: string[];
  sizes: string[];
  tags: string[];
  attributes: Attributes;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const listText = (v: string | string[] | undefined) => (Array.isArray(v) ? v.join(', ') : v ?? '');

function ReviewPanel({
  result,
  mode,
  notes,
  onNotesChange,
  onRegenerate,
  onPublish,
  extra,
}: {
  result: SuggestionResponse;
  mode: 'existing' | 'new';
  notes: string;
  onNotesChange: (v: string) => void;
  onRegenerate: () => void;
  onPublish: (changes: Partial<Record<FieldKey, unknown>>, source: string) => Promise<void>;
  extra?: React.ReactNode;
}) {
  const cur = result.current;
  const sug = result.suggestions;
  const [draft, setDraft] = useState<Draft>({
    name: sug.name,
    description: sug.description,
    category: sug.category,
    colors: sug.colors,
    sizes: sug.sizes,
    tags: sug.tags,
    attributes: sug.attributes,
  });
  const fields: FieldKey[] = ['name', 'description', 'category', 'colors', 'sizes', 'tags', 'attributes'];
  const changed = (k: FieldKey) => !same(cur[k], sug[k]);
  const [accepted, setAccepted] = useState<Record<FieldKey, boolean>>(
    () => Object.fromEntries(fields.map((k) => [k, mode === 'new' || changed(k)])) as Record<FieldKey, boolean>,
  );
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState('');
  const [tagInput, setTagInput] = useState('');

  const changes = useMemo(() => {
    const out: Partial<Record<FieldKey, unknown>> = {};
    for (const k of fields) if (accepted[k] && (mode === 'new' || !same(cur[k], draft[k]))) out[k] = draft[k];
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accepted, draft, mode]);

  const baseListing: ListingInput = useMemo(
    () => ({
      name: cur.name,
      description: cur.description,
      category: cur.category,
      priceInr: cur.priceInr,
      discountPct: cur.discountPct,
      imageUrl: cur.imageUrl,
      colors: cur.colors,
      sizes: cur.sizes,
      tags: cur.tags,
      attributes: cur.attributes,
      fitSpec: cur.fitSpec,
      sizeChart: cur.sizeChart,
    }),
    [cur],
  );
  const live = useMemo(() => {
    const next = applySuggestions(baseListing, changes as Partial<ListingSuggestions>);
    if (changes.attributes) {
      next.attributes = changes.attributes as Attributes;
      next.fitSpec = null; // published attributes become the fabric and fit
    }
    return auditListing(next);
  }, [baseListing, changes]);

  const count = Object.keys(changes).length;
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => {
    setDraft((d) => ({ ...d, [k]: v }));
    setAccepted((a) => ({ ...a, [k]: true }));
  };
  const setAttr = (k: AttributeKey, v: string) => {
    const value = k === 'occasion' ? v.split(',').map((x) => x.trim()).filter(Boolean) : v;
    const next = { ...draft.attributes };
    if ((Array.isArray(value) && value.length === 0) || value === '') delete next[k];
    else next[k] = value;
    set('attributes', next);
  };

  const submit = async () => {
    setError('');
    setPublishing(true);
    try {
      await onPublish(changes, result.source);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not publish.');
    } finally {
      setPublishing(false);
    }
  };

  const issues = [...result.photoIssues, ...result.before.issues];

  return (
    <>
      <div className="flex-1 overflow-y-auto">
        <div className="grid grid-cols-1 lg:grid-cols-[260px_1fr]">
          {/* Left: score and problems */}
          <aside className="p-5 space-y-4 border-b lg:border-b-0 lg:border-r border-[#E7E2DA] dark:border-zinc-800 lg:sticky lg:top-0 self-start">
            <div className="flex items-center gap-3">
              <ScoreRing score={result.before.score} size={52} label="Score now" />
              <span className={MUTED}>→</span>
              <ScoreRing score={live.score} size={64} label="Score with your selected changes" />
              <div className="text-xs">
                <p className="font-semibold">{live.grade}</p>
                <p className={MUTED}>with selected changes</p>
              </div>
            </div>
            <div className="space-y-1.5">
              {(Object.entries(live.breakdown) as [string, { score: number; max: number }][]).map(([k, v]) => (
                <div key={k} className="text-[11px]">
                  <div className="flex justify-between">
                    <span className="capitalize">{k}</span>
                    <span className={`tabular-nums ${MUTED}`}>
                      {v.score}/{v.max}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-[#EFEAE2] dark:bg-zinc-800 overflow-hidden">
                    <div className="h-full rounded-full bg-violet-700" style={{ width: `${(v.score / v.max) * 100}%`, transition: 'width .3s' }} />
                  </div>
                </div>
              ))}
            </div>
            <div className="space-y-2">
              <p className="text-xs font-semibold">{mode === 'new' ? 'What the assistant found' : 'Problems in the live listing'}</p>
              <IssueList issues={issues} limit={5} />
            </div>
            {live.issues.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-semibold">Still to do after these changes</p>
                <IssueList issues={live.issues} limit={3} />
              </div>
            )}
          </aside>

          {/* Right: suggestions */}
          <div className="p-5 space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-semibold ${result.source === 'model' ? 'bg-violet-50 text-violet-700 dark:bg-violet-950/40 dark:text-violet-300' : 'bg-[#EFEAE2] dark:bg-zinc-800'}`}>
                {result.source === 'model' ? <Sparkles className="w-3 h-3" /> : <Wand2 className="w-3 h-3" />}
                {result.source === 'model' ? 'Written by the AI model' : 'Built-in rules'}
              </span>
              <span className={MUTED}>Tick what you want, edit anything, then publish.</span>
            </div>
            {result.notes.length > 0 && (
              <ul className={`text-[11px] ${MUTED} space-y-0.5 list-disc pl-4`}>
                {result.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}

            <Field label="Title" k="name" accepted={accepted.name} onToggle={(v) => setAccepted((a) => ({ ...a, name: v }))} current={mode === 'existing' ? cur.name : ''} changed={changed('name')}>
              <input value={draft.name} onChange={(e) => set('name', e.target.value)} maxLength={120} className={INPUT} aria-label="Suggested title" />
              <p className={`text-[11px] ${draft.name.length > 90 ? 'text-amber-700' : MUTED} text-right tabular-nums`}>{draft.name.length}/90</p>
            </Field>

            <Field label="Description" k="description" accepted={accepted.description} onToggle={(v) => setAccepted((a) => ({ ...a, description: v }))} current={mode === 'existing' ? cur.description : ''} changed={changed('description')}>
              <textarea value={draft.description} onChange={(e) => set('description', e.target.value)} rows={6} maxLength={2000} className={`${INPUT} resize-y leading-relaxed`} aria-label="Suggested description" />
              <p className={`text-[11px] ${MUTED} text-right tabular-nums`}>{draft.description.trim().split(/\s+/).filter(Boolean).length} words</p>
            </Field>

            <div className="grid sm:grid-cols-2 gap-4">
              <Field label="Category" k="category" accepted={accepted.category} onToggle={(v) => setAccepted((a) => ({ ...a, category: v }))} current={mode === 'existing' ? cur.category : ''} changed={changed('category')}>
                <select value={draft.category} onChange={(e) => set('category', e.target.value)} className={INPUT} aria-label="Suggested category">
                  {[...new Set([...STANDARD_CATEGORIES, cur.category, draft.category].filter(Boolean))].map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Colours" k="colors" accepted={accepted.colors} onToggle={(v) => setAccepted((a) => ({ ...a, colors: v }))} current={mode === 'existing' ? cur.colors.join(', ') : ''} changed={changed('colors')}>
                <input
                  value={draft.colors.join(', ')}
                  onChange={(e) => set('colors', e.target.value.split(',').map((x) => x.trimStart()).filter((x, i, a) => x || i === a.length - 1))}
                  onBlur={() => set('colors', draft.colors.map((x) => x.trim()).filter(Boolean))}
                  placeholder="e.g. Olive, Ivory"
                  className={INPUT}
                  aria-label="Colours, separated by commas"
                />
              </Field>
            </div>

            {(draft.sizes.length > 0 || cur.sizes.length > 0) && (
              <Field label="Sizes" k="sizes" accepted={accepted.sizes} onToggle={(v) => setAccepted((a) => ({ ...a, sizes: v }))} current={mode === 'existing' ? cur.sizes.join(', ') : ''} changed={changed('sizes')}>
                <input
                  value={draft.sizes.join(', ')}
                  onChange={(e) => set('sizes', e.target.value.split(',').map((x) => x.trimStart()).filter((x, i, a) => x || i === a.length - 1))}
                  onBlur={() => set('sizes', draft.sizes.map((x) => x.trim()).filter(Boolean))}
                  className={INPUT}
                  aria-label="Sizes, separated by commas"
                />
              </Field>
            )}

            <Field label="Search tags" k="tags" accepted={accepted.tags} onToggle={(v) => setAccepted((a) => ({ ...a, tags: v }))} current={mode === 'existing' ? (cur.tags.length ? cur.tags.join(', ') : 'None') : ''} changed={changed('tags')}>
              <div className="flex flex-wrap gap-1.5">
                {draft.tags.map((t) => (
                  <span key={t} className="inline-flex items-center gap-1 pl-2.5 pr-1 py-0.5 rounded-full bg-[#EFEAE2] dark:bg-zinc-800 text-xs">
                    {t}
                    <button type="button" onClick={() => set('tags', draft.tags.filter((x) => x !== t))} className="p-0.5 rounded-full hover:bg-black/10" aria-label={`Remove tag ${t}`}>
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const t = tagInput.trim().toLowerCase();
                    if (t && !draft.tags.includes(t) && draft.tags.length < 15) set('tags', [...draft.tags, t]);
                    setTagInput('');
                  }}
                >
                  <input value={tagInput} onChange={(e) => setTagInput(e.target.value)} placeholder="Add tag" maxLength={40} className="w-28 px-2 py-0.5 text-xs rounded-full border border-dashed border-[#D7D0C5] dark:border-zinc-700 bg-transparent focus:outline-none" aria-label="Add a tag" />
                </form>
              </div>
            </Field>

            <Field label="Attributes" k="attributes" accepted={accepted.attributes} onToggle={(v) => setAccepted((a) => ({ ...a, attributes: v }))} current={mode === 'existing' ? describeAttrs(cur.attributes, cur.fitSpec) : ''} changed={changed('attributes')}>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {ATTRIBUTE_KEYS.map((k) => {
                  const guessed = sug.inferred.includes(k) && same(draft.attributes[k], sug.attributes[k]);
                  return (
                    <label key={k} className="space-y-0.5">
                      <span className="flex items-center gap-1.5 text-[11px] font-medium">
                        {ATTRIBUTE_LABELS[k]}
                        {guessed && <span className="px-1.5 rounded bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200 text-[10px] font-semibold" title="Guessed by the assistant: please confirm">Check</span>}
                      </span>
                      {k === 'fit' ? (
                        <select value={listText(draft.attributes.fit)} onChange={(e) => setAttr('fit', e.target.value)} className={`${INPUT} !py-1.5 text-xs`}>
                          <option value="">Not set</option>
                          {['slim', 'regular', 'relaxed', 'oversized'].map((f) => (
                            <option key={f} value={f}>
                              {f}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          value={listText(draft.attributes[k])}
                          onChange={(e) => setAttr(k, e.target.value)}
                          placeholder={k === 'occasion' ? 'e.g. work, festive' : 'Not set'}
                          maxLength={k === 'occasion' ? 120 : 60}
                          className={`${INPUT} !py-1.5 text-xs ${guessed ? '!border-amber-300 dark:!border-amber-800' : ''}`}
                        />
                      )}
                    </label>
                  );
                })}
              </div>
            </Field>

            {extra}

            <div className="rounded-lg bg-[#FBF9F6] dark:bg-zinc-900/50 border border-[#EFEAE2] dark:border-zinc-800 p-3 space-y-2">
              <label className="block text-xs font-semibold" htmlFor="la-notes">
                Tell the assistant more (optional)
              </label>
              <textarea
                id="la-notes"
                value={notes}
                onChange={(e) => onNotesChange(e.target.value)}
                rows={2}
                maxLength={600}
                placeholder="e.g. 100% cotton, hand block-printed in Jaipur, runs slightly large"
                className={`${INPUT} resize-none text-xs`}
              />
              <button type="button" onClick={onRegenerate} className={SECONDARY}>
                <RefreshCw className="w-3.5 h-3.5" /> Rewrite suggestions
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="shrink-0 flex flex-wrap items-center justify-between gap-2 px-5 py-3 border-t border-[#E7E2DA] dark:border-zinc-800">
        <p className={`text-xs ${error ? 'text-red-600' : MUTED}`} role={error ? 'alert' : undefined}>
          {error || (count ? `${count} change${count === 1 ? '' : 's'} selected. Nothing is published until you confirm.` : 'No changes selected.')}
        </p>
        <button type="button" onClick={submit} disabled={publishing || count === 0} className={PRIMARY}>
          {publishing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
          {mode === 'new' ? 'Publish product' : `Publish ${count || ''} change${count === 1 ? '' : 's'}`.replace('  ', ' ')}
        </button>
      </div>
    </>
  );
}

function describeAttrs(a: Attributes, spec: ListingInput['fitSpec']): string {
  const merged: Attributes = { ...a };
  if (!merged.fabric && spec?.fabric) merged.fabric = spec.fabric;
  if (!merged.fit && spec?.fitType) merged.fit = spec.fitType;
  const parts = ATTRIBUTE_KEYS.filter((k) => merged[k] && listText(merged[k])).map((k) => `${ATTRIBUTE_LABELS[k]}: ${listText(merged[k])}`);
  return parts.length ? parts.join(' · ') : 'None';
}

function Field({
  label,
  k,
  accepted,
  onToggle,
  current,
  changed,
  children,
}: {
  label: string;
  k: FieldKey;
  accepted: boolean;
  onToggle: (v: boolean) => void;
  current: string;
  changed: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className={`rounded-lg border p-3 space-y-2 transition-colors ${accepted ? 'border-violet-300 dark:border-violet-900 bg-violet-50/40 dark:bg-violet-950/10' : 'border-[#E7E2DA] dark:border-zinc-800'}`}>
      <div className="flex items-center justify-between gap-2">
        <label className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
          <input type="checkbox" checked={accepted} onChange={(e) => onToggle(e.target.checked)} className="accent-violet-700 w-4 h-4" data-field={k} />
          {label}
        </label>
        {current !== '' && !changed && <span className={`text-[11px] ${MUTED}`}>No change suggested</span>}
      </div>
      {current !== '' && changed && (
        <p className={`text-xs ${MUTED} line-clamp-3`}>
          <span className="font-semibold">Now: </span>
          {current}
        </p>
      )}
      {children}
    </div>
  );
}

// ---------------------------------------------------------------------------
// New product: upload, analyse, review, publish
// ---------------------------------------------------------------------------

function NewListing({ brandId, onClose, onPublished }: { brandId: number; onClose: () => void; onPublished: () => void }) {
  const [step, setStep] = useState<'details' | 'analysing' | 'review' | 'done'>('details');
  const [photo, setPhoto] = useState<string>('');
  const [form, setForm] = useState({ name: '', category: '', priceInr: '', discountPct: '', fabric: '', colors: '', sizes: 'S, M, L', merchantUrl: '' });
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [result, setResult] = useState<SuggestionResponse | null>(null);
  const [created, setCreated] = useState<{ name: string; score: number } | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const onFile = (file: File | undefined) => {
    setError('');
    if (!file) return;
    if (!/^image\/(jpeg|png|webp|gif)$/.test(file.type)) return setError('Use a JPEG, PNG, WebP or GIF photo.');
    if (file.size > 7 * 1024 * 1024) return setError('Photos must be 7 MB or smaller.');
    const reader = new FileReader();
    reader.onload = () => setPhoto(String(reader.result));
    reader.readAsDataURL(file);
  };

  const analyse = async () => {
    setError('');
    if (!(Number(form.priceInr) > 0)) return setError('Enter the price in rupees.');
    if (!photo && !form.name.trim() && !form.category) return setError('Add a photo, a name or a category to start.');
    setStep('analysing');
    try {
      const res = await authFetch('/api/v1/listing-assistant/draft', {
        method: 'POST',
        body: JSON.stringify({
          brandId,
          name: form.name,
          category: form.category,
          priceInr: Number(form.priceInr),
          discountPct: Number(form.discountPct) || 0,
          fabric: form.fabric,
          colors: form.colors,
          sizes: form.sizes,
          notes,
          ...(result?.imageUrl ? { imageUrl: result.imageUrl } : photo ? { imageData: photo } : {}),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not analyse the product.');
      setResult(data as SuggestionResponse);
      setStep('review');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not analyse the product.');
      setStep('details');
    }
  };

  const publish = async (changes: Partial<Record<FieldKey, unknown>>) => {
    if (!result) return;
    const cur = result.current;
    const pick = <K extends FieldKey>(k: K) => (k in changes ? changes[k] : cur[k]);
    const res = await authFetch('/api/v1/listing-assistant/products', {
      method: 'POST',
      body: JSON.stringify({
        brandId,
        name: pick('name'),
        description: pick('description'),
        category: pick('category'),
        colors: pick('colors'),
        sizes: pick('sizes'),
        tags: pick('tags'),
        attributes: pick('attributes'),
        priceInr: cur.priceInr,
        discountPct: cur.discountPct,
        imageUrl: result.imageUrl,
        merchantUrl: form.merchantUrl.trim() || undefined,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || 'Could not publish the product.');
    setCreated({ name: data.product?.name ?? 'Your product', score: data.score });
    setStep('done');
    onPublished();
  };

  const field = (key: keyof typeof form, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="space-y-1">
      <span className="text-xs font-medium">{label}</span>
      <input value={form[key]} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} className={INPUT} {...props} />
    </label>
  );

  return (
    <Modal title="New listing with AI" onClose={onClose} wide={step === 'review'}>
      {step === 'details' && (
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          <ol className={`flex flex-wrap gap-x-4 gap-y-1 text-[11px] ${MUTED}`}>
            <li className="font-semibold text-violet-700 dark:text-violet-400">1. Upload</li>
            <li>2. AI analyses</li>
            <li>3. Review suggestions</li>
            <li>4. Publish</li>
          </ol>
          <div className="grid sm:grid-cols-[160px_1fr] gap-4">
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="relative aspect-[3/4] rounded-lg border-2 border-dashed border-[#D7D0C5] dark:border-zinc-700 overflow-hidden flex flex-col items-center justify-center gap-1 text-xs hover:border-violet-400"
              aria-label={photo ? 'Change product photo' : 'Upload product photo'}
            >
              {photo ? (
                <img src={photo} alt="Product preview" className="absolute inset-0 w-full h-full object-cover" />
              ) : (
                <>
                  <ImagePlus className="w-6 h-6 text-violet-700" />
                  <span className="font-semibold">Add photo</span>
                  <span className={MUTED}>JPEG, PNG, WebP</span>
                </>
              )}
            </button>
            <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp,image/gif" className="hidden" onChange={(e) => onFile(e.target.files?.[0])} />
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">{field('name', 'Product name (a rough one is fine)', { placeholder: 'e.g. blue cotton kurta', maxLength: 120 })}</div>
              <label className="space-y-1">
                <span className="text-xs font-medium">Category</span>
                <select value={form.category} onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))} className={INPUT}>
                  <option value="">Let the AI decide</option>
                  {STANDARD_CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </label>
              {field('fabric', 'Fabric', { placeholder: 'e.g. cotton', maxLength: 60 })}
              {field('priceInr', 'Price (₹)', { type: 'number', min: 1, inputMode: 'numeric', required: true })}
              {field('discountPct', 'Discount %', { type: 'number', min: 0, max: 80, inputMode: 'numeric' })}
              {field('colors', 'Colours', { placeholder: 'e.g. Indigo, White' })}
              {field('sizes', 'Sizes', { placeholder: 'e.g. S, M, L, XL' })}
              <div className="col-span-2">{field('merchantUrl', 'Link to your store (optional)', { type: 'url', placeholder: 'https://', maxLength: 500 })}</div>
            </div>
          </div>
          <label className="block space-y-1">
            <span className="text-xs font-medium">Anything else? (optional)</span>
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={600} placeholder="e.g. hand block-printed, straight fit, pockets, for festive wear" className={`${INPUT} resize-none`} />
          </label>
          {error && (
            <p className="text-xs text-red-600" role="alert">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} className={SECONDARY}>
              Cancel
            </button>
            <button type="button" onClick={analyse} className={PRIMARY}>
              <Sparkles className="w-3.5 h-3.5" /> Analyse with AI
            </button>
          </div>
        </div>
      )}
      {step === 'analysing' && <AnalysingState />}
      {step === 'review' && result && (
        <ReviewPanel
          key={`${result.source}-${result.suggestions.name}`}
          result={result}
          mode="new"
          notes={notes}
          onNotesChange={setNotes}
          onRegenerate={analyse}
          onPublish={(changes) => publish(changes)}
        />
      )}
      {step === 'done' && created && (
        <div className="p-8 text-center space-y-4" role="status">
          <div className="flex justify-center">
            <ScoreRing score={created.score} size={84} label="Listing score" />
          </div>
          <div>
            <p className="font-semibold">{created.name} is live</p>
            <p className={`text-sm ${MUTED}`}>Add a size chart in Fit & sizing below to give shoppers accurate size advice.</p>
          </div>
          <button type="button" onClick={onClose} className={PRIMARY}>
            Done
          </button>
        </div>
      )}
    </Modal>
  );
}
