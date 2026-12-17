import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, BadgeCheck, ChevronDown, Cpu, Info, Pencil, RotateCcw, Ruler, Trash2, Users } from 'lucide-react';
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
  measurementWarnings?: string[];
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

export type FitPanelStatus = 'loading' | 'ready' | 'fallback';

interface FitIntelligencePanelProps {
  productId: number;
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  /** Change this number to refetch (e.g. after the fit profile was edited elsewhere). */
  refreshKey?: number;
  /** Called after the shopper saves their fit profile from this panel. */
  onProfileSaved?: () => void;
  /**
   * Reports whether the panel is showing a prediction ('ready'), or has nothing to show because the
   * engine is unavailable or the product has no sizes ('fallback'), so the page can show the simpler
   * Fit Score card instead of two size widgets.
   */
  onStatus?: (status: FitPanelStatus) => void;
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; prediction: FitPrediction }
  | { kind: 'unavailable' }
  | { kind: 'hidden' }
  | { kind: 'error'; message: string };

interface ReviewSummary {
  total: number;
  text: string;
}

const FIT_TEXT: Record<OverallFit, string> = {
  tight: 'text-amber-700 dark:text-amber-400',
  perfect: 'text-emerald-700 dark:text-emerald-400',
  loose: 'text-sky-700 dark:text-sky-400',
};
const AREA_TEXT: Record<AreaFit, string> = {
  tight: 'text-amber-700 dark:text-amber-400',
  regular: 'text-emerald-700 dark:text-emerald-400',
  loose: 'text-sky-700 dark:text-sky-400',
};
const AREA_SEGMENT_IDLE: Record<AreaFit, string> = {
  tight: 'bg-amber-100 dark:bg-amber-950/60',
  regular: 'bg-emerald-100 dark:bg-emerald-950/60',
  loose: 'bg-sky-100 dark:bg-sky-950/60',
};

const SHELL = 'rounded-xl border border-[#E7E2DA] dark:border-zinc-800 bg-[#FBF9F6] dark:bg-zinc-900/40 p-4 text-sm';
const MUTED = 'text-[#6E6963] dark:text-zinc-400';
const LINK = 'font-semibold text-violet-700 hover:text-violet-800 dark:text-violet-400 dark:hover:text-violet-300';

function confidenceWord(pct: number): string {
  if (pct >= 75) return 'High confidence';
  if (pct >= 50) return 'Good confidence';
  return 'Low confidence';
}

function formatEase(n: number | null): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '';
  const r = Math.round(n);
  if (r === 0) return 'no room';
  return r > 0 ? `+${r} cm` : `${r} cm`;
}

export function FitIntelligencePanel({ productId, currentUser, onRequireSignIn, refreshKey = 0, onProfileSaved, onStatus }: FitIntelligencePanelProps) {
  const [state, setState] = useState<LoadState>({ kind: 'loading' });
  const [selected, setSelected] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [profileOpen, setProfileOpen] = useState(false);
  const [showNumbers, setShowNumbers] = useState(false);
  const [reviews, setReviews] = useState<ReviewSummary | null>(null);
  const userId = currentUser?.id ?? null;
  const onStatusRef = useRef(onStatus);
  onStatusRef.current = onStatus;

  useEffect(() => {
    let cancelled = false;
    setState((s) => (s.kind === 'ready' && s.prediction.productId === productId ? s : { kind: 'loading' }));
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

  // What other shoppers said about the fit (from reviews); shown as one line under the prediction.
  useEffect(() => {
    let cancelled = false;
    setReviews(null);
    optionalAuthFetch(`/api/v1/products/${productId}/fit`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data?.reviewSummary) setReviews(data.reviewSummary as ReviewSummary);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [productId, refreshKey]);

  const stale = state.kind === 'ready' && state.prediction.productId !== productId;
  const status: FitPanelStatus = state.kind === 'loading' || stale ? 'loading' : state.kind === 'ready' ? 'ready' : 'fallback';
  useEffect(() => {
    onStatusRef.current?.(status);
  }, [status]);

  const openProfile = () => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setProfileOpen(true);
  };

  if (state.kind === 'hidden') return null;
  if (status === 'loading') {
    return (
      <div className={`${SHELL} space-y-3`} aria-busy="true" aria-label="Checking how each size fits">
        <div className="flex items-center gap-3 animate-pulse">
          <div className="w-12 h-12 rounded-full bg-[#EFEAE2] dark:bg-zinc-800" />
          <div className="flex-1 space-y-2">
            <div className="h-2.5 w-24 rounded bg-[#EFEAE2] dark:bg-zinc-800" />
            <div className="h-3 w-40 rounded bg-[#EFEAE2] dark:bg-zinc-800" />
          </div>
        </div>
        <div className="flex gap-1.5 animate-pulse">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex-1 h-12 rounded-lg bg-[#EFEAE2] dark:bg-zinc-800" />
          ))}
        </div>
      </div>
    );
  }
  if (state.kind === 'unavailable' || state.kind === 'error') {
    return (
      <div className={`flex items-center justify-between gap-2 px-1 text-[11px] ${MUTED}`} data-testid="fit-intel-unavailable">
        <span className="flex items-center gap-1.5">
          <Info className="w-3.5 h-3.5 shrink-0" />
          {state.kind === 'unavailable' ? 'Detailed fit by body area is unavailable right now.' : state.message}
        </span>
        <button type="button" onClick={() => setTick((n) => n + 1)} className={`${LINK} shrink-0`}>
          Retry
        </button>
      </div>
    );
  }
  if (state.kind !== 'ready') return null;

  const p = state.prediction;
  const selectedSize = p.sizes.find((s) => s.size === selected) ?? null;
  const recommended = p.sizes.find((s) => s.size === p.recommendedSize) ?? null;
  const confidence = Math.round(Math.max(0, Math.min(1, p.confidence || 0)) * 100);
  const anyFit = p.sizes.some((s) => s.fit);
  const warnings = p.measurementWarnings ?? [];
  const explanation = (p.explanation ?? []).filter((line) => !warnings.includes(line) && !line.startsWith('Please check your fit profile'));
  const [headline, ...reasons] = explanation;
  const engineLabel =
    p.engine?.type === 'ml' ? `Fit model${p.engine.modelVersion ? ` v${p.engine.modelVersion}` : ''}` : 'Measurement-based';
  const details = [
    p.fabric?.fabric || null,
    p.fabric?.stretch ? STRETCH_LABEL[p.fabric.stretch] ?? `${p.fabric.stretch} stretch` : null,
    p.fabric?.fitType ? `${p.fabric.fitType} fit` : null,
    p.chart?.source === 'brand' ? 'brand size chart' : p.chart?.source === 'standard' ? 'standard size chart' : null,
  ].filter(Boolean) as string[];
  const showPrediction = !p.needsProfile && Boolean(p.recommendedSize);

  return (
    <section className={`${SHELL} space-y-4`} aria-label="Size and fit" data-testid="fit-intel-panel">
      {/* Recommendation */}
      {showPrediction ? (
        <div className="flex items-center gap-3">
          <div
            className="w-12 h-12 shrink-0 rounded-full bg-violet-700 text-white flex items-center justify-center font-semibold text-base tracking-tight"
            aria-hidden="true"
          >
            {p.recommendedSize}
          </div>
          <div className="min-w-0 flex-1">
            <p className={`text-[11px] uppercase tracking-wider ${MUTED}`}>Your best size</p>
            <p className="font-semibold leading-snug">
              Size {p.recommendedSize}
              {recommended?.fit && <span className={FIT_TEXT[recommended.fit]}> · {OVERALL_LABEL[recommended.fit]}</span>}
            </p>
            <p className={`text-[11px] tabular-nums ${confidence < 50 ? 'text-amber-700 dark:text-amber-400' : MUTED}`}>
              {confidenceWord(confidence)} · {confidence}%
            </p>
          </div>
          <button
            type="button"
            onClick={openProfile}
            className={`inline-flex items-center gap-1 shrink-0 px-2.5 py-1.5 rounded-full border border-[#E7E2DA] dark:border-zinc-700 text-[11px] font-semibold hover:border-violet-400 hover:text-violet-700 dark:hover:text-violet-300 ${MUTED}`}
            aria-label="Edit your measurements"
            title="Edit your measurements"
          >
            <Pencil className="w-3 h-3" />
            <span className="hidden sm:inline">Edit</span>
          </button>
        </div>
      ) : (
        <div className="flex items-start gap-3">
          <span className="w-10 h-10 shrink-0 rounded-full bg-violet-700/10 text-violet-700 dark:text-violet-300 flex items-center justify-center">
            <Ruler className="w-5 h-5" />
          </span>
          <div className="min-w-0 flex-1 space-y-2">
            <div>
              <p className="font-semibold">Find your size</p>
              <p className={`text-xs ${MUTED}`}>
                {currentUser
                  ? 'Add your measurements once to see how every size fits at the chest, waist, shoulders and more.'
                  : 'Sign in and add your measurements to see how every size fits you.'}
              </p>
            </div>
            <button
              type="button"
              onClick={openProfile}
              className="px-4 py-2 text-xs font-semibold rounded-full bg-violet-700 hover:bg-violet-800 text-white"
            >
              {currentUser ? 'Add your measurements' : 'Sign in to see your fit'}
            </button>
          </div>
        </div>
      )}

      {warnings.length > 0 && (
        <div
          className="rounded-lg border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 p-3 text-xs text-amber-900 dark:text-amber-200 space-y-1.5"
          role="alert"
        >
          <p className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            Your measurements look unusual
          </p>
          <ul className="list-disc pl-5 space-y-0.5">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
          <p>This size is a guess until they are fixed. Measure in centimetres, around the fullest part.</p>
          <button
            type="button"
            onClick={openProfile}
            className="px-3 py-1 rounded-full border border-amber-400 dark:border-amber-700 font-semibold hover:bg-amber-100 dark:hover:bg-amber-900/50"
          >
            Update measurements
          </button>
        </div>
      )}

      {showPrediction && headline && <p className="text-xs leading-relaxed">{headline}</p>}

      {!p.needsProfile && p.missingMeasurements?.length > 0 && (
        <p className={`text-[11px] ${MUTED}`}>
          Add your {p.missingMeasurements.map((a) => areaLabel(a).toLowerCase()).join(', ')} for a sharper prediction.{' '}
          <button type="button" onClick={openProfile} className={LINK}>
            Add now
          </button>
        </p>
      )}

      {/* Size picker: each size shows how it fits you */}
      <div className="space-y-2">
        <p className={`text-[11px] uppercase tracking-wider ${MUTED}`}>{anyFit ? 'How each size fits you' : 'Sizes'}</p>
        <div className="flex flex-wrap gap-1.5 pt-1" role="radiogroup" aria-label="Size">
          {p.sizes.map((s) => {
            const active = s.size === selected;
            const best = showPrediction && s.size === p.recommendedSize;
            return (
              <button
                key={s.size}
                type="button"
                role="radio"
                aria-checked={active}
                disabled={!s.fit}
                onClick={() => setSelected(s.size)}
                aria-label={`Size ${s.size}${s.fit ? `: ${OVERALL_LABEL[s.fit]}` : ''}${best ? ', recommended' : ''}${s.available ? '' : ', not in stock'}`}
                className={`relative flex-1 min-w-[3.25rem] max-w-[5rem] flex flex-col items-center justify-center gap-0.5 px-1.5 ${anyFit ? 'pt-2 pb-1.5' : 'py-2'} rounded-lg border transition-colors disabled:cursor-default ${
                  active
                    ? 'border-violet-700 bg-violet-50 dark:bg-violet-950/40 ring-1 ring-violet-700'
                    : 'border-[#E7E2DA] dark:border-zinc-700 bg-white dark:bg-zinc-900 enabled:hover:border-[#B9B2A8] dark:enabled:hover:border-zinc-500'
                }`}
              >
                {best && (
                  <span className="absolute -top-2 left-1/2 -translate-x-1/2 px-1.5 rounded-full bg-violet-700 text-white text-[9px] font-bold uppercase tracking-wide leading-4">
                    Best
                  </span>
                )}
                <span className={`text-sm font-semibold ${s.available ? '' : 'line-through opacity-50'}`}>{s.size}</span>
                {s.fit ? (
                  <span className={`flex items-center gap-1 text-[10px] font-medium ${FIT_TEXT[s.fit]}`}>
                    <span className={`w-1.5 h-1.5 rounded-full ${DOT_COLOR[s.fit]}`} />
                    {OVERALL_SHORT[s.fit]}
                  </span>
                ) : (
                  !s.available && <span className={`text-[10px] ${MUTED}`}>Sold out</span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Fit of the selected size, area by area */}
      {selectedSize && selectedSize.fit && selectedSize.areas.length > 0 && (
        <div className="rounded-lg bg-white dark:bg-zinc-900 border border-[#E7E2DA] dark:border-zinc-800 p-3 space-y-2.5" data-testid="fit-intel-size-detail">
          <div className="flex items-baseline justify-between gap-2">
            <p className="text-xs font-semibold">
              Size {selectedSize.size} on you
              {!selectedSize.available && <span className="font-normal text-red-600"> · not in stock</span>}
            </p>
            <p className={`text-[11px] ${MUTED}`}>
              <span className={`font-semibold ${FIT_TEXT[selectedSize.fit]}`}>{OVERALL_LABEL[selectedSize.fit]}</span>
              {typeof selectedSize.probabilities?.[selectedSize.fit] === 'number' &&
                ` · ${Math.round((selectedSize.probabilities[selectedSize.fit] ?? 0) * 100)}% likely`}
            </p>
          </div>
          <ul className="space-y-2">
            {selectedSize.areas.map((a) => (
              <AreaRow key={a.area} area={a} />
            ))}
          </ul>
          {showNumbers && (
            <table className="w-full text-[11px] tabular-nums">
              <thead className={MUTED}>
                <tr>
                  <th className="text-left font-medium py-1">Area</th>
                  <th className="text-right font-medium">You</th>
                  <th className="text-right font-medium">Garment</th>
                  <th className="text-right font-medium">Room</th>
                </tr>
              </thead>
              <tbody>
                {selectedSize.areas.map((a) => (
                  <tr key={a.area} className="border-t border-[#EFEAE2] dark:border-zinc-800">
                    <td className="py-1">{areaLabel(a.area)}</td>
                    <td className="text-right">{formatCm(a.bodyCm)}</td>
                    <td className="text-right">{formatCm(a.garmentCm)}</td>
                    <td className="text-right">{formatEase(a.easeCm) || '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <button type="button" onClick={() => setShowNumbers((v) => !v)} className={`text-[11px] ${LINK}`} aria-expanded={showNumbers}>
            {showNumbers ? 'Hide measurements' : 'Show measurements'}
          </button>
        </div>
      )}

      {showPrediction && reasons.length > 0 && (
        <details className="group text-xs">
          <summary className={`flex items-center gap-1 cursor-pointer select-none list-none [&::-webkit-details-marker]:hidden ${LINK}`}>
            Why this size?
            <ChevronDown className="w-3.5 h-3.5 transition-transform group-open:rotate-180" />
          </summary>
          <ul className={`mt-2 space-y-1 list-disc pl-4 ${MUTED}`}>
            {reasons.slice(0, 5).map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </details>
      )}

      {reviews && reviews.total > 0 && (
        <p className={`flex items-start gap-1.5 text-xs ${MUTED}`}>
          <Users className="w-3.5 h-3.5 mt-0.5 shrink-0" />
          <span>{reviews.text}</span>
        </p>
      )}

      {(details.length > 0 || showPrediction) && (
        <p className={`flex items-center gap-1.5 text-[11px] ${MUTED}`}>
          {p.engine?.type === 'ml' ? <Cpu className="w-3 h-3 shrink-0" /> : <Ruler className="w-3 h-3 shrink-0" />}
          <span>{(showPrediction ? [...details, engineLabel] : details).join(' · ')}</span>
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
      <FitProfileDialog
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        onSaved={() => {
          setTick((n) => n + 1);
          onProfileSaved?.();
        }}
      />
    </section>
  );
}

function AreaRow({ area }: { area: AreaPrediction }) {
  const segments: AreaFit[] = ['tight', 'regular', 'loose'];
  const ease = formatEase(area.easeCm);
  return (
    <li
      className="grid grid-cols-[4.25rem_minmax(3rem,1fr)_5.75rem] items-center gap-x-3"
      title={[area.note, area.bodyCm != null ? `you ${formatCm(area.bodyCm)}, garment ${formatCm(area.garmentCm)}` : ''].filter(Boolean).join(' · ')}
    >
      <span className="text-xs font-medium truncate">{areaLabel(area.area)}</span>
      <span className="grid grid-cols-3 gap-0.5" role="meter" aria-label={`${areaLabel(area.area)}: ${area.fit}`} aria-valuetext={area.fit}>
        {segments.map((seg, i) => (
          <span
            key={seg}
            className={`h-2 ${i === 0 ? 'rounded-l-full' : ''} ${i === 2 ? 'rounded-r-full' : ''} ${
              seg === area.fit ? AREA_SEGMENT_COLOR[seg] : AREA_SEGMENT_IDLE[seg]
            }`}
          />
        ))}
      </span>
      <span className="text-[11px] text-right tabular-nums whitespace-nowrap">
        <span className={`font-semibold capitalize ${AREA_TEXT[area.fit]}`}>{area.fit}</span>
        {ease && <span className={MUTED}> {ease}</span>}
      </span>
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
      <div className="pt-3 border-t border-[#E7E2DA] dark:border-zinc-800 flex items-center justify-between gap-2">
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
    <div className="pt-3 border-t border-[#E7E2DA] dark:border-zinc-800 space-y-2" data-testid="fit-feedback">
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
