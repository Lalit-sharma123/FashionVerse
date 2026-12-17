import { useCallback, useEffect, useState } from 'react';
import {
  BadgeCheck,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Eye,
  Info,
  Loader2,
  MapPin,
  MessageCircle,
  Plus,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Tag,
  X,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { UserProfile } from '../types/fashionverse.ts';
import {
  ListForResaleDialog,
  RESALE_CATEGORIES,
  RESALE_FEE_NOTE,
  RESALE_SIZES,
  conditionLabel,
  formatInr,
} from './ListForResaleDialog.tsx';
import { MediaImage } from './MediaImage.tsx';

interface ResaleViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  onOpenMessages: (userId: number) => void;
}

interface PersonLite {
  id: number;
  username: string;
  displayName: string;
  avatarUrl: string;
  isVerified: boolean;
}

interface Listing {
  id: number;
  sellerId: number;
  title: string;
  description: string;
  category: string;
  brand: string;
  size: string;
  color: string;
  condition: string;
  listingType: 'sell' | 'rent' | 'both';
  priceInr: number;
  rentPerDayInr: number;
  depositInr: number;
  city: string;
  imageUrls: string[];
  status: 'active' | 'reserved' | 'sold' | 'removed';
  viewsCount: number;
  createdAt: string;
  seller?: PersonLite;
}

interface ResaleRequest {
  id: number;
  listingId: number;
  buyerId: number;
  requestType: 'buy' | 'rent';
  offerInr: number;
  rentFrom: string;
  rentTo: string;
  message: string;
  status: 'pending' | 'accepted' | 'declined' | 'cancelled' | 'completed';
  commissionInr: number;
  createdAt: string;
  buyer?: PersonLite;
  listing?: Pick<
    Listing,
    'id' | 'title' | 'imageUrls' | 'listingType' | 'priceInr' | 'rentPerDayInr' | 'depositInr' | 'city' | 'status' | 'seller'
  >;
}

type MyListing = Listing & { requests: ResaleRequest[] };

const PAGE_SIZE = 24;

const STATUS_STYLES: Record<string, string> = {
  active: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300',
  reserved: 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300',
  sold: 'bg-neutral-200 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300',
  removed: 'bg-neutral-200 text-neutral-500 dark:bg-neutral-800 dark:text-neutral-400',
  pending: 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300',
  accepted: 'bg-violet-50 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300',
  declined: 'bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-300',
  cancelled: 'bg-neutral-200 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-400',
  completed: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300',
};

function StatusChip({ status }: { status: string }) {
  return (
    <span className={`inline-block px-2 py-0.5 rounded-full text-[11px] font-semibold capitalize ${STATUS_STYLES[status] ?? STATUS_STYLES.cancelled}`}>
      {status}
    </span>
  );
}

const selectCls =
  'px-3 py-2 text-sm rounded-lg border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 focus:outline-none focus:ring-2 focus:ring-violet-500/40';

/** Local date (the user's day) as YYYY-MM-DD. */
function todayStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function dayNumber(s: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
  const [y, m, d] = s.split('-').map(Number);
  const t = Date.UTC(y, m - 1, d);
  return Number.isNaN(t) ? null : t / 86_400_000;
}

function prettyDate(s: string) {
  const n = dayNumber(s);
  if (n === null) return s;
  return new Date(n * 86_400_000).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' });
}

function rentalDays(from: string, to: string) {
  const a = dayNumber(from);
  const b = dayNumber(to);
  return a === null || b === null ? 0 : b - a + 1;
}

async function readJson(res: Response, fallback: string) {
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || fallback);
  return data;
}

function PriceLines({ listing, compact = false }: { listing: Pick<Listing, 'listingType' | 'priceInr' | 'rentPerDayInr'>; compact?: boolean }) {
  return (
    <div className={compact ? 'flex flex-wrap items-baseline gap-x-2' : 'flex flex-wrap items-baseline gap-x-3 gap-y-1'}>
      {listing.listingType !== 'rent' && (
        <span className={`font-bold ${compact ? 'text-sm' : 'text-xl'}`}>{formatInr(listing.priceInr)}</span>
      )}
      {listing.listingType !== 'sell' && (
        <span className={`font-semibold text-violet-700 dark:text-violet-300 ${compact ? 'text-xs' : 'text-base'}`}>
          Rent {formatInr(listing.rentPerDayInr)}/day
        </span>
      )}
    </div>
  );
}

function Person({ person, onClick, size = 'w-6 h-6' }: { person: PersonLite; onClick?: () => void; size?: string }) {
  return (
    <button type="button" onClick={onClick} className="flex items-center gap-2 min-w-0 text-left hover:opacity-80">
      <MediaImage src={person.avatarUrl} alt={person.displayName} variant="avatar" className={`${size} rounded-full object-cover shrink-0`} />
      <span className="truncate text-xs font-semibold">{person.username}</span>
      {person.isVerified && <BadgeCheck className="w-3.5 h-3.5 text-violet-600 shrink-0" aria-label="Verified" />}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Listing detail modal
// ---------------------------------------------------------------------------

function ListingDetail({
  listingId,
  currentUser,
  onClose,
  onRequireSignIn,
  onSelectUsername,
  onOpenMessages,
  onChanged,
}: {
  listingId: number;
  currentUser: UserProfile | null;
  onClose: () => void;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  onOpenMessages: (userId: number) => void;
  onChanged: () => void;
}) {
  const [listing, setListing] = useState<Listing | null>(null);
  const [booked, setBooked] = useState<{ rentFrom: string; rentTo: string }[]>([]);
  const [myRequests, setMyRequests] = useState<ResaleRequest[]>([]);
  const [isOwner, setIsOwner] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [imageIndex, setImageIndex] = useState(0);
  const [mode, setMode] = useState<'buy' | 'rent'>('buy');
  const [offer, setOffer] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [note, setNote] = useState('');
  const [sending, setSending] = useState(false);
  const [formError, setFormError] = useState('');
  const [sent, setSent] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const data = await readJson(await optionalAuthFetch(`/api/v1/resale/listings/${listingId}`), 'Could not load the listing.');
      const l = data.listing as Listing;
      setListing(l);
      setBooked(data.bookedRanges ?? []);
      setMyRequests(data.myRequests ?? []);
      setIsOwner(Boolean(data.isOwner));
      setMode(l.listingType === 'rent' ? 'rent' : 'buy');
      setOffer(String(l.priceInr || ''));
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Could not load the listing.');
    } finally {
      setLoading(false);
    }
  }, [listingId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const today = todayStr();
  const days = from && to ? rentalDays(from, to) : 0;
  const overlap =
    from && to ? booked.find((b) => b.rentFrom <= to && b.rentTo >= from) : undefined;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!listing) return;
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setFormError('');
    const body: Record<string, unknown> = { requestType: mode, message: note.trim() };
    if (mode === 'buy') {
      const n = Number(offer);
      const min = Math.ceil(listing.priceInr * 0.5);
      if (!Number.isInteger(n) || n < min || n > listing.priceInr) {
        setFormError(`Offer between ${formatInr(min)} and ${formatInr(listing.priceInr)}.`);
        return;
      }
      body.offerInr = n;
    } else {
      if (!from || !to) return setFormError('Choose the rental start and return dates.');
      if (from < today) return setFormError('The rental cannot start in the past.');
      if (days < 1) return setFormError('The return date must be on or after the start date.');
      if (days > 30) return setFormError('Rentals can be at most 30 days.');
      if (overlap) return setFormError(`Already booked ${prettyDate(overlap.rentFrom)} – ${prettyDate(overlap.rentTo)}. Pick other dates.`);
      body.rentFrom = from;
      body.rentTo = to;
    }
    setSending(true);
    try {
      await readJson(
        await authFetch(`/api/v1/resale/listings/${listing.id}/requests`, { method: 'POST', body: JSON.stringify(body) }),
        'Could not send your request.',
      );
      setSent(mode === 'buy' ? 'Offer sent! The seller will reply in Messages.' : 'Rental request sent! The seller will reply in Messages.');
      setNote('');
      onChanged();
      load();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Could not send your request.');
    } finally {
      setSending(false);
    }
  };

  const images = listing?.imageUrls ?? [];
  const pending = myRequests.find((r) => r.status === 'pending');

  return (
    <div
      className="fixed inset-0 z-[60] bg-black/60 flex items-end sm:items-center justify-center sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-label={listing?.title ?? 'Listing'}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative w-full sm:max-w-4xl max-h-[94dvh] overflow-y-auto bg-white dark:bg-neutral-950 rounded-t-2xl sm:rounded-xl border border-neutral-200 dark:border-neutral-800 shadow-xl">
        <button
          type="button"
          onClick={onClose}
          className="absolute top-3 right-3 z-10 w-8 h-8 rounded-full bg-white/90 dark:bg-neutral-900/90 flex items-center justify-center shadow"
          aria-label="Close"
        >
          <X className="w-4 h-4" />
        </button>

        {loading && !listing ? (
          <div className="flex justify-center py-24">
            <Loader2 className="w-6 h-6 animate-spin text-neutral-400" />
          </div>
        ) : loadError || !listing ? (
          <div className="py-20 px-6 text-center text-sm text-neutral-500 space-y-3">
            <p>{loadError || 'Listing not found.'}</p>
            <button type="button" onClick={onClose} className="font-semibold text-violet-600">
              Back to shop
            </button>
          </div>
        ) : (
          <div className="grid md:grid-cols-2">
            {/* Gallery */}
            <div className="bg-neutral-100 dark:bg-neutral-900 md:rounded-l-xl overflow-hidden">
              <div className="relative aspect-square md:aspect-[4/5]">
                <MediaImage src={images[imageIndex]} alt={listing.title} className="w-full h-full object-cover" />
                {images.length > 1 && (
                  <>
                    <button
                      type="button"
                      onClick={() => setImageIndex((i) => (i - 1 + images.length) % images.length)}
                      className="absolute left-2 top-1/2 -translate-y-1/2 w-8 h-8 rounded-full bg-white/85 dark:bg-black/60 flex items-center justify-center"
                      aria-label="Previous photo"
                    >
                      <ChevronLeft className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setImageIndex((i) => (i + 1) % images.length)}
                      className="absolute right-2 top-1/2 -translate-y-1/2 w-8 h-8 rounded-full bg-white/85 dark:bg-black/60 flex items-center justify-center"
                      aria-label="Next photo"
                    >
                      <ChevronRight className="w-4 h-4" />
                    </button>
                  </>
                )}
                {listing.status !== 'active' && (
                  <span className="absolute top-3 left-3"><StatusChip status={listing.status} /></span>
                )}
              </div>
              {images.length > 1 && (
                <div className="flex gap-2 p-2 overflow-x-auto">
                  {images.map((url, i) => (
                    <button
                      key={url}
                      type="button"
                      onClick={() => setImageIndex(i)}
                      className={`w-14 h-16 shrink-0 rounded-md overflow-hidden border-2 ${i === imageIndex ? 'border-violet-600' : 'border-transparent'}`}
                      aria-label={`Photo ${i + 1}`}
                    >
                      <MediaImage src={url} alt="" className="w-full h-full object-cover" />
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Details */}
            <div className="p-5 space-y-4 text-sm">
              <div className="pr-8">
                <p className="text-xs text-neutral-500">
                  {listing.category}
                  {listing.brand ? ` · ${listing.brand}` : ''}
                </p>
                <h2 className="text-lg font-bold leading-snug">{listing.title}</h2>
                <div className="mt-2">
                  <PriceLines listing={listing} />
                </div>
              </div>

              <div className="flex flex-wrap gap-2 text-xs">
                <span className="px-2 py-1 rounded-full bg-neutral-100 dark:bg-neutral-900">Size {listing.size}</span>
                <span className="px-2 py-1 rounded-full bg-violet-50 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300">
                  {conditionLabel(listing.condition)}
                </span>
                {listing.color && <span className="px-2 py-1 rounded-full bg-neutral-100 dark:bg-neutral-900">{listing.color}</span>}
                <span className="px-2 py-1 rounded-full bg-neutral-100 dark:bg-neutral-900 inline-flex items-center gap-1">
                  <MapPin className="w-3 h-3" /> {listing.city}
                </span>
                <span className="px-2 py-1 rounded-full bg-neutral-100 dark:bg-neutral-900 inline-flex items-center gap-1">
                  <Eye className="w-3 h-3" /> {listing.viewsCount}
                </span>
              </div>

              {listing.description && <p className="whitespace-pre-line text-neutral-700 dark:text-neutral-300">{listing.description}</p>}

              {listing.seller && (
                <div className="flex items-center justify-between gap-3 py-3 border-y border-neutral-200 dark:border-neutral-800">
                  <Person person={listing.seller} size="w-9 h-9" onClick={() => onSelectUsername(listing.seller!.username)} />
                  {!isOwner && (
                    <button
                      type="button"
                      onClick={() => (currentUser ? onOpenMessages(listing.sellerId) : onRequireSignIn())}
                      className="shrink-0 px-3 py-1.5 rounded-lg text-xs font-semibold bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 inline-flex items-center gap-1.5"
                    >
                      <MessageCircle className="w-4 h-4" /> Message seller
                    </button>
                  )}
                </div>
              )}

              {!isOwner && myRequests.length > 0 && (
                <ul className="space-y-1.5">
                  {myRequests.map((r) => (
                    <li key={r.id} className="flex items-center justify-between gap-2 rounded-lg bg-neutral-50 dark:bg-neutral-900 px-3 py-2 text-xs">
                      <span>
                        Your {r.requestType === 'buy' ? `offer of ${formatInr(r.offerInr)}` : `rental ${prettyDate(r.rentFrom)} – ${prettyDate(r.rentTo)} (${formatInr(r.offerInr)})`}
                      </span>
                      <StatusChip status={r.status} />
                    </li>
                  ))}
                </ul>
              )}

              {isOwner ? (
                <p className="rounded-lg bg-neutral-100 dark:bg-neutral-900 px-3 py-2 text-xs text-neutral-600 dark:text-neutral-400">
                  This is your listing. Manage requests in <span className="font-semibold">My listings</span>.
                </p>
              ) : listing.status !== 'active' ? (
                <p className="rounded-lg bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-200 px-3 py-2 text-xs">
                  {listing.status === 'sold' ? 'This piece has been sold.' : 'This piece is reserved for another buyer.'}
                </p>
              ) : (
                <form onSubmit={submit} className="space-y-3" noValidate>
                  {listing.listingType === 'both' && (
                    <div className="grid grid-cols-2 p-1 rounded-lg bg-neutral-100 dark:bg-neutral-900 text-xs font-semibold">
                      {(['buy', 'rent'] as const).map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={() => {
                            setMode(m);
                            setFormError('');
                            setSent('');
                          }}
                          className={`py-1.5 rounded-md ${mode === m ? 'bg-white dark:bg-neutral-800 shadow-sm' : 'text-neutral-500'}`}
                        >
                          {m === 'buy' ? 'Buy' : 'Rent'}
                        </button>
                      ))}
                    </div>
                  )}

                  {mode === 'buy' ? (
                    <div>
                      <label htmlFor="rs-offer" className="block text-xs font-semibold mb-1">Your offer (₹)</label>
                      <input
                        id="rs-offer"
                        inputMode="numeric"
                        value={offer}
                        onChange={(e) => setOffer(e.target.value.replace(/[^\d]/g, ''))}
                        className={`${selectCls} w-full`}
                      />
                      <p className="mt-1 text-xs text-neutral-500">
                        Between {formatInr(Math.ceil(listing.priceInr * 0.5))} and {formatInr(listing.priceInr)}.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-2">
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label htmlFor="rs-from" className="block text-xs font-semibold mb-1">From</label>
                          <input
                            id="rs-from"
                            type="date"
                            min={today}
                            value={from}
                            onChange={(e) => {
                              setFrom(e.target.value);
                              if (!to || to < e.target.value) setTo(e.target.value);
                            }}
                            className={`${selectCls} w-full`}
                          />
                        </div>
                        <div>
                          <label htmlFor="rs-to" className="block text-xs font-semibold mb-1">Return by</label>
                          <input
                            id="rs-to"
                            type="date"
                            min={from || today}
                            value={to}
                            onChange={(e) => setTo(e.target.value)}
                            className={`${selectCls} w-full`}
                          />
                        </div>
                      </div>
                      {booked.length > 0 && (
                        <p className="text-xs text-neutral-500 flex gap-1">
                          <CalendarDays className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                          <span>Booked: {booked.map((b) => `${prettyDate(b.rentFrom)} – ${prettyDate(b.rentTo)}`).join(', ')}</span>
                        </p>
                      )}
                      <div className="rounded-lg bg-neutral-50 dark:bg-neutral-900 px-3 py-2 text-xs space-y-1">
                        <div className="flex justify-between">
                          <span>
                            {formatInr(listing.rentPerDayInr)} × {days > 0 ? days : 0} day{days === 1 ? '' : 's'}
                          </span>
                          <span className="font-semibold">{formatInr(Math.max(days, 0) * listing.rentPerDayInr)}</span>
                        </div>
                        {listing.depositInr > 0 && (
                          <div className="flex justify-between text-neutral-500">
                            <span>Refundable deposit</span>
                            <span>{formatInr(listing.depositInr)}</span>
                          </div>
                        )}
                        <div className="flex justify-between pt-1 border-t border-neutral-200 dark:border-neutral-800 font-semibold">
                          <span>Total to settle</span>
                          <span>{formatInr(Math.max(days, 0) * listing.rentPerDayInr + listing.depositInr)}</span>
                        </div>
                      </div>
                    </div>
                  )}

                  <textarea
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    maxLength={500}
                    placeholder="Add a note for the seller (optional)"
                    className={`${selectCls} w-full min-h-[64px]`}
                  />

                  {pending && !sent && (
                    <p className="text-xs text-amber-700 dark:text-amber-300">
                      Wait for the seller to reply, or cancel your pending request in My requests to send a new one.
                    </p>
                  )}
                  {formError && <p role="alert" className="text-xs text-red-600 dark:text-red-400">{formError}</p>}
                  {sent && <p role="status" className="text-xs text-emerald-700 dark:text-emerald-300">{sent}</p>}

                  <button
                    type="submit"
                    disabled={sending || Boolean(pending)}
                    className="w-full py-2.5 rounded-lg text-sm font-semibold bg-violet-600 hover:bg-violet-700 text-white disabled:opacity-60 inline-flex items-center justify-center gap-2"
                  >
                    {sending && <Loader2 className="w-4 h-4 animate-spin" />}
                    {!currentUser ? 'Sign in to send a request' : mode === 'buy' ? 'Send offer' : 'Request to rent'}
                  </button>
                </form>
              )}

              <p className="flex gap-2 text-xs text-neutral-500">
                <ShieldCheck className="w-4 h-4 shrink-0" />
                <span>Payment is settled directly with the seller for now. Meet in safe, public places and check the piece before paying.</span>
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main view
// ---------------------------------------------------------------------------

export function ResaleView({ currentUser, onRequireSignIn, onSelectUsername, onOpenMessages }: ResaleViewProps) {
  const [tab, setTab] = useState<'shop' | 'listings' | 'requests'>('shop');
  const [listOpen, setListOpen] = useState(false);
  const [detailId, setDetailId] = useState<number | null>(null);

  // Shop filters
  const [q, setQ] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [type, setType] = useState<'' | 'sell' | 'rent'>('');
  const [category, setCategory] = useState('');
  const [size, setSize] = useState('');
  const [city, setCity] = useState('');
  const [debouncedCity, setDebouncedCity] = useState('');
  const [minPrice, setMinPrice] = useState('');
  const [maxPrice, setMaxPrice] = useState('');
  const [sort, setSort] = useState('newest');
  const [filtersOpen, setFiltersOpen] = useState(false);

  const [listings, setListings] = useState<Listing[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [shopLoading, setShopLoading] = useState(true);
  const [shopError, setShopError] = useState('');

  const [mine, setMine] = useState<MyListing[]>([]);
  const [myRequests, setMyRequests] = useState<ResaleRequest[]>([]);
  const [mineLoading, setMineLoading] = useState(false);
  const [mineError, setMineError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedQ(q.trim());
      setDebouncedCity(city.trim());
    }, 350);
    return () => clearTimeout(t);
  }, [q, city]);

  const loadShop = useCallback(
    async (offset = 0) => {
      setShopLoading(true);
      setShopError('');
      try {
        const params = new URLSearchParams({ sort, limit: String(PAGE_SIZE), offset: String(offset) });
        if (debouncedQ) params.set('q', debouncedQ);
        if (type) params.set('type', type);
        if (category) params.set('category', category);
        if (size) params.set('size', size);
        if (debouncedCity) params.set('city', debouncedCity);
        if (minPrice) params.set('minPrice', minPrice);
        if (maxPrice) params.set('maxPrice', maxPrice);
        const data = await readJson(await optionalAuthFetch(`/api/v1/resale/listings?${params}`), 'Could not load listings.');
        setListings((prev) => (offset === 0 ? data.listings : [...prev, ...data.listings]));
        setHasMore(Boolean(data.hasMore));
      } catch (err) {
        setShopError(err instanceof Error ? err.message : 'Could not load listings.');
      } finally {
        setShopLoading(false);
      }
    },
    [debouncedQ, type, category, size, debouncedCity, minPrice, maxPrice, sort],
  );

  useEffect(() => {
    if (tab === 'shop') loadShop(0);
  }, [tab, loadShop, currentUser?.id]);

  const loadMine = useCallback(async () => {
    if (!currentUser) return;
    setMineLoading(true);
    setMineError('');
    try {
      const [l, r] = await Promise.all([
        authFetch('/api/v1/resale/mine').then((res) => readJson(res, 'Could not load your listings.')),
        authFetch('/api/v1/resale/requests/mine').then((res) => readJson(res, 'Could not load your requests.')),
      ]);
      setMine(l.listings);
      setMyRequests(r.requests);
    } catch (err) {
      setMineError(err instanceof Error ? err.message : 'Could not load your activity.');
    } finally {
      setMineLoading(false);
    }
  }, [currentUser]);

  useEffect(() => {
    if (tab !== 'shop') loadMine();
  }, [tab, loadMine]);

  const act = async (key: string, url: string, method = 'POST') => {
    setBusyId(key);
    setActionError('');
    try {
      await readJson(await authFetch(url, { method }), 'That did not work. Please try again.');
      await loadMine();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'That did not work. Please try again.');
    } finally {
      setBusyId(null);
    }
  };

  const openList = () => (currentUser ? setListOpen(true) : onRequireSignIn());
  const clearFilters = () => {
    setQ('');
    setType('');
    setCategory('');
    setSize('');
    setCity('');
    setMinPrice('');
    setMaxPrice('');
    setSort('newest');
  };
  const activeFilterCount = [category, size, city, minPrice, maxPrice].filter(Boolean).length;
  const pendingIncoming = mine.reduce((n, l) => n + l.requests.filter((r) => r.status === 'pending').length, 0);

  const signInPrompt = (text: string) => (
    <div className="py-16 text-center space-y-3">
      <p className="text-sm text-neutral-500">{text}</p>
      <button
        type="button"
        onClick={onRequireSignIn}
        className="px-4 py-2 rounded-lg text-sm font-semibold bg-violet-600 hover:bg-violet-700 text-white"
      >
        Sign in
      </button>
    </div>
  );

  const priceInput = (value: string, set: (v: string) => void, label: string) => (
    <input
      aria-label={label}
      placeholder={label}
      inputMode="numeric"
      value={value}
      onChange={(e) => set(e.target.value.replace(/[^\d]/g, '').slice(0, 7))}
      className={`${selectCls} w-full min-w-0`}
    />
  );

  return (
    <div className="space-y-5 pb-10">
      {/* Header */}
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">Pre-loved</h1>
          <p className="text-sm text-neutral-500">Buy, sell and rent fashion from closets near you.</p>
        </div>
        <button
          type="button"
          onClick={openList}
          className="shrink-0 px-3 sm:px-4 py-2 rounded-lg text-sm font-semibold bg-violet-600 hover:bg-violet-700 text-white inline-flex items-center gap-1.5"
        >
          <Plus className="w-4 h-4" /> List an item
        </button>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-neutral-200 dark:border-neutral-800 text-sm" role="tablist">
        {(
          [
            ['shop', 'Shop'],
            ['listings', 'My listings'],
            ['requests', 'My requests'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => {
              setTab(id);
              setActionError('');
            }}
            className={`flex-1 sm:flex-none sm:px-6 py-2.5 -mb-px border-b-2 font-semibold ${
              tab === id
                ? 'border-neutral-900 dark:border-white'
                : 'border-transparent text-neutral-500 hover:text-neutral-800 dark:hover:text-neutral-200'
            }`}
          >
            {label}
            {id === 'listings' && pendingIncoming > 0 && (
              <span className="ml-1.5 inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full bg-violet-600 text-white text-[10px]">
                {pendingIncoming}
              </span>
            )}
          </button>
        ))}
      </div>

      {tab === 'shop' && (
        <div className="space-y-4">
          {/* Search + filter bar */}
          <div className="space-y-2">
            <div className="flex gap-2">
              <div className="relative flex-1 min-w-0">
                <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-neutral-400" />
                <input
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Search lehengas, brands, jackets…"
                  aria-label="Search listings"
                  className={`${selectCls} w-full pl-9`}
                />
              </div>
              <div className="hidden sm:grid grid-cols-3 p-1 rounded-lg bg-neutral-100 dark:bg-neutral-900 text-xs font-semibold shrink-0">
                {(
                  [
                    ['', 'All'],
                    ['sell', 'Buy'],
                    ['rent', 'Rent'],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id || 'all'}
                    type="button"
                    aria-pressed={type === id}
                    onClick={() => setType(id)}
                    className={`px-3 rounded-md ${type === id ? 'bg-white dark:bg-neutral-800 shadow-sm' : 'text-neutral-500'}`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => setFiltersOpen((o) => !o)}
                aria-expanded={filtersOpen}
                className="md:hidden shrink-0 px-3 rounded-lg border border-neutral-300 dark:border-neutral-700 inline-flex items-center gap-1 text-sm"
              >
                <SlidersHorizontal className="w-4 h-4" />
                {activeFilterCount > 0 && <span className="text-xs font-semibold text-violet-600">{activeFilterCount}</span>}
              </button>
            </div>
            <div className="sm:hidden grid grid-cols-3 p-1 rounded-lg bg-neutral-100 dark:bg-neutral-900 text-xs font-semibold">
              {(
                [
                  ['', 'All'],
                  ['sell', 'Buy'],
                  ['rent', 'Rent'],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id || 'all'}
                  type="button"
                  aria-pressed={type === id}
                  onClick={() => setType(id)}
                  className={`py-1.5 rounded-md ${type === id ? 'bg-white dark:bg-neutral-800 shadow-sm' : 'text-neutral-500'}`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className={`${filtersOpen ? 'grid' : 'hidden'} md:grid grid-cols-2 md:grid-cols-6 gap-2`}>
              <select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)} className={selectCls}>
                <option value="">All categories</option>
                {RESALE_CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <select aria-label="Size" value={size} onChange={(e) => setSize(e.target.value)} className={selectCls}>
                <option value="">Any size</option>
                {RESALE_SIZES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
              <input
                aria-label="City"
                placeholder="City"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className={`${selectCls} min-w-0`}
              />
              <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)} className={selectCls}>
                <option value="newest">Newest</option>
                <option value="price_asc">Price: low to high</option>
                <option value="price_desc">Price: high to low</option>
              </select>
              {priceInput(minPrice, setMinPrice, type === 'rent' ? 'Min ₹/day' : 'Min ₹')}
              {priceInput(maxPrice, setMaxPrice, type === 'rent' ? 'Max ₹/day' : 'Max ₹')}
            </div>
          </div>

          {shopError ? (
            <div className="py-12 text-center space-y-2">
              <p className="text-sm text-red-600 dark:text-red-400">{shopError}</p>
              <button type="button" onClick={() => loadShop(0)} className="text-sm font-semibold text-violet-600">
                Try again
              </button>
            </div>
          ) : shopLoading && listings.length === 0 ? (
            <div className="flex justify-center py-16">
              <Loader2 className="w-6 h-6 animate-spin text-neutral-400" />
            </div>
          ) : listings.length === 0 ? (
            <div className="py-16 text-center space-y-3">
              <Tag className="w-10 h-10 mx-auto text-neutral-300 dark:text-neutral-700" strokeWidth={1.4} />
              <p className="text-sm text-neutral-500">No pre-loved pieces match these filters yet.</p>
              <div className="flex justify-center gap-4 text-sm font-semibold">
                <button type="button" onClick={clearFilters} className="text-violet-600">Clear filters</button>
                <button type="button" onClick={openList} className="text-violet-600">List an item</button>
              </div>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-3 sm:gap-4">
                {listings.map((l) => (
                  <article
                    key={l.id}
                    className="group rounded-xl overflow-hidden border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-950 flex flex-col"
                  >
                    <button type="button" onClick={() => setDetailId(l.id)} className="text-left flex-1 flex flex-col">
                      <div className="relative aspect-[4/5] bg-neutral-100 dark:bg-neutral-900 overflow-hidden">
                        <MediaImage
                          src={l.imageUrls[0]}
                          alt={l.title}
                          className="w-full h-full object-cover group-hover:scale-[1.02] transition-transform"
                        />
                        <span className="absolute top-2 left-2 px-2 py-0.5 rounded-full bg-white/90 dark:bg-black/70 text-[10px] font-semibold">
                          {conditionLabel(l.condition)}
                        </span>
                        {l.listingType !== 'sell' && (
                          <span className="absolute top-2 right-2 px-2 py-0.5 rounded-full bg-violet-600 text-white text-[10px] font-semibold">
                            {l.listingType === 'rent' ? 'For rent' : 'Buy or rent'}
                          </span>
                        )}
                      </div>
                      <div className="p-2.5 sm:p-3 space-y-1">
                        <PriceLines listing={l} compact />
                        <p className="text-sm truncate">{l.title}</p>
                        <p className="text-xs text-neutral-500 truncate">
                          Size {l.size} · {l.city}
                        </p>
                      </div>
                    </button>
                    {l.seller && (
                      <div className="px-2.5 sm:px-3 pb-2.5 sm:pb-3">
                        <Person person={l.seller} size="w-5 h-5" onClick={() => onSelectUsername(l.seller!.username)} />
                      </div>
                    )}
                  </article>
                ))}
              </div>
              {hasMore && (
                <div className="flex justify-center">
                  <button
                    type="button"
                    onClick={() => loadShop(listings.length)}
                    disabled={shopLoading}
                    className="px-4 py-2 rounded-lg text-sm font-semibold bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 inline-flex items-center gap-2"
                  >
                    {shopLoading && <Loader2 className="w-4 h-4 animate-spin" />} Load more
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {tab !== 'shop' && !currentUser && signInPrompt(tab === 'listings' ? 'Sign in to sell or rent out your pieces.' : 'Sign in to see your requests.')}

      {tab !== 'shop' && currentUser && (
        <div className="space-y-3">
          {actionError && (
            <p role="alert" className="rounded-lg bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300 px-3 py-2 text-xs">
              {actionError}
            </p>
          )}
          {mineError ? (
            <div className="py-12 text-center space-y-2">
              <p className="text-sm text-red-600 dark:text-red-400">{mineError}</p>
              <button type="button" onClick={loadMine} className="text-sm font-semibold text-violet-600">Try again</button>
            </div>
          ) : mineLoading && mine.length === 0 && myRequests.length === 0 ? (
            <div className="flex justify-center py-16">
              <Loader2 className="w-6 h-6 animate-spin text-neutral-400" />
            </div>
          ) : tab === 'listings' ? (
            <>
              <p className="flex gap-2 text-xs text-neutral-500">
                <Info className="w-4 h-4 shrink-0" /> {RESALE_FEE_NOTE}
              </p>
              {mine.length === 0 ? (
                <div className="py-14 text-center space-y-3">
                  <p className="text-sm text-neutral-500">You haven't listed anything yet. Turn your closet into cash.</p>
                  <button type="button" onClick={openList} className="text-sm font-semibold text-violet-600">List an item</button>
                </div>
              ) : (
                mine.map((l) => (
                  <section key={l.id} className="rounded-xl border border-neutral-200 dark:border-neutral-800 overflow-hidden">
                    <div className="flex gap-3 p-3">
                      <button type="button" onClick={() => setDetailId(l.id)} className="w-16 h-20 shrink-0 rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900">
                        <MediaImage src={l.imageUrls[0]} alt={l.title} className="w-full h-full object-cover" />
                      </button>
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex items-start justify-between gap-2">
                          <button type="button" onClick={() => setDetailId(l.id)} className="text-sm font-semibold text-left truncate hover:underline">
                            {l.title}
                          </button>
                          <StatusChip status={l.status} />
                        </div>
                        <PriceLines listing={l} compact />
                        <p className="text-xs text-neutral-500 flex items-center gap-3">
                          <span className="inline-flex items-center gap-1"><Eye className="w-3 h-3" /> {l.viewsCount}</span>
                          <span>{l.city}</span>
                          {(l.status === 'active' || l.status === 'reserved') && (
                            <button
                              type="button"
                              disabled={busyId === `l${l.id}`}
                              onClick={() => {
                                if (window.confirm(`Remove "${l.title}"? Open requests will be closed.`)) {
                                  act(`l${l.id}`, `/api/v1/resale/listings/${l.id}`, 'DELETE');
                                }
                              }}
                              className="ml-auto text-red-600 hover:underline"
                            >
                              Remove
                            </button>
                          )}
                        </p>
                      </div>
                    </div>
                    {l.requests.length > 0 ? (
                      <ul className="border-t border-neutral-200 dark:border-neutral-800 divide-y divide-neutral-200 dark:divide-neutral-800">
                        {l.requests.map((r) => (
                          <li key={r.id} className="px-3 py-2.5 flex flex-col sm:flex-row sm:items-center gap-2 text-xs">
                            <div className="flex items-center gap-2 min-w-0 flex-1">
                              {r.buyer && (
                                <button type="button" onClick={() => onSelectUsername(r.buyer!.username)} className="shrink-0 hover:opacity-80" aria-label={`View ${r.buyer.displayName}`}>
                                  <MediaImage src={r.buyer.avatarUrl} alt={r.buyer.displayName} variant="avatar" className="w-8 h-8 rounded-full" />
                                </button>
                              )}
                              <div className="min-w-0">
                                <div className="flex items-center gap-2 flex-wrap">
                                  {r.buyer && (
                                    <button type="button" onClick={() => onSelectUsername(r.buyer!.username)} className="font-semibold hover:underline">
                                      {r.buyer.displayName}
                                    </button>
                                  )}
                                  <StatusChip status={r.status} />
                                </div>
                                <p className="text-neutral-500">
                                  {r.requestType === 'buy'
                                    ? `Offers ${formatInr(r.offerInr)}`
                                    : `Rent ${prettyDate(r.rentFrom)} – ${prettyDate(r.rentTo)} · ${formatInr(r.offerInr)}`}
                                  {r.message ? ` · “${r.message}”` : ''}
                                </p>
                              </div>
                            </div>
                            <div className="flex items-center gap-2 flex-wrap">
                              <button
                                type="button"
                                onClick={() => onOpenMessages(r.buyerId)}
                                className="px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 font-semibold inline-flex items-center gap-1"
                                aria-label={`Message ${r.buyer?.displayName ?? 'buyer'}`}
                              >
                                <MessageCircle className="w-3.5 h-3.5" />
                              </button>
                              {r.status === 'pending' && (
                                <>
                                  <button
                                    type="button"
                                    disabled={busyId !== null}
                                    onClick={() => act(`r${r.id}`, `/api/v1/resale/requests/${r.id}/accept`)}
                                    className="px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 text-white font-semibold disabled:opacity-60"
                                  >
                                    Accept
                                  </button>
                                  <button
                                    type="button"
                                    disabled={busyId !== null}
                                    onClick={() => act(`r${r.id}`, `/api/v1/resale/requests/${r.id}/decline`)}
                                    className="px-3 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 font-semibold disabled:opacity-60"
                                  >
                                    Decline
                                  </button>
                                </>
                              )}
                              {r.status === 'accepted' && (
                                <>
                                  <button
                                    type="button"
                                    disabled={busyId !== null}
                                    onClick={() => act(`r${r.id}`, `/api/v1/resale/requests/${r.id}/complete`)}
                                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold disabled:opacity-60"
                                  >
                                    Mark completed
                                  </button>
                                  <button
                                    type="button"
                                    disabled={busyId !== null}
                                    onClick={() => {
                                      if (window.confirm('Release this request? The buyer will be told it was declined.')) {
                                        act(`r${r.id}`, `/api/v1/resale/requests/${r.id}/decline`);
                                      }
                                    }}
                                    className="px-3 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 font-semibold disabled:opacity-60"
                                  >
                                    Release
                                  </button>
                                </>
                              )}
                              {r.status === 'completed' && (
                                <span className="text-neutral-500">FashionVerse fee {formatInr(r.commissionInr)}</span>
                              )}
                              {busyId === `r${r.id}` && <Loader2 className="w-4 h-4 animate-spin text-neutral-400" />}
                            </div>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      l.status === 'active' && (
                        <p className="border-t border-neutral-200 dark:border-neutral-800 px-3 py-2 text-xs text-neutral-500">No requests yet.</p>
                      )
                    )}
                  </section>
                ))
              )}
            </>
          ) : myRequests.length === 0 ? (
            <div className="py-14 text-center space-y-3">
              <p className="text-sm text-neutral-500">No requests yet. Find something you love in the shop.</p>
              <button type="button" onClick={() => setTab('shop')} className="text-sm font-semibold text-violet-600">Browse pre-loved</button>
            </div>
          ) : (
            <ul className="space-y-2">
              {myRequests.map((r) => (
                <li key={r.id} className="flex gap-3 p-3 rounded-xl border border-neutral-200 dark:border-neutral-800">
                  <button
                    type="button"
                    onClick={() => r.listing && setDetailId(r.listing.id)}
                    className="w-14 h-[70px] shrink-0 rounded-lg overflow-hidden bg-neutral-100 dark:bg-neutral-900"
                  >
                    <MediaImage src={r.listing?.imageUrls[0]} alt={r.listing?.title ?? 'Listing'} className="w-full h-full object-cover" />
                  </button>
                  <div className="min-w-0 flex-1 space-y-1 text-xs">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-sm font-semibold truncate">{r.listing?.title}</p>
                      <StatusChip status={r.status} />
                    </div>
                    <p className="text-neutral-600 dark:text-neutral-400">
                      {r.requestType === 'buy'
                        ? `Offer ${formatInr(r.offerInr)}`
                        : `Rent ${prettyDate(r.rentFrom)} – ${prettyDate(r.rentTo)} · ${formatInr(r.offerInr)}${r.listing?.depositInr ? ` + ${formatInr(r.listing.depositInr)} deposit` : ''}`}
                    </p>
                    <div className="flex items-center gap-3 flex-wrap pt-0.5">
                      {r.listing?.seller && (
                        <Person person={r.listing.seller} size="w-5 h-5" onClick={() => onSelectUsername(r.listing!.seller!.username)} />
                      )}
                      {r.listing?.seller && (
                        <button
                          type="button"
                          onClick={() => onOpenMessages(r.listing!.seller!.id)}
                          className="font-semibold text-violet-600 inline-flex items-center gap-1"
                        >
                          <MessageCircle className="w-3.5 h-3.5" /> Message
                        </button>
                      )}
                      {(r.status === 'pending' || r.status === 'accepted') && (
                        <button
                          type="button"
                          disabled={busyId !== null}
                          onClick={() => {
                            if (window.confirm('Cancel this request?')) act(`q${r.id}`, `/api/v1/resale/requests/${r.id}/cancel`);
                          }}
                          className="ml-auto px-3 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 font-semibold disabled:opacity-60"
                        >
                          {busyId === `q${r.id}` ? 'Cancelling…' : 'Cancel'}
                        </button>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {detailId !== null && (
        <ListingDetail
          listingId={detailId}
          currentUser={currentUser}
          onClose={() => setDetailId(null)}
          onRequireSignIn={onRequireSignIn}
          onSelectUsername={(u) => {
            setDetailId(null);
            onSelectUsername(u);
          }}
          onOpenMessages={(id) => {
            setDetailId(null);
            onOpenMessages(id);
          }}
          onChanged={() => {
            if (tab !== 'shop') loadMine();
          }}
        />
      )}

      <ListForResaleDialog
        open={listOpen}
        onClose={() => setListOpen(false)}
        onListed={() => {
          if (tab === 'shop') loadShop(0);
          else loadMine();
        }}
      />
    </div>
  );
}
