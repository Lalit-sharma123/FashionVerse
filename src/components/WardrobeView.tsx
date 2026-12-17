import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeftRight,
  Calendar,
  Camera,
  Check,
  Edit3,
  Heart,
  Layers,
  Plus,
  Share2,
  Sparkles,
  Tag,
  Trash2,
  X,
} from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import type {
  CalendarEntry,
  OutfitRecord,
  UserProfile,
  WardrobeItem,
} from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';
import { ListForResaleDialog } from './ListForResaleDialog.tsx';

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
  const [searchTerm, setSearchTerm] = useState('');
  const [colorFilter, setColorFilter] = useState('All');
  const [availableOnly, setAvailableOnly] = useState(false);

  // Add wardrobe item form
  const [name, setName] = useState('');
  const [category, setCategory] = useState('Jackets');
  const [brand, setBrand] = useState('');
  const [color, setColor] = useState('Ivory');
  const [size, setSize] = useState('M');
  const [priceInr, setPriceInr] = useState('4500');
  const [purchaseDate, setPurchaseDate] = useState('');
  const [collectionName, setCollectionName] = useState('');
  const [aiClassified, setAiClassified] = useState(false);
  const [aiTags, setAiTags] = useState<string[]>([]);
  const [classifying, setClassifying] = useState(false);
  const [classifyNotice, setClassifyNotice] = useState('');
  const [classifyPhoto, setClassifyPhoto] = useState<{ base64: string; mimeType: string } | null>(null);
  const [imageUrl, setImageUrl] = useState('/src/assets/images/product_silk_trench_1797397571676.jpg');

  // Edit wardrobe item modal
  const [editingItem, setEditingItem] = useState<WardrobeItem | null>(null);
  const [resaleItem, setResaleItem] = useState<WardrobeItem | null>(null);
  const [editItemName, setEditItemName] = useState('');
  const [editItemCategory, setEditItemCategory] = useState('Jackets');
  const [editItemColor, setEditItemColor] = useState('');
  const [editItemBrand, setEditItemBrand] = useState('');
  const [editItemSize, setEditItemSize] = useState('');
  const [editItemPriceInr, setEditItemPriceInr] = useState('');
  const [editItemCollectionName, setEditItemCollectionName] = useState('');
  const [savingItemEdit, setSavingItemEdit] = useState(false);

  // Outfit studio builder
  const [outfitTitle, setOutfitTitle] = useState('');
  const [outfitOccasion, setOutfitOccasion] = useState('Office Editorial');
  const [outfitSeason, setOutfitSeason] = useState('All Season');
  const [selectedItemIds, setSelectedItemIds] = useState<number[]>([]);
  const [collageLayout, setCollageLayout] = useState<Record<number, { order: number; scale: number }>>({});
  const [outfitNotes, setOutfitNotes] = useState('');
  const [studioNotice, setStudioNotice] = useState('');
  const [compareIds, setCompareIds] = useState<[number | null, number | null]>([null, null]);
  const [showCompare, setShowCompare] = useState(false);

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
          Sign in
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
        purchaseDate: purchaseDate || undefined,
        collectionName: collectionName || undefined,
        tags: aiTags,
        aiClassified,
      }),
    });
    if (res.ok) {
      setName('');
      setBrand('');
      setPurchaseDate('');
      setCollectionName('');
      setAiClassified(false);
      setAiTags([]);
      setClassifyNotice('');
      setClassifyPhoto(null);
      await loadWardrobeData();
    }
  };

  const handleClassifyUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || '');
      setClassifyPhoto({ base64: res.split(',')[1] || '', mimeType: file.type || 'image/jpeg' });
      setClassifyNotice('Garment photo attached — click AI Auto-Classify to extract details.');
    };
    reader.readAsDataURL(file);
  };

  const handleAiClassify = async () => {
    setClassifying(true);
    setClassifyNotice('');
    try {
      const res = await authFetch('/api/v1/ai/wardrobe/classify', {
        method: 'POST',
        body: JSON.stringify({
          base64Image: classifyPhoto?.base64,
          mimeType: classifyPhoto?.mimeType,
          description: name || `${color} ${category} ${brand}`.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setClassifyNotice(data.error || 'Could not classify garment.');
        return;
      }
      if (data.result) {
        if (data.result.suggestedName) setName(data.result.suggestedName);
        if (data.result.category && WARDROBE_CATEGORIES.includes(data.result.category)) {
          setCategory(data.result.category);
        }
        if (data.result.color) setColor(data.result.color);
        if (Array.isArray(data.result.tags)) setAiTags(data.result.tags);
        setAiClassified(true);
        setClassifyNotice(
          `AI Classified (${data.result.fabric || 'textile'} · ${data.result.styleTag || 'capsule'}) — ${data.remainingCredits ?? ''} credits left.`,
        );
      }
    } finally {
      setClassifying(false);
    }
  };

  const openEditItem = (item: WardrobeItem) => {
    setEditingItem(item);
    setEditItemName(item.name);
    setEditItemCategory(item.category);
    setEditItemColor(item.color);
    setEditItemBrand(item.brand || '');
    setEditItemSize(item.size || 'M');
    setEditItemPriceInr(String(item.priceInr || 0));
    setEditItemCollectionName(item.collectionName || '');
  };

  const handleSaveEditItem = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingItem) return;
    setSavingItemEdit(true);
    try {
      const res = await authFetch(`/api/v1/wardrobe/items/${editingItem.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: editItemName,
          category: editItemCategory,
          color: editItemColor,
          brand: editItemBrand,
          size: editItemSize,
          priceInr: Number(editItemPriceInr || 0),
          collectionName: editItemCollectionName,
        }),
      });
      if (res.ok) {
        setEditingItem(null);
        await loadWardrobeData();
      }
    } finally {
      setSavingItemEdit(false);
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

  const handleToggleAvailability = async (item: WardrobeItem) => {
    const nextAvailable = !item.isAvailable;
    const res = await authFetch(`/api/v1/wardrobe/items/${item.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ isAvailable: nextAvailable }),
    });
    if (res.ok) {
      setItems((prev) =>
        prev.map((i) => (i.id === item.id ? { ...i, isAvailable: nextAvailable } : i)),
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

  const handleToggleOutfitItem = (itemId: number) => {
    setSelectedItemIds((prev) => {
      const exists = prev.includes(itemId);
      const next = exists ? prev.filter((id) => id !== itemId) : [...prev, itemId];
      setCollageLayout((layout) => {
        const copy = { ...layout };
        if (exists) {
          delete copy[itemId];
        } else {
          copy[itemId] = { order: next.length, scale: 1 };
        }
        return copy;
      });
      return next;
    });
  };

  const handleSaveOutfit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!outfitTitle.trim()) return;
    const serializedLayout = selectedItemIds.map((id, idx) => ({
      itemId: id,
      x: collageLayout[id]?.order ?? idx + 1,
      y: 0,
      scale: collageLayout[id]?.scale ?? 1,
    }));
    const res = await authFetch('/api/v1/outfits', {
      method: 'POST',
      body: JSON.stringify({
        title: outfitTitle,
        occasion: outfitOccasion,
        season: outfitSeason,
        itemIds: selectedItemIds,
        collageLayout: serializedLayout,
        notes: outfitNotes,
      }),
    });
    if (res.ok) {
      setOutfitTitle('');
      setSelectedItemIds([]);
      setCollageLayout({});
      setOutfitNotes('');
      setStudioNotice('Outfit board saved to Studio.');
      await loadWardrobeData();
    }
  };

  const handlePublishOutfit = async (outfitId: number) => {
    const res = await authFetch(`/api/v1/outfits/${outfitId}/publish`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      setStudioNotice('Outfit published to the public FashionVerse Feed.');
    } else {
      setStudioNotice(data.error || 'Could not publish outfit.');
    }
  };

  const handleDeleteOutfit = async (outfitId: number) => {
    const res = await authFetch(`/api/v1/outfits/${outfitId}`, { method: 'DELETE' });
    if (res.ok) {
      setOutfits((prev) => prev.filter((o) => o.id !== outfitId));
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

  const handleDeleteCalendarEntry = async (id: number) => {
    const res = await authFetch(`/api/v1/calendar/${id}`, { method: 'DELETE' });
    if (res.ok) {
      setCalendarEntries((prev) => prev.filter((c) => c.id !== id));
    }
  };

  const distinctColors = ['All', ...Array.from(new Set(items.map((i) => i.color).filter(Boolean)))];

  const filteredItems = items.filter((item) => {
    if (categoryFilter !== 'All' && item.category !== categoryFilter) return false;
    if (colorFilter !== 'All' && item.color !== colorFilter) return false;
    if (availableOnly && !item.isAvailable) return false;
    if (searchTerm.trim()) {
      const q = searchTerm.toLowerCase();
      const hit =
        item.name.toLowerCase().includes(q) ||
        item.brand.toLowerCase().includes(q) ||
        (item.collectionName || '').toLowerCase().includes(q);
      if (!hit) return false;
    }
    return true;
  });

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
              <label className="block text-xs font-medium mb-1">Garment Photo (Optional for AI Tagging)</label>
              <div className="flex items-center gap-2">
                <label className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 border border-dashed border-[#D7D0C5] dark:border-zinc-700 rounded-md cursor-pointer text-xs">
                  <Camera className="w-3.5 h-3.5" />
                  <span>{classifyPhoto ? 'Photo ready' : 'Upload Garment Photo'}</span>
                  <input type="file" accept="image/*" onChange={handleClassifyUpload} className="hidden" />
                </label>
                <button
                  type="button"
                  onClick={handleAiClassify}
                  disabled={classifying}
                  className="inline-flex items-center gap-1 px-3 py-2 text-xs font-medium bg-violet-100 dark:bg-violet-950/60 text-violet-800 dark:text-violet-300 rounded-md hover:bg-violet-200 disabled:opacity-60 shrink-0"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  {classifying ? 'Tagging...' : 'AI Auto-Classify'}
                </button>
              </div>
              {classifyNotice && (
                <p className="text-[11px] text-violet-700 dark:text-violet-400 mt-1">{classifyNotice}</p>
              )}
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Purchase Date</label>
                <input
                  type="date"
                  value={purchaseDate}
                  onChange={(e) => setPurchaseDate(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Collection / Capsule</label>
                <input
                  type="text"
                  value={collectionName}
                  onChange={(e) => setCollectionName(e.target.value)}
                  placeholder="e.g. Monsoon Work"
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
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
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
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs">
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search garment, brand, or capsule..."
                className="flex-1 min-w-44 px-3 py-1.5 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
              />
              <select
                value={colorFilter}
                onChange={(e) => setColorFilter(e.target.value)}
                className="px-3 py-1.5 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
              >
                {distinctColors.map((c) => (
                  <option key={c} value={c}>
                    {c === 'All' ? 'All Colors' : c}
                  </option>
                ))}
              </select>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={availableOnly}
                  onChange={(e) => setAvailableOnly(e.target.checked)}
                />
                <span>Available Only</span>
              </label>
            </div>

            {filteredItems.length === 0 ? (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">No matching wardrobe pieces</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Add garments on the left or adjust your closet filters.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                {filteredItems.map((item) => (
                  <div
                    key={item.id}
                    className={`bg-white dark:bg-[#141418] border rounded-lg overflow-hidden flex flex-col ${
                      item.isAvailable
                        ? 'border-[#E7E2DA] dark:border-zinc-800'
                        : 'border-amber-400/70 dark:border-amber-800 opacity-90'
                    }`}
                  >
                    <div className="aspect-[4/3] bg-[#EFEAE2] dark:bg-zinc-900 relative">
                      <MediaImage
                        src={item.imageUrl}
                        alt={item.name}
                        className="w-full h-full object-cover"
                      />
                      {item.aiClassified && (
                        <span className="absolute top-2 left-2 px-2 py-0.5 text-[10px] font-medium bg-violet-700 text-white rounded">
                          AI Tagged
                        </span>
                      )}
                      {!item.isAvailable && (
                        <span className="absolute top-2 right-2 px-2 py-0.5 text-[10px] font-medium bg-amber-600 text-white rounded">
                          Laundry / Lent
                        </span>
                      )}
                    </div>
                    <div className="p-4 space-y-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                            {item.category} · {item.color} · Size {item.size}
                          </p>
                          <h4 className="font-semibold text-sm mt-0.5">{item.name}</h4>
                          <p className="text-xs text-[#57524C] dark:text-zinc-400">
                            {item.brand || 'Personal'} · Worn {item.wearCount} times
                            {item.collectionName ? ` · ${item.collectionName}` : ''}
                            {item.purchaseDate ? ` · ${item.purchaseDate}` : ''}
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

                      {item.tags && item.tags.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {item.tags.slice(0, 4).map((t) => (
                            <span
                              key={t}
                              className="px-2 py-0.5 text-[10px] rounded bg-[#FAF8F5] dark:bg-zinc-900 border border-[#EFEAE2] dark:border-zinc-800 text-[#6E6963] dark:text-zinc-400"
                            >
                              #{t}
                            </span>
                          ))}
                        </div>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                        <div className="flex items-center gap-3">
                          <button
                            type="button"
                            onClick={() => handleLogWear(item)}
                            className="text-xs font-medium text-violet-700 dark:text-violet-400 hover:underline"
                          >
                            + Log Wear
                          </button>
                          <button
                            type="button"
                            onClick={() => handleToggleAvailability(item)}
                            className="text-xs text-[#57524C] dark:text-zinc-400 hover:text-violet-700"
                          >
                            {item.isAvailable ? 'Mark Laundry' : 'Mark Ready'}
                          </button>
                        </div>
                        <div className="flex items-center gap-3">
                          <button
                            type="button"
                            onClick={() => setResaleItem(item)}
                            className="text-xs text-[#6E6963] hover:text-violet-700 dark:hover:text-violet-400 inline-flex items-center gap-1"
                          >
                            <Tag className="w-3.5 h-3.5" />
                            Sell or rent
                          </button>
                          <button
                            type="button"
                            onClick={() => openEditItem(item)}
                            className="text-xs text-[#6E6963] hover:text-violet-700 dark:hover:text-violet-400 inline-flex items-center gap-1"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                            Edit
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
                        onClick={() => handleToggleOutfitItem(item.id)}
                        className={`w-full flex items-center justify-between px-3 py-1.5 text-xs rounded ${
                          selected
                            ? 'bg-violet-700 text-white'
                            : 'hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                        }`}
                      >
                        <span>
                          {item.name} ({item.category}) {!item.isAvailable ? '· Laundry' : ''}
                        </span>
                        {selected && <Check className="w-3.5 h-3.5" />}
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {selectedItemIds.length > 0 && (
              <div className="p-3 rounded-md border border-[#E7E2DA] dark:border-zinc-800 bg-[#FAF8F5] dark:bg-zinc-900/60 space-y-2">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-[#6E6963] dark:text-zinc-400">
                  Visual Collage Canvas
                </p>
                <div className="grid grid-cols-3 gap-2">
                  {[...selectedItemIds]
                    .sort((a, b) => (collageLayout[a]?.order || 0) - (collageLayout[b]?.order || 0))
                    .map((itemId) => {
                      const garment = items.find((i) => i.id === itemId);
                      if (!garment) return null;
                      const scale = collageLayout[itemId]?.scale ?? 1;
                      return (
                        <div
                          key={itemId}
                          className="border border-[#E7E2DA] dark:border-zinc-700 rounded bg-white dark:bg-[#141418] p-1.5 space-y-1 text-center"
                        >
                          <div className="aspect-square overflow-hidden rounded">
                            <MediaImage
                              src={garment.imageUrl}
                              alt={garment.name}
                              className="w-full h-full object-cover transition-transform"
                            />
                          </div>
                          <p className="text-[10px] truncate">{garment.name}</p>
                          <div className="flex justify-center gap-1 text-[10px]">
                            {[0.85, 1, 1.2].map((s) => (
                              <button
                                key={s}
                                type="button"
                                onClick={() =>
                                  setCollageLayout((prev) => ({
                                    ...prev,
                                    [itemId]: { ...(prev[itemId] || { order: 1 }), scale: s },
                                  }))
                                }
                                className={`px-1 rounded ${
                                  scale === s ? 'bg-violet-700 text-white' : 'bg-[#EFEAE2] dark:bg-zinc-800'
                                }`}
                              >
                                {s === 0.85 ? 'S' : s === 1 ? 'M' : 'L'}
                              </button>
                            ))}
                          </div>
                        </div>
                      );
                    })}
                </div>
              </div>
            )}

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
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-editorial text-2xl font-semibold">Saved Outfit Boards</h3>
              {outfits.length >= 2 && (
                <button
                  type="button"
                  onClick={() => {
                    if (!showCompare && !compareIds[0]) {
                      setCompareIds([outfits[0].id, outfits[1].id]);
                    }
                    setShowCompare((v) => !v);
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-900"
                >
                  <ArrowLeftRight className="w-3.5 h-3.5" />
                  {showCompare ? 'Hide Comparison' : 'Compare 2 Looks'}
                </button>
              )}
            </div>

            {studioNotice && (
              <p className="text-xs p-3 rounded-md border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300">
                {studioNotice}
              </p>
            )}

            {showCompare && outfits.length >= 2 && (
              <div className="p-4 bg-white dark:bg-[#141418] border border-violet-300 dark:border-violet-800 rounded-lg space-y-3">
                <p className="text-xs font-semibold">Side-by-Side Look Comparison</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {[0, 1].map((slot) => {
                    const look = outfits.find((o) => o.id === compareIds[slot]);
                    return (
                      <div key={slot} className="space-y-2 border border-[#EFEAE2] dark:border-zinc-800 p-3 rounded-md">
                        <select
                          value={compareIds[slot] ?? ''}
                          onChange={(e) => {
                            const nextId = Number(e.target.value);
                            setCompareIds((prev) =>
                              slot === 0 ? [nextId, prev[1]] : [prev[0], nextId],
                            );
                          }}
                          className="w-full px-2 py-1 text-xs rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                        >
                          {outfits.map((o) => (
                            <option key={o.id} value={o.id}>
                              {o.title}
                            </option>
                          ))}
                        </select>
                        {look && (
                          <div className="text-xs space-y-1.5">
                            <p className="font-semibold">{look.occasion} · {look.season}</p>
                            <p className="text-[#57524C] dark:text-zinc-300">{look.notes || 'No styling notes.'}</p>
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {look.itemIds.map((id) => {
                                const piece = items.find((i) => i.id === id);
                                return piece ? (
                                  <span key={id} className="px-2 py-0.5 text-[10px] rounded bg-[#EFEAE2] dark:bg-zinc-800">
                                    {piece.name} ({piece.color})
                                  </span>
                                ) : null;
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {outfits.length === 0 ? (
              <div className="p-10 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="text-sm text-[#6E6963] dark:text-zinc-400">
                  No saved outfits yet. Combine pieces on the left to build your capsule boards.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {outfits.map((o) => {
                  const boardItems = o.itemIds
                    .map((id) => items.find((i) => i.id === id))
                    .filter((x): x is WardrobeItem => Boolean(x));
                  return (
                    <div
                      key={o.id}
                      className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
                    >
                      <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                        {o.occasion} · {o.season}
                      </p>
                      <h4 className="font-editorial text-xl font-semibold">{o.title}</h4>
                      {boardItems.length > 0 && (
                        <div className="grid grid-cols-4 gap-1.5">
                          {boardItems.slice(0, 4).map((bi) => (
                            <div key={bi.id} className="aspect-square rounded overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900">
                              <MediaImage src={bi.imageUrl} alt={bi.name} className="w-full h-full object-cover" />
                            </div>
                          ))}
                        </div>
                      )}
                      <p className="text-xs text-[#57524C] dark:text-zinc-300">{o.notes || 'Ready to wear.'}</p>
                      <p className="text-xs font-mono text-violet-700 dark:text-violet-400">
                        {o.itemIds.length} linked wardrobe items
                      </p>
                      <div className="flex items-center justify-between gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                        <button
                          type="button"
                          onClick={() => handlePublishOutfit(o.id)}
                          className="inline-flex items-center gap-1 text-xs font-medium text-violet-700 dark:text-violet-400 hover:underline"
                        >
                          <Share2 className="w-3.5 h-3.5" />
                          Publish to Feed
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteOutfit(o.id)}
                          className="inline-flex items-center gap-1 text-xs text-[#6E6963] hover:text-red-600"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                          Remove
                        </button>
                      </div>
                    </div>
                  );
                })}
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
                {calendarEntries.map((entry) => {
                  const linkedOutfit = entry.outfitId
                    ? outfits.find((o) => o.id === entry.outfitId)
                    : undefined;
                  const unavailableNames = linkedOutfit
                    ? linkedOutfit.itemIds
                        .map((id) => items.find((i) => i.id === id))
                        .filter((i): i is WardrobeItem => Boolean(i && !i.isAvailable))
                        .map((i) => i.name)
                    : [];
                  return (
                    <div
                      key={entry.id}
                      className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                    >
                      <div className="space-y-1">
                        <p className="font-mono text-xs text-violet-700 dark:text-violet-400">
                          {entry.plannedDate} · {entry.weatherNote}
                        </p>
                        <h4 className="font-semibold text-sm">{entry.eventName}</h4>
                        {entry.outfitTitle && (
                          <p className="text-xs text-[#57524C] dark:text-zinc-400">
                            Outfit: {entry.outfitTitle}
                          </p>
                        )}
                        {unavailableNames.length > 0 && (
                          <p className="inline-flex items-center gap-1 text-[11px] text-amber-700 dark:text-amber-400">
                            <AlertTriangle className="w-3.5 h-3.5" />
                            Unavailable piece in look: {unavailableNames.join(', ')}
                          </p>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDeleteCalendarEntry(entry.id)}
                        className="inline-flex items-center gap-1 text-xs text-[#6E6963] hover:text-red-600 self-start sm:self-center"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        Remove
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
      {/* Edit Wardrobe Piece Modal */}
      {editingItem && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-editorial text-2xl font-semibold">Edit Wardrobe Piece</h3>
              <button
                type="button"
                onClick={() => setEditingItem(null)}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={handleSaveEditItem} className="space-y-3 text-xs">
              <div>
                <label className="block font-medium mb-1">Garment Name</label>
                <input
                  type="text"
                  required
                  value={editItemName}
                  onChange={(e) => setEditItemName(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-medium mb-1">Category</label>
                  <select
                    value={editItemCategory}
                    onChange={(e) => setEditItemCategory(e.target.value)}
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
                  <label className="block font-medium mb-1">Color</label>
                  <input
                    type="text"
                    value={editItemColor}
                    onChange={(e) => setEditItemColor(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block font-medium mb-1">Brand</label>
                  <input
                    type="text"
                    value={editItemBrand}
                    onChange={(e) => setEditItemBrand(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
                <div>
                  <label className="block font-medium mb-1">Size</label>
                  <input
                    type="text"
                    value={editItemSize}
                    onChange={(e) => setEditItemSize(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
                <div>
                  <label className="block font-medium mb-1">Price (₹)</label>
                  <input
                    type="number"
                    value={editItemPriceInr}
                    onChange={(e) => setEditItemPriceInr(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
              </div>
              <div>
                <label className="block font-medium mb-1">Collection / Capsule</label>
                <input
                  type="text"
                  value={editItemCollectionName}
                  onChange={(e) => setEditItemCollectionName(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingItem(null)}
                  className="px-4 py-2 border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingItemEdit}
                  className="px-4 py-2 bg-violet-700 text-white rounded-md font-medium"
                >
                  {savingItemEdit ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      <ListForResaleDialog open={resaleItem !== null} onClose={() => setResaleItem(null)} wardrobeItem={resaleItem ?? undefined} />
    </div>
  );
}
