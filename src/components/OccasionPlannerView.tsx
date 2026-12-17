import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  CalendarDays,
  ExternalLink,
  Loader2,
  MapPin,
  Pencil,
  Plus,
  RefreshCw,
  ShoppingBag,
  Sparkles,
  Trash2,
  Wallet,
  X,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

// ---------- types ----------

interface Swatch {
  name: string;
  hex: string;
}

interface OccasionInfo {
  id: string;
  label: string;
  group: 'wedding' | 'festival' | 'everyday';
  description: string;
  palette: Swatch[];
  dressCode: string;
  etiquette: string[];
  avoid: string[];
}

interface Festival {
  id: string;
  name: string;
  occasion: string;
  date: string | null;
  month: string;
  monthLabel: string;
  dateApprox: boolean;
  note: string;
}

interface Catalog {
  today: string;
  roles: string[];
  maxBudgetInr: number;
  occasions: OccasionInfo[];
  festivals: Festival[];
}

interface PlanSummary {
  id: number;
  occasion: string;
  title: string;
  eventDate: string;
  city: string;
  role: string;
  budgetInr: number;
  notes: string;
  lookCount: number;
  generatedAt: string | null;
  source: 'ai' | 'rules' | null;
}

interface WardrobePiece {
  id: number;
  name: string;
  category: string;
  color: string;
  imageUrl: string;
}

interface ProductSummary {
  id: number;
  name: string;
  brandName: string;
  priceInr: number;
  discountPct: number;
  imageUrl: string;
  merchantUrl: string;
  inStock: boolean;
}

interface Look {
  name: string;
  description: string;
  palette: string[];
  paletteSwatches: Swatch[];
  wardrobeItems: WardrobePiece[];
  products: ProductSummary[];
  accessories: string[];
  hairAndGrooming: string;
  tips: string[];
  shoppingTotalInr: number;
}

interface PlanDetail extends Omit<PlanSummary, 'lookCount' | 'generatedAt' | 'source'> {
  plan: {
    generatedAt: string;
    source: 'ai' | 'rules';
    looks: Look[];
    avoid: string[];
    shoppingTotalInr: number;
  } | null;
}

interface FormValues {
  title: string;
  occasion: string;
  eventDate: string;
  city: string;
  role: string;
  budgetInr: string;
  notes: string;
}

interface OccasionPlannerViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
}

// ---------- helpers ----------

const inr = (n: number) => `₹${n.toLocaleString('en-IN')}`;
const finalPrice = (p: ProductSummary) => Math.round((p.priceInr * (100 - Math.min(90, Math.max(0, p.discountPct)))) / 100);

const ROLE_LABELS: Record<string, string> = { guest: 'Guest', family: 'Family', bride: 'Bride', groom: 'Groom', host: 'Host' };

function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function daysUntil(iso: string): number {
  return Math.round((Date.parse(`${iso}T00:00:00Z`) - Date.parse(`${localToday()}T00:00:00Z`)) / 86_400_000);
}

function countdown(iso: string): string {
  const d = daysUntil(iso);
  if (d === 0) return 'Today';
  if (d === 1) return 'Tomorrow';
  if (d > 1) return `in ${d} days`;
  if (d === -1) return 'Yesterday';
  return `${-d} days ago`;
}

function formatDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
}

function safeHttpUrl(url: string): string | null {
  try {
    const u = new URL(url, window.location.origin);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null;
  } catch {
    return null;
  }
}

async function readError(res: Response, fallback: string): Promise<string> {
  const data = await res.json().catch(() => ({}));
  return (data as { error?: string }).error || fallback;
}

const EMPTY_FORM: FormValues = { title: '', occasion: '', eventDate: '', city: '', role: 'guest', budgetInr: '', notes: '' };

const inputCls =
  'w-full rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 px-3 py-2 text-sm outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/20 dark:[color-scheme:dark]';

function Swatches({ colors, size = 'sm' }: { colors: Swatch[]; size?: 'sm' | 'md' }) {
  const cls = size === 'md' ? 'w-6 h-6' : 'w-3 h-3';
  return (
    <span className="flex items-center -space-x-1">
      {colors.map((c) => (
        <span
          key={c.name}
          title={c.name}
          aria-label={c.name}
          className={`${cls} rounded-full ring-2 ring-white dark:ring-black border border-black/10 dark:border-white/20`}
          style={{ backgroundColor: c.hex }}
        />
      ))}
    </span>
  );
}

// ---------- component ----------

export function OccasionPlannerView({ currentUser, onRequireSignIn }: OccasionPlannerViewProps) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [catalogError, setCatalogError] = useState('');
  const [activeOccasion, setActiveOccasion] = useState<string | null>(null);

  const [plans, setPlans] = useState<PlanSummary[]>([]);
  const [plansLoading, setPlansLoading] = useState(false);
  const [plansError, setPlansError] = useState('');

  const [form, setForm] = useState<FormValues | null>(null);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');

  const [detail, setDetail] = useState<PlanDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState<{ message: string; noCredits: boolean } | null>(null);

  const occasionById = useMemo(() => new Map((catalog?.occasions ?? []).map((o) => [o.id, o])), [catalog]);

  const loadCatalog = useCallback(async () => {
    setCatalogError('');
    try {
      const res = await optionalAuthFetch('/api/v1/occasions/catalog');
      if (!res.ok) throw new Error(await readError(res, 'Could not load occasions.'));
      setCatalog(await res.json());
    } catch (err) {
      setCatalogError(err instanceof Error ? err.message : 'Could not load occasions.');
    }
  }, []);

  const loadPlans = useCallback(async () => {
    if (!currentUser) {
      setPlans([]);
      return;
    }
    setPlansLoading(true);
    setPlansError('');
    try {
      const res = await authFetch('/api/v1/occasion-plans');
      if (!res.ok) throw new Error(await readError(res, 'Could not load your plans.'));
      setPlans((await res.json()).plans ?? []);
    } catch (err) {
      setPlansError(err instanceof Error ? err.message : 'Could not load your plans.');
    } finally {
      setPlansLoading(false);
    }
  }, [currentUser]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  useEffect(() => {
    void loadPlans();
    if (!currentUser) {
      setDetail(null);
      setForm(null);
    }
  }, [loadPlans, currentUser]);

  const openPlan = useCallback(async (id: number) => {
    setDetailLoading(true);
    setDetailError('');
    setGenerateError(null);
    setForm(null);
    try {
      const res = await authFetch(`/api/v1/occasion-plans/${id}`);
      if (!res.ok) throw new Error(await readError(res, 'Could not open this plan.'));
      setDetail((await res.json()).plan);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Could not open this plan.');
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const startPlan = (prefill: Partial<FormValues> = {}) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setDetail(null);
    setEditingId(null);
    setFormError('');
    setForm({ ...EMPTY_FORM, occasion: activeOccasion ?? '', ...prefill });
    setTimeout(() => document.getElementById('occasion-plan-form')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
  };

  const startFestival = (f: Festival) => {
    const year = (f.date ?? f.month).slice(0, 4);
    startPlan({
      title: `${f.name} ${year}`,
      occasion: f.occasion,
      eventDate: f.date ?? '',
      notes: f.dateApprox ? `Date to confirm (${f.monthLabel}).` : '',
    });
  };

  const startEdit = (p: PlanDetail) => {
    setEditingId(p.id);
    setFormError('');
    setForm({
      title: p.title,
      occasion: p.occasion,
      eventDate: p.eventDate,
      city: p.city,
      role: p.role,
      budgetInr: p.budgetInr ? String(p.budgetInr) : '',
      notes: p.notes,
    });
  };

  const submitForm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form) return;
    if (!form.title.trim()) return setFormError('Give your plan a title.');
    if (!form.occasion) return setFormError('Pick an occasion.');
    const budget = form.budgetInr.trim() === '' ? 0 : Number(form.budgetInr);
    if (!Number.isInteger(budget) || budget < 0 || budget > (catalog?.maxBudgetInr ?? 1_000_000)) {
      return setFormError('Budget must be a whole number between ₹0 and ₹10,00,000.');
    }
    setSaving(true);
    setFormError('');
    try {
      const body = JSON.stringify({ ...form, title: form.title.trim(), budgetInr: budget });
      const res = editingId
        ? await authFetch(`/api/v1/occasion-plans/${editingId}`, { method: 'PATCH', body })
        : await authFetch('/api/v1/occasion-plans', { method: 'POST', body });
      if (!res.ok) throw new Error(await readError(res, 'Could not save your plan.'));
      const saved: PlanDetail = (await res.json()).plan;
      setForm(null);
      setEditingId(null);
      setDetail(saved);
      setGenerateError(null);
      void loadPlans();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Could not save your plan.');
    } finally {
      setSaving(false);
    }
  };

  const deletePlan = async (p: PlanDetail) => {
    if (!window.confirm(`Delete "${p.title}"? This cannot be undone.`)) return;
    setDetailError('');
    try {
      const res = await authFetch(`/api/v1/occasion-plans/${p.id}`, { method: 'DELETE' });
      if (!res.ok) throw new Error(await readError(res, 'Could not delete this plan.'));
      setDetail(null);
      void loadPlans();
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Could not delete this plan.');
    }
  };

  const generate = async (useAi = true) => {
    if (!detail) return;
    setGenerating(true);
    setGenerateError(null);
    try {
      const res = await authFetch(`/api/v1/occasion-plans/${detail.id}/generate`, {
        method: 'POST',
        body: JSON.stringify({ useAi }),
      });
      if (!res.ok) {
        const message = await readError(res, 'Could not style your looks right now.');
        setGenerateError({ message, noCredits: res.status === 402 });
        return;
      }
      setDetail((await res.json()).plan);
      void loadPlans();
    } catch (err) {
      setGenerateError({ message: err instanceof Error ? err.message : 'Could not style your looks right now.', noCredits: false });
    } finally {
      setGenerating(false);
    }
  };

  const shop = (p: ProductSummary) => {
    const url = safeHttpUrl(p.merchantUrl);
    if (!url) return;
    void fetch(`/api/v1/products/${p.id}/click`, {
      method: 'POST',
      keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }).catch(() => undefined);
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const active = activeOccasion ? occasionById.get(activeOccasion) : undefined;

  // ---------- render ----------

  return (
    <div className="max-w-3xl mx-auto px-4 py-6 space-y-8 text-neutral-900 dark:text-neutral-100">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Plan your look</h1>
          <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
            Weddings, festivals and everyday moments: complete looks from your wardrobe, plus pieces to shop within budget.
          </p>
        </div>
        {currentUser && !form && (
          <button
            type="button"
            onClick={() => startPlan()}
            className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-medium px-3 py-2"
          >
            <Plus className="w-4 h-4" /> New plan
          </button>
        )}
      </header>

      {catalogError && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-4 py-3 text-sm text-red-700 dark:text-red-300">
          <span className="flex items-center gap-2"><AlertCircle className="w-4 h-4" /> {catalogError}</span>
          <button type="button" onClick={() => void loadCatalog()} className="font-medium underline">Retry</button>
        </div>
      )}

      {!catalog && !catalogError && (
        <div className="flex items-center gap-2 text-sm text-neutral-500"><Loader2 className="w-4 h-4 animate-spin" /> Loading occasions…</div>
      )}

      {/* Plan detail */}
      {detailLoading && (
        <div className="flex items-center gap-2 text-sm text-neutral-500"><Loader2 className="w-4 h-4 animate-spin" /> Opening plan…</div>
      )}
      {detail && !form && (
        <PlanDetailView
          plan={detail}
          occasion={occasionById.get(detail.occasion)}
          generating={generating}
          generateError={generateError}
          detailError={detailError}
          onBack={() => setDetail(null)}
          onEdit={() => startEdit(detail)}
          onDelete={() => void deletePlan(detail)}
          onGenerate={(useAi) => void generate(useAi)}
          onShop={shop}
        />
      )}

      {/* Create / edit form */}
      {form && catalog && (
        <section id="occasion-plan-form" className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 sm:p-5 scroll-mt-4">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-semibold">{editingId ? 'Edit plan' : 'New plan'}</h2>
            <button
              type="button"
              onClick={() => {
                setForm(null);
                setEditingId(null);
              }}
              aria-label="Close form"
              className="p-1.5 rounded-full hover:bg-neutral-100 dark:hover:bg-neutral-900"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <form onSubmit={submitForm} className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="sm:col-span-2 text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Title
              <input
                className={`${inputCls} mt-1`}
                value={form.title}
                maxLength={80}
                placeholder="e.g. Riya's sangeet"
                onChange={(e) => setForm({ ...form, title: e.target.value })}
              />
            </label>
            <label className="text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Occasion
              <select className={`${inputCls} mt-1`} value={form.occasion} onChange={(e) => setForm({ ...form, occasion: e.target.value })}>
                <option value="">Choose…</option>
                {(['wedding', 'festival', 'everyday'] as const).map((g) => (
                  <optgroup key={g} label={g === 'wedding' ? 'Wedding functions' : g === 'festival' ? 'Festivals' : 'Everyday'}>
                    {catalog.occasions.filter((o) => o.group === g).map((o) => (
                      <option key={o.id} value={o.id}>{o.label}</option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
            <label className="text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Date
              <input
                type="date"
                className={`${inputCls} mt-1`}
                value={form.eventDate}
                min={localToday()}
                onChange={(e) => setForm({ ...form, eventDate: e.target.value })}
              />
            </label>
            <label className="text-xs font-medium text-neutral-600 dark:text-neutral-400">
              City
              <input
                className={`${inputCls} mt-1`}
                value={form.city}
                maxLength={60}
                placeholder="e.g. Jaipur"
                onChange={(e) => setForm({ ...form, city: e.target.value })}
              />
            </label>
            <label className="text-xs font-medium text-neutral-600 dark:text-neutral-400">
              You are the
              <select className={`${inputCls} mt-1`} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                {catalog.roles.map((r) => (
                  <option key={r} value={r}>{ROLE_LABELS[r] ?? r}</option>
                ))}
              </select>
            </label>
            <label className="sm:col-span-2 text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Shopping budget per look (₹)
              <input
                type="number"
                inputMode="numeric"
                min={0}
                max={catalog.maxBudgetInr}
                step={1}
                className={`${inputCls} mt-1`}
                value={form.budgetInr}
                placeholder="Leave empty for no limit"
                onChange={(e) => setForm({ ...form, budgetInr: e.target.value })}
              />
            </label>
            <label className="sm:col-span-2 text-xs font-medium text-neutral-600 dark:text-neutral-400">
              Notes
              <textarea
                className={`${inputCls} mt-1 min-h-[72px]`}
                value={form.notes}
                maxLength={500}
                placeholder="Dress code on the invite, colour theme, anything to keep in mind"
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
              />
            </label>
            {form.occasion && occasionById.get(form.occasion) && (
              <p className="sm:col-span-2 text-xs text-neutral-500 dark:text-neutral-400 flex items-start gap-2">
                <Swatches colors={occasionById.get(form.occasion)!.palette} />
                <span>{occasionById.get(form.occasion)!.dressCode}</span>
              </p>
            )}
            {formError && (
              <p className="sm:col-span-2 text-sm text-red-600 dark:text-red-400 flex items-center gap-1.5">
                <AlertCircle className="w-4 h-4" /> {formError}
              </p>
            )}
            <div className="sm:col-span-2 flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => {
                  setForm(null);
                  setEditingId(null);
                }}
                className="rounded-lg px-3 py-2 text-sm font-medium hover:bg-neutral-100 dark:hover:bg-neutral-900"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white text-sm font-medium px-4 py-2"
              >
                {saving && <Loader2 className="w-4 h-4 animate-spin" />}
                {editingId ? 'Save changes' : 'Create plan'}
              </button>
            </div>
          </form>
        </section>
      )}

      {catalog && !detail && !form && (
        <>
          {/* Occasion chips */}
          <section>
            <h2 className="text-sm font-semibold mb-3">Occasions</h2>
            <div className="flex gap-2 overflow-x-auto pb-2 -mx-4 px-4 sm:mx-0 sm:px-0 sm:flex-wrap [scrollbar-width:none]">
              {catalog.occasions.map((o) => {
                const on = activeOccasion === o.id;
                return (
                  <button
                    key={o.id}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setActiveOccasion(on ? null : o.id)}
                    className={`shrink-0 inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition-colors ${
                      on
                        ? 'border-violet-600 bg-violet-50 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300'
                        : 'border-neutral-200 dark:border-neutral-800 hover:bg-neutral-50 dark:hover:bg-neutral-900'
                    }`}
                  >
                    <Swatches colors={o.palette.slice(0, 3)} />
                    {o.label}
                  </button>
                );
              })}
            </div>
            {active && (
              <div className="mt-3 rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h3 className="font-semibold">{active.label}</h3>
                    <p className="text-sm text-neutral-500 dark:text-neutral-400">{active.description}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => startPlan({ occasion: active.id })}
                    className="shrink-0 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-medium px-3 py-1.5"
                  >
                    Plan this
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {active.palette.map((c) => (
                    <span key={c.name} className="inline-flex items-center gap-1.5 text-xs text-neutral-600 dark:text-neutral-300">
                      <span className="w-4 h-4 rounded-full border border-black/10 dark:border-white/20" style={{ backgroundColor: c.hex }} />
                      {c.name}
                    </span>
                  ))}
                </div>
                <p className="text-sm"><span className="font-medium">Dress code: </span>{active.dressCode}</p>
                <div className="grid sm:grid-cols-2 gap-3 text-sm">
                  <div>
                    <p className="font-medium mb-1">Good to know</p>
                    <ul className="list-disc pl-5 space-y-1 text-neutral-600 dark:text-neutral-300">
                      {active.etiquette.map((t) => <li key={t}>{t}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="font-medium mb-1">Usually avoided</p>
                    <ul className="list-disc pl-5 space-y-1 text-neutral-600 dark:text-neutral-300">
                      {active.avoid.map((t) => <li key={t}>{t}</li>)}
                    </ul>
                  </div>
                </div>
              </div>
            )}
          </section>

          {/* Festivals */}
          <section>
            <h2 className="text-sm font-semibold mb-3">Upcoming festivals</h2>
            {catalog.festivals.length === 0 ? (
              <p className="text-sm text-neutral-500">No festivals in our calendar for the next few months.</p>
            ) : (
              <div className="flex gap-3 overflow-x-auto pb-2 -mx-4 px-4 sm:mx-0 sm:px-0 snap-x [scrollbar-width:thin]">
                {catalog.festivals.map((f) => {
                  const occ = occasionById.get(f.occasion);
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => startFestival(f)}
                      title={f.note || undefined}
                      className="snap-start shrink-0 w-40 flex flex-col items-start justify-start text-left rounded-xl border border-neutral-200 dark:border-neutral-800 p-3 hover:border-violet-400 dark:hover:border-violet-700 transition-colors"
                    >
                      {occ && <Swatches colors={occ.palette.slice(0, 4)} />}
                      <p className="mt-2 text-sm font-semibold leading-tight">{f.name}</p>
                      <p className={`mt-1 text-xs ${f.dateApprox ? 'text-neutral-500 dark:text-neutral-400' : 'text-violet-600 dark:text-violet-400 font-medium'}`}>
                        {f.date ? countdown(f.date) : f.monthLabel}
                      </p>
                      <p className="text-[11px] text-neutral-400 mt-0.5">
                        {f.date ? formatDate(f.date) : 'Approx. · check local calendar'}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          {/* Plans or sign-in prompt */}
          {!currentUser ? (
            <section className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-6 text-center">
              <Sparkles className="w-6 h-6 mx-auto text-violet-600" />
              <h2 className="mt-2 font-semibold">Save plans and get styled</h2>
              <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
                Sign in to plan outfits for your events, built from your own wardrobe with pieces to shop within your budget.
              </p>
              <button
                type="button"
                onClick={onRequireSignIn}
                className="mt-4 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-medium px-4 py-2"
              >
                Sign in to start planning
              </button>
            </section>
          ) : (
            <section>
              <h2 className="text-sm font-semibold mb-3">My plans</h2>
              {detailError && <p className="mb-3 text-sm text-red-600 dark:text-red-400">{detailError}</p>}
              {plansLoading && plans.length === 0 ? (
                <div className="flex items-center gap-2 text-sm text-neutral-500"><Loader2 className="w-4 h-4 animate-spin" /> Loading your plans…</div>
              ) : plansError ? (
                <div className="flex items-center gap-3 text-sm text-red-600 dark:text-red-400">
                  <AlertCircle className="w-4 h-4" /> {plansError}
                  <button type="button" onClick={() => void loadPlans()} className="underline font-medium">Retry</button>
                </div>
              ) : plans.length === 0 ? (
                <div className="rounded-xl border border-dashed border-neutral-300 dark:border-neutral-700 p-6 text-center text-sm text-neutral-500 dark:text-neutral-400">
                  No plans yet. Pick an occasion or a festival above, or{' '}
                  <button type="button" onClick={() => startPlan()} className="text-violet-600 dark:text-violet-400 font-medium">create a plan</button>.
                </div>
              ) : (
                <div className="grid sm:grid-cols-2 gap-3">
                  {plans.map((p) => {
                    const occ = occasionById.get(p.occasion);
                    const past = p.eventDate && daysUntil(p.eventDate) < 0;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => void openPlan(p.id)}
                        className={`text-left rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 hover:border-violet-400 dark:hover:border-violet-700 transition-colors ${past ? 'opacity-70' : ''}`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          {occ ? <Swatches colors={occ.palette.slice(0, 4)} /> : <span />}
                          {p.eventDate ? (
                            <span className={`text-xs font-medium ${past ? 'text-neutral-400' : 'text-violet-600 dark:text-violet-400'}`}>{countdown(p.eventDate)}</span>
                          ) : (
                            <span className="text-xs text-neutral-400">No date yet</span>
                          )}
                        </div>
                        <p className="mt-2 font-semibold truncate">{p.title}</p>
                        <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5 truncate">
                          {occ?.label ?? p.occasion} · {ROLE_LABELS[p.role] ?? p.role}
                          {p.city ? ` · ${p.city}` : ''}
                          {p.eventDate ? ` · ${formatDate(p.eventDate)}` : ''}
                        </p>
                        <p className="mt-2 text-xs">
                          {p.lookCount > 0 ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 dark:bg-violet-950/50 text-violet-700 dark:text-violet-300 px-2 py-0.5">
                              <Sparkles className="w-3 h-3" /> {p.lookCount} looks ready
                            </span>
                          ) : (
                            <span className="text-neutral-400">Looks not generated yet</span>
                          )}
                        </p>
                      </button>
                    );
                  })}
                </div>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}

// ---------- plan detail ----------

interface PlanDetailViewProps {
  plan: PlanDetail;
  occasion?: OccasionInfo;
  generating: boolean;
  generateError: { message: string; noCredits: boolean } | null;
  detailError: string;
  onBack: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onGenerate: (useAi: boolean) => void;
  onShop: (p: ProductSummary) => void;
}

function PlanDetailView({ plan, occasion, generating, generateError, detailError, onBack, onEdit, onDelete, onGenerate, onShop }: PlanDetailViewProps) {
  const generated = plan.plan;
  return (
    <section className="space-y-5">
      <button type="button" onClick={onBack} className="inline-flex items-center gap-1 text-sm text-neutral-500 hover:text-neutral-900 dark:hover:text-white">
        <ArrowLeft className="w-4 h-4" /> All plans
      </button>

      <div className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 sm:p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            {occasion && <Swatches colors={occasion.palette} size="md" />}
            <h2 className="mt-2 text-xl font-semibold break-words">{plan.title}</h2>
            <p className="text-sm text-neutral-500 dark:text-neutral-400">
              {occasion?.label ?? plan.occasion} · {ROLE_LABELS[plan.role] ?? plan.role}
            </p>
          </div>
          <div className="flex gap-1 shrink-0">
            <button type="button" onClick={onEdit} aria-label="Edit plan" title="Edit plan" className="p-2 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-900">
              <Pencil className="w-4 h-4" />
            </button>
            <button type="button" onClick={onDelete} aria-label="Delete plan" title="Delete plan" className="p-2 rounded-lg text-red-600 hover:bg-red-50 dark:hover:bg-red-950/40">
              <Trash2 className="w-4 h-4" />
            </button>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-sm text-neutral-600 dark:text-neutral-300">
          <span className="inline-flex items-center gap-1.5">
            <CalendarDays className="w-4 h-4 text-neutral-400" />
            {plan.eventDate ? `${formatDate(plan.eventDate)} · ${countdown(plan.eventDate)}` : 'No date yet'}
          </span>
          {plan.city && <span className="inline-flex items-center gap-1.5"><MapPin className="w-4 h-4 text-neutral-400" />{plan.city}</span>}
          <span className="inline-flex items-center gap-1.5">
            <Wallet className="w-4 h-4 text-neutral-400" />
            {plan.budgetInr > 0 ? `${inr(plan.budgetInr)} per look` : 'No budget limit'}
          </span>
        </div>
        {plan.notes && <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-300 whitespace-pre-wrap break-words">{plan.notes}</p>}
        {detailError && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{detailError}</p>}

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => onGenerate(true)}
            disabled={generating}
            className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white text-sm font-medium px-4 py-2"
          >
            {generating ? <Loader2 className="w-4 h-4 animate-spin" /> : generated ? <RefreshCw className="w-4 h-4" /> : <Sparkles className="w-4 h-4" />}
            {generating ? 'Styling your looks…' : generated ? 'Regenerate' : 'Generate looks'}
          </button>
          {generated && !generating && (
            <span className="text-xs text-neutral-500 dark:text-neutral-400">
              {generated.source === 'ai' ? 'Styled by our AI stylist' : 'Styled by our free stylist'} ·{' '}
              {new Date(generated.generatedAt).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}
            </span>
          )}
          {!generated && !generating && (
            <span className="text-xs text-neutral-500 dark:text-neutral-400">Uses 1 AI credit when the AI stylist is used.</span>
          )}
        </div>
        {generateError && (
          <div className="mt-3 rounded-lg border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/40 px-3 py-2 text-sm text-amber-800 dark:text-amber-200 flex flex-wrap items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span className="flex-1 min-w-0">{generateError.message}</span>
            {generateError.noCredits && (
              <button type="button" onClick={() => onGenerate(false)} className="font-medium underline">Use the free stylist</button>
            )}
          </div>
        )}
      </div>

      {generating && !generated && (
        <div className="grid gap-4">
          {[0, 1].map((i) => (
            <div key={i} className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 animate-pulse space-y-3">
              <div className="h-4 w-1/3 rounded bg-neutral-200 dark:bg-neutral-800" />
              <div className="h-3 w-2/3 rounded bg-neutral-200 dark:bg-neutral-800" />
              <div className="flex gap-2">
                {[0, 1, 2].map((j) => <div key={j} className="w-20 h-24 rounded-lg bg-neutral-200 dark:bg-neutral-800" />)}
              </div>
            </div>
          ))}
        </div>
      )}

      {!generated && !generating && (
        <div className="rounded-xl border border-dashed border-neutral-300 dark:border-neutral-700 p-6 text-center text-sm text-neutral-500 dark:text-neutral-400">
          Tap <span className="font-medium text-neutral-700 dark:text-neutral-200">Generate looks</span> for 2–3 complete outfits built from your wardrobe first.
          {occasion && <p className="mt-2 text-xs">{occasion.dressCode}</p>}
        </div>
      )}

      {generated && (
        <div className={`space-y-4 ${generating ? 'opacity-50 pointer-events-none' : ''}`}>
          {generated.looks.map((look, i) => (
            <LookCard key={`${look.name}-${i}`} look={look} index={i} budget={plan.budgetInr} onShop={onShop} />
          ))}
          {generated.avoid.length > 0 && (
            <div className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-4">
              <h3 className="text-sm font-semibold mb-2">Avoid</h3>
              <ul className="space-y-1 text-sm text-neutral-600 dark:text-neutral-300">
                {generated.avoid.map((a) => (
                  <li key={a} className="flex gap-2"><X className="w-4 h-4 mt-0.5 shrink-0 text-red-500" /> {a}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function LookCard({ look, index, budget, onShop }: { look: Look; index: number; budget: number; onShop: (p: ProductSummary) => void }) {
  return (
    <article className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 sm:p-5 space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] uppercase tracking-wider text-neutral-400">Look {index + 1}</p>
          <h3 className="text-lg font-semibold leading-tight">{look.name}</h3>
        </div>
        <Swatches colors={look.paletteSwatches} size="md" />
      </div>
      <p className="text-sm text-neutral-700 dark:text-neutral-300">{look.description}</p>
      {look.paletteSwatches.length > 0 && (
        <p className="text-xs text-neutral-500 dark:text-neutral-400">Palette: {look.paletteSwatches.map((s) => s.name).join(', ')}</p>
      )}

      {look.wardrobeItems.length > 0 && (
        <div>
          <p className="text-xs font-semibold text-neutral-500 dark:text-neutral-400 mb-2">From your wardrobe</p>
          <div className="flex gap-3 overflow-x-auto pb-1">
            {look.wardrobeItems.map((w) => (
              <div key={w.id} className="shrink-0 w-24">
                <MediaImage src={w.imageUrl} alt={w.name} fallbackLabel={w.category} className="w-24 h-28 rounded-lg object-cover bg-neutral-100 dark:bg-neutral-900 text-xs [&:not(img)]:!p-2" />
                <p className="mt-1 text-xs font-medium leading-tight line-clamp-2">{w.name}</p>
                <p className="text-[11px] text-neutral-400 truncate">{w.color}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {look.products.length > 0 && (
        <div>
          <div className="flex items-baseline justify-between mb-2">
            <p className="text-xs font-semibold text-neutral-500 dark:text-neutral-400">Shop</p>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              Total {inr(look.shoppingTotalInr)}{budget > 0 ? ` of ${inr(budget)}` : ''}
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {look.products.map((p) => {
              const url = safeHttpUrl(p.merchantUrl);
              const price = finalPrice(p);
              return (
                <div key={p.id} className="flex gap-3 rounded-lg border border-neutral-200 dark:border-neutral-800 p-2">
                  <MediaImage src={p.imageUrl} alt={p.name} fallbackLabel={p.brandName} className="w-16 h-20 shrink-0 rounded-md object-cover bg-neutral-100 dark:bg-neutral-900 text-[10px] [&:not(img)]:!p-1" />
                  <div className="min-w-0 flex-1 flex flex-col">
                    <p className="text-[11px] text-neutral-400 truncate">{p.brandName}</p>
                    <p className="text-sm font-medium leading-tight line-clamp-2">{p.name}</p>
                    <p className="mt-0.5 text-sm">
                      <span className="font-semibold">{inr(price)}</span>
                      {p.discountPct > 0 && (
                        <>
                          <span className="ml-1.5 text-xs text-neutral-400 line-through">{inr(p.priceInr)}</span>
                          <span className="ml-1 text-xs text-emerald-600 dark:text-emerald-400">{p.discountPct}% off</span>
                        </>
                      )}
                    </p>
                    <div className="mt-auto pt-1">
                      {!p.inStock ? (
                        <span className="text-xs text-neutral-400">Out of stock</span>
                      ) : url ? (
                        <button
                          type="button"
                          onClick={() => onShop(p)}
                          className="inline-flex items-center gap-1 rounded-md bg-neutral-900 dark:bg-white text-white dark:text-black text-xs font-medium px-2.5 py-1"
                        >
                          <ShoppingBag className="w-3 h-3" /> Shop <ExternalLink className="w-3 h-3" />
                        </button>
                      ) : (
                        <span className="text-xs text-neutral-400">Link unavailable</span>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {look.wardrobeItems.length === 0 && look.products.length === 0 && (
        <p className="text-xs text-neutral-500 dark:text-neutral-400">
          No matching pieces yet. Add items to your wardrobe or raise the budget, then regenerate.
        </p>
      )}

      <div className="grid sm:grid-cols-2 gap-4 text-sm">
        {look.accessories.length > 0 && (
          <div>
            <p className="text-xs font-semibold text-neutral-500 dark:text-neutral-400 mb-1">Accessories</p>
            <ul className="list-disc pl-5 space-y-0.5 text-neutral-700 dark:text-neutral-300">
              {look.accessories.map((a) => <li key={a}>{a}</li>)}
            </ul>
          </div>
        )}
        {look.hairAndGrooming && (
          <div>
            <p className="text-xs font-semibold text-neutral-500 dark:text-neutral-400 mb-1">Hair &amp; grooming</p>
            <p className="text-neutral-700 dark:text-neutral-300">{look.hairAndGrooming}</p>
          </div>
        )}
      </div>
      {look.tips.length > 0 && (
        <div className="rounded-lg bg-violet-50 dark:bg-violet-950/30 p-3">
          <p className="text-xs font-semibold text-violet-700 dark:text-violet-300 mb-1">Tips</p>
          <ul className="space-y-1 text-sm text-neutral-700 dark:text-neutral-300">
            {look.tips.map((t) => <li key={t} className="flex gap-2"><Sparkles className="w-3.5 h-3.5 mt-0.5 shrink-0 text-violet-500" /> {t}</li>)}
          </ul>
        </div>
      )}
    </article>
  );
}
