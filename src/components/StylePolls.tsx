import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BadgeCheck,
  Check,
  ChevronLeft,
  Crown,
  ImagePlus,
  Loader2,
  MoreHorizontal,
  Plus,
  Search,
  ShoppingBag,
  Trash2,
  X,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import { uploadImage } from '../lib/uploads.ts';
import type { Product, UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

// ---------- types ----------

type Choice = 'a' | 'b';

interface PollProduct {
  id: number;
  name: string;
  brandName: string;
  priceInr: number;
  imageUrl: string;
  merchantUrl: string;
}

interface PollOption {
  label: string;
  imageUrl: string;
  product: PollProduct | null;
}

export interface StylePoll {
  id: number;
  question: string;
  author: { id: number; username: string; displayName: string; avatarUrl: string; isVerified: boolean; role: string };
  options: { a: PollOption; b: PollOption };
  myVote: Choice | null;
  totalVotes: number;
  results: { a: number; b: number; aPct: number; bPct: number } | null;
  isMine: boolean;
  ended: boolean;
  expiresAt: string;
  createdAt: string;
}

// ---------- helpers ----------

const inr = (n: number) => `₹${n.toLocaleString('en-IN')}`;

/** Only open real web links from catalog data (never javascript: or other schemes). */
function safeMerchantUrl(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.href : null;
  } catch {
    return null;
  }
}

function timeLeft(iso: string): string {
  const ms = new Date(iso).getTime() - Date.now();
  if (ms <= 0) return 'Ended';
  const mins = Math.ceil(ms / 60000);
  if (mins < 60) return `${mins}m left`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h left`;
  return `${Math.floor(hours / 24)}d left`;
}

const votesLabel = (n: number) => `${n.toLocaleString('en-IN')} ${n === 1 ? 'vote' : 'votes'}`;

function trackClick(productId: number) {
  void fetch(`/api/v1/products/${productId}/click`, { method: 'POST', keepalive: true }).catch(() => undefined);
}

async function readError(res: Response, fallback: string): Promise<string> {
  const data = await res.json().catch(() => ({}));
  return (data as { error?: string }).error || fallback;
}

// ---------- strip ----------

interface StylePollsStripProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
}

export function StylePollsStrip({ currentUser, onRequireSignIn, onSelectUsername }: StylePollsStripProps) {
  const [polls, setPolls] = useState<StylePoll[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [composerOpen, setComposerOpen] = useState(false);

  const load = useCallback(async () => {
    setError('');
    try {
      const res = await optionalAuthFetch('/api/v1/polls/feed');
      if (!res.ok) throw new Error(await readError(res, 'Could not load polls.'));
      setPolls(((await res.json()) as { polls?: StylePoll[] }).polls || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load polls.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load, currentUser?.id]);

  const openComposer = () => (currentUser ? setComposerOpen(true) : onRequireSignIn());
  const replace = (poll: StylePoll) => setPolls((prev) => prev.map((p) => (p.id === poll.id ? poll : p)));
  const remove = (id: number) => setPolls((prev) => prev.filter((p) => p.id !== id));

  return (
    <section className="mb-4" aria-label="Which one? style polls">
      <div className="flex items-center justify-between px-4 sm:px-0 mb-2.5">
        <div>
          <h2 className="!font-sans text-base font-semibold leading-tight">Which one?</h2>
          <p className="text-xs text-neutral-500">Help friends pick a look. Tap a photo to vote.</p>
        </div>
        <button
          type="button"
          onClick={openComposer}
          className="inline-flex items-center gap-1 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-semibold px-3 py-1.5"
        >
          <Plus className="w-4 h-4" strokeWidth={2.5} />
          Ask
        </button>
      </div>

      {loading ? (
        <div className="flex gap-3 overflow-hidden px-4 sm:px-0" aria-busy="true" aria-label="Loading polls">
          {[0, 1].map((i) => (
            <div key={i} className="w-[min(80vw,300px)] shrink-0 rounded-xl border border-neutral-200 dark:border-neutral-800 p-3 animate-pulse">
              <div className="h-4 w-2/3 rounded bg-neutral-200 dark:bg-neutral-800 mb-3" />
              <div className="grid grid-cols-2 gap-1.5">
                <div className="aspect-[3/4] rounded-lg bg-neutral-200 dark:bg-neutral-800" />
                <div className="aspect-[3/4] rounded-lg bg-neutral-200 dark:bg-neutral-800" />
              </div>
            </div>
          ))}
        </div>
      ) : error ? (
        <div className="mx-4 sm:mx-0 rounded-xl border border-neutral-200 dark:border-neutral-800 p-4 text-sm flex items-center justify-between gap-3">
          <span className="text-red-600 dark:text-red-400">{error}</span>
          <button type="button" onClick={() => void load()} className="font-semibold text-violet-600 shrink-0">
            Try again
          </button>
        </div>
      ) : polls.length === 0 ? (
        <button
          type="button"
          onClick={openComposer}
          className="mx-4 sm:mx-0 w-[calc(100%-2rem)] sm:w-full rounded-xl border border-dashed border-neutral-300 dark:border-neutral-700 p-5 flex items-center gap-4 text-left hover:bg-neutral-50 dark:hover:bg-neutral-900"
        >
          <span className="flex shrink-0 -space-x-3">
            <span className="w-11 h-14 rounded-lg bg-gradient-to-br from-violet-200 to-rose-200 dark:from-violet-900 dark:to-rose-900 rotate-[-6deg]" />
            <span className="w-11 h-14 rounded-lg bg-gradient-to-br from-amber-100 to-violet-200 dark:from-amber-900 dark:to-violet-900 rotate-[6deg] ring-2 ring-white dark:ring-black" />
          </span>
          <span>
            <span className="block text-sm font-semibold">Can't decide what to wear?</span>
            <span className="block text-sm text-neutral-500">
              {currentUser ? 'Post two looks and let your followers pick. Be the first to ask.' : 'Sign in to ask your followers which look wins.'}
            </span>
          </span>
        </button>
      ) : (
        <div className="flex gap-3 overflow-x-auto px-4 sm:px-0 pb-2 snap-x [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {polls.map((p) => (
            <PollCard
              key={p.id}
              poll={p}
              currentUser={currentUser}
              onRequireSignIn={onRequireSignIn}
              onSelectUsername={onSelectUsername}
              onUpdated={replace}
              onDeleted={remove}
            />
          ))}
        </div>
      )}

      {composerOpen && (
        <PollComposer
          onClose={() => setComposerOpen(false)}
          onCreated={(poll) => {
            setPolls((prev) => [poll, ...prev.filter((p) => p.id !== poll.id)]);
            setComposerOpen(false);
          }}
        />
      )}
    </section>
  );
}

// ---------- card ----------

function PollCard({
  poll,
  currentUser,
  onRequireSignIn,
  onSelectUsername,
  onUpdated,
  onDeleted,
}: {
  poll: StylePoll;
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  onUpdated: (poll: StylePoll) => void;
  onDeleted: (id: number) => void;
}) {
  const [pending, setPending] = useState<Choice | null>(null);
  const [error, setError] = useState('');
  const [menuOpen, setMenuOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const close = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [menuOpen]);

  const isBrand = poll.author.role === 'brand';
  const canDelete = poll.isMine || currentUser?.role === 'admin' || currentUser?.role === 'moderator';
  const canVote = !poll.isMine && !poll.ended;
  const r = poll.results;
  const winner: Choice | null = r && poll.totalVotes > 0 && r.a !== r.b ? (r.a > r.b ? 'a' : 'b') : null;

  const vote = async (choice: Choice) => {
    if (!currentUser) return onRequireSignIn();
    if (!canVote || pending || poll.myVote === choice) return;
    setPending(choice);
    setError('');
    try {
      const res = await authFetch(`/api/v1/polls/${poll.id}/vote`, {
        method: 'POST',
        body: JSON.stringify({ choice }),
      });
      if (!res.ok) throw new Error(await readError(res, 'Could not save your vote.'));
      onUpdated(((await res.json()) as { poll: StylePoll }).poll);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save your vote.');
    } finally {
      setPending(null);
    }
  };

  const del = async () => {
    setMenuOpen(false);
    if (!window.confirm('Delete this poll? Its votes will be removed too.')) return;
    setDeleting(true);
    setError('');
    try {
      const res = await authFetch(`/api/v1/polls/${poll.id}`, { method: 'DELETE' });
      if (!res.ok) throw new Error(await readError(res, 'Could not delete the poll.'));
      onDeleted(poll.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete the poll.');
      setDeleting(false);
    }
  };

  return (
    <article
      className={`w-[min(80vw,300px)] shrink-0 snap-start rounded-xl border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-950 p-3 flex flex-col ${
        deleting ? 'opacity-50 pointer-events-none' : ''
      }`}
    >
      <header className="flex items-center gap-2 mb-2">
        <button
          type="button"
          onClick={() => onSelectUsername(poll.author.username)}
          className="flex items-center gap-2 min-w-0 flex-1 text-left"
        >
          <span className="w-7 h-7 rounded-full overflow-hidden shrink-0 bg-neutral-200 dark:bg-neutral-800">
            <MediaImage
              src={poll.author.avatarUrl}
              alt={poll.author.displayName}
              fallbackLabel={poll.author.displayName}
              variant="avatar"
              className="w-full h-full object-cover"
            />
          </span>
          <span className="text-sm font-semibold truncate">{poll.author.username}</span>
          {poll.author.isVerified && <BadgeCheck className="w-3.5 h-3.5 text-violet-600 shrink-0" aria-label="Verified" />}
          {isBrand && (
            <span className="text-[10px] font-semibold uppercase tracking-wide rounded px-1.5 py-0.5 bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300 shrink-0">
              Brand
            </span>
          )}
        </button>
        {canDelete && (
          <div className="relative" ref={menuRef}>
            <button
              type="button"
              onClick={() => setMenuOpen((o) => !o)}
              className="p-1 rounded-full hover:bg-neutral-100 dark:hover:bg-neutral-800"
              aria-label="Poll options"
              aria-expanded={menuOpen}
            >
              <MoreHorizontal className="w-4 h-4" />
            </button>
            {menuOpen && (
              <div className="absolute right-0 top-7 z-10 w-36 rounded-lg border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-900 shadow-lg py-1">
                <button
                  type="button"
                  onClick={() => void del()}
                  className="w-full flex items-center gap-2 px-3 py-2 text-sm text-red-600 hover:bg-neutral-50 dark:hover:bg-neutral-800"
                >
                  <Trash2 className="w-4 h-4" />
                  Delete poll
                </button>
              </div>
            )}
          </div>
        )}
      </header>

      <p className="text-sm font-medium mb-2 line-clamp-2 min-h-[2.5rem]">{poll.question}</p>

      <div className="grid grid-cols-2 gap-1.5">
        {(['a', 'b'] as const).map((key) => {
          const opt = poll.options[key];
          const pct = r ? (key === 'a' ? r.aPct : r.bPct) : 0;
          const count = r ? r[key] : 0;
          const mine = poll.myVote === key;
          const isWinner = winner === key;
          const isPending = pending === key;
          const name = opt.label || (key === 'a' ? 'Option A' : 'Option B');
          return (
            <div key={key} className="min-w-0">
              <button
                type="button"
                onClick={() => void vote(key)}
                disabled={Boolean(pending) || (!canVote && Boolean(currentUser))}
                aria-pressed={mine}
                aria-label={canVote ? `Vote for ${name}` : name}
                className={`group relative block w-full aspect-[3/4] rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900 transition-transform duration-200 ${
                  canVote ? 'cursor-pointer active:scale-95' : 'cursor-default'
                } ${isPending ? 'scale-95' : ''} ${mine ? 'ring-2 ring-violet-600 ring-offset-2 ring-offset-white dark:ring-offset-neutral-950' : ''}`}
              >
                <MediaImage
                  src={opt.imageUrl}
                  alt={name}
                  fallbackLabel={name}
                  className={`w-full h-full object-cover transition-transform duration-300 ${canVote ? 'group-hover:scale-105' : ''}`}
                />
                {r && (
                  <span
                    className={`absolute inset-x-0 bottom-0 transition-[height] duration-700 ease-out ${
                      mine ? 'bg-violet-600/45' : 'bg-black/35'
                    }`}
                    style={{ height: `${pct}%` }}
                    aria-hidden="true"
                  />
                )}
                <span className="absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-black/70 to-transparent pointer-events-none" />
                {isWinner && (
                  <span className="absolute top-1.5 left-1.5 inline-flex items-center gap-0.5 rounded-full bg-amber-400 text-amber-950 text-[10px] font-bold px-1.5 py-0.5">
                    <Crown className="w-3 h-3" />
                    Top pick
                  </span>
                )}
                {mine && (
                  <span className="absolute top-1.5 right-1.5 w-5 h-5 rounded-full bg-violet-600 text-white flex items-center justify-center animate-[pollpop_300ms_ease-out]">
                    <Check className="w-3 h-3" strokeWidth={3} />
                  </span>
                )}
                {isPending && (
                  <span className="absolute inset-0 flex items-center justify-center bg-black/20">
                    <Loader2 className="w-6 h-6 text-white animate-spin" />
                  </span>
                )}
                <span className="absolute inset-x-0 bottom-0 p-2 text-left text-white">
                  {r && (
                    <span className="block text-xl font-bold leading-none tabular-nums">
                      {pct}%
                      {poll.isMine && <span className="ml-1 text-[11px] font-medium opacity-90">({count})</span>}
                    </span>
                  )}
                  {opt.label && <span className="block text-xs font-medium truncate mt-0.5">{opt.label}</span>}
                </span>
              </button>
              {opt.product && <ShopLink product={opt.product} />}
            </div>
          );
        })}
      </div>

      {r && poll.totalVotes > 0 && (
        <div className="mt-2.5 h-1.5 rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800 flex" aria-hidden="true">
          <span className="h-full bg-violet-600 transition-[width] duration-700 ease-out" style={{ width: `${r.aPct}%` }} />
          <span className="h-full bg-rose-400 transition-[width] duration-700 ease-out" style={{ width: `${r.bPct}%` }} />
        </div>
      )}

      {poll.isMine && isBrand && r && poll.totalVotes > 0 && (
        <p className="mt-2 text-xs rounded-md bg-violet-50 dark:bg-violet-950/50 text-violet-800 dark:text-violet-200 px-2 py-1.5">
          {winner
            ? `${poll.options[winner].label || (winner === 'a' ? 'Option A' : 'Option B')} leads ${Math.max(r.aPct, r.bPct)}–${Math.min(r.aPct, r.bPct)} (${r[winner]} of ${poll.totalVotes} votes).`
            : `Tied at ${r.a} votes each.`}
        </p>
      )}

      <footer className="mt-auto pt-2 flex items-center justify-between text-xs text-neutral-500">
        <span>
          {votesLabel(poll.totalVotes)} · {timeLeft(poll.expiresAt)}
        </span>
        <span>
          {poll.isMine
            ? 'Your poll'
            : poll.myVote
              ? 'Tap the other to change'
              : !currentUser
                ? 'Sign in to vote'
                : 'Vote to see results'}
        </span>
      </footer>
      {error && <p className="mt-1 text-xs text-red-600 dark:text-red-400">{error}</p>}
      <style>{'@keyframes pollpop{0%{transform:scale(0)}70%{transform:scale(1.25)}100%{transform:scale(1)}}'}</style>
    </article>
  );
}

function ShopLink({ product }: { product: PollProduct }) {
  const href = safeMerchantUrl(product.merchantUrl);
  const text = (
    <>
      <ShoppingBag className="w-3 h-3 shrink-0" />
      <span className="truncate">
        {inr(product.priceInr)} · Shop
      </span>
    </>
  );
  if (!href) {
    return <span className="mt-1 flex items-center gap-1 text-[11px] text-neutral-500">{text}</span>;
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={() => trackClick(product.id)}
      title={`${product.name} by ${product.brandName}`}
      className="mt-1 flex items-center gap-1 text-[11px] font-semibold text-violet-600 dark:text-violet-400 hover:underline"
    >
      {text}
    </a>
  );
}

// ---------- composer ----------

interface SlotState {
  imageUrl: string;
  product: Product | null;
  label: string;
  uploading: boolean;
}

const emptySlot = (): SlotState => ({ imageUrl: '', product: null, label: '', uploading: false });

const SUGGESTIONS = ['Which one for the sangeet?', 'Office tomorrow?', 'Date night: A or B?', 'Wedding guest look?'];
const DURATIONS = [
  { hours: 6, label: '6h' },
  { hours: 24, label: '24h' },
  { hours: 72, label: '3 days' },
];

function PollComposer({ onClose, onCreated }: { onClose: () => void; onCreated: (poll: StylePoll) => void }) {
  const [question, setQuestion] = useState('');
  const [slots, setSlots] = useState<{ a: SlotState; b: SlotState }>({ a: emptySlot(), b: emptySlot() });
  const [duration, setDuration] = useState(24);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [picking, setPicking] = useState<Choice | null>(null);

  const setSlot = (key: Choice, patch: Partial<SlotState>) =>
    setSlots((prev) => ({ ...prev, [key]: { ...prev[key], ...patch } }));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) (picking ? setPicking(null) : onClose());
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, picking, onClose]);

  const onFile = async (key: Choice, file: File | undefined) => {
    if (!file) return;
    setError('');
    setSlot(key, { uploading: true });
    try {
      const url = await uploadImage(file);
      setSlot(key, { imageUrl: url, product: null, uploading: false });
    } catch (err) {
      setSlot(key, { uploading: false });
      setError(err instanceof Error ? err.message : 'Upload failed.');
    }
  };

  const submit = async () => {
    const q = question.trim();
    if (q.length < 3) return setError('Write a question of at least 3 characters.');
    if (q.length > 140) return setError('Keep the question under 140 characters.');
    for (const key of ['a', 'b'] as const) {
      const s = slots[key];
      if (s.uploading) return setError('Wait for the photo to finish uploading.');
      if (!s.imageUrl && !s.product) return setError(`Add a photo or a product for option ${key.toUpperCase()}.`);
    }
    setBusy(true);
    setError('');
    const option = (s: SlotState) =>
      s.product ? { productId: s.product.id, label: s.label.trim() } : { imageUrl: s.imageUrl, label: s.label.trim() };
    try {
      const res = await authFetch('/api/v1/polls', {
        method: 'POST',
        body: JSON.stringify({ question: q, optionA: option(slots.a), optionB: option(slots.b), durationHours: duration }),
      });
      if (!res.ok) throw new Error(await readError(res, 'Could not post the poll.'));
      onCreated(((await res.json()) as { poll: StylePoll }).poll);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not post the poll.');
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/60 flex items-end sm:items-center justify-center sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Ask which one"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="w-full sm:max-w-md max-h-[92vh] overflow-y-auto bg-white dark:bg-neutral-900 rounded-t-2xl sm:rounded-xl">
        <div className="sticky top-0 z-10 bg-white dark:bg-neutral-900 flex items-center justify-between px-4 h-12 border-b border-neutral-200 dark:border-neutral-800">
          <button type="button" onClick={picking ? () => setPicking(null) : onClose} disabled={busy} aria-label={picking ? 'Back' : 'Close'}>
            {picking ? <ChevronLeft className="w-5 h-5" /> : <X className="w-5 h-5" />}
          </button>
          <p className="font-semibold text-sm">{picking ? `Pick a product for ${picking.toUpperCase()}` : 'Which one?'}</p>
          {picking ? (
            <span className="w-5" />
          ) : (
            <button
              type="button"
              onClick={() => void submit()}
              disabled={busy}
              className="text-sm font-semibold text-violet-600 disabled:opacity-50 inline-flex items-center gap-1"
            >
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              Post
            </button>
          )}
        </div>

        {picking ? (
          <ProductPicker
            onPick={(p) => {
              setSlot(picking, { product: p, imageUrl: '' });
              setPicking(null);
            }}
          />
        ) : (
          <div className="p-4 space-y-4">
            <div>
              <label htmlFor="poll-question" className="block text-xs font-semibold text-neutral-500 mb-1">
                Your question
              </label>
              <input
                id="poll-question"
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                maxLength={140}
                placeholder="Sangeet tonight, which one?"
                className="w-full px-3 py-2 text-sm rounded-lg bg-neutral-100 dark:bg-neutral-800 outline-none focus:ring-2 focus:ring-violet-600"
                autoFocus
              />
              <div className="flex items-center justify-between mt-1.5 gap-2">
                <div className="flex gap-1.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setQuestion(s)}
                      className="shrink-0 rounded-full border border-neutral-200 dark:border-neutral-700 px-2.5 py-1 text-xs hover:bg-neutral-100 dark:hover:bg-neutral-800"
                    >
                      {s}
                    </button>
                  ))}
                </div>
                <span className="text-[11px] text-neutral-400 tabular-nums shrink-0">{question.length}/140</span>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {(['a', 'b'] as const).map((key) => (
                <OptionSlot
                  key={key}
                  name={key.toUpperCase()}
                  slot={slots[key]}
                  onFile={(f) => void onFile(key, f)}
                  onPickProduct={() => setPicking(key)}
                  onClear={() => setSlot(key, { imageUrl: '', product: null })}
                  onLabel={(label) => setSlot(key, { label })}
                />
              ))}
            </div>

            <div>
              <p className="text-xs font-semibold text-neutral-500 mb-1">Poll runs for</p>
              <div className="grid grid-cols-3 gap-1 rounded-lg bg-neutral-100 dark:bg-neutral-800 p-1" role="radiogroup">
                {DURATIONS.map((d) => (
                  <button
                    key={d.hours}
                    type="button"
                    role="radio"
                    aria-checked={duration === d.hours}
                    onClick={() => setDuration(d.hours)}
                    className={`rounded-md py-1.5 text-sm font-medium ${
                      duration === d.hours ? 'bg-white dark:bg-neutral-950 shadow-sm' : 'text-neutral-500'
                    }`}
                  >
                    {d.label}
                  </button>
                ))}
              </div>
            </div>

            {error && (
              <p className="text-sm text-red-600 dark:text-red-400" role="alert">
                {error}
              </p>
            )}

            <button
              type="button"
              onClick={() => void submit()}
              disabled={busy}
              className="w-full rounded-lg bg-violet-600 hover:bg-violet-700 disabled:opacity-60 text-white text-sm font-semibold py-2.5 inline-flex items-center justify-center gap-2"
            >
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy ? 'Posting…' : 'Post poll'}
            </button>
            <p className="text-[11px] text-neutral-500 text-center">Voters see the results after they vote.</p>
          </div>
        )}
      </div>
    </div>
  );
}

function OptionSlot({
  name,
  slot,
  onFile,
  onPickProduct,
  onClear,
  onLabel,
}: {
  name: string;
  slot: SlotState;
  onFile: (file: File | undefined) => void;
  onPickProduct: () => void;
  onClear: () => void;
  onLabel: (label: string) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const preview = slot.product ? slot.product.imageUrl : slot.imageUrl;
  return (
    <div className="min-w-0">
      <p className="text-xs font-semibold text-neutral-500 mb-1">Option {name}</p>
      <input
        ref={fileRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          onFile(e.target.files?.[0]);
          e.target.value = '';
        }}
      />
      <div className="relative aspect-[3/4] rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-800">
        {slot.uploading ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-xs text-neutral-500">
            <Loader2 className="w-5 h-5 animate-spin" />
            Uploading…
          </div>
        ) : preview || slot.product ? (
          <>
            <MediaImage src={preview} alt={`Option ${name}`} fallbackLabel={slot.product?.name} className="w-full h-full object-cover" />
            <button
              type="button"
              onClick={onClear}
              className="absolute top-1.5 right-1.5 w-6 h-6 rounded-full bg-black/60 text-white flex items-center justify-center"
              aria-label={`Remove option ${name}`}
            >
              <X className="w-3.5 h-3.5" />
            </button>
            {slot.product && (
              <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/75 to-transparent p-2 pt-6 text-white text-[11px] leading-tight">
                <span className="block font-semibold truncate">{slot.product.name}</span>
                <span className="block opacity-90 truncate">
                  {slot.product.brandName ? `${slot.product.brandName} · ` : ''}
                  {inr(slot.product.priceInr)}
                </span>
              </span>
            )}
          </>
        ) : (
          <div className="absolute inset-0 flex flex-col items-stretch justify-center gap-2 p-2.5">
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="flex flex-col items-center gap-1 rounded-lg border border-dashed border-neutral-300 dark:border-neutral-600 py-3 text-xs font-medium hover:bg-white dark:hover:bg-neutral-700"
            >
              <ImagePlus className="w-5 h-5 text-violet-600" />
              Upload photo
            </button>
            <button
              type="button"
              onClick={onPickProduct}
              className="flex flex-col items-center gap-1 rounded-lg border border-dashed border-neutral-300 dark:border-neutral-600 py-3 text-xs font-medium hover:bg-white dark:hover:bg-neutral-700"
            >
              <ShoppingBag className="w-5 h-5 text-violet-600" />
              Pick a product
            </button>
          </div>
        )}
      </div>
      <input
        type="text"
        value={slot.label}
        onChange={(e) => onLabel(e.target.value)}
        maxLength={40}
        placeholder={slot.product ? slot.product.name.slice(0, 40) : 'Label (optional)'}
        aria-label={`Label for option ${name}`}
        className="mt-1.5 w-full px-2.5 py-1.5 text-xs rounded-lg bg-neutral-100 dark:bg-neutral-800 outline-none focus:ring-2 focus:ring-violet-600"
      />
    </div>
  );
}

let productCache: Product[] | null = null;

function ProductPicker({ onPick }: { onPick: (p: Product) => void }) {
  const [all, setAll] = useState<Product[] | null>(productCache);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (productCache) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await optionalAuthFetch('/api/v1/products');
        if (!res.ok) throw new Error(await readError(res, 'Could not load products.'));
        const list = (((await res.json()) as { products?: Product[] }).products || []).filter((p) => p.imageUrl);
        productCache = list;
        if (!cancelled) setAll(list);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Could not load products.');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const results = useMemo(() => {
    if (!all) return [];
    const q = query.trim().toLowerCase();
    const list = q
      ? all.filter((p) => [p.name, p.brandName || '', p.category].some((f) => f.toLowerCase().includes(q)))
      : all;
    return list.slice(0, 40);
  }, [all, query]);

  return (
    <div className="p-4">
      <div className="relative mb-3">
        <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-neutral-400" />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by name, brand or category"
          aria-label="Search products"
          className="w-full pl-9 pr-3 py-2 text-sm rounded-lg bg-neutral-100 dark:bg-neutral-800 outline-none focus:ring-2 focus:ring-violet-600"
          autoFocus
        />
      </div>
      {error ? (
        <p className="text-sm text-red-600 dark:text-red-400 py-6 text-center">{error}</p>
      ) : !all ? (
        <div className="py-10 flex justify-center">
          <Loader2 className="w-5 h-5 animate-spin text-neutral-400" />
        </div>
      ) : results.length === 0 ? (
        <p className="text-sm text-neutral-500 py-6 text-center">No products match “{query}”.</p>
      ) : (
        <ul className="grid grid-cols-3 gap-2">
          {results.map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => onPick(p)} className="w-full text-left group">
                <span className="block aspect-[3/4] rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-800">
                  <MediaImage src={p.imageUrl} alt={p.name} fallbackLabel={p.name} className="w-full h-full object-cover group-hover:scale-105 transition-transform" />
                </span>
                <span className="block text-[11px] font-medium truncate mt-1">{p.name}</span>
                <span className="block text-[11px] text-neutral-500 truncate">
                  {p.brandName} · {inr(p.priceInr)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
