import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Eye, Loader2, Plus, ShoppingBag, Trash2, X } from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import { uploadImage } from '../lib/uploads.ts';
import { STORY_KINDS, type StoryKind } from '../lib/fashionSocial.ts';
import type { Product, UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

const STORY_MS = 5000;

interface StoryItem {
  id: number;
  mediaUrl: string;
  caption: string;
  kind?: string;
  product?: { id: number; name: string; priceInr: number; imageUrl: string; brandName: string } | null;
  createdAt: string;
  seen: boolean;
}

interface StoryGroup {
  user: { id: number; username: string; displayName: string; avatarUrl: string; isVerified: boolean };
  stories: StoryItem[];
  allSeen: boolean;
}

function ago(iso: string): string {
  const mins = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return mins < 60 ? `${mins}m` : `${Math.floor(mins / 60)}h`;
}

function Avatar({ src, name, className }: { src: string; name: string; className: string }) {
  return (
    <span className={`block rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800 ${className}`}>
      <MediaImage src={src} alt={name} className="w-full h-full object-cover" fallbackLabel={name[0]} variant="avatar" />
    </span>
  );
}

interface StoriesBarProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  /** Opens the shop when someone taps a story's product sticker. */
  onOpenShop?: () => void;
}

export function StoriesBar({ currentUser, onRequireSignIn, onSelectUsername, onOpenShop }: StoriesBarProps) {
  const [groups, setGroups] = useState<StoryGroup[]>([]);
  const [viewerIndex, setViewerIndex] = useState<number | null>(null);
  const [draft, setDraft] = useState<{ file: File; preview: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const res = await optionalAuthFetch('/api/v1/stories/feed');
      if (res.ok) setGroups((await res.json()).groups || []);
    } catch {
      // Stories are optional; the feed still works without them.
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, currentUser?.id]);

  const ownIndex = currentUser ? groups.findIndex((g) => g.user.id === currentUser.id) : -1;
  const others = groups.map((g, i) => ({ g, i })).filter(({ i }) => i !== ownIndex);

  const pickFile = () => {
    if (!currentUser) return onRequireSignIn();
    fileRef.current?.click();
  };

  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) setDraft({ file, preview: URL.createObjectURL(file) });
  };

  const closeDraft = () => {
    if (draft) URL.revokeObjectURL(draft.preview);
    setDraft(null);
  };

  return (
    <>
      <div className="flex gap-4 overflow-x-auto px-4 sm:px-0 pb-4 mb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onFile} />

        {currentUser && (
          <div className="flex flex-col items-center gap-1.5 w-[72px] shrink-0">
            <span className="relative w-[66px] h-[66px]">
              <button
                type="button"
                onClick={() => (ownIndex >= 0 ? setViewerIndex(ownIndex) : pickFile())}
                className={`block w-full h-full rounded-full p-[2.5px] ${
                  ownIndex >= 0 ? 'bg-gradient-to-tr from-amber-400 via-rose-500 to-violet-600' : ''
                }`}
                aria-label={ownIndex >= 0 ? 'View your story' : 'Add to your story'}
              >
                <span className="block w-full h-full rounded-full p-[2.5px] bg-white dark:bg-black">
                  <Avatar src={currentUser.avatarUrl} name={currentUser.displayName} className="w-full h-full" />
                </span>
              </button>
              <button
                type="button"
                onClick={pickFile}
                className="absolute bottom-0 right-0 w-6 h-6 rounded-full bg-violet-600 hover:bg-violet-700 text-white flex items-center justify-center ring-[3px] ring-white dark:ring-black"
                aria-label="Add to your story"
              >
                <Plus className="w-3.5 h-3.5" strokeWidth={3} />
              </button>
            </span>
            <span className="text-xs text-neutral-500 truncate w-full text-center">Your story</span>
          </div>
        )}

        {others.map(({ g, i }) => (
          <button
            key={g.user.id}
            type="button"
            onClick={() => setViewerIndex(i)}
            className="flex flex-col items-center gap-1.5 w-[72px] shrink-0"
          >
            <span
              className={`w-[66px] h-[66px] rounded-full p-[2.5px] ${
                g.allSeen
                  ? 'bg-neutral-300 dark:bg-neutral-700'
                  : 'bg-gradient-to-tr from-amber-400 via-rose-500 to-violet-600'
              }`}
            >
              <span className="block w-full h-full rounded-full p-[2.5px] bg-white dark:bg-black">
                <Avatar src={g.user.avatarUrl} name={g.user.displayName} className="w-full h-full" />
              </span>
            </span>
            <span className={`text-xs truncate w-full text-center ${g.allSeen ? 'text-neutral-500' : ''}`}>
              {g.user.username}
            </span>
          </button>
        ))}

        {!currentUser && groups.length === 0 && (
          <button type="button" onClick={onRequireSignIn} className="text-sm text-neutral-500 py-6">
            Sign in to see and share stories.
          </button>
        )}
      </div>

      {draft && (
        <StoryComposer
          file={draft.file}
          preview={draft.preview}
          onClose={closeDraft}
          onShared={async () => {
            closeDraft();
            await load();
          }}
        />
      )}

      {viewerIndex !== null && groups[viewerIndex] && (
        <StoryViewer
          groups={groups}
          startIndex={viewerIndex}
          currentUser={currentUser}
          onClose={() => {
            setViewerIndex(null);
            void load();
          }}
          onSelectUsername={(u) => {
            setViewerIndex(null);
            onSelectUsername(u);
          }}
          onAddStory={() => {
            setViewerIndex(null);
            pickFile();
          }}
          onOpenProduct={(productId) => {
            setViewerIndex(null);
            void fetch(`/api/v1/products/${productId}/click`, { method: 'POST' }).catch(() => undefined);
            onOpenShop?.();
          }}
        />
      )}
    </>
  );
}

function StoryComposer({
  file,
  preview,
  onClose,
  onShared,
}: {
  file: File;
  preview: string;
  onClose: () => void;
  onShared: () => void | Promise<void>;
}) {
  const [caption, setCaption] = useState('');
  const [kind, setKind] = useState<StoryKind>('ootd');
  const [products, setProducts] = useState<Product[] | null>(null);
  const [productId, setProductId] = useState<number | null>(null);
  const [showProducts, setShowProducts] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!showProducts || products) return;
    optionalAuthFetch('/api/v1/products')
      .then((r) => (r.ok ? r.json() : { products: [] }))
      .then((d) => setProducts(d.products || []))
      .catch(() => setProducts([]));
  }, [showProducts, products]);

  const tagged = products?.find((p) => p.id === productId) ?? null;

  const share = async () => {
    setBusy(true);
    setError('');
    try {
      const mediaUrl = await uploadImage(file);
      const res = await authFetch('/api/v1/stories', {
        method: 'POST',
        body: JSON.stringify({ mediaUrl, caption, kind, productId }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not share the story.');
      await onShared();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not share the story.');
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[70] bg-black/85 flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="w-full max-w-sm bg-white dark:bg-neutral-900 rounded-xl overflow-hidden">
        <div className="flex items-center justify-between px-4 h-12 border-b border-neutral-200 dark:border-neutral-800">
          <button type="button" onClick={onClose} disabled={busy} aria-label="Discard">
            <X className="w-5 h-5" />
          </button>
          <p className="font-semibold text-sm">New story</p>
          <button
            type="button"
            onClick={share}
            disabled={busy}
            className="text-sm font-semibold text-violet-600 disabled:opacity-50 inline-flex items-center gap-1"
          >
            {busy && <Loader2 className="w-4 h-4 animate-spin" />}
            Share
          </button>
        </div>
        <div className="relative w-full h-[50vh] max-h-[520px] bg-black">
          <img src={preview} alt="Story preview" className="w-full h-full object-contain" />
          <span className="absolute top-3 left-3 px-2.5 py-1 rounded-full bg-white/90 text-neutral-900 text-xs font-semibold">
            {STORY_KINDS.find((k) => k.id === kind)?.label}
          </span>
          {tagged && (
            <span className="absolute bottom-3 left-3 right-3 flex items-center gap-2 p-1.5 pr-3 rounded-xl bg-white/95 text-neutral-900 shadow-lg">
              <span className="w-9 h-9 rounded-lg overflow-hidden bg-neutral-100 shrink-0">
                <MediaImage src={tagged.imageUrl} alt="" className="w-full h-full object-cover" />
              </span>
              <span className="min-w-0 flex-1 text-xs">
                <span className="block font-semibold truncate">{tagged.name}</span>
                <span className="block text-neutral-500 tabular-nums">₹{tagged.priceInr.toLocaleString('en-IN')}</span>
              </span>
              <ShoppingBag className="w-4 h-4 text-violet-700" />
            </span>
          )}
        </div>
        <div className="p-3 space-y-2.5">
          <div className="flex gap-1.5 overflow-x-auto no-scrollbar" role="group" aria-label="Story type">
            {STORY_KINDS.map((k) => (
              <button
                key={k.id}
                type="button"
                onClick={() => setKind(k.id)}
                aria-pressed={kind === k.id}
                className={`shrink-0 px-3 py-1 rounded-full text-xs font-medium ${
                  kind === k.id
                    ? 'bg-violet-700 text-white'
                    : 'bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700'
                }`}
              >
                {k.label}
              </button>
            ))}
          </div>
          <input
            type="text"
            value={caption}
            onChange={(e) => setCaption(e.target.value)}
            maxLength={200}
            placeholder={kind === 'fit_check' ? 'Ask your followers: this or that?' : 'Say something about the look…'}
            className="w-full px-3 py-2 text-sm rounded-lg bg-neutral-100 dark:bg-neutral-800 outline-none"
          />
          <button
            type="button"
            onClick={() => setShowProducts((v) => !v)}
            aria-expanded={showProducts}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-violet-700 dark:text-violet-400"
          >
            <ShoppingBag className="w-3.5 h-3.5" />
            {tagged ? 'Change product sticker' : 'Add a "Shop this" sticker'}
          </button>
          {showProducts && (
            <div className="flex gap-2 overflow-x-auto no-scrollbar pb-1">
              {products === null ? (
                <p className="text-xs text-neutral-500">Loading the shop…</p>
              ) : (
                products.slice(0, 30).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      setProductId(productId === p.id ? null : p.id);
                      setShowProducts(false);
                    }}
                    aria-pressed={productId === p.id}
                    className={`w-16 shrink-0 rounded-lg p-0.5 text-left ${productId === p.id ? 'ring-2 ring-violet-600' : ''}`}
                  >
                    <span className="block aspect-square rounded-md overflow-hidden bg-neutral-100 dark:bg-neutral-800">
                      <MediaImage src={p.imageUrl} alt={p.name} className="w-full h-full object-cover" />
                    </span>
                    <span className="block mt-0.5 text-[10px] leading-tight line-clamp-2">{p.name}</span>
                  </button>
                ))
              )}
            </div>
          )}
          {error && <p className="text-xs text-red-600">{error}</p>}
          <p className="text-[11px] text-neutral-500">Stories disappear after 24 hours.</p>
        </div>
      </div>
    </div>
  );
}

function StoryViewer({
  groups,
  startIndex,
  currentUser,
  onClose,
  onSelectUsername,
  onAddStory,
  onOpenProduct,
}: {
  groups: StoryGroup[];
  startIndex: number;
  currentUser: UserProfile | null;
  onClose: () => void;
  onSelectUsername: (username: string) => void;
  onAddStory: () => void;
  onOpenProduct: (productId: number) => void;
}) {
  const [list, setList] = useState(groups);
  const [gi, setGi] = useState(startIndex);
  const [si, setSi] = useState(() => {
    const first = groups[startIndex].stories.findIndex((s) => !s.seen);
    return first >= 0 ? first : 0;
  });
  const [progress, setProgress] = useState(0);
  const [paused, setPaused] = useState(false);
  const [viewers, setViewers] = useState<Array<{ id: number; username: string; displayName: string; avatarUrl: string }> | null>(null);

  const group = list[gi];
  const story = group?.stories[si];
  const isOwn = Boolean(currentUser && group && group.user.id === currentUser.id);

  const next = useCallback(() => {
    setProgress(0);
    setViewers(null);
    if (si + 1 < list[gi].stories.length) setSi(si + 1);
    else if (gi + 1 < list.length) {
      setGi(gi + 1);
      setSi(0);
    } else onClose();
  }, [gi, si, list, onClose]);

  const prev = () => {
    setProgress(0);
    setViewers(null);
    if (si > 0) setSi(si - 1);
    else if (gi > 0) {
      setGi(gi - 1);
      setSi(list[gi - 1].stories.length - 1);
    }
  };

  // Record the view once per story.
  useEffect(() => {
    if (!story || !currentUser || isOwn || story.seen) return;
    void authFetch(`/api/v1/stories/${story.id}/view`, { method: 'POST' }).catch(() => undefined);
    story.seen = true;
  }, [story?.id, currentUser?.id, isOwn]);

  // Progress timer; pauses while held down or while the viewers sheet is open.
  useEffect(() => {
    if (!story || paused || viewers) return;
    const started = performance.now() - progress * STORY_MS;
    let raf = 0;
    const tick = (t: number) => {
      const p = (t - started) / STORY_MS;
      if (p >= 1) next();
      else {
        setProgress(p);
        raf = requestAnimationFrame(tick);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [story?.id, paused, viewers, next]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      if (e.key === 'ArrowRight') next();
      if (e.key === 'ArrowLeft') prev();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  if (!group || !story) return null;

  const showViewers = async () => {
    const res = await authFetch(`/api/v1/stories/${story.id}/viewers`);
    if (res.ok) setViewers((await res.json()).viewers || []);
  };

  const remove = async () => {
    if (!window.confirm('Delete this story?')) return;
    const res = await authFetch(`/api/v1/stories/${story.id}`, { method: 'DELETE' });
    if (!res.ok) return;
    const remaining = group.stories.filter((s) => s.id !== story.id);
    if (remaining.length === 0) {
      onClose();
      return;
    }
    setList(list.map((g, i) => (i === gi ? { ...g, stories: remaining } : g)));
    setSi(Math.min(si, remaining.length - 1));
    setProgress(0);
  };

  return (
    <div className="fixed inset-0 z-[70] bg-neutral-950 flex items-center justify-center" role="dialog" aria-modal="true">
      <button
        type="button"
        onClick={onClose}
        className="absolute top-4 right-4 text-white/90 hover:text-white z-10"
        aria-label="Close stories"
      >
        <X className="w-7 h-7" />
      </button>

      {(gi > 0 || si > 0) && (
        <button
          type="button"
          onClick={prev}
          className="hidden sm:flex absolute left-[calc(50%-260px)] w-8 h-8 rounded-full bg-white/80 text-black items-center justify-center z-10"
          aria-label="Previous"
        >
          <ChevronLeft className="w-5 h-5" />
        </button>
      )}
      <button
        type="button"
        onClick={next}
        className="hidden sm:flex absolute right-[calc(50%-260px)] w-8 h-8 rounded-full bg-white/80 text-black items-center justify-center z-10"
        aria-label="Next"
      >
        <ChevronRight className="w-5 h-5" />
      </button>

      <div className="relative w-full h-full sm:w-[420px] sm:h-[min(92vh,746px)] sm:rounded-xl overflow-hidden bg-black select-none">
        <img src={story.mediaUrl} alt={story.caption || `${group.user.username}'s story`} className="absolute inset-0 w-full h-full object-contain" />

        {/* Tap zones: left third goes back, the rest goes forward; holding pauses. */}
        <div
          className="absolute inset-0 flex"
          onPointerDown={() => setPaused(true)}
          onPointerUp={() => setPaused(false)}
          onPointerLeave={() => setPaused(false)}
        >
          <button type="button" className="w-1/3 h-full" onClick={prev} aria-label="Previous story" />
          <button type="button" className="flex-1 h-full" onClick={next} aria-label="Next story" />
        </div>

        <div className="absolute top-0 inset-x-0 p-3 bg-gradient-to-b from-black/60 to-transparent pointer-events-none">
          <div className="flex gap-1">
            {group.stories.map((s, i) => (
              <span key={s.id} className="flex-1 h-0.5 rounded-full bg-white/35 overflow-hidden">
                <span
                  className="block h-full bg-white"
                  style={{ width: `${i < si ? 100 : i === si ? progress * 100 : 0}%` }}
                />
              </span>
            ))}
          </div>
          <div className="mt-3 flex items-center gap-2 pointer-events-auto">
            <button
              type="button"
              onClick={() => onSelectUsername(group.user.username)}
              className="flex items-center gap-2 text-white"
            >
              <Avatar src={group.user.avatarUrl} name={group.user.displayName} className="w-8 h-8" />
              <span className="text-sm font-semibold">{group.user.username}</span>
            </button>
            <span className="text-sm text-white/70">{ago(story.createdAt)}</span>
            {STORY_KINDS.find((k) => k.id === story.kind) && (
              <span className="px-2 py-0.5 rounded-full bg-white/20 text-white text-[11px] font-semibold backdrop-blur-sm">
                {STORY_KINDS.find((k) => k.id === story.kind)!.label}
              </span>
            )}
            {isOwn && (
              <button type="button" onClick={remove} className="ml-auto text-white/90 hover:text-white" aria-label="Delete story">
                <Trash2 className="w-5 h-5" />
              </button>
            )}
          </div>
        </div>

        <div className="absolute bottom-0 inset-x-0 p-4 bg-gradient-to-t from-black/70 to-transparent">
          {story.caption && <p className="text-white text-sm mb-3">{story.caption}</p>}
          {story.product && (
            <button
              type="button"
              onClick={() => onOpenProduct(story.product!.id)}
              className="mb-3 w-full flex items-center gap-2.5 p-1.5 pr-3 rounded-xl bg-white/95 text-neutral-900 text-left shadow-lg hover:bg-white"
            >
              <span className="w-11 h-11 rounded-lg overflow-hidden bg-neutral-100 shrink-0">
                <MediaImage src={story.product.imageUrl} alt="" className="w-full h-full object-cover" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold truncate">{story.product.name}</span>
                <span className="block text-xs text-neutral-500 truncate">
                  {story.product.brandName} · <span className="tabular-nums">₹{story.product.priceInr.toLocaleString('en-IN')}</span>
                </span>
              </span>
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-violet-700">
                <ShoppingBag className="w-4 h-4" /> Shop this
              </span>
            </button>
          )}
          {isOwn && (
            <div className="flex items-center justify-between">
              <button type="button" onClick={showViewers} className="inline-flex items-center gap-1.5 text-white text-sm font-semibold">
                <Eye className="w-4 h-4" /> Activity
              </button>
              <button type="button" onClick={onAddStory} className="inline-flex items-center gap-1.5 text-white text-sm font-semibold">
                <Plus className="w-4 h-4" /> Add story
              </button>
            </div>
          )}
        </div>

        {viewers && (
          <div className="absolute inset-x-0 bottom-0 max-h-[60%] bg-white dark:bg-neutral-900 rounded-t-2xl p-4 overflow-y-auto">
            <div className="flex items-center justify-between mb-3">
              <p className="font-semibold text-sm">Viewed by {viewers.length}</p>
              <button type="button" onClick={() => setViewers(null)} aria-label="Close">
                <X className="w-5 h-5" />
              </button>
            </div>
            {viewers.length === 0 ? (
              <p className="text-sm text-neutral-500">No views yet.</p>
            ) : (
              viewers.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  onClick={() => onSelectUsername(v.username)}
                  className="w-full flex items-center gap-3 py-2 text-left"
                >
                  <Avatar src={v.avatarUrl} name={v.displayName} className="w-10 h-10" />
                  <span>
                    <span className="block text-sm font-semibold">{v.username}</span>
                    <span className="block text-xs text-neutral-500">{v.displayName}</span>
                  </span>
                </button>
              ))
            )}
          </div>
        )}
      </div>
    </div>
  );
}
