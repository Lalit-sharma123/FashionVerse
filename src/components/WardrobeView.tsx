import { useEffect, useState } from 'react';
import { Calendar, Check, Heart, Layers, Plus, Trash2 } from 'lucide-react';
import { authFetch } from '../lib/firebase.ts';
import type {
  CalendarEntry,
  OutfitRecord,
  UserProfile,
  WardrobeItem,
} from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

interface WardrobeViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
}

const WARDROBE_CATEGORIES = [
  'Shirts',
  'T-shirts',
  'Jeans',
  'Trousers',
  'Dresses',
  'Skirts',
  'Jackets',
  'Coats',
  'Shoes',
  'Bags',
  'Accessories',
  'Ethnic Wear',
];

export function WardrobeView({ currentUser, onRequireSignIn }: WardrobeViewProps) {
  const [tab, setTab] = useState<'closet' | 'studio' | 'calendar'>('closet');
  const [items, setItems] = useState<WardrobeItem[]>([]);
  const [outfits, setOutfits] = useState<OutfitRecord[]>([]);
  const [calendarEntries, setCalendarEntries] = useState<CalendarEntry[]>([]);
  const [categoryFilter, setCategoryFilter] = useState('All');

  // Add wardrobe item form
  const [name, setName] = useState('');
  const [category, setCategory] = useState('Jackets');
  const [brand, setBrand] = useState('');
  const [color, setColor] = useState('Ivory');
  const [size, setSize] = useState('M');
  const [priceInr, setPriceInr] = useState('4500');
  const [imageUrl, setImageUrl] = useState('/src/assets/images/product_silk_trench_1797397571676.jpg');

  // Outfit studio builder
  const [outfitTitle, setOutfitTitle] = useState('');
  const [outfitOccasion, setOutfitOccasion] = useState('Office Editorial');
  const [outfitSeason, setOutfitSeason] = useState('All Season');
  const [selectedItemIds, setSelectedItemIds] = useState<number[]>([]);
  const [outfitNotes, setOutfitNotes] = useState('');

  // Calendar planner
  const [plannedDate, setPlannedDate] = useState(new Date().toISOString().slice(0, 10));
  const [eventName, setEventName] = useState('');
  const [selectedOutfitId, setSelectedOutfitId] = useState<string>('');
  const [weatherNote, setWeatherNote] = useState('26°C · Clear Evening');

  const loadWardrobeData = async () => {
    if (!currentUser) return;
    const [wRes, oRes, cRes] = await Promise.all([
      authFetch('/api/v1/wardrobe'),
      authFetch('/api/v1/outfits'),
      authFetch('/api/v1/calendar'),
    ]);
    const [wData, oData, cData] = await Promise.all([wRes.json(), oRes.json(), cRes.json()]);
    setItems(wData.items || []);
    setOutfits(oData.outfits || []);
    setCalendarEntries(cData.entries || []);
  };

  useEffect(() => {
    void loadWardrobeData();
  }, [currentUser?.id]);

  if (!currentUser) {
    return (
      <div className="py-20 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418] space-y-4">
        <h2 className="font-editorial text-3xl font-semibold">Your Personal Digital Closet</h2>
        <p className="text-sm text-[#6E6963] dark:text-zinc-400 max-w-md mx-auto">
          Sign in to catalog your garments, compose outfit boards in the studio, and schedule looks on your wardrobe calendar.
        </p>
        <button
          type="button"
          onClick={onRequireSignIn}
          className="px-5 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md"
        >
          Sign in with Google
        </button>
      </div>
    );
  }

  const handleAddItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await authFetch('/api/v1/wardrobe/items', {
      method: 'POST',
      body: JSON.stringify({
        name,
        category,
        brand,
        color,
        size,
        priceInr: Number(priceInr || 0),
        imageUrl,
      }),
    });
    if (res.ok) {
      setName('');
      setBrand('');
      await loadWardrobeData();
    }
  };

  const handleToggleFavorite = async (item: WardrobeItem) => {
    const res = await authFetch(`/api/v1/wardrobe/items/${item.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ isFavorite: !item.isFavorite }),
    });
    if (res.ok) {
      setItems((prev) =>
        prev.map((i) => (i.id === item.id ? { ...i, isFavorite: !i.isFavorite } : i)),
      );
    }
  };

  const handleLogWear = async (item: WardrobeItem) => {
    const res = await authFetch(`/api/v1/wardrobe/items/${item.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ incrementWear: true }),
    });
    if (res.ok) {
      setItems((prev) =>
        prev.map((i) => (i.id === item.id ? { ...i, wearCount: i.wearCount + 1 } : i)),
      );
    }
  };

  const handleDeleteItem = async (id: number) => {
    await authFetch(`/api/v1/wardrobe/items/${id}`, { method: 'DELETE' });
    setItems((prev) => prev.filter((i) => i.id !== id));
  };

  const handleSaveOutfit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!outfitTitle.trim()) return;
    const res = await authFetch('/api/v1/outfits', {
      method: 'POST',
      body: JSON.stringify({
        title: outfitTitle,
        occasion: outfitOccasion,
        season: outfitSeason,
        itemIds: selectedItemIds,
        notes: outfitNotes,
      }),
    });
    if (res.ok) {
      setOutfitTitle('');
      setSelectedItemIds([]);
      setOutfitNotes('');
      await loadWardrobeData();
    }
  };

  const handleScheduleOutfit = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await authFetch('/api/v1/calendar', {
      method: 'POST',
      body: JSON.stringify({
        plannedDate,
        eventName,
        outfitId: selectedOutfitId ? Number(selectedOutfitId) : null,
        weatherNote,
      }),
    });
    if (res.ok) {
      setEventName('');
      await loadWardrobeData();
    }
  };

  const filteredItems =
    categoryFilter === 'All' ? items : items.filter((i) => i.category === categoryFilter);

  return (
    <div className="space-y-8">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-[#E7E2DA] dark:border-zinc-800 pb-6">
        <div>
          <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
            Wardrobe Architecture
          </p>
          <h2 className="font-editorial text-3xl sm:text-4xl font-semibold mt-1">
            Digital Closet, Outfit Studio &amp; Calendar
          </h2>
        </div>

        <div className="inline-flex items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg self-start">
          {(
            [
              { id: 'closet', label: 'Closet Inventory' },
              { id: 'studio', label: 'Outfit Studio' },
              { id: 'calendar', label: 'Outfit Planner' },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`px-4 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                tab === t.id
                  ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                  : 'text-[#6E6963] dark:text-zinc-400'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* CLOSET INVENTORY */}
      {tab === 'closet' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleAddItem}
            className="lg:col-span-4 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">Add Wardrobe Piece</h3>
            <div>
              <label className="block text-xs font-medium mb-1">Garment Name</label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Tailored Linen Blazer"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Category</label>
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  {WARDROBE_CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Color</label>
                <input
                  type="text"
                  value={color}
                  onChange={(e) => setColor(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Brand</label>
                <input
                  type="text"
                  value={brand}
                  onChange={(e) => setBrand(e.target.value)}
                  placeholder="Kora"
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Size</label>
                <input
                  type="text"
                  value={size}
                  onChange={(e) => setSize(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Price (₹)</label>
                <input
                  type="number"
                  value={priceInr}
                  onChange={(e) => setPriceInr(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium mb-1">Visual Preview</label>
              <select
                value={imageUrl}
                onChange={(e) => setImageUrl(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                <option value="/src/assets/images/product_silk_trench_1797397571676.jpg">
                  Sand Trench Coat
                </option>
                <option value="/src/assets/images/product_sculptural_bag_1797397571543.jpg">
                  Obsidian Top-Handle Bag
                </option>
                <option value="/src/assets/images/look_minimal_monochrome_1797397571025.jpg">
                  Ivory Poplin &amp; Wool Trousers
                </option>
                <option value="/src/assets/images/look_streetwear_mumbai_1797397570570.jpg">
                  Slate Linen Blazer
                </option>
              </select>
            </div>

            <button
              type="submit"
              className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2.5 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md"
            >
              <Plus className="w-4 h-4" />
              Save to Wardrobe
            </button>
          </form>

          <div className="lg:col-span-8 space-y-5">
            <div className="flex flex-wrap gap-2">
              {['All', ...WARDROBE_CATEGORIES.slice(0, 7)].map((cat) => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCategoryFilter(cat)}
                  className={`px-3 py-1 text-xs rounded-md border ${
                    categoryFilter === cat
                      ? 'border-violet-700 bg-violet-700 text-white'
                      : 'border-[#E7E2DA] dark:border-zinc-800'
                  }`}
                >
                  {cat}
                </button>
              ))}
            </div>

            {filteredItems.length === 0 ? (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">Your digital closet is empty</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Add garments on the left to unlock AI wardrobe styling and outfit planning.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                {filteredItems.map((item) => (
                  <div
                    key={item.id}
                    className="bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden flex flex-col"
                  >
                    <div className="aspect-[4/3] bg-[#EFEAE2] dark:bg-zinc-900">
                      <MediaImage
                        src={item.imageUrl}
                        alt={item.name}
                        className="w-full h-full object-cover"
                      />
                    </div>
                    <div className="p-4 space-y-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                            {item.category} · {item.color} · Size {item.size}
                          </p>
                          <h4 className="font-semibold text-sm mt-0.5">{item.name}</h4>
                          <p className="text-xs text-[#57524C] dark:text-zinc-400">
                            {item.brand} · Worn {item.wearCount} times
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleToggleFavorite(item)}
                          className={`p-1.5 rounded ${
                            item.isFavorite ? 'text-violet-700 dark:text-violet-400' : 'text-[#6E6963]'
                          }`}
                        >
                          <Heart className={`w-4 h-4 ${item.isFavorite ? 'fill-current' : ''}`} />
                        </button>
                      </div>

                      <div className="flex items-center justify-between pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                        <button
                          type="button"
                          onClick={() => handleLogWear(item)}
                          className="text-xs font-medium text-violet-700 dark:text-violet-400 hover:underline"
                        >
                          + Log Wear
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteItem(item.id)}
                          className="text-xs text-[#6E6963] hover:text-red-600 inline-flex items-center gap-1"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                          Remove
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* OUTFIT STUDIO */}
      {tab === 'studio' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleSaveOutfit}
            className="lg:col-span-5 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">Compose Outfit Combination</h3>
            <div>
              <label className="block text-xs font-medium mb-1">Outfit Name</label>
              <input
                type="text"
                required
                value={outfitTitle}
                onChange={(e) => setOutfitTitle(e.target.value)}
                placeholder="e.g. Monsoon Gallery Walk"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Occasion</label>
                <input
                  type="text"
                  value={outfitOccasion}
                  onChange={(e) => setOutfitOccasion(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Season</label>
                <input
                  type="text"
                  value={outfitSeason}
                  onChange={(e) => setOutfitSeason(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium mb-1.5">
                Select Wardrobe Pieces ({selectedItemIds.length} selected)
              </label>
              <div className="max-h-48 overflow-y-auto space-y-1.5 border border-[#E7E2DA] dark:border-zinc-800 rounded-md p-2">
                {items.length === 0 ? (
                  <p className="text-xs text-[#6E6963] p-2">
                    Add items to your closet first, or save a concept outfit with notes.
                  </p>
                ) : (
                  items.map((item) => {
                    const selected = selectedItemIds.includes(item.id);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() =>
                          setSelectedItemIds((prev) =>
                            selected ? prev.filter((id) => id !== item.id) : [...prev, item.id],
                          )
                        }
                        className={`w-full flex items-center justify-between px-3 py-1.5 text-xs rounded ${
                          selected
                            ? 'bg-violet-700 text-white'
                            : 'hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                        }`}
                      >
                        <span>
                          {item.name} ({item.category})
                        </span>
                        {selected && <Check className="w-3.5 h-3.5" />}
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium mb-1">Styling Notes</label>
              <textarea
                rows={2}
                value={outfitNotes}
                onChange={(e) => setOutfitNotes(e.target.value)}
                placeholder="Sleeve roll, belt styling, fragrance pairing..."
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>

            <button
              type="submit"
              className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              <Layers className="w-4 h-4" />
              Save Outfit Board
            </button>
          </form>

          <div className="lg:col-span-7 space-y-4">
            <h3 className="font-editorial text-2xl font-semibold">Saved Outfit Boards</h3>
            {outfits.length === 0 ? (
              <div className="p-10 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="text-sm text-[#6E6963] dark:text-zinc-400">
                  No saved outfits yet. Combine pieces on the left to build your capsule boards.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {outfits.map((o) => (
                  <div
                    key={o.id}
                    className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2"
                  >
                    <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                      {o.occasion} · {o.season}
                    </p>
                    <h4 className="font-editorial text-xl font-semibold">{o.title}</h4>
                    <p className="text-xs text-[#57524C] dark:text-zinc-300">{o.notes || 'Ready to wear.'}</p>
                    <p className="text-xs font-mono text-violet-700 dark:text-violet-400">
                      {o.itemIds.length} linked wardrobe items
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* OUTFIT CALENDAR */}
      {tab === 'calendar' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleScheduleOutfit}
            className="lg:col-span-4 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">Schedule Look on Calendar</h3>
            <div>
              <label className="block text-xs font-medium mb-1">Date</label>
              <input
                type="date"
                required
                value={plannedDate}
                onChange={(e) => setPlannedDate(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Event / Occasion</label>
              <input
                type="text"
                required
                value={eventName}
                onChange={(e) => setEventName(e.target.value)}
                placeholder="e.g. Client Design Review"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Saved Outfit (Optional)</label>
              <select
                value={selectedOutfitId}
                onChange={(e) => setSelectedOutfitId(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                <option value="">Freeform Look</option>
                {outfits.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.title}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Weather Note</label>
              <input
                type="text"
                value={weatherNote}
                onChange={(e) => setWeatherNote(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <button
              type="submit"
              className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              <Calendar className="w-4 h-4" />
              Save to Calendar
            </button>
          </form>

          <div className="lg:col-span-8 space-y-4">
            <h3 className="font-editorial text-2xl font-semibold">Upcoming Planned Outfits</h3>
            {calendarEntries.length === 0 ? (
              <div className="p-10 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="text-sm text-[#6E6963] dark:text-zinc-400">
                  No outfits scheduled yet. Plan your week on the left.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {calendarEntries.map((entry) => (
                  <div
                    key={entry.id}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                  >
                    <div>
                      <p className="font-mono text-xs text-violet-700 dark:text-violet-400">
                        {entry.plannedDate} · {entry.weatherNote}
                      </p>
                      <h4 className="font-semibold text-sm mt-0.5">{entry.eventName}</h4>
                      {entry.outfitTitle && (
                        <p className="text-xs text-[#57524C] dark:text-zinc-400">
                          Outfit: {entry.outfitTitle}
                        </p>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
