import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown, ImagePlus, Loader2, Plus, Shirt, ShoppingBag, Sparkles, X } from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import { uploadImage } from '../lib/uploads.ts';
import {
  canonicalCategory,
  isFashionRelated,
  LOOK_TYPES,
  OCCASIONS,
  STYLE_CATEGORIES,
  suggestHashtags,
  type LookType,
  type WornPiece,
} from '../lib/fashionSocial.ts';
import type { Product, UserProfile, WardrobeItem } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

const SAMPLE_LOOKS = [
  { label: 'Festive silk', url: '/src/assets/images/look_festive_silk_1797397570962.jpg' },
  { label: 'Street tailoring', url: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg' },
  { label: 'Monochrome', url: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg' },
];

const MAX_PHOTOS = 5;

const CAPTION_PROMPTS: Record<LookType, string> = {
  ootd: 'Where you wore it, how it felt, the detail you love most…',
  fit_check: 'What do you want feedback on? Fit, colours, shoes, proportions…',
  style_tip: 'The rule or trick, and how this look shows it…',
  haul: 'What you picked up, where from, and what you will pair it with…',
  grwm: 'Walk us through it: base layer, statement piece, finishing touch…',
  thrift_find: 'Where you found it, what you paid, how you restyled it…',
};

const INPUT =
  'w-full px-3 py-2.5 text-sm rounded-xl border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900 focus:outline-none focus:ring-2 focus:ring-violet-500/40';

interface LookComposerProps {
  currentUser: UserProfile;
  products: Product[];
  onClose: () => void;
  onPublished: (status: 'published' | 'draft' | 'scheduled') => void;
}

export function LookComposer({ currentUser, products, onClose, onPublished }: LookComposerProps) {
  const [photos, setPhotos] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [lookType, setLookType] = useState<LookType>('ootd');
  const [title, setTitle] = useState('');
  const [caption, setCaption] = useState('');
  const [category, setCategory] = useState<string>(
    () => [...(currentUser.favoriteStyles ?? []), ...(currentUser.fashionInterests ?? [])]
      .map((s) => canonicalCategory(s))
      .find(Boolean) ?? 'Streetwear',
  );
  const [occasion, setOccasion] = useState('');
  const [pieces, setPieces] = useState<WornPiece[]>([]);
  const [productIds, setProductIds] = useState<number[]>([]);
  const [hashtags, setHashtags] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState('');
  const [pieceSource, setPieceSource] = useState<'closet' | 'shop' | 'manual' | null>(null);
  const [wardrobe, setWardrobe] = useState<WardrobeItem[] | null>(null);
  const [manual, setManual] = useState({ name: '', brand: '', color: '' });
  const [mentions, setMentions] = useState('');
  const [location, setLocation] = useState(currentUser.location || '');
  const [videoUrl, setVideoUrl] = useState('');
  const [visibility, setVisibility] = useState<'public' | 'private'>('public');
  const [scheduledAt, setScheduledAt] = useState('');
  const [isSponsored, setIsSponsored] = useState(false);
  const [sponsorBrandName, setSponsorBrandName] = useState('');
  const [submitting, setSubmitting] = useState<null | 'published' | 'draft' | 'scheduled'>(null);
  const [error, setError] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);

  useEffect(() => {
    if (pieceSource !== 'closet' || wardrobe) return;
    authFetch('/api/v1/wardrobe')
      .then((r) => (r.ok ? r.json() : { items: [] }))
      .then((d) => setWardrobe(d.items || []))
      .catch(() => setWardrobe([]));
  }, [pieceSource, wardrobe]);

  const suggested = useMemo(
    () => suggestHashtags({ lookType, category, occasion, wornPieces: pieces }).filter((t) => !hashtags.includes(t)),
    [lookType, category, occasion, pieces, hashtags],
  );

  const onTopic = isFashionRelated({ title, caption, hashtags, wornPieces: pieces, taggedProductIds: productIds });
  const ready = photos.length > 0 && title.trim() && caption.trim();

  const addFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    setError('');
    setUploading(true);
    try {
      const room = MAX_PHOTOS - photos.length;
      for (const file of [...files].slice(0, room)) {
        const url = await uploadImage(file);
        setPhotos((prev) => (prev.length < MAX_PHOTOS ? [...prev, url] : prev));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const addPiece = (piece: WornPiece) => {
    setPieces((prev) =>
      prev.some((p) => p.name === piece.name && p.brand === piece.brand) || prev.length >= 8 ? prev : [...prev, piece],
    );
  };

  const toggleProduct = (prod: Product) => {
    if (productIds.includes(prod.id)) {
      setProductIds((prev) => prev.filter((id) => id !== prod.id));
      setPieces((prev) => prev.filter((p) => p.productId !== prod.id));
      return;
    }
    setProductIds((prev) => [...prev, prod.id].slice(0, 8));
    addPiece({
      name: prod.name,
      brand: prod.brandName || '',
      category: prod.category,
      color: prod.colors?.[0] || '',
      productId: prod.id,
    });
  };

  const removePiece = (idx: number) => {
    const piece = pieces[idx];
    setPieces((prev) => prev.filter((_, i) => i !== idx));
    if (piece?.productId) setProductIds((prev) => prev.filter((id) => id !== piece.productId));
  };

  const addTag = (raw: string) => {
    const t = raw.replace(/^#/, '').toLowerCase().replace(/[^a-z0-9_]/g, '');
    if (t && !hashtags.includes(t) && hashtags.length < 8) setHashtags((prev) => [...prev, t]);
  };

  const submit = async (status: 'published' | 'draft' | 'scheduled') => {
    if (!ready) {
      setError(photos.length ? 'Give your look a title and a caption.' : 'Add at least one photo of the look.');
      return;
    }
    if (status === 'scheduled' && !scheduledAt) {
      setError('Pick a date and time to schedule this look.');
      return;
    }
    setSubmitting(status);
    setError('');
    try {
      const res = await authFetch('/api/v1/posts', {
        method: 'POST',
        body: JSON.stringify({
          title,
          caption,
          imageUrl: photos[0],
          mediaUrls: photos,
          videoUrl: videoUrl.trim(),
          category,
          lookType,
          occasion,
          wornPieces: pieces,
          hashtags,
          taggedProductIds: productIds,
          taggedBrandNames: [...new Set(pieces.map((p) => p.brand).filter(Boolean))],
          taggedCreatorUsernames: mentions
            .split(/[\s,]+/)
            .map((s) => s.replace(/^@/, '').trim())
            .filter(Boolean),
          isSponsored,
          sponsorBrandName,
          location,
          visibility,
          scheduledAt: status === 'scheduled' ? new Date(scheduledAt).toISOString() : null,
          status,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not share the look.');
      onPublished(status);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not share the look.');
    } finally {
      setSubmitting(null);
    }
  };

  const activeType = LOOK_TYPES.find((t) => t.id === lookType)!;

  return createPortal(
    <div
      className="fixed inset-0 z-[60] bg-black/55 backdrop-blur-sm flex items-end sm:items-center justify-center sm:p-4"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="look-composer-title"
        className="w-full sm:max-w-3xl max-h-[94vh] flex flex-col bg-[#FBF9F6] dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-t-3xl sm:rounded-3xl shadow-2xl overflow-hidden"
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-3 px-5 sm:px-6 py-4 border-b border-[#E7E2DA] dark:border-zinc-800">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">
              New post
            </p>
            <h2 id="look-composer-title" className="font-editorial text-2xl font-semibold leading-tight">
              Share a look
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-full hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
            aria-label="Close"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">
          <div className="grid md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
            {/* Photos */}
            <div className="p-5 sm:p-6 md:border-r border-[#E7E2DA] dark:border-zinc-800 space-y-3 md:sticky md:top-0 md:self-start">
              <div className="relative aspect-[4/5] rounded-2xl overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900">
                {photos[0] ? (
                  <>
                    <MediaImage src={photos[0]} alt="Cover photo" className="w-full h-full object-cover" />
                    <span className="absolute top-3 left-3 px-2.5 py-1 rounded-full bg-black/65 text-white text-xs font-semibold">
                      {activeType.emoji} {activeType.label}
                    </span>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => fileRef.current?.click()}
                    disabled={uploading}
                    className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-center px-6 hover:bg-[#E7E2DA]/60 dark:hover:bg-zinc-800/60 transition-colors"
                  >
                    {uploading ? (
                      <Loader2 className="w-8 h-8 animate-spin text-violet-700" />
                    ) : (
                      <ImagePlus className="w-9 h-9 text-violet-700 dark:text-violet-400" strokeWidth={1.5} />
                    )}
                    <span className="font-semibold">Add photos of your look</span>
                    <span className="text-xs text-neutral-500">Up to {MAX_PHOTOS}. Full-length shots work best.</span>
                  </button>
                )}
              </div>
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                multiple
                className="hidden"
                onChange={(e) => void addFiles(e.target.files)}
              />
              <div className="flex gap-2">
                {photos.map((url, i) => (
                  <div key={url} className="relative w-14 h-[70px] rounded-lg overflow-hidden bg-neutral-200 shrink-0">
                    <MediaImage src={url} alt={`Photo ${i + 1}`} className="w-full h-full object-cover" />
                    <button
                      type="button"
                      onClick={() => setPhotos((prev) => prev.filter((p) => p !== url))}
                      className="absolute top-0.5 right-0.5 w-5 h-5 rounded-full bg-black/70 text-white flex items-center justify-center"
                      aria-label={`Remove photo ${i + 1}`}
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                ))}
                {photos.length > 0 && photos.length < MAX_PHOTOS && (
                  <button
                    type="button"
                    onClick={() => fileRef.current?.click()}
                    disabled={uploading}
                    className="w-14 h-[70px] rounded-lg border border-dashed border-[#C9C0B3] dark:border-zinc-700 flex items-center justify-center text-neutral-500 hover:text-violet-700 shrink-0"
                    aria-label="Add another photo"
                  >
                    {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-5 h-5" />}
                  </button>
                )}
              </div>
              {photos.length === 0 && (
                <div>
                  <p className="text-xs text-neutral-500 mb-1.5">No photo handy? Start from a sample look:</p>
                  <div className="flex gap-2">
                    {SAMPLE_LOOKS.map((s) => (
                      <button
                        key={s.url}
                        type="button"
                        onClick={() => setPhotos([s.url])}
                        className="group relative w-14 h-[70px] rounded-lg overflow-hidden shrink-0 ring-1 ring-[#E7E2DA] dark:ring-zinc-800"
                        title={s.label}
                      >
                        <MediaImage src={s.url} alt={s.label} className="w-full h-full object-cover group-hover:scale-105 transition-transform" />
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Details */}
            <div className="p-5 sm:p-6 space-y-5">
              <fieldset>
                <legend className="text-xs font-semibold mb-2">What are you sharing?</legend>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {LOOK_TYPES.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setLookType(t.id)}
                      aria-pressed={lookType === t.id}
                      className={`text-left px-3 py-2 rounded-xl border transition-colors ${
                        lookType === t.id
                          ? 'border-violet-700 bg-violet-50 dark:bg-violet-950/50 dark:border-violet-500'
                          : 'border-[#E7E2DA] dark:border-zinc-800 hover:border-[#C9C0B3]'
                      }`}
                    >
                      <span className="block text-sm font-semibold">
                        {t.emoji} {t.label}
                      </span>
                      <span className="block text-[11px] text-neutral-500 leading-snug">{t.hint}</span>
                    </button>
                  ))}
                </div>
              </fieldset>

              <div className="space-y-3">
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  maxLength={140}
                  placeholder="Name this look, e.g. Linen co-ord for a monsoon brunch"
                  className={INPUT}
                  aria-label="Look title"
                />
                <textarea
                  value={caption}
                  onChange={(e) => setCaption(e.target.value)}
                  maxLength={1000}
                  rows={3}
                  placeholder={CAPTION_PROMPTS[lookType]}
                  className={INPUT}
                  aria-label="Caption"
                />
              </div>

              {/* Pieces */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <p className="text-xs font-semibold">What I'm wearing</p>
                  <span className="text-[11px] text-neutral-500">{pieces.length}/8 pieces</span>
                </div>
                {pieces.length > 0 && (
                  <ul className="flex flex-wrap gap-1.5 mb-2">
                    {pieces.map((p, i) => (
                      <li
                        key={`${p.name}-${i}`}
                        className="inline-flex max-w-full items-center gap-1.5 pl-2.5 pr-1 py-1 rounded-full bg-white dark:bg-zinc-900 border border-[#E7E2DA] dark:border-zinc-800 text-xs"
                      >
                        {p.productId ? <ShoppingBag className="w-3 h-3 shrink-0 text-violet-700" /> : <Shirt className="w-3 h-3 shrink-0 text-neutral-500" />}
                        <span className="font-medium truncate">{p.name}</span>
                        {p.brand && <span className="text-neutral-500 whitespace-nowrap">· {p.brand}</span>}
                        <button
                          type="button"
                          onClick={() => removePiece(i)}
                          className="w-5 h-5 shrink-0 rounded-full hover:bg-neutral-100 dark:hover:bg-zinc-800 flex items-center justify-center"
                          aria-label={`Remove ${p.name}`}
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <div className="flex flex-wrap gap-1.5">
                  {(
                    [
                      { id: 'closet', label: 'From my wardrobe', icon: Shirt },
                      { id: 'shop', label: 'Tag a shop product', icon: ShoppingBag },
                      { id: 'manual', label: 'Type a piece', icon: Plus },
                    ] as const
                  ).map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => setPieceSource(pieceSource === s.id ? null : s.id)}
                      aria-expanded={pieceSource === s.id}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
                        pieceSource === s.id
                          ? 'bg-neutral-900 text-white border-neutral-900 dark:bg-white dark:text-black dark:border-white'
                          : 'border-[#D7D0C5] dark:border-zinc-700 hover:bg-white dark:hover:bg-zinc-900'
                      }`}
                    >
                      <s.icon className="w-3.5 h-3.5" />
                      {s.label}
                    </button>
                  ))}
                </div>

                {pieceSource === 'closet' && (
                  <div className="mt-2 p-2 rounded-xl border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-zinc-900">
                    {wardrobe === null ? (
                      <p className="p-2 text-xs text-neutral-500">Opening your wardrobe…</p>
                    ) : wardrobe.length === 0 ? (
                      <p className="p-2 text-xs text-neutral-500">Your wardrobe is empty. Add pieces in Wardrobe, or type one in.</p>
                    ) : (
                      <div className="flex gap-2 overflow-x-auto no-scrollbar">
                        {wardrobe.map((w) => {
                          const picked = pieces.some((p) => p.name === w.name && p.brand === w.brand);
                          return (
                            <button
                              key={w.id}
                              type="button"
                              onClick={() =>
                                picked
                                  ? setPieces((prev) => prev.filter((p) => !(p.name === w.name && p.brand === w.brand)))
                                  : addPiece({ name: w.name, brand: w.brand, category: w.category, color: w.color })
                              }
                              aria-pressed={picked}
                              className={`w-20 shrink-0 text-left rounded-lg p-1 ${picked ? 'ring-2 ring-violet-600' : 'hover:bg-neutral-50 dark:hover:bg-zinc-800'}`}
                            >
                              <span className="block aspect-[4/5] rounded-md overflow-hidden bg-neutral-100 dark:bg-zinc-800">
                                <MediaImage src={w.imageUrl} alt={w.name} className="w-full h-full object-cover" fallbackLabel={w.name[0]} />
                              </span>
                              <span className="block mt-1 text-[11px] leading-tight line-clamp-2">{w.name}</span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}

                {pieceSource === 'shop' && (
                  <div className="mt-2 p-2 rounded-xl border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-zinc-900">
                    <div className="flex gap-2 overflow-x-auto no-scrollbar">
                      {products.map((prod) => {
                        const picked = productIds.includes(prod.id);
                        return (
                          <button
                            key={prod.id}
                            type="button"
                            onClick={() => toggleProduct(prod)}
                            aria-pressed={picked}
                            className={`w-24 shrink-0 text-left rounded-lg p-1 ${picked ? 'ring-2 ring-violet-600' : 'hover:bg-neutral-50 dark:hover:bg-zinc-800'}`}
                          >
                            <span className="block aspect-[4/5] rounded-md overflow-hidden bg-neutral-100 dark:bg-zinc-800">
                              <MediaImage src={prod.imageUrl} alt={prod.name} className="w-full h-full object-cover" />
                            </span>
                            <span className="block mt-1 text-[11px] leading-tight line-clamp-2">{prod.name}</span>
                            <span className="block text-[11px] text-neutral-500 tabular-nums">₹{prod.priceInr.toLocaleString('en-IN')}</span>
                          </button>
                        );
                      })}
                    </div>
                    <p className="px-1 pt-1.5 text-[11px] text-neutral-500">Tagged products appear in "Shop the look" on your post.</p>
                  </div>
                )}

                {pieceSource === 'manual' && (
                  <form
                    className="mt-2 grid grid-cols-[1fr_1fr_auto] sm:grid-cols-[2fr_1.3fr_1fr_auto] gap-2"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!manual.name.trim()) return;
                      addPiece({ name: manual.name.trim(), brand: manual.brand.trim(), color: manual.color.trim(), category: '' });
                      setManual({ name: '', brand: '', color: '' });
                    }}
                  >
                    <input
                      value={manual.name}
                      onChange={(e) => setManual({ ...manual, name: e.target.value })}
                      placeholder="Piece, e.g. Ivory linen shirt"
                      className={`${INPUT} col-span-3 sm:col-span-1`}
                      aria-label="Piece name"
                    />
                    <input
                      value={manual.brand}
                      onChange={(e) => setManual({ ...manual, brand: e.target.value })}
                      placeholder="Brand"
                      className={INPUT}
                      aria-label="Brand"
                    />
                    <input
                      value={manual.color}
                      onChange={(e) => setManual({ ...manual, color: e.target.value })}
                      placeholder="Colour"
                      className={INPUT}
                      aria-label="Colour"
                    />
                    <button type="submit" className="px-3 rounded-xl bg-neutral-900 text-white dark:bg-white dark:text-black text-sm font-semibold">
                      Add
                    </button>
                  </form>
                )}
              </div>

              {/* Style + occasion */}
              <div className="grid sm:grid-cols-2 gap-4">
                <label className="block">
                  <span className="block text-xs font-semibold mb-1.5">Style</span>
                  <select value={category} onChange={(e) => setCategory(e.target.value)} className={INPUT}>
                    {STYLE_CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block">
                  <span className="block text-xs font-semibold mb-1.5">Worn for</span>
                  <select value={occasion} onChange={(e) => setOccasion(e.target.value)} className={INPUT}>
                    <option value="">Any occasion</option>
                    {OCCASIONS.map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              {/* Hashtags */}
              <div>
                <p className="text-xs font-semibold mb-1.5">Hashtags</p>
                <div className="flex flex-wrap items-center gap-1.5 p-2 rounded-xl border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900">
                  {hashtags.map((t) => (
                    <span key={t} className="inline-flex items-center gap-1 pl-2 pr-1 py-0.5 rounded-full bg-violet-50 dark:bg-violet-950/60 text-violet-800 dark:text-violet-200 text-xs">
                      #{t}
                      <button type="button" onClick={() => setHashtags((prev) => prev.filter((x) => x !== t))} aria-label={`Remove #${t}`}>
                        <X className="w-3 h-3" />
                      </button>
                    </span>
                  ))}
                  <input
                    value={tagInput}
                    onChange={(e) => setTagInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ',' || e.key === ' ') {
                        e.preventDefault();
                        addTag(tagInput);
                        setTagInput('');
                      } else if (e.key === 'Backspace' && !tagInput && hashtags.length) {
                        setHashtags((prev) => prev.slice(0, -1));
                      }
                    }}
                    onBlur={() => {
                      addTag(tagInput);
                      setTagInput('');
                    }}
                    placeholder={hashtags.length ? '' : 'Add a tag and press Enter'}
                    className="flex-1 min-w-[8rem] bg-transparent text-sm px-1 py-0.5 focus:outline-none"
                    aria-label="Add hashtag"
                  />
                </div>
                {suggested.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-violet-700" />
                    {suggested.map((t) => (
                      <button
                        key={t}
                        type="button"
                        onClick={() => addTag(t)}
                        className="px-2 py-0.5 rounded-full text-xs text-violet-800 dark:text-violet-300 hover:bg-violet-50 dark:hover:bg-violet-950/50"
                      >
                        +#{t}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* More options */}
              <details className="group rounded-xl border border-[#E7E2DA] dark:border-zinc-800">
                <summary className="flex items-center justify-between cursor-pointer list-none px-4 py-3 text-sm font-semibold">
                  More options
                  <span className="flex items-center gap-2 text-xs font-normal text-neutral-500">
                    <span className="hidden sm:inline">Mentions, location, video, audience</span>
                    <ChevronDown className="w-4 h-4 transition-transform group-open:rotate-180" />
                  </span>
                </summary>
                <div className="px-4 pb-4 space-y-3">
                  <div className="grid sm:grid-cols-2 gap-3">
                    <input value={mentions} onChange={(e) => setMentions(e.target.value)} placeholder="Tag stylists or friends: @ananya" className={INPUT} aria-label="Mentions" />
                    <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="Location" className={INPUT} aria-label="Location" />
                  </div>
                  <input value={videoUrl} onChange={(e) => setVideoUrl(e.target.value)} placeholder="Video link (https://…) for a try-on or GRWM clip" className={INPUT} aria-label="Video link" />
                  <div className="grid sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="block text-xs font-semibold mb-1.5">Who can see it</span>
                      <select value={visibility} onChange={(e) => setVisibility(e.target.value as 'public' | 'private')} className={INPUT}>
                        <option value="public">Everyone</option>
                        <option value="private">Followers only</option>
                      </select>
                    </label>
                    <label className="block">
                      <span className="block text-xs font-semibold mb-1.5">Schedule for later</span>
                      <input type="datetime-local" value={scheduledAt} onChange={(e) => setScheduledAt(e.target.value)} className={INPUT} />
                    </label>
                  </div>
                  <label className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={isSponsored} onChange={(e) => setIsSponsored(e.target.checked)} className="accent-violet-700" />
                    Paid partnership with a brand
                  </label>
                  {isSponsored && (
                    <input value={sponsorBrandName} onChange={(e) => setSponsorBrandName(e.target.value)} placeholder="Brand name" className={INPUT} aria-label="Sponsor brand" />
                  )}
                </div>
              </details>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 sm:px-6 py-3.5 border-t border-[#E7E2DA] dark:border-zinc-800 bg-white/70 dark:bg-zinc-950/60 space-y-2">
          {error && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              {error}
            </p>
          )}
          {!error && ready && !onTopic && (
            <p className="text-xs text-amber-700 dark:text-amber-300">
              FashionVerse is for style. Add a piece you're wearing or describe the outfit so the look can be shared.
            </p>
          )}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => void submit('draft')}
              disabled={submitting !== null}
              className="px-4 py-2.5 rounded-full text-sm font-semibold hover:bg-[#EFEAE2] dark:hover:bg-zinc-800 disabled:opacity-50"
            >
              {submitting === 'draft' ? 'Saving…' : 'Save draft'}
            </button>
            {scheduledAt ? (
              <button
                type="button"
                onClick={() => void submit('scheduled')}
                disabled={submitting !== null}
                className="px-5 py-2.5 rounded-full bg-violet-700 hover:bg-violet-800 text-white text-sm font-semibold disabled:opacity-50"
              >
                {submitting === 'scheduled' ? 'Scheduling…' : 'Schedule look'}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void submit('published')}
                disabled={submitting !== null || uploading}
                className="px-5 py-2.5 rounded-full bg-violet-700 hover:bg-violet-800 text-white text-sm font-semibold disabled:opacity-50"
              >
                {submitting === 'published' ? 'Sharing…' : 'Share look'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
