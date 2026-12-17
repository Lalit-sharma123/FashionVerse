import { useEffect, useState } from 'react';
import { BadgeCheck, ChevronDown, Cpu, Info, Loader2, Pencil, RotateCcw, Ruler, Trash2 } from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { UserProfile } from '../types/fashionverse.ts';
import { FitProfileDialog } from './FitScore.tsx';

// ---------------------------------------------------------------------------
// Types (fit_engine/API.md, POST /v1/predict)
// ---------------------------------------------------------------------------

type OverallFit = 'tight' | 'perfect' | 'loose';
type AreaFit = 'tight' | 'regular' | 'loose';

interface AreaPrediction {
  area: string;
  fit: AreaFit;
  bodyCm: number | null;
  garmentCm: number | null;
  easeCm: number | null;
  note: string;
}

interface SizePrediction {
  size: string;
  available: boolean;
  fit: OverallFit | null;
  probabilities?: Partial<Record<OverallFit, number>>;
  areas: AreaPrediction[];
}

export interface FitPrediction {
  productId: number;
  garmentType: 'top' | 'dress' | 'bottom' | 'none';
  applicable: boolean;
  hasProfile: boolean;
  needsProfile: boolean;
  missingMeasurements: string[];
  recommendedSize: string | null;
  confidence: number;
  engine: { type: 'rules' | 'ml'; modelVersion: string | null; label: string };
  chart: { source: 'brand' | 'standard' | null; type: 'body' | 'garment' | null } | null;
  fabric: { stretch: string; fitType: string; fabric: string } | null;
  sizes: SizePrediction[];
  explanation: string[];
}

interface MyFeedback {
  id: number;
  sizeWorn: string;
  overall: OverallFit;
  areas: Record<string, OverallFit>;
  returned: boolean;
  returnReason: string;
  comment: string;
  verified: boolean;
  updatedAt: string;
}

interface MyFeedbackResponse {
  feedback: MyFeedback[];
  areas: string[];
  sizes: string[];
  hasConfirmedPurchase: boolean;
}

// ---------------------------------------------------------------------------
// Labels & colours
// ---------------------------------------------------------------------------

const AREA_LABEL: Record<string, string> = {
  chest: 'Chest',
  waist: 'Waist',
  hip: 'Hips',
  shoulder: 'Shoulders',
  sleeve: 'Sleeves',
  inseam: 'Inseam',
  length: 'Length',
};
const areaLabel = (a: string) => AREA_LABEL[a] ?? a.charAt(0).toUpperCase() + a.slice(1);

const OVERALL_LABEL: Record<OverallFit, string> = { tight: 'Tight', perfect: 'Perfect fit', loose: 'Loose' };
const OVERALL_SHORT: Record<OverallFit, string> = { tight: 'Tight', perfect: 'Perfect', loose: 'Loose' };

const CHIP_COLOR: Record<OverallFit, string> = {
  tight: 'border-amber-400 text-amber-800 bg-amber-50 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-700',
  perfect: 'border-emerald-500 text-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-700',
  loose: 'border-sky-400 text-sky-800 bg-sky-50 dark:bg-sky-950/40 dark:text-sky-300 dark:border-sky-700',
};
const DOT_COLOR: Record<OverallFit, string> = { tight: 'bg-amber-500', perfect: 'bg-emerald-500', loose: 'bg-sky-500' };
const AREA_SEGMENT_COLOR: Record<AreaFit, string> = { tight: 'bg-amber-500', regular: 'bg-emerald-500', loose: 'bg-sky-500' };

const RETURN_REASONS: { value: string; label: string }[] = [
  { value: 'too_small', label: 'Too small' },
  { value: 'too_large', label: 'Too large' },
  { value: 'fit_issue', label: 'Fit issue (other)' },
  { value: 'quality', label: 'Quality' },
  { value: 'not_as_described', label: 'Not as described' },
  { value: 'changed_mind', label: 'Changed my mind' },
  { value: 'other', label: 'Other' },
];
const reasonLabel = (r: string) => RETURN_REASONS.find((x) => x.value === r)?.label ?? r;

const STRETCH_LABEL: Record<string, string> = { none: 'no stretch', low: 'low stretch', medium: 'medium stretch', high: 'high stretch' };

function formatCm(n: number | null | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '–';
  return `${Math.round(n * 10) / 10} cm`;
}

// ---------------------------------------------------------------------------
// Panel
// ---------------------------------------------------------------------------

interface FitIntelligencePanelProps {
  productId: number;
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  /** Change this number to refetch (e.g. after the fit profile was edited elsewhere). */
  refreshKey?: number;
  /** Called after the shopper saves their fit profile from this panel. */
  onProfileSaved?: () => void;
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; prediction: FitPrediction }
  | { kind: 'unavailable' }
  | { kind: 'hidden' }
  | { kind: 'error'; message: string };

export function FitIntelligencePanel({ productId, currentUser, onRequireSignIn, refreshKey = 0, onProfileSaved }: FitIntelligencePanelProps) {
  const [state, setState] = useState<LoadState>({ kind: 'loading' });
  const [selected, setSelected] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [profileOpen, setProfileOpen] = useState(false);
  const userId = currentUser?.id ?? null;

  useEffect(() => {
    let cancelled = false;
    setState((s) => (s.kind === 'ready' ? s : { kind: 'loading' }));
    optionalAuthFetch(`/api/v1/products/${productId}/fit-prediction`)
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (cancelled) return;
        if (res.status === 503) return setState({ kind: 'unavailable' });
        if (res.status === 404) return setState({ kind: 'hidden' });
        if (!res.ok) return setState({ kind: 'error', message: data.error || 'Could not load fit predictions.' });
        const prediction = data as FitPrediction;
        if (!prediction.applicable || !Array.isArray(prediction.sizes)) return setState({ kind: 'hidden' });
        setState({ kind: 'ready', prediction });
        setSelected((prev) => {
          if (prev && prediction.sizes.some((s) => s.size === prev)) return prev;
          return prediction.recommendedSize ?? prediction.sizes.find((s) => s.available && s.fit)?.size ?? null;
        });
      })
      .catch(() => {
        if (!cancelled) setState({ kind: 'unavailable' });
      });
    return () => {
      cancelled = true;
    };
  }, [productId, userId, refreshKey, tick]);

  const openProfile = () => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setProfileOpen(true);
  };

  const shell = 'rounded-xl border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-950 p-3.5 text-sm';

  if (state.kind === 'hidden') return null;
  // A different product is still loading: don't show the previous product's sizes meanwhile.
  if (state.kind === 'loading' || (state.kind === 'ready' && state.prediction.productId !== productId)) {
    return (
      <div className={`${shell} flex items-center gap-2 text-neutral-500`} aria-busy="true">
        <Loader2 className="w-4 h-4 animate-spin" />
        <span className="text-xs">Checking how each size fits…</span>
      </div>
    );
  }
  if (state.kind === 'unavailable' || state.kind === 'error') {
    return (
      <div className="flex items-center justify-between gap-2 px-1 text-[11px] text-neutral-400 dark:text-neutral-500" data-testid="fit-intel-unavailable">
        <span className="flex items-center gap-1.5">
          <Info className="w-3.5 h-3.5 shrink-0" />
          {state.kind === 'unavailable' ? 'Detailed fit predictions are unavailable right now.' : state.message}
        </span>
        <button type="button" onClick={() => setTick((n) => n + 1)} className="font-semibold text-violet-600 hover:text-violet-700 shrink-0">
          Retry
        </button>
      </div>
    );
  }

  const p = state.prediction;
  const selectedSize = p.sizes.find((s) => s.size === selected) ?? null;
  const confidence = Math.round(Math.max(0, Math.min(1, p.confidence || 0)) * 100);
  const anyFit = p.sizes.some((s) => s.fit);
  const engineBadge =
    p.engine?.type === 'ml' ? `ML model ${p.engine.modelVersion ? `v${p.engine.modelVersion}` : ''}`.trim() : p.engine?.label || 'Measurement-based';

  const profileDialog = (
    <FitProfileDialog
      open={profileOpen}
      onClose={() => setProfileOpen(false)}
      onSaved={() => {
        setTick((n) => n + 1);
        onProfileSaved?.();
      }}
    />
  );

  return (
    <section className={`${shell} space-y-3`} aria-label="Fit intelligence" data-testid="fit-intel-panel">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[11px] uppercase tracking-wide text-neutral-500 dark:text-neutral-400">Size &amp; fit by body area</p>
          {p.recommendedSize && !p.needsProfile ? (
            <p className="text-base font-semibold">
              Best size: <span className="text-violet-600 dark:text-violet-400">{p.recommendedSize}</span>
              <span className="ml-2 text-xs font-medium text-neutral-500 dark:text-neutral-400 tabular-nums whitespace-nowrap">{confidence}% confidence</span>
            </p>
          ) : (
            <p className="text-sm font-semibold">See how each size fits you</p>
          )}
        </div>
        <span
          className="inline-flex items-center gap-1 shrink-0 px-2 py-0.5 rounded-full text-[10px] font-semibold border border-violet-200 dark:border-violet-900 text-violet-700 dark:text-violet-300 bg-violet-50 dark:bg-violet-950/40"
          title={p.engine?.type === 'ml' ? 'Predicted by a trained fit model' : 'Predicted from body and garment measurements'}
        >
          {p.engine?.type === 'ml' ? <Cpu className="w-3 h-3" /> : <Ruler className="w-3 h-3" />}
          {engineBadge}
        </span>
      </div>

      {p.needsProfile && (
        <div className="rounded-lg bg-violet-50 dark:bg-violet-950/30 border border-violet-100 dark:border-violet-900/60 p-2.5 space-y-2">
          <p className="text-xs text-neutral-700 dark:text-neutral-300">
            {currentUser
              ? 'Add your measurements to see whether each size will feel tight, regular or loose at the chest, waist, shoulders and more.'
              : 'Sign in and add your measurements to see how each size fits you, area by area.'}
          </p>
          <button
            type="button"
            onClick={openProfile}
            className="w-full px-3 py-1.5 text-xs font-semibold rounded-lg bg-violet-600 hover:bg-violet-700 text-white"
          >
            {currentUser ? 'Add your measurements' : 'Sign in to see your fit'}
          </button>
        </div>
      )}

      {!p.needsProfile && p.missingMeasurements?.length > 0 && (
        <p className="text-[11px] text-neutral-500 dark:text-neutral-400">
          Add your {p.missingMeasurements.map(areaLabel).map((s) => s.toLowerCase()).join(', ')} for a sharper prediction.{' '}
          <button type="button" onClick={openProfile} className="font-semibold text-violet-600 hover:text-violet-700 dark:text-violet-400">
            Update measurements
          </button>
        </p>
      )}

      {anyFit && (
        <div className="space-y-1.5">
          <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Size">
            {p.sizes.map((s) => {
              const active = s.size === selected;
              const color = s.fit ? CHIP_COLOR[s.fit] : 'border-neutral-300 text-neutral-600 dark:border-neutral-700 dark:text-neutral-300';
              return (
                <button
                  key={s.size}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => setSelected(s.size)}
                  title={s.available ? (s.fit ? OVERALL_LABEL[s.fit] : 'No prediction') : 'Not stocked'}
                  className={`relative min-w-[2.5rem] px-2 py-1 rounded-md border text-xs font-semibold transition-shadow ${color} ${
                    active ? 'ring-2 ring-violet-600 ring-offset-1 ring-offset-white dark:ring-offset-neutral-950' : ''
                  } ${s.available ? '' : 'opacity-50 line-through'}`}
                >
                  {s.size}
                  {s.size === p.recommendedSize && !p.needsProfile && (
                    <span className="absolute -top-1.5 -right-1.5 w-3 h-3 rounded-full bg-violet-600 border-2 border-white dark:border-neutral-950" aria-label="Recommended" />
                  )}
                </button>
              );
            })}
          </div>
          <div className="flex items-center gap-3 text-[10px] text-neutral-500 dark:text-neutral-400">
            {(['tight', 'perfect', 'loose'] as OverallFit[]).map((f) => (
              <span key={f} className="inline-flex items-center gap-1">
                <span className={`w-2 h-2 rounded-full ${DOT_COLOR[f]}`} />
                {OVERALL_SHORT[f]}
              </span>
            ))}
          </div>
        </div>
      )}

      {selectedSize && selectedSize.fit && (
        <div className="space-y-2" data-testid="fit-intel-size-detail">
          <p className="text-xs">
            <span className="font-semibold">Size {selectedSize.size}:</span>{' '}
            <span className="text-neutral-600 dark:text-neutral-300">{OVERALL_LABEL[selectedSize.fit]}</span>
            {selectedSize.probabilities && typeof selectedSize.probabilities[selectedSize.fit] === 'number' && (
              <span className="text-neutral-400"> · {Math.round((selectedSize.probabilities[selectedSize.fit] ?? 0) * 100)}% likely</span>
            )}
            {!selectedSize.available && <span className="text-red-600"> · not stocked</span>}
          </p>
          {selectedSize.areas.length > 0 && (
            <ul className="space-y-2">
              {selectedSize.areas.map((a) => (
                <AreaMeter key={a.area} area={a} />
              ))}
            </ul>
          )}
        </div>
      )}

      {p.explanation?.length > 0 && (
        <ul className="space-y-1 text-xs text-neutral-600 dark:text-neutral-300 list-disc pl-4">
          {p.explanation.slice(0, 6).map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      )}

      {(p.fabric || p.chart) && (
        <p className="text-[11px] text-neutral-500 dark:text-neutral-400">
          {[
            p.fabric?.fabric ? p.fabric.fabric : null,
            p.fabric?.stretch ? STRETCH_LABEL[p.fabric.stretch] ?? `${p.fabric.stretch} stretch` : null,
            p.fabric?.fitType ? `${p.fabric.fitType} fit` : null,
            p.chart?.source === 'brand'
              ? `brand size chart${p.chart.type === 'garment' ? ' (garment measurements)' : ''}`
              : p.chart?.source === 'standard'
                ? 'standard size chart'
                : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      )}

      <FitFeedbackSection
        productId={productId}
        currentUser={currentUser}
        onRequireSignIn={onRequireSignIn}
        sizes={p.sizes.map((s) => s.size)}
        areasForSize={(size) => p.sizes.find((s) => s.size === size)?.areas.map((a) => a.area) ?? []}
        defaultSize={selected ?? p.recommendedSize ?? ''}
        onOpenProfile={openProfile}
        onSaved={() => setTick((n) => n + 1)}
      />
      {profileDialog}
    </section>
  );
}

function AreaMeter({ area }: { area: AreaPrediction }) {
  const segments: AreaFit[] = ['tight', 'regular', 'loose'];
  return (
    <li className="space-y-1">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="font-medium">{areaLabel(area.area)}</span>
        <span className="text-[11px] text-neutral-500 dark:text-neutral-400 tabular-nums">
          body {formatCm(area.bodyCm)} · garment {formatCm(area.garmentCm)}
        </span>
      </div>
      <div className="grid grid-cols-3 gap-0.5" role="meter" aria-label={`${areaLabel(area.area)}: ${area.fit}`} aria-valuetext={area.fit}>
        {segments.map((seg) => (
          <div key={seg} className="space-y-0.5">
            <div
              className={`h-1.5 rounded-full ${seg === area.fit ? AREA_SEGMENT_COLOR[seg] : 'bg-neutral-200 dark:bg-neutral-800'}`}
            />
            <p
              className={`text-[10px] text-center capitalize ${
                seg === area.fit ? 'font-semibold text-neutral-800 dark:text-neutral-100' : 'text-neutral-400 dark:text-neutral-500'
              }`}
            >
              {seg}
            </p>
          </div>
        ))}
      </div>
      {area.note && <p className="text-[11px] text-neutral-500 dark:text-neutral-400">{area.note}</p>}
    </li>
  );
}

// ---------------------------------------------------------------------------
// "How did it fit?"
// ---------------------------------------------------------------------------

interface FeedbackForm {
  sizeWorn: string;
  overall: OverallFit | '';
  areas: Record<string, OverallFit>;
  returned: boolean;
  returnReason: string;
  comment: string;
}

interface FitFeedbackSectionProps {
  productId: number;
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  sizes: string[];
  areasForSize: (size: string) => string[];
  defaultSize: string;
  onOpenProfile: () => void;
  onSaved: () => void;
}

function FitFeedbackSection({
  productId,
  currentUser,
  onRequireSignIn,
  sizes,
  areasForSize,
  defaultSize,
  onOpenProfile,
  onSaved,
}: FitFeedbackSectionProps) {
  const [mine, setMine] = useState<MyFeedbackResponse | null>(null);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<FeedbackForm>({ sizeWorn: '', overall: '', areas: {}, returned: false, returnReason: '', comment: '' });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [needsMeasurements, setNeedsMeasurements] = useState(false);
  const [notice, setNotice] = useState('');
  const userId = currentUser?.id ?? null;

  const load = async () => {
    try {
      const res = await authFetch(`/api/v1/products/${productId}/fit-feedback/mine`);
      const data = await res.json().catch(() => ({}));
      if (res.ok) setMine(data as MyFeedbackResponse);
    } catch {
      // Not signed in or offline: the form still works for a fresh submission.
    }
  };

  useEffect(() => {
    setMine(null);
    setOpen(false);
    setNotice('');
    if (userId) void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [productId, userId]);

  const startForm = (existing?: MyFeedback) => {
    setError('');
    setNotice('');
    setNeedsMeasurements(false);
    setForm(
      existing
        ? {
            sizeWorn: existing.sizeWorn,
            overall: existing.overall,
            areas: { ...existing.areas },
            returned: existing.returned,
            returnReason: existing.returnReason,
            comment: existing.comment,
          }
        : { sizeWorn: sizes.includes(defaultSize) ? defaultSize : '', overall: '', areas: {}, returned: false, returnReason: '', comment: '' },
    );
    setOpen(true);
  };

  if (!currentUser) {
    return (
      <div className="pt-2 border-t border-neutral-200 dark:border-neutral-800 flex items-center justify-between gap-2">
        <span className="text-xs text-neutral-500 dark:text-neutral-400">Bought it? Tell others how it fitted.</span>
        <button type="button" onClick={onRequireSignIn} className="text-xs font-semibold text-violet-600 hover:text-violet-700 shrink-0">
          Sign in to share
        </button>
      </div>
    );
  }

  // Areas: what the prediction showed for this size, else the garment's areas.
  const shownAreas = form.sizeWorn ? areasForSize(form.sizeWorn) : [];
  const areaOptions = shownAreas.length > 0 ? shownAreas : mine?.areas ?? [];
  const sizeOptions = mine?.sizes?.length ? mine.sizes : sizes;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNeedsMeasurements(false);
    if (!form.sizeWorn) return setError('Pick the size you wore.');
    if (!form.overall) return setError('Pick how it fitted overall.');
    if (form.returned && !form.returnReason) return setError('Pick why you returned it.');
    setSaving(true);
    try {
      const areas = Object.fromEntries(Object.entries(form.areas).filter(([a]) => areaOptions.includes(a)));
      const res = await authFetch(`/api/v1/products/${productId}/fit-feedback`, {
        method: 'POST',
        body: JSON.stringify({
          sizeWorn: form.sizeWorn,
          overall: form.overall,
          areas,
          returned: form.returned,
          returnReason: form.returned ? form.returnReason : '',
          comment: form.comment.trim(),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (data.code === 'needs_measurements') setNeedsMeasurements(true);
        throw new Error(data.error || 'Could not save your fit feedback.');
      }
      setOpen(false);
      setNotice(data.feedback?.verified ? 'Thanks! Saved as a verified purchase.' : 'Thanks! Your fit feedback was saved.');
      await load();
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your fit feedback.');
    } finally {
      setSaving(false);
    }
  };

  const remove = async (fb: MyFeedback) => {
    if (!window.confirm(`Delete your fit feedback for size ${fb.sizeWorn}?`)) return;
    try {
      const res = await authFetch(`/api/v1/products/${productId}/fit-feedback/mine?size=${encodeURIComponent(fb.sizeWorn)}`, {
        method: 'DELETE',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not delete your fit feedback.');
      setNotice('Your fit feedback was deleted.');
      await load();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Could not delete your fit feedback.');
    }
  };

  const chip = (active: boolean, color: string) =>
    `px-2 py-1 rounded-md border text-[11px] font-semibold ${
      active ? color : 'border-neutral-300 dark:border-neutral-700 text-neutral-600 dark:text-neutral-300 hover:border-violet-400'
    }`;
  const selectCls =
    'w-full px-2.5 py-1.5 text-xs rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 focus:outline-none focus:ring-2 focus:ring-violet-600/40';

  return (
    <div className="pt-2 border-t border-neutral-200 dark:border-neutral-800 space-y-2" data-testid="fit-feedback">
      {mine && mine.feedback.length > 0 && (
        <ul className="space-y-1.5">
          {mine.feedback.map((fb) => (
            <li key={fb.id} className="flex items-start justify-between gap-2 text-xs">
              <div className="min-w-0">
                <p>
                  You wore <span className="font-semibold">{fb.sizeWorn}</span>: {OVERALL_LABEL[fb.overall] ?? fb.overall}
                  {fb.returned && <span className="text-neutral-500"> · returned ({reasonLabel(fb.returnReason)})</span>}
                </p>
                {fb.verified ? (
                  <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-700 dark:text-emerald-400">
                    <BadgeCheck className="w-3 h-3" /> Verified purchase
                  </span>
                ) : (
                  <span className="text-[10px] text-neutral-400">Not yet verified by the brand</span>
                )}
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button type="button" onClick={() => startForm(fb)} className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-900" aria-label={`Edit feedback for ${fb.sizeWorn}`}>
                  <Pencil className="w-3.5 h-3.5" />
                </button>
                <button type="button" onClick={() => remove(fb)} className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-900 text-red-600" aria-label={`Delete feedback for ${fb.sizeWorn}`}>
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {notice && <p className="text-[11px] text-emerald-700 dark:text-emerald-400" role="status">{notice}</p>}

      {!open ? (
        <button
          type="button"
          onClick={() => startForm()}
          className="w-full inline-flex items-center justify-between text-xs font-semibold text-violet-600 hover:text-violet-700 dark:text-violet-400"
        >
          {mine?.feedback.length ? 'Add feedback for another size' : 'Bought it? How did it fit?'}
          <ChevronDown className="w-3.5 h-3.5" />
        </button>
      ) : (
        <form onSubmit={submit} className="space-y-2.5" noValidate>
          <p className="text-xs font-semibold">How did it fit?</p>
          {mine?.hasConfirmedPurchase && (
            <p className="text-[11px] text-emerald-700 dark:text-emerald-400 flex items-center gap-1">
              <BadgeCheck className="w-3 h-3" /> The brand confirmed your order: your feedback counts as verified.
            </p>
          )}
          <label className="block space-y-1">
            <span className="text-[11px] font-medium">Size you wore</span>
            <select value={form.sizeWorn} onChange={(e) => setForm((f) => ({ ...f, sizeWorn: e.target.value }))} className={selectCls}>
              <option value="">Choose a size</option>
              {sizeOptions.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <div className="space-y-1">
            <span className="text-[11px] font-medium">Overall</span>
            <div className="flex gap-1.5" role="radiogroup" aria-label="Overall fit">
              {(['tight', 'perfect', 'loose'] as OverallFit[]).map((f) => (
                <button
                  key={f}
                  type="button"
                  role="radio"
                  aria-checked={form.overall === f}
                  onClick={() => setForm((x) => ({ ...x, overall: f }))}
                  className={`flex-1 ${chip(form.overall === f, CHIP_COLOR[f])}`}
                >
                  {OVERALL_SHORT[f]}
                </button>
              ))}
            </div>
          </div>
          {areaOptions.length > 0 && (
            <div className="space-y-1">
              <span className="text-[11px] font-medium">By area (optional)</span>
              <div className="space-y-1">
                {areaOptions.map((area) => (
                  <div key={area} className="flex items-center gap-1.5">
                    <span className="w-16 shrink-0 text-[11px] text-neutral-600 dark:text-neutral-300">{areaLabel(area)}</span>
                    <div className="flex gap-1 flex-1" role="radiogroup" aria-label={`${areaLabel(area)} fit`}>
                      {(['tight', 'perfect', 'loose'] as OverallFit[]).map((f) => {
                        const active = form.areas[area] === f;
                        return (
                          <button
                            key={f}
                            type="button"
                            role="radio"
                            aria-checked={active}
                            onClick={() =>
                              setForm((x) => {
                                const next = { ...x.areas };
                                if (active) delete next[area];
                                else next[area] = f;
                                return { ...x, areas: next };
                              })
                            }
                            className={`flex-1 ${chip(active, CHIP_COLOR[f])} !px-1 !py-0.5 !text-[10px]`}
                          >
                            {OVERALL_SHORT[f]}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={form.returned}
              onChange={(e) => setForm((x) => ({ ...x, returned: e.target.checked, returnReason: e.target.checked ? x.returnReason : '' }))}
              className="accent-violet-600"
            />
            I returned it
          </label>
          {form.returned && (
            <select value={form.returnReason} onChange={(e) => setForm((x) => ({ ...x, returnReason: e.target.value }))} className={selectCls} aria-label="Return reason">
              <option value="">Why did you return it?</option>
              {RETURN_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          )}
          <textarea
            rows={2}
            maxLength={500}
            value={form.comment}
            onChange={(e) => setForm((x) => ({ ...x, comment: e.target.value }))}
            placeholder="Anything others should know? (optional)"
            className={`${selectCls} resize-none`}
          />
          {error && (
            <div className="text-[11px] text-red-600 space-y-1" role="alert">
              <p>{error}</p>
              {needsMeasurements && (
                <button type="button" onClick={onOpenProfile} className="font-semibold text-violet-600 hover:text-violet-700">
                  Add measurements
                </button>
              )}
            </div>
          )}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="flex-1 inline-flex items-center justify-center gap-1 px-3 py-1.5 text-xs font-semibold rounded-lg border border-neutral-300 dark:border-neutral-700 hover:bg-neutral-50 dark:hover:bg-neutral-900"
            >
              <RotateCcw className="w-3 h-3" /> Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex-1 px-3 py-1.5 text-xs font-semibold rounded-lg bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white"
            >
              {saving ? 'Saving…' : 'Save feedback'}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
