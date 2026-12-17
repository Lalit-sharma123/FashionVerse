import { useEffect, useRef, useState } from 'react';
import { Activity, Cpu, Loader2, Play, Power, RefreshCw } from 'lucide-react';
import { authFetch } from '../lib/auth.ts';

// ---------------------------------------------------------------------------
// Types (fit_engine/API.md, model registry + monitoring)
// ---------------------------------------------------------------------------

interface ClassMetrics {
  precision: number;
  recall: number;
  f1: number;
  support: number;
}

interface ModelVersion {
  version: string;
  algorithm: string;
  status: string;
  dataSource: string;
  trainSamples: number;
  testSamples: number;
  trainedAt: string | null;
  activatedAt: string | null;
  notes: string;
  metrics: {
    accuracy?: number;
    precisionMacro?: number;
    recallMacro?: number;
    f1Macro?: number;
    perClass?: Record<string, ClassMetrics>;
    confusionMatrix?: { labels: string[]; matrix: number[][] };
    baselineRulesAccuracy?: number;
  };
}

interface ModelsResponse {
  models: ModelVersion[];
  active: string | null;
  training: {
    running: boolean;
    queued?: boolean;
    backend?: 'celery' | 'thread';
    trainThreads?: number;
    lastRunAt: string | null;
    lastResult: string | null;
    recentRuns?: Array<{
      id: number;
      source: string;
      trigger: string;
      status: 'queued' | 'running' | 'succeeded' | 'failed' | 'skipped';
      version: string | null;
      message: string;
      durationMs: number | null;
      peakMemoryMb: number | null;
      createdAt: string;
    }>;
  };
  readiness: { labelledSamples: number; minSamples: number; newSinceLastTraining: number };
}

interface Monitoring {
  days: number;
  predictions: number;
  byEngine: Record<string, number>;
  avgConfidence: number | null;
  lowConfidenceShare: number | null;
  realisedAccuracy: Record<string, { n: number; accuracy: number | null }>;
  drift: Record<string, { trainMean: number; recentMean: number; shift: number }>;
  daily: { date: string; predictions: number; avgConfidence: number }[];
}

const card = 'p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg';
const muted = 'text-[#6E6963] dark:text-zinc-400';

function pct(n: number | null | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '–';
  return `${Math.round(n * 1000) / 10}%`;
}

function fmtDateTime(s: string | null | undefined): string {
  if (!s) return '–';
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? '–' : d.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

const STATUS_STYLE: Record<string, string> = {
  active: 'border-emerald-500 text-emerald-700 dark:text-emerald-400',
  candidate: 'border-violet-400 text-violet-700 dark:text-violet-300',
  retired: 'border-zinc-400 text-zinc-500',
  rejected: 'border-red-400 text-red-600',
};

export function AdminFitModels() {
  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [monitoring, setMonitoring] = useState<Monitoring | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'unavailable' | 'error'>('loading');
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [days, setDays] = useState(30);
  const pollRef = useRef<number | null>(null);

  const load = async (quiet = false) => {
    if (!quiet) setState((s) => (s === 'ready' ? s : 'loading'));
    try {
      const [mRes, monRes] = await Promise.all([authFetch('/api/v1/admin/fit-models'), authFetch(`/api/v1/admin/fit-monitoring?days=${days}`)]);
      if (mRes.status === 503 || monRes.status === 503) {
        setState('unavailable');
        return;
      }
      const m = await mRes.json().catch(() => ({}));
      const mon = await monRes.json().catch(() => ({}));
      if (!mRes.ok) throw new Error(m.error || 'Could not load the fit models.');
      setModels(m as ModelsResponse);
      if (monRes.ok) setMonitoring(mon as Monitoring);
      setSelected((prev) => prev ?? (m as ModelsResponse).active ?? (m as ModelsResponse).models?.[0]?.version ?? null);
      setState('ready');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the fit models.');
      setState('error');
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [days]);

  // While a training run is in progress, refresh every 5 s.
  useEffect(() => {
    if (models?.training?.running || models?.training?.queued) {
      pollRef.current = window.setTimeout(() => void load(true), 5000);
    }
    return () => {
      if (pollRef.current) window.clearTimeout(pollRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [models]);

  const act = async (label: string, url: string, body?: unknown) => {
    setBusy(label);
    setMessage(null);
    try {
      const res = await authFetch(url, { method: 'POST', body: JSON.stringify(body ?? {}) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'The fit engine rejected this request.');
      if (label.startsWith('train')) {
        setMessage(
          data.started
            ? { ok: true, text: 'Training started. This page refreshes while it runs.' }
            : { ok: false, text: data.reason || 'Training did not start.' },
        );
      } else {
        setMessage({ ok: true, text: label === 'deactivate' ? 'Back to measurement-based predictions.' : 'Model activated.' });
      }
      await load(true);
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : 'Request failed.' });
    } finally {
      setBusy('');
    }
  };

  const header = (
    <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
      <Cpu className="w-4 h-4 text-violet-700 dark:text-violet-400" />
      Fit models
    </h4>
  );

  if (state === 'loading' && !models) {
    return (
      <div className={`${card} space-y-2`}>
        {header}
        <p className={`text-xs ${muted} flex items-center gap-2`}>
          <Loader2 className="w-4 h-4 animate-spin" /> Loading…
        </p>
      </div>
    );
  }
  if (state === 'unavailable' || (state === 'error' && !models)) {
    return (
      <div className={`${card} space-y-2`} data-testid="admin-fit-models">
        {header}
        <div className={`text-xs ${state === 'error' ? 'text-red-600' : muted} flex items-center justify-between gap-2`}>
          <span>{state === 'unavailable' ? 'The fit engine is not reachable. Shoppers still get the basic Fit Score.' : error}</span>
          <button type="button" onClick={() => void load()} className="font-semibold text-violet-700 dark:text-violet-400 shrink-0">
            Retry
          </button>
        </div>
      </div>
    );
  }
  if (!models) return null;

  const r = models.readiness;
  const readyPct = r && r.minSamples > 0 ? Math.min(100, Math.round((r.labelledSamples / r.minSamples) * 100)) : 0;
  const sel = models.models.find((m) => m.version === selected) ?? null;
  const cm = sel?.metrics?.confusionMatrix;
  const cmMax = cm ? Math.max(1, ...cm.matrix.flat()) : 1;

  return (
    <div className={`${card} space-y-5 text-xs`} data-testid="admin-fit-models">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {header}
        <button type="button" onClick={() => void load()} className={`inline-flex items-center gap-1 ${muted} hover:text-violet-700`}>
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="p-3 rounded-md border border-[#EFEAE2] dark:border-zinc-800">
          <p className={`uppercase tracking-wide text-[10px] ${muted}`}>Serving</p>
          <p className="text-sm font-semibold mt-0.5">{models.active ? `ML model v${models.active}` : 'Measurement-based rules'}</p>
          {models.active && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => window.confirm('Switch back to measurement-based predictions?') && act('deactivate', '/api/v1/admin/fit-models/deactivate')}
              className="mt-1 inline-flex items-center gap-1 text-red-600 font-semibold disabled:opacity-50"
            >
              <Power className="w-3 h-3" /> Deactivate
            </button>
          )}
        </div>
        <div className="p-3 rounded-md border border-[#EFEAE2] dark:border-zinc-800">
          <p className={`uppercase tracking-wide text-[10px] ${muted}`}>Training data</p>
          <p className="text-sm font-semibold mt-0.5 tabular-nums">
            {r?.labelledSamples ?? 0} / {r?.minSamples ?? 0} labelled samples
          </p>
          <div className="h-1.5 rounded-full bg-[#EFEAE2] dark:bg-zinc-800 overflow-hidden mt-1">
            <div className={`h-full ${readyPct >= 100 ? 'bg-emerald-500' : 'bg-amber-500'}`} style={{ width: `${readyPct}%` }} />
          </div>
          <p className={`mt-1 ${muted}`}>{r?.newSinceLastTraining ?? 0} new since last training</p>
        </div>
        <div className="p-3 rounded-md border border-[#EFEAE2] dark:border-zinc-800 space-y-1.5">
          <p className={`uppercase tracking-wide text-[10px] ${muted}`}>Training</p>
          {models.training?.running || models.training?.queued ? (
            <p className="flex items-center gap-1.5 font-semibold text-violet-700 dark:text-violet-300">
              <Loader2 className="w-3.5 h-3.5 animate-spin" />{' '}
              {models.training.running ? 'Training in progress…' : 'Queued, waiting for a training worker…'}
            </p>
          ) : (
            <p className={muted}>
              Last run {fmtDateTime(models.training?.lastRunAt)}
              {models.training?.lastResult ? `: ${models.training.lastResult}` : ''}
            </p>
          )}
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={Boolean(busy) || models.training?.running || models.training?.queued}
              onClick={() => act('train-production', '/api/v1/admin/fit-models/train', { source: 'production', force: false })}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-violet-700 hover:bg-violet-800 text-white font-medium disabled:opacity-50"
            >
              <Play className="w-3 h-3" /> {busy === 'train-production' ? 'Starting…' : 'Train now'}
            </button>
            <button
              type="button"
              disabled={Boolean(busy) || models.training?.running || models.training?.queued}
              onClick={() => act('train-synthetic', '/api/v1/admin/fit-models/train', { source: 'synthetic', force: true })}
              className="px-2.5 py-1 rounded-md border border-[#D7D0C5] dark:border-zinc-700 font-medium disabled:opacity-50"
              title="Train on generated data to try the pipeline before real feedback exists"
            >
              {busy === 'train-synthetic' ? 'Starting…' : 'Train on synthetic data'}
            </button>
          </div>
          <p className={`text-[10px] ${muted}`}>
            CPU only · {models.training?.trainThreads ?? '–'} training threads ·{' '}
            {models.training?.backend === 'celery' ? 'runs as a background Celery job' : 'runs in a background thread'}
          </p>
          {(models.training?.recentRuns?.length ?? 0) > 0 && (
            <ul className="space-y-0.5 text-[10px]">
              {models.training!.recentRuns!.slice(0, 4).map((run) => (
                <li key={run.id} className="flex flex-wrap gap-x-1.5" title={run.message}>
                  <span
                    className={
                      run.status === 'succeeded'
                        ? 'text-emerald-700 dark:text-emerald-400'
                        : run.status === 'failed'
                          ? 'text-red-600 dark:text-red-400'
                          : muted
                    }
                  >
                    {run.status}
                  </span>
                  <span className={muted}>
                    {run.source} · {run.trigger}
                    {run.version ? ` · ${run.version}` : ''}
                    {run.durationMs != null ? ` · ${(run.durationMs / 1000).toFixed(1)} s` : ''}
                    {run.peakMemoryMb != null ? ` · ${run.peakMemoryMb} MB` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {message && (
        <p className={message.ok ? 'text-emerald-700 dark:text-emerald-400' : 'text-amber-700 dark:text-amber-400'} role="status">
          {message.text}
        </p>
      )}

      <div className="space-y-2">
        <p className="font-semibold">Versions</p>
        {models.models.length === 0 ? (
          <p className={muted}>
            No models trained yet. Predictions use body and garment measurements until enough verified fit feedback exists; you can train on
            synthetic data to try the pipeline.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px]">
              <thead>
                <tr className={`text-left ${muted} border-b border-[#EFEAE2] dark:border-zinc-800`}>
                  <th className="py-1.5 pr-2 font-medium">Version</th>
                  <th className="py-1.5 pr-2 font-medium">Status</th>
                  <th className="py-1.5 pr-2 font-medium">Data</th>
                  <th className="py-1.5 pr-2 font-medium">Accuracy</th>
                  <th className="py-1.5 pr-2 font-medium">Macro P / R / F1</th>
                  <th className="py-1.5 pr-2 font-medium">Rules baseline</th>
                  <th className="py-1.5 pr-2 font-medium">Trained</th>
                  <th className="py-1.5 font-medium" />
                </tr>
              </thead>
              <tbody>
                {models.models.map((m) => (
                  <tr
                    key={m.version}
                    onClick={() => setSelected(m.version)}
                    className={`border-b border-[#EFEAE2] dark:border-zinc-800 cursor-pointer ${
                      m.version === selected ? 'bg-violet-50 dark:bg-violet-950/30' : 'hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                    }`}
                  >
                    <td className="py-1.5 pr-2 font-mono">
                      {m.version}
                      <span className={`block text-[10px] ${muted}`}>{m.algorithm}</span>
                    </td>
                    <td className="py-1.5 pr-2">
                      <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold ${STATUS_STYLE[m.status] ?? ''}`}>{m.status}</span>
                    </td>
                    <td className="py-1.5 pr-2">
                      {m.dataSource}
                      <span className={`block text-[10px] ${muted}`}>
                        {m.trainSamples} train / {m.testSamples} test
                      </span>
                    </td>
                    <td className="py-1.5 pr-2 tabular-nums font-semibold">{pct(m.metrics?.accuracy)}</td>
                    <td className="py-1.5 pr-2 tabular-nums">
                      {pct(m.metrics?.precisionMacro)} / {pct(m.metrics?.recallMacro)} / {pct(m.metrics?.f1Macro)}
                    </td>
                    <td className="py-1.5 pr-2 tabular-nums">{pct(m.metrics?.baselineRulesAccuracy)}</td>
                    <td className="py-1.5 pr-2 whitespace-nowrap">{fmtDateTime(m.trainedAt)}</td>
                    <td className="py-1.5 text-right">
                      {m.status !== 'active' && m.status !== 'rejected' && (
                        <button
                          type="button"
                          disabled={Boolean(busy)}
                          onClick={(e) => {
                            e.stopPropagation();
                            if (window.confirm(`Serve predictions from model ${m.version}?`)) {
                              void act(`activate-${m.version}`, `/api/v1/admin/fit-models/${encodeURIComponent(m.version)}/activate`);
                            }
                          }}
                          className="px-2 py-0.5 rounded border border-violet-500 text-violet-700 dark:text-violet-300 font-semibold disabled:opacity-50"
                        >
                          {busy === `activate-${m.version}` ? '…' : 'Activate'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {sel && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="space-y-2">
            <p className="font-semibold">Confusion matrix · {sel.version}</p>
            {cm && cm.labels?.length ? (
              <div className="inline-block">
                <div className="grid gap-0.5" style={{ gridTemplateColumns: `auto repeat(${cm.labels.length}, minmax(3rem, 1fr))` }}>
                  <div className={`text-[10px] ${muted} pr-1 self-end`}>actual ↓ / predicted →</div>
                  {cm.labels.map((l) => (
                    <div key={`h-${l}`} className={`text-[10px] ${muted} text-center capitalize`}>
                      {l}
                    </div>
                  ))}
                  {cm.matrix.map((row, i) => (
                    <div key={`r-${i}`} className="contents">
                      <div className="text-[11px] capitalize pr-2 self-center">{cm.labels[i]}</div>
                      {row.map((v, j) => {
                        const alpha = v / cmMax;
                        return (
                          <div
                            key={j}
                            className={`h-10 rounded flex items-center justify-center tabular-nums font-semibold ${
                              alpha > 0.5 ? 'text-white' : 'text-[#141312] dark:text-white'
                            }`}
                            style={{ backgroundColor: i === j ? `rgba(16,185,129,${0.12 + alpha * 0.8})` : `rgba(245,158,11,${0.08 + alpha * 0.8})` }}
                            title={`Actual ${cm.labels[i]}, predicted ${cm.labels[j]}: ${v}`}
                          >
                            {v}
                          </div>
                        );
                      })}
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <p className={muted}>No confusion matrix recorded.</p>
            )}
          </div>
          <div className="space-y-2">
            <p className="font-semibold">Per class</p>
            {sel.metrics?.perClass ? (
              <table className="w-full">
                <thead>
                  <tr className={`text-left ${muted}`}>
                    <th className="py-1 font-medium">Class</th>
                    <th className="py-1 font-medium">Precision</th>
                    <th className="py-1 font-medium">Recall</th>
                    <th className="py-1 font-medium">F1</th>
                    <th className="py-1 font-medium">Support</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(sel.metrics.perClass).map(([cls, v]) => (
                    <tr key={cls} className="tabular-nums">
                      <td className="py-0.5 capitalize">{cls}</td>
                      <td>{pct(v.precision)}</td>
                      <td>{pct(v.recall)}</td>
                      <td>{pct(v.f1)}</td>
                      <td>{v.support}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className={muted}>No per-class metrics.</p>
            )}
            {sel.notes && <p className={muted}>{sel.notes}</p>}
          </div>
        </div>
      )}

      <div className="space-y-2 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800">
        <div className="flex items-center justify-between gap-2">
          <p className="font-semibold flex items-center gap-1.5">
            <Activity className="w-3.5 h-3.5" /> Monitoring
          </p>
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="px-2 py-1 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            aria-label="Monitoring period"
          >
            <option value={7}>7 days</option>
            <option value={30}>30 days</option>
            <option value={90}>90 days</option>
          </select>
        </div>
        {!monitoring ? (
          <p className={muted}>No monitoring data.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <Stat label="Predictions" value={String(monitoring.predictions ?? 0)} sub={Object.entries(monitoring.byEngine || {}).map(([k, v]) => `${k} ${v}`).join(' · ') || '–'} />
              <Stat label="Avg confidence" value={pct(monitoring.avgConfidence)} sub={`${pct(monitoring.lowConfidenceShare)} low-confidence`} />
              {(['rules', 'ml'] as const).map((eng) => {
                const ra = monitoring.realisedAccuracy?.[eng];
                return (
                  <Stat
                    key={eng}
                    label={`Realised accuracy (${eng === 'ml' ? 'ML' : 'rules'})`}
                    value={ra && ra.n > 0 ? pct(ra.accuracy) : '–'}
                    sub={`${ra?.n ?? 0} fit reports`}
                  />
                );
              })}
            </div>
            {Object.keys(monitoring.drift || {}).length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead>
                    <tr className={`text-left ${muted}`}>
                      <th className="py-1 font-medium">Feature drift</th>
                      <th className="py-1 font-medium">Training mean</th>
                      <th className="py-1 font-medium">Recent mean</th>
                      <th className="py-1 font-medium">Shift</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(monitoring.drift).map(([k, d]) => (
                      <tr key={k} className="tabular-nums">
                        <td className="py-0.5 font-mono">{k}</td>
                        <td>{d.trainMean}</td>
                        <td>{d.recentMean}</td>
                        <td className={typeof d.shift !== 'number' ? '' : Math.abs(d.shift) >= 0.5 ? 'text-red-600 font-semibold' : Math.abs(d.shift) >= 0.2 ? 'text-amber-700 dark:text-amber-400' : ''}>
                          {typeof d.shift === 'number' ? d.shift.toFixed(2) : '–'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className={`text-[10px] ${muted}`}>Shift compares recent shoppers’ measurements with the training data; a large shift suggests retraining.</p>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="p-3 rounded-md border border-[#EFEAE2] dark:border-zinc-800">
      <p className={`uppercase tracking-wide text-[10px] ${muted}`}>{label}</p>
      <p className="font-mono text-lg font-semibold tabular-nums">{value}</p>
      <p className={`text-[10px] ${muted} truncate`}>{sub}</p>
    </div>
  );
}
