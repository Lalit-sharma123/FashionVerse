import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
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
  Search,
  Share2,
  Shirt,
  Sparkles,
  Tag,
  Trash2,
  WashingMachine,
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
  const [plannedDate, setPlannedDate] = useState(() => new Date().toLocaleDateString('en-CA'));
  const [eventName, setEventName] = useState('');
  const [selectedOutfitId, setSelectedOutfitId] = useState<string>('');
  const [weatherNote, setWeatherNote] = useState('26°C · Clear Evening');

  // Closet UI
  const [showAddForm, setShowAddForm] = useState(false);
  const [addSaving, setAddSaving] = useState(false);
  const [addError, setAddError] = useState('');
  const [sortBy, setSortBy] = useState<'recent' | 'most' | 'least' | 'price'>('recent');
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [editPhoto, setEditPhoto] = useState<{ base64: string; mimeType: string } | null>(null);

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
      <div className={`${CARD} px-6 py-16 sm:py-20 text-center bg-gradient-to-b from-[#FBF9F6] to-white dark:from-[#141418] dark:to-[#141418]`}>
        <span className="mx-auto w-14 h-14 rounded-2xl bg-violet-50 dark:bg-violet-950/40 text-violet-700 dark:text-violet-400 flex items-center justify-center">
          <Shirt className="w-6 h-6" aria-hidden />
        </span>
        <h2 className="font-editorial text-3xl font-semibold mt-4">Your closet, on your phone</h2>
        <p className="text-sm text-[#6E6963] dark:text-zinc-400 max-w-md mx-auto mt-2 leading-relaxed">
          Photograph what you own, build outfits from it and plan what to wear each day. Sign in to get started.
        </p>
        <button type="button" onClick={onRequireSignIn} className={`${PRIMARY_BTN} mt-6`}>
          Sign in
        </button>
      </div>
    );
  }

  /** Upload a picked photo and return its /uploads URL. */
  const uploadPhoto = async (photo: { base64: string; mimeType: string }): Promise<string> => {
    const res = await authFetch('/api/v1/uploads', {
      method: 'POST',
      body: JSON.stringify({ dataUrl: `data:${photo.mimeType};base64,${photo.base64}` }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.url) throw new Error(data.error || 'Could not upload the photo.');
    return data.url as string;
  };

  const handleAddItem = async (e: React.FormEvent) => {
    e.preventDefault();
    setAddSaving(true);
    setAddError('');
    try {
      const finalImage = classifyPhoto ? await uploadPhoto(classifyPhoto) : imageUrl;
      const res = await authFetch('/api/v1/wardrobe/items', {
        method: 'POST',
        body: JSON.stringify({
          name,
          category,
          brand,
          color,
          size,
          priceInr: Number(priceInr || 0),
          imageUrl: finalImage,
          purchaseDate: purchaseDate || undefined,
          collectionName: collectionName || undefined,
          tags: aiTags,
          aiClassified,
        }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || 'Could not save this piece.');
      }
      setName('');
      setBrand('');
      setPurchaseDate('');
      setCollectionName('');
      setAiClassified(false);
      setAiTags([]);
      setClassifyNotice('');
      setClassifyPhoto(null);
      setShowAddForm(false);
      await loadWardrobeData();
    } catch (err) {
      setAddError(err instanceof Error ? err.message : 'Could not save this piece.');
    } finally {
      setAddSaving(false);
    }
  };

  const handleClassifyUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || '');
      setClassifyPhoto({ base64: res.split(',')[1] || '', mimeType: file.type || 'image/jpeg' });
      setClassifyNotice('Photo added. Tap "Fill in with AI" to detect the name, category and colour.');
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
          `Filled in by AI${data.result.fabric ? ` · ${data.result.fabric}` : ''}${data.result.styleTag ? ` · ${data.result.styleTag}` : ''}. Check the details before saving.`,
        );
      }
    } finally {
      setClassifying(false);
    }
  };

  const openEditItem = (item: WardrobeItem) => {
    setEditingItem(item);
    setEditPhoto(null);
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
      const newImage = editPhoto ? await uploadPhoto(editPhoto) : undefined;
      const res = await authFetch(`/api/v1/wardrobe/items/${editingItem.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          ...(newImage ? { imageUrl: newImage } : {}),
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
    } catch (err) {
      window.alert(err instanceof Error ? err.message : 'Could not save changes.');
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
    const res = await authFetch(`/api/v1/wardrobe/items/${id}`, { method: 'DELETE' });
    setConfirmDeleteId(null);
    if (res.ok) setItems((prev) => prev.filter((i) => i.id !== id));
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
  const categoryCounts = items.reduce<Record<string, number>>((acc, i) => {
    acc[i.category] = (acc[i.category] || 0) + 1;
    return acc;
  }, {});
  const categoryChips = ['All', ...WARDROBE_CATEGORIES.filter((c) => categoryCounts[c])];

  const filteredItems = items
    .filter((item) => {
      if (categoryFilter !== 'All' && item.category !== categoryFilter) return false;
      if (colorFilter !== 'All' && item.color !== colorFilter) return false;
      if (availableOnly && !item.isAvailable) return false;
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase();
        const hit =
          item.name.toLowerCase().includes(q) ||
          item.brand.toLowerCase().includes(q) ||
          item.color.toLowerCase().includes(q) ||
          (item.collectionName || '').toLowerCase().includes(q) ||
          (item.tags || []).some((t) => t.toLowerCase().includes(q));
        if (!hit) return false;
      }
      return true;
    })
    .sort((a, b) => {
      if (sortBy === 'most') return b.wearCount - a.wearCount;
      if (sortBy === 'least') return a.wearCount - b.wearCount;
      if (sortBy === 'price') return (b.priceInr || 0) - (a.priceInr || 0);
      return b.id - a.id;
    });

  const filtersActive = categoryFilter !== 'All' || colorFilter !== 'All' || availableOnly || searchTerm.trim() !== '';
  const closetValue = items.reduce((sum, i) => sum + (i.priceInr || 0), 0);
  const readyCount = items.filter((i) => i.isAvailable).length;
  const neverWorn = items.filter((i) => i.wearCount === 0).length;
  const favouriteCount = items.filter((i) => i.isFavorite).length;

  const todayIso = localIso(new Date());
  const sortedEntries = [...calendarEntries].sort((a, b) => a.plannedDate.localeCompare(b.plannedDate));
  const upcomingEntries = sortedEntries.filter((e) => e.plannedDate >= todayIso);
  const pastEntries = sortedEntries.filter((e) => e.plannedDate < todayIso).reverse();

  const TABS = [
    { id: 'closet', label: 'Closet', icon: Shirt, count: items.length, title: 'Your closet', blurb: 'Everything you own in one place. Track what you wear, what needs washing and what earns its keep.' },
    { id: 'studio', label: 'Outfit studio', icon: Layers, count: outfits.length, title: 'Outfit studio', blurb: 'Put pieces together into outfits you can reuse, compare and share.' },
    { id: 'calendar', label: 'Planner', icon: Calendar, count: upcomingEntries.length, title: 'Outfit planner', blurb: 'Decide what to wear before the day arrives. We flag anything still in the wash.' },
  ] as const;
  const activeTab = TABS.find((t) => t.id === tab) ?? TABS[0];

  return (
    <div className="space-y-6 sm:space-y-8">
      <header className="space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">Wardrobe</p>
            <h2 className="font-editorial text-3xl sm:text-[2.6rem] leading-tight font-semibold mt-1">{activeTab.title}</h2>
            <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1.5 max-w-xl">{activeTab.blurb}</p>
          </div>
          {tab === 'closet' && (
            <button type="button" onClick={() => setShowAddForm(true)} className={`${PRIMARY_BTN} self-start sm:self-end`}>
              <Plus className="w-4 h-4" aria-hidden />
              Add a piece
            </button>
          )}
        </div>

        <nav
          aria-label="Wardrobe sections"
          className="sticky top-14 md:top-0 z-20 -mx-4 sm:mx-0 bg-white/90 dark:bg-black/85 backdrop-blur border-b border-[#E7E2DA] dark:border-zinc-800"
        >
          <div className="flex gap-1 overflow-x-auto no-scrollbar px-4 sm:px-0" role="tablist">
            {TABS.map((t) => {
              const Icon = t.icon;
              const active = tab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setTab(t.id)}
                  className={`relative inline-flex items-center gap-2 px-3 sm:px-4 py-3 text-sm whitespace-nowrap shrink-0 transition-colors ${
                    active ? 'text-[#141312] dark:text-white font-semibold' : 'text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
                  }`}
                >
                  <Icon className={`w-4 h-4 ${active ? 'text-violet-700 dark:text-violet-400' : ''}`} aria-hidden />
                  {t.label}
                  {t.count > 0 && (
                    <span className={`min-w-5 px-1.5 py-0.5 rounded-full text-[10px] font-semibold tabular-nums ${active ? 'bg-violet-700 text-white' : 'bg-[#EFEAE2] dark:bg-zinc-800 text-[#57524C] dark:text-zinc-300'}`}>
                      {t.count}
                    </span>
                  )}
                  {active && <span className="absolute left-2 right-2 -bottom-px h-0.5 rounded-full bg-violet-700 dark:bg-violet-400" />}
                </button>
              );
            })}
          </div>
        </nav>
      </header>

      {/* CLOSET */}
      {tab === 'closet' && (
        <div className="space-y-6">
          {items.length > 0 && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Stat label="Pieces" value={items.length} note={`${favouriteCount} favourite${favouriteCount === 1 ? '' : 's'}`} />
              <Stat label="Ready to wear" value={readyCount} note={`${items.length - readyCount} in the wash or lent`} />
              <Stat label="Closet value" value={`₹${closetValue.toLocaleString('en-IN')}`} note="What you paid" />
              <Stat
                label="Not worn yet"
                value={neverWorn}
                note={neverWorn ? 'Give them a day out' : 'Everything gets worn'}
                tone={neverWorn ? 'warn' : 'good'}
              />
            </div>
          )}

          {items.length > 0 && (
            <div className="space-y-3">
              <div className="flex gap-2 overflow-x-auto no-scrollbar -mx-4 px-4 sm:mx-0 sm:px-0 sm:flex-wrap">
                {categoryChips.map((cat) => {
                  const active = categoryFilter === cat;
                  return (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setCategoryFilter(cat)}
                      className={`shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-full border transition-colors ${
                        active
                          ? 'border-[#141312] bg-[#141312] text-white dark:border-white dark:bg-white dark:text-black'
                          : 'border-[#E7E2DA] dark:border-zinc-700 hover:border-[#141312] dark:hover:border-zinc-400'
                      }`}
                    >
                      {cat}
                      <span className={`tabular-nums ${active ? 'opacity-70' : 'text-[#A39D95]'}`}>
                        {cat === 'All' ? items.length : categoryCounts[cat]}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 min-w-[200px]">
                  <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-[#A39D95]" aria-hidden />
                  <input
                    type="search"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    placeholder="Search by name, brand, colour or tag"
                    aria-label="Search your closet"
                    className={`${INPUT} pl-9 py-2`}
                  />
                </div>
                <select value={colorFilter} onChange={(e) => setColorFilter(e.target.value)} aria-label="Filter by colour" className={FILTER_SELECT}>
                  {distinctColors.map((c) => (
                    <option key={c} value={c}>
                      {c === 'All' ? 'All colours' : c}
                    </option>
                  ))}
                </select>
                <select value={sortBy} onChange={(e) => setSortBy(e.target.value as typeof sortBy)} aria-label="Sort" className={FILTER_SELECT}>
                  <option value="recent">Newest first</option>
                  <option value="most">Most worn</option>
                  <option value="least">Least worn</option>
                  <option value="price">Highest price</option>
                </select>
                <button
                  type="button"
                  role="switch"
                  aria-checked={availableOnly}
                  onClick={() => setAvailableOnly((v) => !v)}
                  className={`inline-flex items-center gap-2 px-3 py-2 text-xs font-medium rounded-xl border transition-colors ${
                    availableOnly
                      ? 'border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-300'
                      : 'border-[#D7D0C5] dark:border-zinc-700'
                  }`}
                >
                  <Check className={`w-3.5 h-3.5 ${availableOnly ? '' : 'opacity-30'}`} aria-hidden />
                  Ready to wear
                </button>
              </div>
            </div>
          )}

          {items.length === 0 ? (
            <EmptyState
              icon={Shirt}
              title="Start your digital closet"
              text="Snap a photo of a piece you own and AI fills in the name, category and colour. Add a few favourites to begin. You can build outfits from them straight away."
              action={
                <button type="button" onClick={() => setShowAddForm(true)} className={PRIMARY_BTN}>
                  <Camera className="w-4 h-4" aria-hidden />
                  Add your first piece
                </button>
              }
            />
          ) : filteredItems.length === 0 ? (
            <EmptyState
              icon={Search}
              title="Nothing matches"
              text="No pieces fit these filters."
              action={
                filtersActive ? (
                  <button
                    type="button"
                    onClick={() => {
                      setCategoryFilter('All');
                      setColorFilter('All');
                      setAvailableOnly(false);
                      setSearchTerm('');
                    }}
                    className={GHOST_BTN}
                  >
                    Clear filters
                  </button>
                ) : null
              }
            />
          ) : (
            <div className="grid grid-cols-2 md:grid-cols-3 gap-3 sm:gap-5">
              {filteredItems.map((item) => {
                const costPerWear = item.priceInr > 0 && item.wearCount > 0 ? Math.round(item.priceInr / item.wearCount) : null;
                return (
                  <article
                    key={item.id}
                    className={`group bg-white dark:bg-[#141418] border rounded-2xl overflow-hidden flex flex-col transition-shadow hover:shadow-md ${
                      item.isAvailable ? 'border-[#E7E2DA] dark:border-zinc-800' : 'border-amber-300 dark:border-amber-800'
                    }`}
                  >
                    <div className="aspect-[4/5] bg-[#EFEAE2] dark:bg-zinc-900 relative overflow-hidden">
                      <MediaImage
                        src={item.imageUrl}
                        alt={item.name}
                        fallbackLabel={item.category}
                        className={`w-full h-full object-cover transition-transform duration-300 group-hover:scale-[1.03] ${item.isAvailable ? '' : 'opacity-60 grayscale-[40%]'}`}
                      />
                      <div className="absolute top-2 left-2 flex flex-col items-start gap-1">
                        {!item.isAvailable && (
                          <span className="px-2 py-0.5 text-[10px] font-semibold bg-amber-500 text-white rounded-full">In the wash</span>
                        )}
                        {item.aiClassified && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-semibold bg-white/90 text-violet-800 rounded-full backdrop-blur">
                            <Sparkles className="w-3 h-3" aria-hidden />
                            AI
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleToggleFavorite(item)}
                        aria-label={item.isFavorite ? `Remove ${item.name} from favourites` : `Add ${item.name} to favourites`}
                        aria-pressed={item.isFavorite}
                        className="absolute top-2 right-2 w-8 h-8 rounded-full bg-white/90 dark:bg-black/60 backdrop-blur flex items-center justify-center shadow-sm hover:scale-105 transition-transform"
                      >
                        <Heart className={`w-4 h-4 ${item.isFavorite ? 'fill-rose-500 text-rose-500' : 'text-[#3F3A35] dark:text-white'}`} />
                      </button>
                      <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded-full bg-black/60 text-white text-[10px] font-medium backdrop-blur tabular-nums">
                        Worn {item.wearCount}×
                      </span>
                    </div>

                    <div className="p-3 sm:p-4 flex-1 flex flex-col gap-2">
                      <div className="min-w-0">
                        <h4 className="text-sm font-semibold leading-snug line-clamp-2">{item.name}</h4>
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400 mt-0.5 truncate">
                          {[item.brand && item.brand !== 'Personal Piece' ? item.brand : null, item.color, item.size ? `Size ${item.size}` : null]
                            .filter(Boolean)
                            .join(' · ')}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        <Pill>{item.category}</Pill>
                        {item.collectionName && item.collectionName !== 'Main Closet' && <Pill>{item.collectionName}</Pill>}
                        {costPerWear !== null && <Pill tone="violet">₹{costPerWear.toLocaleString('en-IN')}/wear</Pill>}
                      </div>

                      <div className="mt-auto pt-2 flex flex-wrap sm:flex-nowrap items-center gap-1 border-t border-[#EFEAE2] dark:border-zinc-800">
                        <button
                          type="button"
                          onClick={() => handleLogWear(item)}
                          className="w-full sm:w-auto sm:flex-1 inline-flex items-center justify-center gap-1 px-2 py-1.5 text-xs font-semibold whitespace-nowrap rounded-lg bg-violet-50 sm:bg-transparent dark:bg-violet-950/30 sm:dark:bg-transparent text-violet-700 dark:text-violet-300 hover:bg-violet-50 dark:hover:bg-violet-950/30"
                        >
                          <Plus className="w-3.5 h-3.5" aria-hidden />
                          Wore it
                        </button>
                        <div className="flex flex-1 sm:flex-none items-center justify-between sm:justify-start gap-0.5">
                        <IconButton
                          label={item.isAvailable ? 'Mark as in the wash' : 'Mark as ready to wear'}
                          onClick={() => handleToggleAvailability(item)}
                          active={!item.isAvailable}
                        >
                          <WashingMachine className="w-4 h-4" />
                        </IconButton>
                        <IconButton label="Sell or rent" onClick={() => setResaleItem(item)}>
                          <Tag className="w-4 h-4" />
                        </IconButton>
                        <IconButton label="Edit" onClick={() => openEditItem(item)}>
                          <Edit3 className="w-4 h-4" />
                        </IconButton>
                        <IconButton label="Remove" onClick={() => setConfirmDeleteId(item.id)} danger>
                          <Trash2 className="w-4 h-4" />
                        </IconButton>
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* OUTFIT STUDIO */}
      {tab === 'studio' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <form onSubmit={handleSaveOutfit} className={`lg:col-span-5 ${CARD} p-5 sm:p-6 space-y-4`}>
            <div>
              <h3 className="font-editorial text-2xl font-semibold">Create an outfit</h3>
              <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">Tap pieces from your closet to add them.</p>
            </div>
            <Field label="Outfit name">
              <input type="text" required value={outfitTitle} onChange={(e) => setOutfitTitle(e.target.value)} placeholder="e.g. Monsoon gallery walk" className={INPUT} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Occasion">
                <input type="text" value={outfitOccasion} onChange={(e) => setOutfitOccasion(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Season">
                <select value={outfitSeason} onChange={(e) => setOutfitSeason(e.target.value)} className={SELECT}>
                  {['All Season', 'Summer', 'Monsoon', 'Winter', 'Festive'].map((s) => (
                    <option key={s} value={s}>
                      {s === 'All Season' ? 'Any season' : s}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-medium text-[#57524C] dark:text-zinc-300">Pieces</span>
                <span className="text-xs text-[#6E6963] dark:text-zinc-400 tabular-nums">{selectedItemIds.length} selected</span>
              </div>
              {items.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400 p-4 rounded-xl bg-[#F8F5F0] dark:bg-zinc-900/60">
                  Your closet is empty. Add pieces in the Closet tab, or save this outfit with notes only.
                </p>
              ) : (
                <div className="grid grid-cols-4 sm:grid-cols-5 gap-2 max-h-64 overflow-y-auto p-0.5">
                  {items.map((item) => {
                    const selected = selectedItemIds.includes(item.id);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => handleToggleOutfitItem(item.id)}
                        aria-pressed={selected}
                        title={item.name}
                        className={`relative aspect-square rounded-xl overflow-hidden ring-2 transition ${
                          selected ? 'ring-violet-600' : 'ring-transparent hover:ring-[#D7D0C5]'
                        }`}
                      >
                        <MediaImage src={item.imageUrl} alt={item.name} fallbackLabel={item.category.slice(0, 1)} className={`w-full h-full object-cover ${item.isAvailable ? '' : 'opacity-50'}`} />
                        {selected && (
                          <span className="absolute inset-0 bg-violet-700/30 flex items-center justify-center">
                            <span className="w-6 h-6 rounded-full bg-violet-700 text-white flex items-center justify-center">
                              <Check className="w-3.5 h-3.5" />
                            </span>
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {selectedItemIds.length > 0 && (
              <div className="p-3 rounded-xl bg-[#F8F5F0] dark:bg-zinc-900/60 space-y-2">
                <p className="text-xs font-medium text-[#57524C] dark:text-zinc-300">Board preview · set how big each piece shows</p>
                <div className="grid grid-cols-3 gap-2">
                  {[...selectedItemIds]
                    .sort((a, b) => (collageLayout[a]?.order || 0) - (collageLayout[b]?.order || 0))
                    .map((itemId) => {
                      const garment = items.find((i) => i.id === itemId);
                      if (!garment) return null;
                      const scale = collageLayout[itemId]?.scale ?? 1;
                      return (
                        <div key={itemId} className="rounded-lg bg-white dark:bg-[#141418] p-1.5 space-y-1 text-center">
                          <div className="aspect-square overflow-hidden rounded-md">
                            <MediaImage src={garment.imageUrl} alt={garment.name} className="w-full h-full object-cover" />
                          </div>
                          <p className="text-[10px] truncate">{garment.name}</p>
                          <div className="flex justify-center gap-1 text-[10px]" role="group" aria-label={`Size of ${garment.name} on the board`}>
                            {[0.85, 1, 1.2].map((sz) => (
                              <button
                                key={sz}
                                type="button"
                                aria-pressed={scale === sz}
                                onClick={() =>
                                  setCollageLayout((prev) => ({
                                    ...prev,
                                    [itemId]: { ...(prev[itemId] || { order: 1 }), scale: sz },
                                  }))
                                }
                                className={`w-6 py-0.5 rounded ${scale === sz ? 'bg-violet-700 text-white' : 'bg-[#EFEAE2] dark:bg-zinc-800'}`}
                              >
                                {sz === 0.85 ? 'S' : sz === 1 ? 'M' : 'L'}
                              </button>
                            ))}
                          </div>
                        </div>
                      );
                    })}
                </div>
              </div>
            )}

            <Field label="Styling notes (optional)">
              <textarea rows={2} value={outfitNotes} onChange={(e) => setOutfitNotes(e.target.value)} placeholder="Roll the sleeves, add a belt, swap to loafers if it rains…" className={`${INPUT} resize-none`} />
            </Field>
            <button type="submit" className={`${PRIMARY_BTN} w-full justify-center py-3`}>
              <Layers className="w-4 h-4" aria-hidden />
              Save outfit
            </button>
          </form>

          <div className="lg:col-span-7 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-editorial text-2xl font-semibold">Saved outfits</h3>
              {outfits.length >= 2 && (
                <button
                  type="button"
                  onClick={() => {
                    if (!showCompare && !compareIds[0]) setCompareIds([outfits[0].id, outfits[1].id]);
                    setShowCompare((v) => !v);
                  }}
                  className={GHOST_BTN}
                >
                  <ArrowLeftRight className="w-3.5 h-3.5" aria-hidden />
                  {showCompare ? 'Hide comparison' : 'Compare two'}
                </button>
              )}
            </div>

            {studioNotice && (
              <div role="status" className="flex items-start gap-2.5 p-3 text-sm border border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded-xl">
                <Check className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
                <p className="flex-1">{studioNotice}</p>
                <button type="button" onClick={() => setStudioNotice('')} aria-label="Dismiss" className="opacity-70 hover:opacity-100">
                  <X className="w-4 h-4" />
                </button>
              </div>
            )}

            {showCompare && outfits.length >= 2 && (
              <div className={`${CARD} p-4 border-violet-300 dark:border-violet-800`}>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {[0, 1].map((slot) => {
                    const look = outfits.find((o) => o.id === compareIds[slot]);
                    const lookItems = look ? look.itemIds.map((id) => items.find((i) => i.id === id)).filter((x): x is WardrobeItem => Boolean(x)) : [];
                    return (
                      <div key={slot} className="space-y-3">
                        <select
                          value={compareIds[slot] ?? ''}
                          onChange={(e) => {
                            const nextId = Number(e.target.value);
                            setCompareIds((prev) => (slot === 0 ? [nextId, prev[1]] : [prev[0], nextId]));
                          }}
                          aria-label={`Outfit ${slot + 1}`}
                          className={SELECT}
                        >
                          {outfits.map((o) => (
                            <option key={o.id} value={o.id}>
                              {o.title}
                            </option>
                          ))}
                        </select>
                        {look && (
                          <>
                            <Mosaic items={lookItems} />
                            <p className="text-xs text-[#6E6963] dark:text-zinc-400">{look.occasion} · {look.season}</p>
                            <p className="text-sm text-[#3F3A35] dark:text-zinc-300">{look.notes || 'No notes.'}</p>
                          </>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {outfits.length === 0 ? (
              <EmptyState icon={Layers} title="No outfits yet" text="Pick a few pieces on the left and save them as an outfit. You can plan it for a date or share it to your feed later." />
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {outfits.map((o) => {
                  const boardItems = o.itemIds.map((id) => items.find((i) => i.id === id)).filter((x): x is WardrobeItem => Boolean(x));
                  return (
                    <article key={o.id} className={`${CARD} overflow-hidden flex flex-col`}>
                      <Mosaic items={boardItems} />
                      <div className="p-4 flex-1 flex flex-col gap-2">
                        <p className="text-[11px] font-semibold uppercase tracking-wider text-violet-700 dark:text-violet-400">
                          {o.occasion}
                          {o.season && o.season !== 'All Season' ? ` · ${o.season}` : ''}
                        </p>
                        <h4 className="font-editorial text-xl font-semibold leading-snug">{o.title}</h4>
                        {o.notes && <p className="text-sm text-[#57524C] dark:text-zinc-300 line-clamp-3">{o.notes}</p>}
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                          {o.itemIds.length} piece{o.itemIds.length === 1 ? '' : 's'}
                          {o.isPublished ? ' · Shared' : ''}
                        </p>
                        <div className="mt-auto pt-2 flex items-center gap-1 border-t border-[#EFEAE2] dark:border-zinc-800">
                          <button
                            type="button"
                            onClick={() => handlePublishOutfit(o.id)}
                            className="flex-1 inline-flex items-center justify-center gap-1.5 px-2 py-1.5 text-xs font-semibold rounded-lg text-violet-700 dark:text-violet-300 hover:bg-violet-50 dark:hover:bg-violet-950/30"
                          >
                            <Share2 className="w-3.5 h-3.5" aria-hidden />
                            Share to feed
                          </button>
                          <IconButton
                            label="Plan for a date"
                            onClick={() => {
                              setSelectedOutfitId(String(o.id));
                              if (!eventName) setEventName(o.occasion || o.title);
                              setTab('calendar');
                            }}
                          >
                            <Calendar className="w-4 h-4" />
                          </IconButton>
                          <IconButton
                            label="Delete outfit"
                            danger
                            onClick={() => {
                              if (window.confirm(`Delete the outfit "${o.title}"?`)) void handleDeleteOutfit(o.id);
                            }}
                          >
                            <Trash2 className="w-4 h-4" />
                          </IconButton>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* PLANNER */}
      {tab === 'calendar' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <form onSubmit={handleScheduleOutfit} className={`lg:col-span-5 ${CARD} p-5 sm:p-6 space-y-4`}>
            <div>
              <h3 className="font-editorial text-2xl font-semibold">Plan a day</h3>
              <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">Pick the date, say what it's for and attach a saved outfit.</p>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Date">
                <input type="date" required value={plannedDate} onChange={(e) => setPlannedDate(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Weather">
                <input type="text" value={weatherNote} onChange={(e) => setWeatherNote(e.target.value)} className={INPUT} />
              </Field>
            </div>
            <Field label="What's it for?">
              <input type="text" required value={eventName} onChange={(e) => setEventName(e.target.value)} placeholder="e.g. Client presentation" className={INPUT} />
            </Field>
            <Field label="Outfit">
              <select value={selectedOutfitId} onChange={(e) => setSelectedOutfitId(e.target.value)} className={SELECT}>
                <option value="">Decide later</option>
                {outfits.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.title}
                  </option>
                ))}
              </select>
            </Field>
            {selectedOutfitId && (
              <div className="rounded-xl overflow-hidden border border-[#E7E2DA] dark:border-zinc-800">
                <Mosaic
                  items={(outfits.find((o) => String(o.id) === selectedOutfitId)?.itemIds ?? [])
                    .map((id) => items.find((i) => i.id === id))
                    .filter((x): x is WardrobeItem => Boolean(x))}
                  compact
                />
              </div>
            )}
            <button type="submit" className={`${PRIMARY_BTN} w-full justify-center py-3`}>
              <Calendar className="w-4 h-4" aria-hidden />
              Add to planner
            </button>
          </form>

          <div className="lg:col-span-7 space-y-6">
            <section className="space-y-3">
              <h3 className="font-editorial text-2xl font-semibold">Coming up</h3>
              {upcomingEntries.length === 0 ? (
                <EmptyState icon={Calendar} title="Nothing planned" text="Plan tomorrow's outfit tonight and skip the morning scramble." />
              ) : (
                <ul className="space-y-3">
                  {upcomingEntries.map((entry) => (
                    <PlannerRow key={entry.id} entry={entry} outfits={outfits} items={items} todayIso={todayIso} onDelete={() => handleDeleteCalendarEntry(entry.id)} />
                  ))}
                </ul>
              )}
            </section>
            {pastEntries.length > 0 && (
              <details className="group">
                <summary className="cursor-pointer list-none [&::-webkit-details-marker]:hidden text-sm font-medium text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white">
                  Past plans ({pastEntries.length}) <span className="inline-block transition-transform group-open:rotate-90">›</span>
                </summary>
                <ul className="space-y-3 mt-3 opacity-80">
                  {pastEntries.map((entry) => (
                    <PlannerRow key={entry.id} entry={entry} outfits={outfits} items={items} todayIso={todayIso} onDelete={() => handleDeleteCalendarEntry(entry.id)} />
                  ))}
                </ul>
              </details>
            )}
          </div>
        </div>
      )}

      {/* ADD A PIECE */}
      {showAddForm && (
        <Dialog title="Add a piece" onClose={() => !addSaving && setShowAddForm(false)}>
          <form onSubmit={handleAddItem} className="space-y-4">
            <PhotoField
              preview={classifyPhoto ? `data:${classifyPhoto.mimeType};base64,${classifyPhoto.base64}` : ''}
              onChange={handleClassifyUpload}
              onClear={() => {
                setClassifyPhoto(null);
                setClassifyNotice('');
              }}
            />
            <div className="flex flex-col sm:flex-row sm:items-center gap-2">
              <button
                type="button"
                onClick={handleAiClassify}
                disabled={classifying || (!classifyPhoto && !name.trim())}
                className="shrink-0 whitespace-nowrap inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-full bg-violet-50 dark:bg-violet-950/50 text-violet-800 dark:text-violet-300 hover:bg-violet-100 disabled:opacity-50"
              >
                <Sparkles className="w-3.5 h-3.5" aria-hidden />
                {classifying ? 'Reading the photo…' : 'Fill in with AI · 1 credit'}
              </button>
              {classifyNotice && <p className="text-xs text-violet-700 dark:text-violet-400">{classifyNotice}</p>}
            </div>
            {aiTags.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {aiTags.map((t) => (
                  <Pill key={t} tone="violet">#{t}</Pill>
                ))}
              </div>
            )}

            <Field label="Name">
              <input type="text" required value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Tailored linen blazer" className={INPUT} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Category">
                <select value={category} onChange={(e) => setCategory(e.target.value)} className={SELECT}>
                  {WARDROBE_CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Colour">
                <input type="text" value={color} onChange={(e) => setColor(e.target.value)} className={INPUT} />
              </Field>
            </div>
            <div className="grid grid-cols-3 gap-3">
              <Field label="Brand">
                <input type="text" value={brand} onChange={(e) => setBrand(e.target.value)} placeholder="Optional" className={INPUT} />
              </Field>
              <Field label="Size">
                <input type="text" value={size} onChange={(e) => setSize(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Price (₹)">
                <input type="number" min={0} value={priceInr} onChange={(e) => setPriceInr(e.target.value)} className={INPUT} />
              </Field>
            </div>

            <details className="group rounded-xl border border-[#E7E2DA] dark:border-zinc-800">
              <summary className="px-3.5 py-2.5 text-xs font-medium cursor-pointer list-none [&::-webkit-details-marker]:hidden flex items-center justify-between">
                More details (optional)
                <span className="transition-transform group-open:rotate-90">›</span>
              </summary>
              <div className="px-3.5 pb-3.5 space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Bought on">
                    <input type="date" value={purchaseDate} onChange={(e) => setPurchaseDate(e.target.value)} className={INPUT} />
                  </Field>
                  <Field label="Capsule">
                    <input type="text" value={collectionName} onChange={(e) => setCollectionName(e.target.value)} placeholder="e.g. Monsoon work" className={INPUT} />
                  </Field>
                </div>
                {!classifyPhoto && (
                  <Field label="No photo? Use a sample image">
                    <select value={imageUrl} onChange={(e) => setImageUrl(e.target.value)} className={SELECT}>
                      {SAMPLE_IMAGES.map((img) => (
                        <option key={img.url} value={img.url}>
                          {img.label}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
              </div>
            </details>

            {addError && (
              <p role="alert" className="text-sm text-red-700 dark:text-red-400 flex items-center gap-1.5">
                <AlertTriangle className="w-4 h-4" aria-hidden />
                {addError}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setShowAddForm(false)} disabled={addSaving} className={GHOST_BTN}>
                Cancel
              </button>
              <button type="submit" disabled={addSaving} className={PRIMARY_BTN}>
                {addSaving ? 'Saving…' : 'Save to closet'}
              </button>
            </div>
          </form>
        </Dialog>
      )}

      {/* EDIT A PIECE */}
      {editingItem && (
        <Dialog title="Edit piece" onClose={() => !savingItemEdit && setEditingItem(null)}>
          <form onSubmit={handleSaveEditItem} className="space-y-4">
            <div className="flex items-center gap-3">
              <div className="w-16 h-20 rounded-xl overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900 shrink-0">
                {editPhoto ? (
                  <img src={`data:${editPhoto.mimeType};base64,${editPhoto.base64}`} alt="New photo" className="w-full h-full object-cover" />
                ) : (
                  <MediaImage src={editingItem.imageUrl} alt={editingItem.name} fallbackLabel={editingItem.category.slice(0, 1)} className="w-full h-full object-cover" />
                )}
              </div>
              <label className="text-xs font-medium text-violet-700 dark:text-violet-400 cursor-pointer hover:underline">
                {editPhoto ? 'Choose a different photo' : 'Change photo'}
                <input
                  type="file"
                  accept="image/*"
                  className="sr-only"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    const reader = new FileReader();
                    reader.onload = () => {
                      const res = String(reader.result || '');
                      setEditPhoto({ base64: res.split(',')[1] || '', mimeType: file.type || 'image/jpeg' });
                    };
                    reader.readAsDataURL(file);
                  }}
                />
              </label>
            </div>
            <Field label="Name">
              <input type="text" required value={editItemName} onChange={(e) => setEditItemName(e.target.value)} className={INPUT} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Category">
                <select value={editItemCategory} onChange={(e) => setEditItemCategory(e.target.value)} className={SELECT}>
                  {WARDROBE_CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Colour">
                <input type="text" value={editItemColor} onChange={(e) => setEditItemColor(e.target.value)} className={INPUT} />
              </Field>
            </div>
            <div className="grid grid-cols-3 gap-3">
              <Field label="Brand">
                <input type="text" value={editItemBrand} onChange={(e) => setEditItemBrand(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Size">
                <input type="text" value={editItemSize} onChange={(e) => setEditItemSize(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Price (₹)">
                <input type="number" min={0} value={editItemPriceInr} onChange={(e) => setEditItemPriceInr(e.target.value)} className={INPUT} />
              </Field>
            </div>
            <Field label="Capsule">
              <input type="text" value={editItemCollectionName} onChange={(e) => setEditItemCollectionName(e.target.value)} className={INPUT} />
            </Field>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setEditingItem(null)} className={GHOST_BTN}>
                Cancel
              </button>
              <button type="submit" disabled={savingItemEdit} className={PRIMARY_BTN}>
                {savingItemEdit ? 'Saving…' : 'Save changes'}
              </button>
            </div>
          </form>
        </Dialog>
      )}

      {/* CONFIRM REMOVE */}
      {confirmDeleteId !== null && (
        <Dialog title="Remove this piece?" onClose={() => setConfirmDeleteId(null)} narrow>
          <p className="text-sm text-[#57524C] dark:text-zinc-300">
            <span className="font-semibold">{items.find((i) => i.id === confirmDeleteId)?.name}</span> will be removed from your closet.
            Outfits that used it keep their other pieces. This can't be undone.
          </p>
          <div className="flex justify-end gap-2 pt-5">
            <button type="button" onClick={() => setConfirmDeleteId(null)} className={GHOST_BTN}>
              Keep it
            </button>
            <button
              type="button"
              onClick={() => void handleDeleteItem(confirmDeleteId)}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold rounded-xl bg-red-600 hover:bg-red-700 text-white"
            >
              <Trash2 className="w-4 h-4" aria-hidden />
              Remove
            </button>
          </div>
        </Dialog>
      )}

      <ListForResaleDialog open={resaleItem !== null} onClose={() => setResaleItem(null)} wardrobeItem={resaleItem ?? undefined} />
    </div>
  );
}

/* ---------- presentation helpers ---------- */

const CARD = 'bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-2xl';
const INPUT =
  'w-full px-3.5 py-2.5 text-sm rounded-xl border border-[#D7D0C5] dark:border-zinc-700 bg-transparent placeholder:text-[#A39D95] focus:outline-none focus:ring-2 focus:ring-violet-500/40 focus:border-violet-500';
const SELECT = `${INPUT} bg-white dark:bg-zinc-900`;
const FILTER_SELECT =
  'px-3 py-2 text-sm rounded-xl border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900 focus:outline-none focus:ring-2 focus:ring-violet-500/40';
/** YYYY-MM-DD in the user's own time zone (toISOString would give UTC). */
const localIso = (d: Date) => d.toLocaleDateString('en-CA');
const PRIMARY_BTN =
  'inline-flex items-center gap-1.5 px-4 py-2.5 text-sm font-semibold rounded-xl bg-violet-700 hover:bg-violet-800 text-white shadow-sm shadow-violet-700/20 disabled:opacity-60 transition-colors';
const GHOST_BTN =
  'inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium rounded-xl border border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#F4F0EA] dark:hover:bg-zinc-900 disabled:opacity-60';

const SAMPLE_IMAGES = [
  { url: '/src/assets/images/product_silk_trench_1797397571676.jpg', label: 'Sand trench coat' },
  { url: '/src/assets/images/product_sculptural_bag_1797397571543.jpg', label: 'Black top-handle bag' },
  { url: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg', label: 'Ivory shirt & trousers' },
  { url: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg', label: 'Slate blazer' },
];

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-[#57524C] dark:text-zinc-300 mb-1.5">{label}</span>
      {children}
    </label>
  );
}

function Stat({ label, value, note, tone }: { label: string; value: React.ReactNode; note: string; tone?: 'warn' | 'good' }) {
  return (
    <div className={`${CARD} p-4`}>
      <p className="text-xs text-[#6E6963] dark:text-zinc-400">{label}</p>
      <p
        className={`text-2xl font-semibold tabular-nums tracking-tight mt-1 ${
          tone === 'warn' ? 'text-amber-700 dark:text-amber-400' : tone === 'good' ? 'text-emerald-700 dark:text-emerald-400' : ''
        }`}
      >
        {value}
      </p>
      <p className="text-[11px] text-[#A39D95] dark:text-zinc-500 mt-0.5 truncate">{note}</p>
    </div>
  );
}

function Pill({ children, tone }: { children: React.ReactNode; tone?: 'violet' }) {
  return (
    <span
      className={`px-2 py-0.5 text-[10px] font-medium rounded-full ${
        tone === 'violet' ? 'bg-violet-50 dark:bg-violet-950/40 text-violet-800 dark:text-violet-300' : 'bg-[#F4F0EA] dark:bg-zinc-800 text-[#57524C] dark:text-zinc-300'
      }`}
    >
      {children}
    </span>
  );
}

function IconButton({
  label,
  onClick,
  children,
  danger,
  active,
}: {
  label: string;
  onClick: () => void;
  children: React.ReactNode;
  danger?: boolean;
  active?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={`w-8 h-8 shrink-0 rounded-lg flex items-center justify-center transition-colors ${
        active
          ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300'
          : danger
            ? 'text-[#6E6963] hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/30'
            : 'text-[#6E6963] dark:text-zinc-400 hover:bg-[#F4F0EA] dark:hover:bg-zinc-800 hover:text-[#141312] dark:hover:text-white'
      }`}
    >
      {children}
    </button>
  );
}

function EmptyState({ icon: Icon, title, text, action }: { icon: typeof Shirt; title: string; text: string; action?: React.ReactNode }) {
  return (
    <div className={`${CARD} p-8 sm:p-12 text-center bg-gradient-to-b from-[#FBF9F6] to-white dark:from-[#141418] dark:to-[#141418]`}>
      <span className="mx-auto w-14 h-14 rounded-2xl bg-violet-50 dark:bg-violet-950/40 text-violet-700 dark:text-violet-400 flex items-center justify-center">
        <Icon className="w-6 h-6" aria-hidden />
      </span>
      <h3 className="font-editorial text-2xl font-semibold mt-4">{title}</h3>
      <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-2 max-w-md mx-auto leading-relaxed">{text}</p>
      {action && <div className="mt-5 flex justify-center">{action}</div>}
    </div>
  );
}

/** Up to four piece photos as a grid; used for outfit cards and the planner. */
function Mosaic({ items, compact }: { items: WardrobeItem[]; compact?: boolean }) {
  const shown = items.slice(0, 4);
  if (shown.length === 0) {
    return (
      <div className={`${compact ? 'h-20' : 'aspect-[4/3]'} bg-gradient-to-br from-[#EFEAE2] to-[#E5DDD0] dark:from-zinc-900 dark:to-zinc-800 flex items-center justify-center`}>
        <Layers className="w-6 h-6 text-[#A39D95]" aria-hidden />
      </div>
    );
  }
  const layout = compact ? 'grid-cols-4 h-24' : `${shown.length === 1 ? 'grid-cols-1' : 'grid-cols-2'} aspect-[4/3]`;
  return (
    <div className={`grid ${layout} gap-0.5 bg-[#E7E2DA] dark:bg-zinc-800`}>
      {shown.map((it, i) => (
        <div key={it.id} className={`overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900 ${!compact && shown.length === 3 && i === 0 ? 'row-span-2' : ''}`}>
          <MediaImage src={it.imageUrl} alt={it.name} fallbackLabel={it.category.slice(0, 1)} className="w-full h-full object-cover" />
        </div>
      ))}
      {items.length > 4 && !compact && <span className="sr-only">and {items.length - 4} more</span>}
    </div>
  );
}

function PlannerRow({
  entry,
  outfits,
  items,
  todayIso,
  onDelete,
}: {
  entry: CalendarEntry;
  outfits: OutfitRecord[];
  items: WardrobeItem[];
  todayIso: string;
  onDelete: () => void;
}) {
  const linked = entry.outfitId ? outfits.find((o) => o.id === entry.outfitId) : undefined;
  const pieces = linked ? linked.itemIds.map((id) => items.find((i) => i.id === id)).filter((x): x is WardrobeItem => Boolean(x)) : [];
  const unavailable = pieces.filter((p) => !p.isAvailable).map((p) => p.name);
  const date = new Date(`${entry.plannedDate}T00:00:00`);
  const valid = !Number.isNaN(date.getTime());
  const tomorrow = localIso(new Date(Date.now() + 86_400_000));
  const relative = entry.plannedDate === todayIso ? 'Today' : entry.plannedDate === tomorrow ? 'Tomorrow' : null;
  return (
    <li className={`${CARD} p-3 sm:p-4 flex items-center gap-3 sm:gap-4`}>
      <div className="w-14 shrink-0 text-center rounded-xl bg-[#F8F5F0] dark:bg-zinc-900 py-2">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-violet-700 dark:text-violet-400">
          {valid ? date.toLocaleDateString('en-IN', { month: 'short' }) : '—'}
        </p>
        <p className="text-xl font-semibold leading-none mt-0.5 tabular-nums">{valid ? date.getDate() : '?'}</p>
        <p className="text-[10px] text-[#6E6963] dark:text-zinc-400 mt-0.5">{valid ? date.toLocaleDateString('en-IN', { weekday: 'short' }) : ''}</p>
      </div>
      <div className="flex-1 min-w-0 space-y-1">
        <div className="flex items-center gap-2">
          <h4 className="font-semibold text-sm truncate">{entry.eventName}</h4>
          {relative && <span className="px-2 py-0.5 rounded-full bg-violet-700 text-white text-[10px] font-semibold shrink-0">{relative}</span>}
        </div>
        <p className="text-xs text-[#6E6963] dark:text-zinc-400 truncate">
          {[entry.outfitTitle ? `Wearing: ${entry.outfitTitle}` : 'Outfit not chosen yet', entry.weatherNote].filter(Boolean).join(' · ')}
        </p>
        {unavailable.length > 0 && (
          <p className="inline-flex items-center gap-1 text-[11px] font-medium text-amber-700 dark:text-amber-400">
            <AlertTriangle className="w-3.5 h-3.5" aria-hidden />
            Still in the wash: {unavailable.join(', ')}
          </p>
        )}
      </div>
      {pieces.length > 0 && (
        <div className="hidden sm:flex -space-x-3">
          {pieces.slice(0, 3).map((p) => (
            <span key={p.id} className="w-10 h-10 rounded-full overflow-hidden ring-2 ring-white dark:ring-[#141418] bg-[#EFEAE2]">
              <MediaImage src={p.imageUrl} alt={p.name} fallbackLabel={p.category.slice(0, 1)} className="w-full h-full object-cover" />
            </span>
          ))}
        </div>
      )}
      <IconButton label="Remove from planner" onClick={onDelete} danger>
        <Trash2 className="w-4 h-4" />
      </IconButton>
    </li>
  );
}

function PhotoField({
  preview,
  onChange,
  onClear,
}: {
  preview: string;
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onClear: () => void;
}) {
  if (preview) {
    return (
      <div className="relative rounded-2xl overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900 aspect-[4/3]">
        <img src={preview} alt="Your piece" className="w-full h-full object-contain" />
        <div className="absolute bottom-2 right-2 flex gap-2">
          <label className="px-3 py-1.5 rounded-full bg-white/90 dark:bg-black/70 text-xs font-medium cursor-pointer backdrop-blur">
            Change
            <input type="file" accept="image/*" onChange={onChange} className="sr-only" />
          </label>
          <button type="button" onClick={onClear} className="px-3 py-1.5 rounded-full bg-white/90 dark:bg-black/70 text-xs font-medium backdrop-blur">
            Remove
          </button>
        </div>
      </div>
    );
  }
  return (
    <label className="flex flex-col items-center justify-center gap-2 px-4 py-8 rounded-2xl border-2 border-dashed border-[#D7D0C5] dark:border-zinc-700 cursor-pointer hover:border-violet-400 hover:bg-violet-50/40 dark:hover:bg-violet-950/20 transition-colors text-center">
      <span className="w-12 h-12 rounded-full bg-[#F4F0EA] dark:bg-zinc-800 flex items-center justify-center">
        <Camera className="w-5 h-5 text-[#6E6963]" aria-hidden />
      </span>
      <span className="text-sm font-semibold">Add a photo</span>
      <span className="text-xs text-[#A39D95] max-w-xs">Lay it flat or hang it up in good light. This becomes the picture in your closet.</span>
      <input type="file" accept="image/*" onChange={onChange} className="sr-only" />
    </label>
  );
}

function Dialog({
  title,
  onClose,
  children,
  narrow,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  narrow?: boolean;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);
  return createPortal(
    <div className="fixed inset-0 z-[60] bg-black/50 backdrop-blur-sm flex items-end sm:items-center justify-center sm:p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`w-full ${narrow ? 'sm:max-w-sm' : 'sm:max-w-lg'} max-h-[92vh] overflow-y-auto bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-t-3xl sm:rounded-2xl p-5 sm:p-6 shadow-2xl`}
      >
        <div className="flex items-center justify-between mb-4">
          <h3 className="font-editorial text-2xl font-semibold">{title}</h3>
          <button type="button" onClick={onClose} aria-label="Close" className="p-1.5 rounded-full hover:bg-[#F4F0EA] dark:hover:bg-zinc-800">
            <X className="w-5 h-5" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}
