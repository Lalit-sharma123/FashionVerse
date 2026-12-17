import { Fragment, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ChevronDown, ChevronRight, ClipboardList, Loader2, Ruler, Save, Upload } from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import type { BrandItem, Product } from '../types/fashionverse.ts';

// ---------------------------------------------------------------------------
// Types (fit_engine/API.md, GET /v1/brands/{id}/insights)
// ---------------------------------------------------------------------------

interface InsightSummary {
  orders: number;
  returns: number;
  sizeReturns: number;
  sizeReturnRate: number;
  feedbackCount: number;
  verifiedFeedback: number;
  perfectFitRate: number | null;
  predictionsServed: number;
}

interface ProductInsight {
  productId: number;
  name: string;
  category: string;
  orders: number;
  returns: number;
  sizeReturns: number;
  sizeReturnRate: number;
  returnReasons: Record<string, number>;
  feedback: { total: number; tight: number; perfect: number; loose: number };
  problemAreas: { area: string; tight: number; loose: number; total: number }[];
  sizes: { size: string; orders: number; returns: number; tight: number; perfect: number; loose: number }[];
  verdict: string | null;
  insight: string;
  hasSizeChart: boolean;
  hasFitSpec: boolean;
}

interface Insights {
  brandId: number;
  days: number;
  summary: InsightSummary;
  products: ProductInsight[];
  insights: string[];
}

interface OrderRow {
  ref: string;
  productId: number;
  productName: string;
  size: string;
  status: string;
  returnReason: string;
  createdAt: string;
  confirmedAt: string | null;
  shopper: string;
}

const RETURN_REASONS = ['too_small', 'too_large', 'fit_issue', 'quality', 'not_as_described', 'changed_mind', 'other'];
const ORDER_STATUSES = ['purchased', 'returned', 'exchanged', 'cancelled'];
const REASON_LABEL: Record<string, string> = {
  too_small: 'Too small',
  too_large: 'Too large',
  fit_issue: 'Fit issue',
  quality: 'Quality',
  not_as_described: 'Not as described',
  changed_mind: 'Changed mind',
  other: 'Other',
};
const AREA_LABEL: Record<string, string> = {
  chest: 'Chest',
  waist: 'Waist',
  hip: 'Hip',
  shoulder: 'Shoulder',
  sleeve: 'Sleeve',
  inseam: 'Inseam',
  length: 'Length',
};
const REF_RE = /^[a-z0-9]{12,40}$/;

const card = 'p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg';
const inputCls = 'px-2.5 py-1.5 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent';
const muted = 'text-[#6E6963] dark:text-zinc-400';

function pct(n: number | null | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '–';
  return `${Math.round(n * 1000) / 10}%`;
}

function fmtDate(s: string | null | undefined): string {
  if (!s) return '–';
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? '–' : d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

interface BrandFitDashboardProps {
  /** Brands the signed-in user may manage (owner, or every brand for admins). */
  brands: BrandItem[];
  /** Catalog products; filtered to the selected brand here. */
  products: Product[];
}

export function BrandFitDashboard({ brands, products }: BrandFitDashboardProps) {
  const [brandId, setBrandId] = useState<number>(brands[0]?.id ?? 0);
  const [days, setDays] = useState(90);
  const [insights, setInsights] = useState<Insights | null>(null);
  const [insightsState, setInsightsState] = useState<'loading' | 'ready' | 'unavailable' | 'error'>('loading');
  const [insightsError, setInsightsError] = useState('');
  const [expanded, setExpanded] = useState<number | null>(null);
  const [editProductId, setEditProductId] = useState<number>(0);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!brands.some((b) => b.id === brandId)) setBrandId(brands[0]?.id ?? 0);
  }, [brands, brandId]);

  const brandProducts = useMemo(() => products.filter((p) => p.brandId === brandId), [products, brandId]);

  useEffect(() => {
    if (!brandId) return;
    let cancelled = false;
    setInsightsState('loading');
    authFetch(`/api/v1/brands/${brandId}/fit-insights?days=${days}`)
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (cancelled) return;
        if (res.status === 503) {
          setInsightsState('unavailable');
          return;
        }
        if (!res.ok) {
          setInsightsError(data.error || 'Could not load sizing insights.');
          setInsightsState('error');
          return;
        }
        setInsights(data as Insights);
        setInsightsState('ready');
      })
      .catch(() => {
        if (!cancelled) setInsightsState('unavailable');
      });
    return () => {
      cancelled = true;
    };
  }, [brandId, days, reloadKey]);

  useEffect(() => {
    setEditProductId((id) => (brandProducts.some((p) => p.id === id) ? id : brandProducts[0]?.id ?? 0));
  }, [brandProducts]);

  if (brands.length === 0) return null;
  const summary = insights?.summary;

  return (
    <div className="space-y-6" data-testid="brand-fit-dashboard">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div>
          <h3 className="font-editorial text-2xl font-semibold flex items-center gap-2">
            <Ruler className="w-4 h-4" />
            Fit &amp; sizing
          </h3>
          <p className={`text-xs ${muted}`}>Size-related returns, how shoppers say your products fit, and where to adjust your size charts.</p>
        </div>
        <div className="flex items-center gap-2">
          {brands.length > 1 && (
            <select value={brandId} onChange={(e) => setBrandId(Number(e.target.value))} className={inputCls} aria-label="Brand">
              {brands.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          )}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} className={inputCls} aria-label="Period">
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
            <option value={365}>Last 12 months</option>
          </select>
        </div>
      </div>

      {/* KPIs + per-product insights (engine) */}
      {insightsState === 'loading' && !insights && (
        <div className={`${card} flex items-center gap-2 text-xs ${muted}`}>
          <Loader2 className="w-4 h-4 animate-spin" /> Loading sizing insights…
        </div>
      )}
      {insightsState === 'unavailable' && (
        <div className={`${card} text-xs ${muted} flex items-center justify-between gap-3`}>
          <span>Sizing insights are temporarily unavailable. Size charts, fit details and order reports below still work.</span>
          <button type="button" onClick={() => setReloadKey((n) => n + 1)} className="font-semibold text-violet-700 dark:text-violet-400 shrink-0">
            Retry
          </button>
        </div>
      )}
      {insightsState === 'error' && <div className={`${card} text-xs text-red-600`}>{insightsError}</div>}

      {insights && insightsState !== 'unavailable' && summary && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              { label: 'Orders reported', val: String(summary.orders), sub: `${summary.returns} returns` },
              { label: 'Size-related return rate', val: pct(summary.sizeReturnRate), sub: `${summary.sizeReturns} size returns` },
              { label: 'Perfect-fit rate', val: pct(summary.perfectFitRate), sub: `${summary.feedbackCount} fit reports` },
              { label: 'Verified feedback', val: String(summary.verifiedFeedback), sub: `${summary.predictionsServed} size predictions` },
            ].map((k) => (
              <div key={k.label} className={`${card} !p-4`}>
                <p className={`text-[11px] uppercase tracking-wide ${muted}`}>{k.label}</p>
                <p className="font-mono text-2xl font-semibold tabular-nums mt-1">{k.val}</p>
                <p className={`text-[11px] ${muted}`}>{k.sub}</p>
              </div>
            ))}
          </div>

          {insights.insights?.length > 0 && (
            <ul className={`${card} !p-4 space-y-1.5 text-xs`}>
              {insights.insights.map((line, i) => (
                <li key={i} className="flex gap-2">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-500 shrink-0 mt-0.5" />
                  {line}
                </li>
              ))}
            </ul>
          )}

          <div className={`${card} space-y-3`}>
            <h4 className="font-editorial text-xl font-semibold">Products</h4>
            {insights.products.length === 0 ? (
              <EmptyExplainer />
            ) : (
              <div className="overflow-x-auto -mx-5 px-5">
                <table className="w-full text-xs min-w-[720px]">
                  <thead>
                    <tr className={`text-left ${muted} border-b border-[#EFEAE2] dark:border-zinc-800`}>
                      <th className="py-2 pr-2 font-medium">Product</th>
                      <th className="py-2 pr-2 font-medium">Orders</th>
                      <th className="py-2 pr-2 font-medium">Returns by reason</th>
                      <th className="py-2 pr-2 font-medium">Fit reports</th>
                      <th className="py-2 pr-2 font-medium">Top problem</th>
                      <th className="py-2 font-medium">Insight</th>
                    </tr>
                  </thead>
                  <tbody>
                    {insights.products.map((p) => {
                      const open = expanded === p.productId;
                      const top = p.problemAreas?.[0];
                      return (
                        <Fragment key={p.productId}>
                          <tr className="border-b border-[#EFEAE2] dark:border-zinc-800 align-top">
                            <td className="py-2 pr-2">
                              <button
                                type="button"
                                onClick={() => setExpanded(open ? null : p.productId)}
                                className="flex items-start gap-1 text-left font-semibold hover:text-violet-700"
                                aria-expanded={open}
                              >
                                {open ? <ChevronDown className="w-3.5 h-3.5 mt-0.5 shrink-0" /> : <ChevronRight className="w-3.5 h-3.5 mt-0.5 shrink-0" />}
                                {p.name}
                              </button>
                              <div className="flex flex-wrap gap-1 mt-1 pl-4">
                                {!p.hasSizeChart && <Flag text="No size chart" />}
                                {!p.hasFitSpec && <Flag text="No fit details" />}
                              </div>
                            </td>
                            <td className="py-2 pr-2 tabular-nums">
                              {p.orders}
                              <span className={`block text-[11px] ${muted}`}>{pct(p.sizeReturnRate)} size returns</span>
                            </td>
                            <td className="py-2 pr-2">
                              {Object.keys(p.returnReasons || {}).length === 0 ? (
                                <span className={muted}>None</span>
                              ) : (
                                <div className="flex flex-wrap gap-1">
                                  {Object.entries(p.returnReasons).map(([r, n]) => (
                                    <span key={r} className="px-1.5 py-0.5 rounded bg-[#EFEAE2] dark:bg-zinc-800 whitespace-nowrap">
                                      {REASON_LABEL[r] ?? r} {n}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </td>
                            <td className="py-2 pr-2 w-36">
                              <FitSplit tight={p.feedback.tight} perfect={p.feedback.perfect} loose={p.feedback.loose} />
                            </td>
                            <td className="py-2 pr-2">
                              {top ? (
                                <span>
                                  {AREA_LABEL[top.area] ?? top.area}
                                  <span className={`block text-[11px] ${muted}`}>
                                    {top.tight >= top.loose ? `${top.tight} tight` : `${top.loose} loose`} of {top.total}
                                  </span>
                                </span>
                              ) : (
                                <span className={muted}>–</span>
                              )}
                            </td>
                            <td className="py-2 max-w-xs">
                              <p>{p.insight || <span className={muted}>Not enough data yet.</span>}</p>
                              <button
                                type="button"
                                onClick={() => {
                                  setEditProductId(p.productId);
                                  document.getElementById('fit-chart-editor')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                                }}
                                className="mt-1 font-semibold text-violet-700 dark:text-violet-400"
                              >
                                Edit size chart
                              </button>
                            </td>
                          </tr>
                          {open && (
                            <tr className="border-b border-[#EFEAE2] dark:border-zinc-800">
                              <td colSpan={6} className="py-2 pl-5">
                                {p.sizes?.length ? (
                                  <table className="text-[11px] w-full max-w-lg">
                                    <thead>
                                      <tr className={`text-left ${muted}`}>
                                        <th className="py-1 font-medium">Size</th>
                                        <th className="py-1 font-medium">Orders</th>
                                        <th className="py-1 font-medium">Returns</th>
                                        <th className="py-1 font-medium">Tight</th>
                                        <th className="py-1 font-medium">Perfect</th>
                                        <th className="py-1 font-medium">Loose</th>
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {p.sizes.map((s) => (
                                        <tr key={s.size} className="tabular-nums">
                                          <td className="py-0.5 font-semibold">{s.size}</td>
                                          <td>{s.orders}</td>
                                          <td>{s.returns}</td>
                                          <td className="text-amber-700 dark:text-amber-400">{s.tight}</td>
                                          <td className="text-emerald-700 dark:text-emerald-400">{s.perfect}</td>
                                          <td className="text-sky-700 dark:text-sky-400">{s.loose}</td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                ) : (
                                  <p className={`text-[11px] ${muted}`}>No per-size data yet.</p>
                                )}
                                {p.problemAreas?.length > 1 && (
                                  <p className={`text-[11px] mt-1 ${muted}`}>
                                    Problem areas:{' '}
                                    {p.problemAreas
                                      .map((a) => `${AREA_LABEL[a.area] ?? a.area} (${a.tight} tight, ${a.loose} loose of ${a.total})`)
                                      .join('; ')}
                                  </p>
                                )}
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div id="fit-chart-editor" className={`${card} space-y-3 scroll-mt-4`}>
          <h4 className="font-editorial text-xl font-semibold">Size chart &amp; fit details</h4>
          {brandProducts.length === 0 ? (
            <p className={`text-xs ${muted}`}>Add a catalog product first; its size chart and fabric details are edited here.</p>
          ) : (
            <>
              <select
                value={editProductId}
                onChange={(e) => setEditProductId(Number(e.target.value))}
                className={`${inputCls} w-full`}
                aria-label="Product"
              >
                {brandProducts.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} · {p.category}
                  </option>
                ))}
              </select>
              {editProductId > 0 && (
                <SizeChartEditor
                  key={editProductId}
                  product={brandProducts.find((p) => p.id === editProductId)!}
                  onSaved={() => setReloadKey((n) => n + 1)}
                />
              )}
            </>
          )}
        </div>

        <OrdersPanel brandId={brandId} onImported={() => setReloadKey((n) => n + 1)} reloadKey={reloadKey} />
      </div>
    </div>
  );
}

function Flag({ text }: { text: string }) {
  return (
    <span className="px-1.5 py-0.5 rounded text-[10px] font-medium border border-amber-400 text-amber-700 dark:text-amber-400 whitespace-nowrap">
      {text}
    </span>
  );
}

function FitSplit({ tight, perfect, loose }: { tight: number; perfect: number; loose: number }) {
  const total = tight + perfect + loose;
  if (total === 0) return <span className={muted}>No reports</span>;
  const w = (n: number) => `${(n / total) * 100}%`;
  return (
    <div className="space-y-1">
      <div className="flex h-2 rounded-full overflow-hidden bg-[#EFEAE2] dark:bg-zinc-800" title={`${tight} tight, ${perfect} perfect, ${loose} loose`}>
        <div className="bg-amber-500" style={{ width: w(tight) }} />
        <div className="bg-emerald-500" style={{ width: w(perfect) }} />
        <div className="bg-sky-500" style={{ width: w(loose) }} />
      </div>
      <p className={`text-[10px] ${muted} tabular-nums`}>
        {tight} tight · {perfect} perfect · {loose} loose
      </p>
    </div>
  );
}

function EmptyExplainer() {
  return (
    <div className={`text-xs ${muted} space-y-1.5`}>
      <p>No fit data yet. It arrives in two ways:</p>
      <ol className="list-decimal pl-4 space-y-1">
        <li>
          Signed-in shoppers who click <span className="font-semibold">Shop at Merchant</span> reach your store with an{' '}
          <code className="font-mono">fv_ref</code> code in the link. Keep that code with the order.
        </li>
        <li>
          Report which codes became orders, returns or exchanges under <span className="font-semibold">Orders &amp; returns</span>. Shoppers then
          tell us how it fitted, and their feedback counts as a verified purchase.
        </li>
      </ol>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Size chart + fit spec editor
// ---------------------------------------------------------------------------

type ChartGrid = Record<string, Record<string, string>>;

export function SizeChartEditor({ product, onSaved }: { product: Product; onSaved: () => void }) {
  const [loading, setLoading] = useState(true);
  const [areas, setAreas] = useState<string[]>([]);
  const [grid, setGrid] = useState<ChartGrid>({});
  const [hadChart, setHadChart] = useState(false);
  const [standard, setStandard] = useState<Record<string, Record<string, number>>>({});
  const [chartType, setChartType] = useState<'body' | 'garment'>('body');
  const [stretch, setStretch] = useState('low');
  const [fitType, setFitType] = useState('regular');
  const [fabric, setFabric] = useState('');
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const sizes = product.sizes || [];

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const [chartRes, specRes] = await Promise.all([
          authFetch(`/api/v1/products/${product.id}/size-chart`),
          authFetch(`/api/v1/products/${product.id}/fit-spec`),
        ]);
        const chartData = await chartRes.json().catch(() => ({}));
        const specData = await specRes.json().catch(() => ({}));
        if (cancelled) return;
        setAreas(Array.isArray(specData.areas) ? specData.areas : []);
        const chart: Record<string, Record<string, number>> = chartData.chart || {};
        setHadChart(Boolean(chartData.chart));
        setStandard(chartData.standardChart || {});
        const g: ChartGrid = {};
        for (const s of sizes) {
          g[s] = {};
          for (const [k, v] of Object.entries(chart[s] || {})) g[s][k] = String(v);
        }
        setGrid(g);
        const spec = specData.spec;
        setChartType(spec?.chartType === 'garment' ? 'garment' : 'body');
        setStretch(spec?.fabricStretch || 'low');
        setFitType(spec?.fitType || 'regular');
        setFabric(spec?.fabric || '');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [product.id]);

  if (loading) {
    return (
      <div className={`flex items-center gap-2 text-xs ${muted}`}>
        <Loader2 className="w-4 h-4 animate-spin" /> Loading…
      </div>
    );
  }
  if (areas.length === 0 || sizes.length === 0) {
    return <p className={`text-xs ${muted}`}>This product is not sized (for example bags or accessories), so it needs no size chart.</p>;
  }

  const save = async () => {
    setMsg(null);
    const chart: Record<string, Record<string, number>> = {};
    for (const s of sizes) {
      const row: Record<string, number> = {};
      for (const a of areas) {
        const raw = (grid[s]?.[a] ?? '').trim();
        if (!raw) continue;
        const n = Number(raw);
        if (!Number.isFinite(n) || n <= 0) {
          setMsg({ ok: false, text: `${s} ${AREA_LABEL[a] ?? a}: enter a number of cm.` });
          return;
        }
        row[a] = n;
      }
      if (Object.keys(row).length) chart[s] = row;
    }
    setSaving(true);
    try {
      const specRes = await authFetch(`/api/v1/products/${product.id}/fit-spec`, {
        method: 'PUT',
        body: JSON.stringify({ chartType, fabricStretch: stretch, fitType, fabric }),
      });
      const specData = await specRes.json().catch(() => ({}));
      if (!specRes.ok) throw new Error(specData.error || 'Could not save the fit details.');
      if (Object.keys(chart).length) {
        const res = await authFetch(`/api/v1/products/${product.id}/size-chart`, { method: 'PUT', body: JSON.stringify({ chart }) });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'Could not save the size chart.');
        setHadChart(true);
      } else if (hadChart) {
        const res = await authFetch(`/api/v1/products/${product.id}/size-chart`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Could not remove the size chart.');
        setHadChart(false);
      }
      setMsg({ ok: true, text: 'Saved. Shoppers now get predictions from these measurements.' });
      onSaved();
    } catch (err) {
      setMsg({ ok: false, text: err instanceof Error ? err.message : 'Could not save.' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Chart lists</span>
        <div className="inline-flex p-0.5 rounded-md bg-[#EFEAE2] dark:bg-zinc-900" role="radiogroup" aria-label="Chart type">
          {(['body', 'garment'] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="radio"
              aria-checked={chartType === t}
              onClick={() => setChartType(t)}
              className={`px-2.5 py-1 rounded ${chartType === t ? 'bg-white dark:bg-zinc-800 shadow-xs font-semibold' : muted}`}
            >
              {t === 'body' ? 'Body measurements' : 'Garment measurements'}
            </button>
          ))}
        </div>
      </div>
      <p className={`text-[11px] ${muted}`}>
        {chartType === 'body'
          ? 'Body measurements: the body each size is cut for (what most brand charts show).'
          : 'Garment measurements: the finished garment, measured flat and doubled for chest, waist and hip.'}{' '}
        All values in cm; leave blank what you don’t have.
      </p>
      <div className="overflow-x-auto">
        <table className="text-xs">
          <thead>
            <tr className={muted}>
              <th className="py-1 pr-2 text-left font-medium">Size</th>
              {areas.map((a) => (
                <th key={a} className="py-1 px-1 text-left font-medium">
                  {AREA_LABEL[a] ?? a}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sizes.map((s) => (
              <tr key={s}>
                <td className="py-0.5 pr-2 font-semibold">{s}</td>
                {areas.map((a) => (
                  <td key={a} className="py-0.5 px-1">
                    <input
                      type="number"
                      inputMode="decimal"
                      value={grid[s]?.[a] ?? ''}
                      placeholder={standard[s]?.[a] !== undefined && chartType === 'body' ? String(standard[s][a]) : ''}
                      onChange={(e) => setGrid((g) => ({ ...g, [s]: { ...g[s], [a]: e.target.value } }))}
                      className={`${inputCls} w-16 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none`}
                      aria-label={`${s} ${AREA_LABEL[a] ?? a} (cm)`}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <label className="space-y-1">
          <span className="font-medium">Fabric stretch</span>
          <select value={stretch} onChange={(e) => setStretch(e.target.value)} className={`${inputCls} w-full`}>
            <option value="none">None (woven, rigid)</option>
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High (jersey, elastane)</option>
          </select>
        </label>
        <label className="space-y-1">
          <span className="font-medium">Cut</span>
          <select value={fitType} onChange={(e) => setFitType(e.target.value)} className={`${inputCls} w-full`}>
            <option value="slim">Slim</option>
            <option value="regular">Regular</option>
            <option value="relaxed">Relaxed</option>
            <option value="oversized">Oversized</option>
          </select>
        </label>
        <label className="space-y-1">
          <span className="font-medium">Fabric</span>
          <input
            type="text"
            maxLength={120}
            value={fabric}
            onChange={(e) => setFabric(e.target.value)}
            placeholder="e.g. 96% cotton, 4% elastane"
            className={`${inputCls} w-full`}
          />
        </label>
      </div>
      {msg && <p className={msg.ok ? 'text-emerald-700 dark:text-emerald-400' : 'text-red-600'} role={msg.ok ? 'status' : 'alert'}>{msg.text}</p>}
      <button
        type="button"
        onClick={save}
        disabled={saving}
        className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 disabled:opacity-60 text-white rounded-md"
      >
        <Save className="w-3.5 h-3.5" /> {saving ? 'Saving…' : 'Save size chart & fit details'}
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Orders & returns: CSV importer + recent refs
// ---------------------------------------------------------------------------

interface ParsedLine {
  line: number;
  ref: string;
  size: string;
  status: string;
  returnReason: string;
  error: string;
}

function parseOrders(text: string): ParsedLine[] {
  const out: ParsedLine[] = [];
  text.split(/\r?\n/).forEach((raw, i) => {
    const trimmed = raw.trim();
    if (!trimmed) return;
    const cells = trimmed.split(/[,;\t]/).map((c) => c.trim());
    if (i === 0 && cells[0]?.toLowerCase() === 'ref') return; // header
    const [ref = '', size = '', status = '', returnReason = ''] = cells;
    const r = { line: i + 1, ref: ref.toLowerCase(), size: size.toUpperCase(), status: status.toLowerCase(), returnReason: returnReason.toLowerCase(), error: '' };
    if (!REF_RE.test(r.ref)) r.error = 'Reference should be the 12–40 character fv_ref code';
    else if (!ORDER_STATUSES.includes(r.status)) r.error = 'Status must be purchased, returned, exchanged or cancelled';
    else if (r.returnReason && !RETURN_REASONS.includes(r.returnReason)) r.error = `Unknown return reason`;
    else if (r.status === 'returned' && !r.returnReason) r.error = 'Returned orders need a reason';
    out.push(r);
  });
  return out;
}

function OrdersPanel({ brandId, onImported, reloadKey }: { brandId: number; onImported: () => void; reloadKey: number }) {
  const [text, setText] = useState('');
  const [preview, setPreview] = useState<ParsedLine[] | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<{ updated: number; notFound: string[]; invalid: { ref: string; error: string }[] } | null>(null);
  const [error, setError] = useState('');
  const [orders, setOrders] = useState<OrderRow[]>([]);
  const [counts, setCounts] = useState<{ total: number; clicked: number; confirmed: number } | null>(null);
  const [statusFilter, setStatusFilter] = useState('all');
  const [loadingOrders, setLoadingOrders] = useState(true);

  useEffect(() => {
    if (!brandId) return;
    let cancelled = false;
    setLoadingOrders(true);
    authFetch(`/api/v1/brands/${brandId}/fit-orders?status=${statusFilter}&limit=50`)
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (cancelled) return;
        if (res.ok) {
          setOrders(data.orders || []);
          setCounts(data.counts || null);
        }
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setLoadingOrders(false);
      });
    return () => {
      cancelled = true;
    };
  }, [brandId, statusFilter, reloadKey]);

  const submit = async () => {
    if (!preview) return;
    const good = preview.filter((l) => !l.error);
    if (good.length === 0) {
      setError('No valid lines to send.');
      return;
    }
    if (good.length > 500) {
      setError('Send at most 500 lines at a time.');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      const res = await authFetch(`/api/v1/brands/${brandId}/fit-orders`, {
        method: 'POST',
        body: JSON.stringify({ orders: good.map(({ ref, size, status, returnReason }) => ({ ref, size, status, returnReason })) }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not import the orders.');
      setResult(data);
      setPreview(null);
      setText('');
      onImported();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not import the orders.');
    } finally {
      setSubmitting(false);
    }
  };

  const statusColor = (s: string) =>
    s === 'purchased'
      ? 'text-emerald-700 dark:text-emerald-400'
      : s === 'returned'
        ? 'text-amber-700 dark:text-amber-400'
        : s === 'clicked'
          ? muted
          : '';

  return (
    <div className={`${card} space-y-3`}>
      <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
        <ClipboardList className="w-4 h-4" /> Orders &amp; returns
      </h4>
      <p className={`text-xs ${muted}`}>
        Shoppers who click through from FashionVerse arrive with an <code className="font-mono">fv_ref</code> code in the URL. Paste one line per
        order: <code className="font-mono">ref,size,status,returnReason</code>. Status is purchased, returned, exchanged or cancelled; reasons are{' '}
        {RETURN_REASONS.join(', ')}.
      </p>
      <textarea
        rows={4}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setPreview(null);
          setResult(null);
        }}
        placeholder={'ref,size,status,returnReason\nk3x9a1b2c3d4e5f6,M,purchased,\np0q9r8s7t6u5v4w3,L,returned,too_large'}
        className={`${inputCls} w-full font-mono`}
        aria-label="Orders CSV"
      />
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => {
            setResult(null);
            setError('');
            setPreview(parseOrders(text));
          }}
          disabled={!text.trim()}
          className="px-3 py-1.5 text-xs font-medium rounded-md border border-[#D7D0C5] dark:border-zinc-700 disabled:opacity-50"
        >
          Preview
        </button>
        <button
          type="button"
          onClick={submit}
          disabled={!preview || submitting || preview.every((l) => l.error)}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium bg-violet-700 hover:bg-violet-800 disabled:opacity-50 text-white rounded-md"
        >
          <Upload className="w-3.5 h-3.5" />
          {submitting ? 'Sending…' : `Send ${preview ? preview.filter((l) => !l.error).length : ''} orders`.replace('  ', ' ')}
        </button>
      </div>
      {error && <p className="text-xs text-red-600" role="alert">{error}</p>}
      {preview && (
        <div className="max-h-48 overflow-auto border border-[#EFEAE2] dark:border-zinc-800 rounded-md">
          <table className="w-full text-[11px]">
            <tbody>
              {preview.length === 0 && (
                <tr>
                  <td className={`p-2 ${muted}`}>No lines found.</td>
                </tr>
              )}
              {preview.map((l) => (
                <tr key={l.line} className="border-b border-[#EFEAE2] dark:border-zinc-800 last:border-none">
                  <td className={`px-2 py-1 ${muted}`}>{l.line}</td>
                  <td className="px-2 py-1 font-mono break-all">{l.ref || '–'}</td>
                  <td className="px-2 py-1">{l.size}</td>
                  <td className="px-2 py-1">{l.status}</td>
                  <td className="px-2 py-1">{l.returnReason}</td>
                  <td className={`px-2 py-1 ${l.error ? 'text-red-600' : 'text-emerald-700 dark:text-emerald-400'}`}>{l.error || 'OK'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {result && (
        <div className="text-xs space-y-1" role="status" data-testid="fit-orders-result">
          <p className="text-emerald-700 dark:text-emerald-400 font-medium">{result.updated} order{result.updated === 1 ? '' : 's'} updated.</p>
          {result.notFound.length > 0 && (
            <p className="text-amber-700 dark:text-amber-400">
              Not found for your brand ({result.notFound.length}): <span className="font-mono break-all">{result.notFound.join(', ')}</span>
            </p>
          )}
          {result.invalid.length > 0 && (
            <ul className="text-red-600 list-disc pl-4">
              {result.invalid.map((x, i) => (
                <li key={i}>
                  <span className="font-mono">{x.ref || '(blank)'}</span>: {x.error}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-2">
        <div className="flex items-center justify-between gap-2">
          <p className="text-xs font-semibold">
            Recent store visits
            {counts && (
              <span className={`font-normal ${muted}`}>
                {' '}
                · {counts.total} total, {counts.confirmed} reported
              </span>
            )}
          </p>
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className={inputCls} aria-label="Filter by status">
            <option value="all">All</option>
            <option value="clicked">Awaiting report</option>
            {ORDER_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s.charAt(0).toUpperCase() + s.slice(1)}
              </option>
            ))}
          </select>
        </div>
        {loadingOrders ? (
          <div className={`flex items-center gap-2 text-xs ${muted}`}>
            <Loader2 className="w-4 h-4 animate-spin" /> Loading…
          </div>
        ) : orders.length === 0 ? (
          <p className={`text-xs ${muted}`}>
            {statusFilter === 'all'
              ? 'No store visits yet. When signed-in shoppers click Shop at Merchant on your products, their fv_ref codes appear here so you can match them to orders.'
              : 'Nothing with this status.'}
          </p>
        ) : (
          <div className="max-h-72 overflow-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className={`text-left ${muted}`}>
                  <th className="py-1 pr-2 font-medium">Ref</th>
                  <th className="py-1 pr-2 font-medium">Product</th>
                  <th className="py-1 pr-2 font-medium">Size</th>
                  <th className="py-1 pr-2 font-medium">Status</th>
                  <th className="py-1 pr-2 font-medium">Shopper</th>
                  <th className="py-1 font-medium">Date</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.ref} className="border-t border-[#EFEAE2] dark:border-zinc-800 align-top">
                    <td className="py-1 pr-2 font-mono select-all break-all">{o.ref}</td>
                    <td className="py-1 pr-2">{o.productName}</td>
                    <td className="py-1 pr-2">{o.size || '–'}</td>
                    <td className={`py-1 pr-2 ${statusColor(o.status)}`}>
                      {o.status}
                      {o.returnReason && <span className={`block ${muted}`}>{REASON_LABEL[o.returnReason] ?? o.returnReason}</span>}
                    </td>
                    <td className={`py-1 pr-2 font-mono whitespace-nowrap ${muted}`}>{o.shopper}</td>
                    <td className="py-1 whitespace-nowrap">{fmtDate(o.confirmedAt ?? o.createdAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
