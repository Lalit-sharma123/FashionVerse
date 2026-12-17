import { useEffect, useRef, useState } from 'react';
import { ImagePlus, Info, Loader2, X } from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import { uploadImage } from '../lib/uploads.ts';
import { MediaImage } from './MediaImage.tsx';

export const RESALE_CATEGORIES = [
  'Ethnic Wear',
  'Lehengas',
  'Sarees',
  'Kurtas',
  'Sherwanis',
  'Dresses',
  'Tops',
  'Shirts',
  'T-shirts',
  'Jeans',
  'Trousers',
  'Skirts',
  'Jackets',
  'Coats',
  'Shoes',
  'Bags',
  'Accessories',
  'Jewellery',
];

export const RESALE_SIZES = ['XS', 'S', 'M', 'L', 'XL', 'XXL', '3XL', 'Free size', '26', '28', '30', '32', '34', '36', '38', '40'];

export const RESALE_CONDITIONS: { id: string; label: string }[] = [
  { id: 'new_with_tags', label: 'New with tags' },
  { id: 'like_new', label: 'Like new' },
  { id: 'good', label: 'Good' },
  { id: 'fair', label: 'Fair' },
];

export const conditionLabel = (id: string) => RESALE_CONDITIONS.find((c) => c.id === id)?.label ?? id;

export const formatInr = (n: number) => `₹${n.toLocaleString('en-IN')}`;

export const RESALE_FEE_NOTE = 'FashionVerse fee: 10% on sales, 15% on rentals, charged when completed.';

const MAX_PRICE = 1_000_000;
const MAX_PHOTOS = 6;

/** Share of the original price a pre-loved piece usually sells for, by condition. */
const SALE_RANGE: Record<string, [number, number]> = {
  new_with_tags: [0.7, 0.85],
  like_new: [0.55, 0.7],
  good: [0.4, 0.6],
  fair: [0.25, 0.4],
};

interface WardrobeSource {
  id: number;
  name: string;
  category: string;
  brand: string;
  color: string;
  size: string;
  imageUrl: string;
  priceInr: number;
}

interface ListForResaleDialogProps {
  open: boolean;
  onClose: () => void;
  onListed?: () => void;
  wardrobeItem?: WardrobeSource;
}

const inputCls =
  'w-full px-3 py-2 text-sm rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 focus:outline-none focus:ring-2 focus:ring-violet-500/40 focus:border-violet-500';
const labelCls = 'block text-xs font-semibold mb-1 text-neutral-700 dark:text-neutral-300';

function roundTo(n: number, step: number) {
  return Math.max(step, Math.round(n / step) * step);
}

function isServableImage(url: string) {
  return url.startsWith('/uploads/') || url.startsWith('/src/assets/images/');
}

export function ListForResaleDialog({ open, onClose, onListed, wardrobeItem }: ListForResaleDialogProps) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('Ethnic Wear');
  const [brand, setBrand] = useState('');
  const [size, setSize] = useState('M');
  const [color, setColor] = useState('');
  const [condition, setCondition] = useState('like_new');
  const [listingType, setListingType] = useState<'sell' | 'rent' | 'both'>('sell');
  const [price, setPrice] = useState('');
  const [rentPerDay, setRentPerDay] = useState('');
  const [deposit, setDeposit] = useState('');
  const [city, setCity] = useState('');
  const [originalPrice, setOriginalPrice] = useState('');
  const [images, setImages] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const fileRef = useRef<HTMLInputElement>(null);

  // Reset the form each time the dialog opens (prefilled from the wardrobe item when given).
  useEffect(() => {
    if (!open) return;
    setTitle(wardrobeItem?.name.slice(0, 100) ?? '');
    setDescription('');
    setCategory(wardrobeItem?.category || 'Ethnic Wear');
    setBrand(wardrobeItem?.brand && wardrobeItem.brand !== 'Personal Piece' ? wardrobeItem.brand : '');
    setSize(wardrobeItem?.size || 'M');
    setColor(wardrobeItem?.color && wardrobeItem.color !== 'Neutral' ? wardrobeItem.color : '');
    setCondition('like_new');
    setListingType('sell');
    setPrice('');
    setRentPerDay('');
    setDeposit('');
    setOriginalPrice(wardrobeItem?.priceInr ? String(wardrobeItem.priceInr) : '');
    setImages(wardrobeItem?.imageUrl && isServableImage(wardrobeItem.imageUrl) ? [wardrobeItem.imageUrl] : []);
    setError('');
    setFieldErrors({});
  }, [open, wardrobeItem]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, saving, onClose]);

  if (!open) return null;

  const sells = listingType !== 'rent';
  const rents = listingType !== 'sell';
  const original = Number(originalPrice);
  const hasOriginal = Number.isInteger(original) && original > 0;
  const range = SALE_RANGE[condition] ?? SALE_RANGE.good;
  const saleHint = hasOriginal
    ? `${formatInr(roundTo(original * range[0], 50))} – ${formatInr(roundTo(original * range[1], 50))}`
    : '';
  const rentHint = hasOriginal
    ? `${formatInr(roundTo(original * 0.03, 50))} – ${formatInr(roundTo(original * 0.06, 50))}/day, deposit about ${formatInr(roundTo(original * 0.3, 100))}`
    : '';

  const addFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    const room = MAX_PHOTOS - images.length;
    if (room <= 0) {
      setError(`You can add up to ${MAX_PHOTOS} photos.`);
      return;
    }
    setUploading(true);
    setError('');
    try {
      const picked = Array.from(files).slice(0, room);
      const urls: string[] = [];
      for (const f of picked) urls.push(await uploadImage(f));
      setImages((prev) => [...prev, ...urls].slice(0, MAX_PHOTOS));
      if (files.length > room) setError(`Only the first ${room} photo(s) were added (max ${MAX_PHOTOS}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const parsePrice = (v: string) => {
    const t = v.trim();
    if (!/^\d+$/.test(t)) return NaN;
    return Number(t);
  };

  const validate = () => {
    const errs: Record<string, string> = {};
    const t = title.trim();
    if (t.length < 3 || t.length > 100) errs.title = 'Title must be 3 to 100 characters.';
    if (!category) errs.category = 'Choose a category.';
    if (!/^[A-Za-z0-9 .,/()+-]{1,20}$/.test(size.trim())) errs.size = 'Enter a size such as S, M, XL or 32.';
    if (!/^[\p{L} .'-]{2,60}$/u.test(city.trim())) errs.city = 'Enter your city (letters only).';
    if (sells) {
      const p = parsePrice(price);
      if (!(p > 0 && p <= MAX_PRICE)) errs.price = `Enter a price between ₹1 and ${formatInr(MAX_PRICE)}.`;
    }
    if (rents) {
      const r = parsePrice(rentPerDay);
      if (!(r > 0 && r <= MAX_PRICE)) errs.rentPerDay = `Enter a rent per day between ₹1 and ${formatInr(MAX_PRICE)}.`;
      if (deposit.trim()) {
        const d = parsePrice(deposit);
        if (!(d >= 0 && d <= MAX_PRICE)) errs.deposit = 'Deposit must be a whole number of rupees.';
      }
    }
    if (description.length > 1000) errs.description = 'Keep the description under 1000 characters.';
    if (images.length < 1) errs.images = 'Add at least one photo.';
    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!validate()) {
      setError('Please fix the highlighted fields.');
      return;
    }
    setSaving(true);
    try {
      const body: Record<string, unknown> = {
        title: title.trim(),
        description: description.trim(),
        category,
        brand: brand.trim(),
        size: size.trim(),
        color: color.trim(),
        condition,
        listingType,
        city: city.trim(),
        imageUrls: images,
      };
      if (sells) body.priceInr = parsePrice(price);
      if (rents) {
        body.rentPerDayInr = parsePrice(rentPerDay);
        body.depositInr = deposit.trim() ? parsePrice(deposit) : 0;
      }
      if (wardrobeItem) body.wardrobeItemId = wardrobeItem.id;
      const res = await authFetch('/api/v1/resale/listings', { method: 'POST', body: JSON.stringify(body) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Could not create the listing.');
      onListed?.();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create the listing.');
    } finally {
      setSaving(false);
    }
  };

  const fieldError = (key: string) =>
    fieldErrors[key] ? <p className="mt-1 text-xs text-red-600 dark:text-red-400">{fieldErrors[key]}</p> : null;

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/60 flex items-end sm:items-center justify-center sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="list-resale-title"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !saving) onClose();
      }}
    >
      <div className="w-full sm:max-w-lg max-h-[92dvh] flex flex-col bg-white dark:bg-neutral-950 rounded-t-2xl sm:rounded-xl border border-neutral-200 dark:border-neutral-800 shadow-xl">
        <div className="flex items-center justify-between px-4 h-12 shrink-0 border-b border-neutral-200 dark:border-neutral-800">
          <button type="button" onClick={onClose} disabled={saving} aria-label="Close">
            <X className="w-5 h-5" />
          </button>
          <p id="list-resale-title" className="font-semibold text-sm">
            {wardrobeItem ? 'Sell or rent this piece' : 'List an item'}
          </p>
          <span className="w-5" />
        </div>

        <form onSubmit={submit} noValidate className="flex-1 overflow-y-auto px-4 py-4 space-y-4 text-sm">
          {/* Photos */}
          <div>
            <span className={labelCls}>
              Photos <span className="font-normal text-neutral-500">({images.length}/{MAX_PHOTOS})</span>
            </span>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {images.map((url, i) => (
                <div key={url} className="relative w-20 h-24 shrink-0 rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900">
                  <MediaImage src={url} alt={`Photo ${i + 1}`} className="w-full h-full object-cover" />
                  {i === 0 && (
                    <span className="absolute bottom-1 left-1 px-1.5 py-0.5 rounded bg-black/60 text-white text-[10px]">Cover</span>
                  )}
                  <button
                    type="button"
                    onClick={() => setImages((prev) => prev.filter((u) => u !== url))}
                    className="absolute top-1 right-1 w-5 h-5 rounded-full bg-black/60 text-white flex items-center justify-center"
                    aria-label={`Remove photo ${i + 1}`}
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              ))}
              {images.length < MAX_PHOTOS && (
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  disabled={uploading}
                  className="w-20 h-24 shrink-0 rounded-lg border-2 border-dashed border-neutral-300 dark:border-neutral-700 flex flex-col items-center justify-center gap-1 text-neutral-500 hover:border-violet-500 hover:text-violet-600"
                >
                  {uploading ? <Loader2 className="w-5 h-5 animate-spin" /> : <ImagePlus className="w-5 h-5" />}
                  <span className="text-[11px]">{uploading ? 'Uploading' : 'Add photo'}</span>
                </button>
              )}
            </div>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={(e) => addFiles(e.target.files)}
            />
            {fieldError('images')}
          </div>

          <div>
            <label className={labelCls} htmlFor="rs-title">Title</label>
            <input
              id="rs-title"
              className={inputCls}
              value={title}
              maxLength={100}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Red Banarasi silk lehenga"
            />
            {fieldError('title')}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className={labelCls} htmlFor="rs-category">Category</label>
              <select id="rs-category" className={inputCls} value={category} onChange={(e) => setCategory(e.target.value)}>
                {[...new Set([category, ...RESALE_CATEGORIES])].filter(Boolean).map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              {fieldError('category')}
            </div>
            <div>
              <label className={labelCls} htmlFor="rs-size">Size</label>
              <input
                id="rs-size"
                className={inputCls}
                value={size}
                maxLength={20}
                list="rs-size-list"
                onChange={(e) => setSize(e.target.value)}
              />
              <datalist id="rs-size-list">
                {RESALE_SIZES.map((s) => <option key={s} value={s} />)}
              </datalist>
              {fieldError('size')}
            </div>
            <div>
              <label className={labelCls} htmlFor="rs-brand">Brand <span className="font-normal text-neutral-500">(optional)</span></label>
              <input id="rs-brand" className={inputCls} value={brand} maxLength={60} onChange={(e) => setBrand(e.target.value)} />
            </div>
            <div>
              <label className={labelCls} htmlFor="rs-color">Colour <span className="font-normal text-neutral-500">(optional)</span></label>
              <input id="rs-color" className={inputCls} value={color} maxLength={30} onChange={(e) => setColor(e.target.value)} />
            </div>
          </div>

          <div>
            <span className={labelCls}>Condition</span>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {RESALE_CONDITIONS.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setCondition(c.id)}
                  aria-pressed={condition === c.id}
                  className={`px-2 py-2 rounded-lg border text-xs font-medium ${
                    condition === c.id
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300'
                      : 'border-neutral-300 dark:border-neutral-700 hover:bg-neutral-50 dark:hover:bg-neutral-900'
                  }`}
                >
                  {c.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <span className={labelCls}>I want to</span>
            <div className="grid grid-cols-3 gap-2">
              {(
                [
                  ['sell', 'Sell'],
                  ['rent', 'Rent out'],
                  ['both', 'Both'],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setListingType(id)}
                  aria-pressed={listingType === id}
                  className={`px-2 py-2 rounded-lg border text-xs font-medium ${
                    listingType === id
                      ? 'border-violet-600 bg-violet-50 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300'
                      : 'border-neutral-300 dark:border-neutral-700 hover:bg-neutral-50 dark:hover:bg-neutral-900'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            {rents && (
              <p className="mt-1 text-xs text-neutral-500">Renting works well for wedding wear and lehengas.</p>
            )}
          </div>

          <div>
            <label className={labelCls} htmlFor="rs-original">
              Original price <span className="font-normal text-neutral-500">(optional, for a price suggestion)</span>
            </label>
            <input
              id="rs-original"
              className={inputCls}
              inputMode="numeric"
              value={originalPrice}
              onChange={(e) => setOriginalPrice(e.target.value.replace(/[^\d]/g, ''))}
              placeholder="₹"
            />
            {hasOriginal && (
              <div className="mt-2 flex gap-2 rounded-lg bg-violet-50 dark:bg-violet-950/40 text-violet-900 dark:text-violet-200 px-3 py-2 text-xs">
                <Info className="w-4 h-4 shrink-0 mt-0.5" />
                <div className="space-y-0.5">
                  {sells && <p>Suggested price for {conditionLabel(condition).toLowerCase()} condition: {saleHint}</p>}
                  {rents && <p>Suggested rent: {rentHint}</p>}
                </div>
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            {sells && (
              <div>
                <label className={labelCls} htmlFor="rs-price">Selling price (₹)</label>
                <input
                  id="rs-price"
                  className={inputCls}
                  inputMode="numeric"
                  value={price}
                  onChange={(e) => setPrice(e.target.value.replace(/[^\d]/g, ''))}
                />
                {fieldError('price')}
              </div>
            )}
            {rents && (
              <>
                <div>
                  <label className={labelCls} htmlFor="rs-rent">Rent per day (₹)</label>
                  <input
                    id="rs-rent"
                    className={inputCls}
                    inputMode="numeric"
                    value={rentPerDay}
                    onChange={(e) => setRentPerDay(e.target.value.replace(/[^\d]/g, ''))}
                  />
                  {fieldError('rentPerDay')}
                </div>
                <div>
                  <label className={labelCls} htmlFor="rs-deposit">
                    Deposit (₹) <span className="font-normal text-neutral-500">(optional)</span>
                  </label>
                  <input
                    id="rs-deposit"
                    className={inputCls}
                    inputMode="numeric"
                    value={deposit}
                    onChange={(e) => setDeposit(e.target.value.replace(/[^\d]/g, ''))}
                  />
                  {fieldError('deposit')}
                </div>
              </>
            )}
            <div>
              <label className={labelCls} htmlFor="rs-city">City</label>
              <input
                id="rs-city"
                className={inputCls}
                value={city}
                maxLength={60}
                onChange={(e) => setCity(e.target.value)}
                placeholder="e.g. Jaipur"
              />
              {fieldError('city')}
            </div>
          </div>

          <div>
            <label className={labelCls} htmlFor="rs-desc">Description <span className="font-normal text-neutral-500">(optional)</span></label>
            <textarea
              id="rs-desc"
              className={`${inputCls} min-h-[80px]`}
              value={description}
              maxLength={1000}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Fabric, fit, how many times worn, any flaws…"
            />
            {fieldError('description')}
          </div>

          <p className="flex gap-2 text-xs text-neutral-500">
            <Info className="w-4 h-4 shrink-0" />
            <span>{RESALE_FEE_NOTE} Payment is settled directly with the buyer for now.</span>
          </p>

          {error && (
            <p role="alert" className="rounded-lg bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300 px-3 py-2 text-xs">
              {error}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1 pb-2">
            <button
              type="button"
              onClick={onClose}
              disabled={saving}
              className="px-4 py-2 rounded-lg text-sm font-semibold bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving || uploading}
              className="px-4 py-2 rounded-lg text-sm font-semibold bg-violet-600 hover:bg-violet-700 text-white disabled:opacity-60 inline-flex items-center gap-2"
            >
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}
              {saving ? 'Listing…' : 'Publish listing'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
