import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Loader2, Pencil, Ruler, X } from 'lucide-react';
import { MEASUREMENT_LIMITS, rangeError, type MeasurementKey } from '../lib/fitPlausibility.ts';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { UserProfile } from '../types/fashionverse.ts';

type FitVerdict = 'runs_small' | 'true_to_size' | 'runs_large';
type FitPreference = 'slim' | 'regular' | 'relaxed';

export interface ProductFit {
  recommendedSize: string | null;
  confidence: number;
  basis: 'measurements' | 'usual_size' | 'reviews_only' | 'none';
  reviewSummary: {
    total: number;
    runsSmall: number;
    trueToSize: number;
    runsLarge: number;
    verdict: FitVerdict | null;
    text: string;
  };
  advice: string;
  needsProfile: boolean;
  hasProfile?: boolean;
  availableSizes: string[];
  garmentType?: 'top' | 'dress' | 'bottom' | 'none';
  chartSource?: 'brand' | 'standard' | null;
}

const LETTER_SIZES = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', 'XXXL'];
const WAIST_SIZES = Array.from({ length: 21 }, (_, i) => String(24 + i));

const BASIS_LABEL: Record<ProductFit['basis'], string> = {
  measurements: 'Based on your measurements',
  usual_size: 'Based on your usual size',
  reviews_only: 'Based on reviews',
  none: '',
};

function meterColor(confidence: number): string {
  if (confidence >= 75) return 'bg-emerald-500';
  if (confidence >= 50) return 'bg-violet-600';
  return 'bg-amber-500';
}

interface FitScoreCardProps {
  productId: number;
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  /** Change this number to refetch (e.g. after a review with fit feedback is posted). */
  refreshKey?: number;
  /** Called after the shopper saves their fit profile from this card. */
  onProfileSaved?: () => void;
}

export function FitScoreCard({ productId, currentUser, onRequireSignIn, refreshKey = 0, onProfileSaved }: FitScoreCardProps) {
  const [fit, setFit] = useState<ProductFit | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [dialogOpen, setDialogOpen] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);
  const userId = currentUser?.id ?? null;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    optionalAuthFetch(`/api/v1/products/${productId}/fit`)
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'Could not load size advice.');
        if (!cancelled) setFit(data as ProductFit);
      })
      .catch((err) => {
        if (!cancelled) {
          setFit(null);
          setError(err instanceof Error ? err.message : 'Could not load size advice.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [productId, userId, refreshKey, reloadTick]);

  const openProfile = () => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setDialogOpen(true);
  };

  const shell =
    'rounded-xl border border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-neutral-950 p-3.5 text-sm';

  if (loading && !fit) {
    return (
      <div className={`${shell} flex items-center gap-2 text-neutral-500`} aria-busy="true">
        <Loader2 className="w-4 h-4 animate-spin" />
        <span className="text-xs">Finding your size…</span>
      </div>
    );
  }

  if (error || !fit) {
    return (
      <div className={`${shell} flex items-center justify-between gap-3`}>
        <p className="text-xs text-red-600" role="alert">{error || 'Size advice is unavailable.'}</p>
        <button
          type="button"
          onClick={() => setReloadTick((n) => n + 1)}
          className="text-xs font-semibold text-violet-600 hover:text-violet-700 shrink-0"
        >
          Retry
        </button>
      </div>
    );
  }

  // Bags, accessories and the like: no size advice to give.
  if (fit.garmentType === 'none' || (fit.basis === 'none' && !fit.needsProfile)) {
    return (
      <div className={`${shell} flex items-center gap-2 text-neutral-600 dark:text-neutral-400`}>
        <Ruler className="w-4 h-4 shrink-0" />
        <span className="text-xs">{fit.advice}</span>
      </div>
    );
  }

  const summary = fit.reviewSummary;
  const dialog = (
    <FitProfileDialog
      open={dialogOpen}
      onClose={() => setDialogOpen(false)}
      onSaved={() => {
        setReloadTick((n) => n + 1);
        onProfileSaved?.();
      }}
    />
  );

  if (fit.needsProfile || !fit.recommendedSize) {
    return (
      <div className={`${shell} space-y-2.5`}>
        <div className="flex items-start gap-2.5">
          <span className="w-8 h-8 shrink-0 rounded-full bg-violet-600/10 text-violet-600 dark:text-violet-400 flex items-center justify-center">
            <Ruler className="w-4 h-4" />
          </span>
          <div className="min-w-0">
            <p className="font-semibold">Find your size</p>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              {fit.hasProfile
                ? fit.advice
                : 'Add your measurements once and we will match you to every product’s size chart.'}
            </p>
          </div>
        </div>
        {summary.total > 0 && (
          <p className="text-xs text-neutral-600 dark:text-neutral-300">{summary.text}</p>
        )}
        <button
          type="button"
          onClick={openProfile}
          className="w-full px-3 py-2 text-xs font-semibold rounded-lg bg-violet-600 hover:bg-violet-700 text-white"
        >
          {currentUser ? (fit.hasProfile ? 'Complete your fit profile' : 'Add your measurements') : 'Sign in to find your size'}
        </button>
        {dialog}
      </div>
    );
  }

  const confidence = Math.max(0, Math.min(100, Math.round(fit.confidence)));
  return (
    <div className={`${shell} space-y-2.5`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] uppercase tracking-wide text-neutral-500 dark:text-neutral-400">Fit Score</p>
          <p className="text-base font-semibold">
            Your size: <span className="text-violet-600 dark:text-violet-400">{fit.recommendedSize}</span>
          </p>
        </div>
        <button
          type="button"
          onClick={openProfile}
          className="inline-flex items-center gap-1 text-xs font-medium text-neutral-500 hover:text-violet-600 dark:text-neutral-400 shrink-0"
          aria-label="Edit your fit profile"
        >
          <Pencil className="w-3.5 h-3.5" />
          Edit
        </button>
      </div>
      <div>
        <div className="flex items-center justify-between text-xs mb-1">
          <span className="font-semibold tabular-nums">{confidence}% match</span>
          <span className="text-neutral-500 dark:text-neutral-400 truncate ml-2">{BASIS_LABEL[fit.basis]}</span>
        </div>
        <div
          className="h-1.5 rounded-full bg-neutral-200 dark:bg-neutral-800 overflow-hidden"
          role="meter"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={confidence}
          aria-label="Fit confidence"
        >
          <div className={`h-full rounded-full ${meterColor(confidence)}`} style={{ width: `${confidence}%` }} />
        </div>
      </div>
      <p className="text-xs text-neutral-600 dark:text-neutral-300">{summary.text}</p>
      <p className="text-xs text-neutral-500 dark:text-neutral-400">{fit.advice}</p>
      {dialog}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Fit profile dialog
// ---------------------------------------------------------------------------

interface FitProfileForm {
  heightCm: string;
  weightKg: string;
  chestCm: string;
  waistCm: string;
  hipCm: string;
  shoulderCm: string;
  inseamCm: string;
  sleeveCm: string;
  usualTopSize: string;
  usualBottomSize: string;
  fitPreference: FitPreference;
}

const EMPTY_FORM: FitProfileForm = {
  heightCm: '',
  weightKg: '',
  chestCm: '',
  waistCm: '',
  hipCm: '',
  shoulderCm: '',
  inseamCm: '',
  sleeveCm: '',
  usualTopSize: '',
  usualBottomSize: '',
  fitPreference: 'regular',
};

const NUMBER_FIELDS: { key: keyof FitProfileForm; label: string; unit: string; min: number; max: number; hint: string }[] = [
  { key: 'heightCm', label: 'Height', unit: 'cm', ...limits('heightCm'), hint: '' },
  { key: 'weightKg', label: 'Weight', unit: 'kg', ...limits('weightKg'), hint: '' },
  { key: 'chestCm', label: 'Chest / bust', unit: 'cm', ...limits('chestCm'), hint: 'Fullest part, tape level' },
  { key: 'waistCm', label: 'Waist', unit: 'cm', ...limits('waistCm'), hint: 'Where your trousers sit' },
  { key: 'hipCm', label: 'Hips', unit: 'cm', ...limits('hipCm'), hint: 'Widest part' },
  { key: 'shoulderCm', label: 'Shoulders', unit: 'cm', ...limits('shoulderCm'), hint: 'Across the back, shoulder tip to tip' },
  { key: 'inseamCm', label: 'Inseam', unit: 'cm', ...limits('inseamCm'), hint: 'Crotch to ankle, inside of the leg' },
  { key: 'sleeveCm', label: 'Sleeve', unit: 'cm', ...limits('sleeveCm'), hint: 'Shoulder tip to wrist, arm relaxed' },
];

function limits(key: MeasurementKey) {
  return { min: MEASUREMENT_LIMITS[key].min, max: MEASUREMENT_LIMITS[key].max };
}

const PREFERENCES: { value: FitPreference; label: string }[] = [
  { value: 'slim', label: 'Slim' },
  { value: 'regular', label: 'Regular' },
  { value: 'relaxed', label: 'Relaxed' },
];

interface FitProfileDialogProps {
  open: boolean;
  onClose: () => void;
  onSaved?: () => void;
}

export function FitProfileDialog({ open, onClose, onSaved }: FitProfileDialogProps) {
  const [form, setForm] = useState<FitProfileForm>(EMPTY_FORM);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [needsConfirm, setNeedsConfirm] = useState(false);
  const [mode, setMode] = useState<'measurements' | 'sizes'>('measurements');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const titleId = useId();
  const firstFieldRef = useRef<HTMLInputElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setError('');
    setLoading(true);
    (async () => {
      try {
        const res = await authFetch('/api/v1/me/fit-profile');
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'Could not load your fit profile.');
        if (cancelled) return;
        setWarnings(Array.isArray(data.warnings) ? data.warnings : []);
        setNeedsConfirm(false);
        const p = data.profile;
        if (p) {
          const str = (v: unknown) => (typeof v === 'number' ? String(v) : '');
          setForm({
            heightCm: str(p.heightCm),
            weightKg: str(p.weightKg),
            chestCm: str(p.chestCm),
            waistCm: str(p.waistCm),
            hipCm: str(p.hipCm),
            shoulderCm: str(p.shoulderCm),
            inseamCm: str(p.inseamCm),
            sleeveCm: str(p.sleeveCm),
            usualTopSize: p.usualTopSize || '',
            usualBottomSize: p.usualBottomSize || '',
            fitPreference: (['slim', 'regular', 'relaxed'].includes(p.fitPreference) ? p.fitPreference : 'regular') as FitPreference,
          });
          const hasMeasurements = Boolean(p.chestCm || p.waistCm || p.hipCm || p.shoulderCm || p.inseamCm || p.sleeveCm);
          setMode(!hasMeasurements && (p.usualTopSize || p.usualBottomSize) ? 'sizes' : 'measurements');
        } else {
          setForm(EMPTY_FORM);
          setMode('measurements');
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Could not load your fit profile.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open]);

  // Esc closes this dialog only (capture phase, so a parent modal's Esc handler does not also fire).
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onCloseRef.current();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open]);

  useEffect(() => {
    if (open && !loading) firstFieldRef.current?.focus();
  }, [open, loading, mode]);

  if (!open) return null;

  const set = <K extends keyof FitProfileForm>(key: K, value: FitProfileForm[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setNeedsConfirm(false); // "save anyway" only confirms the numbers that were checked
  };

  const handleSubmit = async (e: React.FormEvent | null, confirmUnusual?: boolean) => {
    e?.preventDefault();
    setError('');
    if (!confirmUnusual) setNeedsConfirm(false);
    for (const field of NUMBER_FIELDS) {
      const raw = form[field.key].trim();
      if (!raw) continue;
      const problem = rangeError(field.key as MeasurementKey, Number(raw));
      if (problem) {
        setError(problem);
        return;
      }
    }
    const hasAny =
      form.chestCm.trim() ||
      form.waistCm.trim() ||
      form.hipCm.trim() ||
      form.shoulderCm.trim() ||
      form.inseamCm.trim() ||
      form.sleeveCm.trim() ||
      form.usualTopSize ||
      form.usualBottomSize;
    if (!hasAny) {
      setError(
        mode === 'sizes'
          ? 'Pick at least your usual top or bottom size.'
          : 'Add your chest, waist or hips, or pick your usual sizes instead.',
      );
      return;
    }
    setSaving(true);
    try {
      const num = (v: string) => (v.trim() ? Number(v) : null);
      const res = await authFetch('/api/v1/me/fit-profile', {
        method: 'PUT',
        body: JSON.stringify({
          heightCm: num(form.heightCm),
          weightKg: num(form.weightKg),
          chestCm: num(form.chestCm),
          waistCm: num(form.waistCm),
          hipCm: num(form.hipCm),
          shoulderCm: num(form.shoulderCm),
          inseamCm: num(form.inseamCm),
          sleeveCm: num(form.sleeveCm),
          usualTopSize: form.usualTopSize,
          usualBottomSize: form.usualBottomSize,
          fitPreference: form.fitPreference,
          confirmUnusual: confirmUnusual === true,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 422 && data.code === 'check_measurements' && Array.isArray(data.warnings)) {
        setWarnings(data.warnings);
        setNeedsConfirm(true);
        return;
      }
      if (!res.ok) throw new Error(data.error || 'Could not save your fit profile.');
      onSaved?.();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your fit profile.');
    } finally {
      setSaving(false);
    }
  };

  const inputCls =
    'w-full pl-3 pr-10 py-2 text-sm rounded-lg [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 focus:outline-none focus:ring-2 focus:ring-violet-600/40';
  const selectCls =
    'w-full px-3 py-2 text-sm rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 focus:outline-none focus:ring-2 focus:ring-violet-600/40';

  const sizeSelects = (
    <div className="grid grid-cols-2 gap-3">
      <label className="space-y-1">
        <span className="text-xs font-medium">Usual top size</span>
        <select value={form.usualTopSize} onChange={(e) => set('usualTopSize', e.target.value)} className={selectCls}>
          <option value="">Not sure</option>
          {LETTER_SIZES.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </label>
      <label className="space-y-1">
        <span className="text-xs font-medium">Usual bottom size</span>
        <select value={form.usualBottomSize} onChange={(e) => set('usualBottomSize', e.target.value)} className={selectCls}>
          <option value="">Not sure</option>
          <optgroup label="Letter sizes">
            {LETTER_SIZES.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </optgroup>
          <optgroup label="Waist (inches)">
            {WAIST_SIZES.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </optgroup>
        </select>
      </label>
    </div>
  );

  return createPortal(
    <div
      className="fixed inset-0 z-[60] bg-black/60 flex items-end sm:items-center justify-center sm:p-4"
      onClick={(e) => {
        e.stopPropagation();
        onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
        className="w-full sm:max-w-md bg-white dark:bg-black text-neutral-900 dark:text-neutral-100 border border-neutral-200 dark:border-neutral-800 rounded-t-2xl sm:rounded-xl max-h-[92dvh] flex flex-col"
      >
        <div className="flex items-center justify-between px-5 h-14 shrink-0 border-b border-neutral-200 dark:border-neutral-800">
          <h2 id={titleId} className="text-base font-semibold">Your fit profile</h2>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-full hover:bg-neutral-100 dark:hover:bg-neutral-900"
            aria-label="Close"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {loading ? (
          <div className="flex justify-center py-16">
            <Loader2 className="w-5 h-5 animate-spin text-neutral-400" />
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto px-5 py-4 space-y-4" noValidate>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              We use this to match you to each product’s size chart. Only you can see it.
            </p>

            {mode === 'measurements' ? (
              <>
                <div className="grid grid-cols-2 gap-3">
                  {NUMBER_FIELDS.map((field, i) => (
                    <label key={field.key} className="space-y-1">
                      <span className="text-xs font-medium">{field.label}</span>
                      <span className="relative block">
                        <input
                          ref={i === 0 ? firstFieldRef : undefined}
                          type="number"
                          inputMode="numeric"
                          min={field.min}
                          max={field.max}
                          value={form[field.key]}
                          onChange={(e) => set(field.key, e.target.value)}
                          placeholder={`${field.min}–${field.max}`}
                          className={inputCls}
                        />
                        <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-neutral-400 pointer-events-none">
                          {field.unit}
                        </span>
                      </span>
                      {field.hint && <span className="block text-[11px] text-neutral-400">{field.hint}</span>}
                    </label>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => setMode('sizes')}
                  className="text-xs font-semibold text-violet-600 hover:text-violet-700 dark:text-violet-400"
                >
                  Not sure? Just pick your usual sizes
                </button>
              </>
            ) : (
              <>
                {sizeSelects}
                <button
                  type="button"
                  onClick={() => setMode('measurements')}
                  className="text-xs font-semibold text-violet-600 hover:text-violet-700 dark:text-violet-400"
                >
                  Add measurements for a sharper match
                </button>
              </>
            )}

            {mode === 'measurements' && (
              <details className="rounded-lg border border-neutral-200 dark:border-neutral-800 px-3 py-2">
                <summary className="text-xs font-medium cursor-pointer select-none">Usual sizes (optional)</summary>
                <div className="pt-3">{sizeSelects}</div>
              </details>
            )}

            <div className="space-y-1.5">
              <span className="text-xs font-medium">How do you like clothes to fit?</span>
              <div className="grid grid-cols-3 gap-1 p-1 rounded-lg bg-neutral-100 dark:bg-neutral-900" role="radiogroup" aria-label="Fit preference">
                {PREFERENCES.map((p) => (
                  <button
                    key={p.value}
                    type="button"
                    role="radio"
                    aria-checked={form.fitPreference === p.value}
                    onClick={() => set('fitPreference', p.value)}
                    className={`py-1.5 text-xs font-semibold rounded-md transition-colors ${
                      form.fitPreference === p.value
                        ? 'bg-white dark:bg-neutral-700 shadow-sm text-violet-700 dark:text-white'
                        : 'text-neutral-500 hover:text-neutral-800 dark:hover:text-neutral-200'
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            {warnings.length > 0 && (
              <div className="rounded-lg border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 p-2.5 text-xs text-amber-900 dark:text-amber-200" role="alert">
                <p className="font-semibold mb-1">Please check your measurements</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  {warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
                <p className="mt-1">Measure in centimetres around the fullest part. Wrong numbers make every size suggestion wrong.</p>
                {needsConfirm && (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleSubmit(null, true)}
                    className="mt-2 px-3 py-1 rounded-md border border-amber-400 dark:border-amber-700 font-semibold hover:bg-amber-100 dark:hover:bg-amber-900/50 disabled:opacity-50"
                  >
                    They're correct, save anyway
                  </button>
                )}
              </div>
            )}

            {error && <p className="text-xs text-red-600" role="alert">{error}</p>}

            <div className="flex gap-2 pt-1 pb-1">
              <button
                type="button"
                onClick={onClose}
                className="flex-1 px-4 py-2 text-sm font-semibold rounded-lg border border-neutral-300 dark:border-neutral-700 hover:bg-neutral-50 dark:hover:bg-neutral-900"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="flex-1 px-4 py-2 text-sm font-semibold rounded-lg bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white"
              >
                {saving ? 'Saving…' : 'Save'}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>,
    document.body,
  );
}
