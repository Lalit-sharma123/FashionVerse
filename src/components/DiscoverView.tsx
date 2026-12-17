import { useEffect, useRef, useState } from 'react';
import {
  ArrowLeftRight,
  ArrowRight,
  Camera,
  ExternalLink,
  Heart,
  Search,
  Sparkles,
  Star,
  Tag,
  UserCheck,
  UserPlus,
  Users,
  WandSparkles,
  X,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type {
  BrandItem,
  CreatorDirectoryItem,
  Product,
  UserProfile,
} from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';
import { FitScoreCard } from './FitScore.tsx';
import { FitIntelligencePanel, type FitPanelStatus } from './FitIntelligencePanel.tsx';
import { openMerchantStore } from '../lib/fitTracking.ts';

interface DiscoverViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  onOpenAssistant?: () => void;
}

interface ProductReviewItem {
  id: number;
  userId?: number;
  rating: number;
  comment: string;
  fitFeedback?: '' | ReviewFitFeedback;
  sizePurchased?: string;
  authorName: string;
  authorUsername: string;
  authorAvatarUrl?: string;
  createdAt: string;
}

type ReviewFitFeedback = 'runs_small' | 'true_to_size' | 'runs_large';

const FIT_FEEDBACK_OPTIONS: { value: ReviewFitFeedback; label: string }[] = [
  { value: 'runs_small', label: 'Runs small' },
  { value: 'true_to_size', label: 'True to size' },
  { value: 'runs_large', label: 'Runs large' },
];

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

export function DiscoverView({
  currentUser,
  onRequireSignIn,
  onSelectUsername,
  onOpenAssistant,
}: DiscoverViewProps) {
  const [subTab, setSubTab] = useState<'products' | 'creators' | 'brands' | 'visual-search'>(
    'products',
  );
  const [products, setProducts] = useState<Product[]>([]);
  const [creators, setCreators] = useState<CreatorDirectoryItem[]>([]);
  const [brands, setBrands] = useState<BrandItem[]>([]);
  const [categoryFilter, setCategoryFilter] = useState('All');
  const [colorFilter, setColorFilter] = useState('All');
  const [brandFilter, setBrandFilter] = useState('');
  const [sortOrder, setSortOrder] = useState<'popular' | 'price-asc' | 'price-desc'>('popular');
  const [maxPriceInr, setMaxPriceInr] = useState<number>(0);
  const [wishlistOnly, setWishlistOnly] = useState(false);
  const [compareProductIds, setCompareProductIds] = useState<number[]>([]);
  const [showCompareModal, setShowCompareModal] = useState(false);

  const [searchQuery, setSearchQuery] = useState('');
  const [recentSearches, setRecentSearches] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem('fv_recent_searches');
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  });
  const [searchResults, setSearchResults] = useState<{
    posts: Array<{ id: number; title: string; category: string }>;
    products: Product[];
    creators: Array<{ id: number; displayName: string; username: string }>;
    brands: BrandItem[];
    communities?: Array<{ id: number; name: string; category: string; membersCount: number }>;
  } | null>(null);

  // Product detail & reviews modal
  const [detailProduct, setDetailProduct] = useState<Product | null>(null);
  const [detailReviews, setDetailReviews] = useState<ProductReviewItem[]>([]);
  const [reviewRating, setReviewRating] = useState(5);
  const [reviewComment, setReviewComment] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState('');
  const [reviewNotice, setReviewNotice] = useState('');
  const [reviewFit, setReviewFit] = useState<'' | ReviewFitFeedback>('');
  const [reviewSize, setReviewSize] = useState('');
  const [fitRefreshKey, setFitRefreshKey] = useState(0);
  const [fitPanelStatus, setFitPanelStatus] = useState<FitPanelStatus>('loading');
  const detailScrollRef = useRef<HTMLDivElement>(null);

  // Visual Search state
  const [visualPrompt, setVisualPrompt] = useState('');
  const [visualFileData, setVisualFileData] = useState<{ base64: string; mimeType: string } | null>(
    null,
  );
  const [visualLoading, setVisualLoading] = useState(false);
  const [visualResult, setVisualResult] = useState<{
    analysis: { detectedAesthetic: string; dominantColors: string[]; matchReasoning: string };
    matchedProducts: Product[];
  } | null>(null);
  const [visualError, setVisualError] = useState('');

  // Creator filters
  const [minFollowers, setMinFollowers] = useState(0);
  const [nicheQuery, setNicheQuery] = useState('');
  const [affiliateNotice, setAffiliateNotice] = useState<{
    type: 'success' | 'error';
    message: string;
  } | null>(null);

  const loadData = async () => {
    const prodParams = new URLSearchParams();
    prodParams.set('category', categoryFilter);
    if (colorFilter !== 'All') prodParams.set('color', colorFilter);
    if (brandFilter) prodParams.set('brandId', brandFilter);

    const [prodRes, creatorRes, brandRes] = await Promise.all([
      optionalAuthFetch(`/api/v1/products?${prodParams.toString()}`),
      optionalAuthFetch(
        `/api/v1/creators?minFollowers=${minFollowers}&niche=${encodeURIComponent(nicheQuery)}`,
      ),
      optionalAuthFetch('/api/v1/brands'),
    ]);
    const [pData, cData, bData] = await Promise.all([
      prodRes.json(),
      creatorRes.json(),
      brandRes.json(),
    ]);
    setProducts(pData.products || []);
    setCreators(cData.creators || []);
    setBrands(bData.brands || []);
  };

  useEffect(() => {
    void loadData();
  }, [categoryFilter, colorFilter, brandFilter, minFollowers, nicheQuery, currentUser?.id]);

  const toggleCompareProduct = (productId: number) => {
    setCompareProductIds((prev) => {
      if (prev.includes(productId)) return prev.filter((id) => id !== productId);
      if (prev.length >= 3) return [...prev.slice(1), productId];
      return [...prev, productId];
    });
  };

  const executeSearch = async (rawTerm: string) => {
    const trimmed = rawTerm.trim();
    if (!trimmed) {
      setSearchResults(null);
      return;
    }
    setSearchQuery(trimmed);
    setRecentSearches((prev) => {
      const next = [trimmed, ...prev.filter((t) => t.toLowerCase() !== trimmed.toLowerCase())].slice(0, 5);
      try {
        localStorage.setItem('fv_recent_searches', JSON.stringify(next));
      } catch {
        // ignore storage quota errors
      }
      return next;
    });
    const res = await fetch(`/api/v1/search?q=${encodeURIComponent(trimmed)}`);
    const data = await res.json();
    setSearchResults(data);
  };

  const handleGlobalSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeSearch(searchQuery);
  };

  const handleWishlist = async (productId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    const res = await authFetch(`/api/v1/products/${productId}/wishlist`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      setProducts((prev) =>
        prev.map((p) => (p.id === productId ? { ...p, inWishlist: data.inWishlist } : p)),
      );
    }
  };

  const handleMerchantClick = (product: Product) => {
    const url = safeMerchantUrl(product.merchantUrl);
    if (!url) {
      setReviewError('This brand has not added a store link yet.');
      return;
    }
    // Open synchronously inside the click so pop-up blockers allow it; record the click (and, when
    // signed in, the fv_ref purchase intent used for verified fit feedback) in the background.
    openMerchantStore(product.id, url);
    setProducts((prev) =>
      prev.map((p) => (p.id === product.id ? { ...p, clicksCount: p.clicksCount + 1 } : p)),
    );
  };

  const openProductDetail = async (product: Product) => {
    setDetailProduct(product);
    setDetailReviews([]);
    setReviewComment('');
    setReviewRating(5);
    setReviewFit('');
    setReviewSize('');
    setReviewError('');
    setReviewNotice('');
    detailScrollRef.current?.scrollTo({ top: 0 });
    const res = await optionalAuthFetch(`/api/v1/products/${product.id}`);
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      if (data.product) setDetailProduct({ ...product, ...data.product });
      const reviews: ProductReviewItem[] = data.reviews || [];
      setDetailReviews(reviews);
      // Prefill the form with your earlier review so posting again edits it.
      const mine = currentUser ? reviews.find((r) => r.userId === currentUser.id) : undefined;
      if (mine) {
        setReviewRating(mine.rating);
        setReviewComment(mine.comment);
        setReviewFit(mine.fitFeedback || '');
        setReviewSize(mine.sizePurchased || '');
      }
    }
  };

  const closeProductDetail = () => {
    setDetailProduct(null);
    setReviewError('');
    setReviewNotice('');
  };

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    if (!detailProduct) return;
    setReviewError('');
    setReviewNotice('');
    if (reviewComment.trim().length < 3) {
      setReviewError('Write a few words about the fit or quality.');
      return;
    }
    setReviewBusy(true);
    try {
      const res = await authFetch(`/api/v1/products/${detailProduct.id}/reviews`, {
        method: 'POST',
        body: JSON.stringify({
          rating: reviewRating,
          comment: reviewComment,
          fitFeedback: reviewFit,
          sizePurchased: reviewSize,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.review) throw new Error(data.error || 'Could not post your review.');
      const review: ProductReviewItem = { ...data.review, authorAvatarUrl: currentUser.avatarUrl };
      setDetailReviews((prev) => [review, ...prev.filter((r) => r.userId !== currentUser.id)]);
      setReviewNotice(data.updated ? 'Your review was updated.' : 'Thanks! Your review is posted.');
      setFitRefreshKey((k) => k + 1);
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : 'Could not post your review.');
    } finally {
      setReviewBusy(false);
    }
  };

  const handleDeleteReview = async () => {
    if (!detailProduct || !currentUser || !window.confirm('Delete your review?')) return;
    const res = await authFetch(`/api/v1/products/${detailProduct.id}/reviews/mine`, { method: 'DELETE' });
    if (res.ok) {
      setDetailReviews((prev) => prev.filter((r) => r.userId !== currentUser.id));
      setReviewComment('');
      setReviewRating(5);
      setReviewFit('');
      setReviewSize('');
      setReviewNotice('Your review was deleted.');
      setFitRefreshKey((k) => k + 1);
    }
  };

  useEffect(() => {
    if (!detailProduct) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeProductDetail();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [detailProduct]);

  const handleToggleFollowCreator = async (creatorUserId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    const res = await authFetch(`/api/v1/users/${creatorUserId}/follow`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      setCreators((prev) =>
        prev.map((c) =>
          c.userId === creatorUserId
            ? {
                ...c,
                isFollowing: data.following,
                followersCount: data.targetFollowersCount ?? c.followersCount,
              }
            : c,
        ),
      );
    }
  };

  const handleToggleFollowBrand = async (brandId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    const res = await authFetch(`/api/v1/brands/${brandId}/follow`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      setBrands((prev) =>
        prev.map((b) =>
          b.id === brandId
            ? {
                ...b,
                isFollowing: data.following,
                followersCount: data.followersCount ?? b.followersCount,
              }
            : b,
        ),
      );
    }
  };

  const handleCreateAffiliateLink = async (productId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    const res = await authFetch('/api/v1/affiliates/links', {
      method: 'POST',
      body: JSON.stringify({ productId }),
    });
    const data = await res.json();
    if (res.ok && data.link) {
      setVisualError('');
      setAffiliateNotice({
        type: 'success',
        message: `Affiliate tracking code generated: ${data.link.trackingCode}. View performance and simulate clicks in Marketplace → Creator Hub.`,
      });
    } else {
      setAffiliateNotice({
        type: 'error',
        message: data.error || 'Could not generate affiliate link.',
      });
    }
  };

  const handleVisualFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      const base64 = result.split(',')[1] || '';
      setVisualFileData({ base64, mimeType: file.type || 'image/jpeg' });
    };
    reader.readAsDataURL(file);
  };

  const handleRunVisualSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setVisualLoading(true);
    setVisualError('');
    try {
      const res = await authFetch('/api/v1/ai/visual-search', {
        method: 'POST',
        body: JSON.stringify({
          queryText: visualPrompt || 'Tailored neutral coat and structured leather bag',
          base64Image: visualFileData?.base64,
          mimeType: visualFileData?.mimeType,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Visual search failed.');
      setVisualResult(data);
    } catch (err) {
      setVisualError(err instanceof Error ? err.message : 'Visual search failed.');
    } finally {
      setVisualLoading(false);
    }
  };

  const filteredSortedProducts = products
    .filter((p) => (maxPriceInr > 0 ? p.priceInr <= maxPriceInr : true))
    .filter((p) => (wishlistOnly ? Boolean(p.inWishlist) : true))
    .sort((a, b) => {
      if (sortOrder === 'price-asc') return a.priceInr - b.priceInr;
      if (sortOrder === 'price-desc') return b.priceInr - a.priceInr;
      return b.clicksCount - a.clicksCount;
    });

  return (
    <div className="space-y-8">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 border-b border-[#E7E2DA] dark:border-zinc-800 pb-6">
        <div>
          <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
            Marketplace Discovery
          </p>
          <h2 className="font-editorial text-3xl sm:text-4xl font-semibold mt-1">
            Shop Curated Pieces &amp; Creators
          </h2>
        </div>

        <div className="w-full md:w-96 space-y-2">
          <form onSubmit={handleGlobalSearch} className="flex items-center gap-2 w-full">
            <div className="relative flex-1">
              <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-[#6E6963]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search looks, products, creators, brands..."
                className="w-full pl-9 pr-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
              />
            </div>
            <button
              type="submit"
              className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md shrink-0"
            >
              Search
            </button>
          </form>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[#6E6963] dark:text-zinc-400">
            <span>{recentSearches.length > 0 ? 'Recent:' : 'Trending:'}</span>
            {(recentSearches.length > 0 ? recentSearches : ['Silk', 'Trench', 'Ethnic', 'Minimalist']).map(
              (term) => (
                <button
                  key={term}
                  type="button"
                  onClick={() => executeSearch(term)}
                  className="px-2 py-0.5 rounded bg-[#EFEAE2] dark:bg-zinc-900 hover:text-violet-700 dark:hover:text-violet-400"
                >
                  {term}
                </button>
              ),
            )}
          </div>
        </div>
      </div>

      {/* Member Promo Coupon Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-lg border border-violet-300 dark:border-violet-800 bg-violet-50/70 dark:bg-violet-950/30 text-xs">
        <div className="flex items-center gap-2">
          <Tag className="w-4 h-4 text-violet-700 dark:text-violet-400 shrink-0" />
          <span>
            Creator &amp; Pro Membership Offer: Use code <strong className="font-mono">FASHION20</strong> for 20% off or <strong className="font-mono">ATELIER500</strong> for ₹500 off in Account → Plans &amp; Billing.
          </span>
        </div>
      </div>

      {searchResults && (
        <div className="p-5 rounded-lg border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418] space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">Search Results for "{searchQuery}"</h3>
            <button
              type="button"
              onClick={() => setSearchResults(null)}
              className="text-xs text-violet-700 dark:text-violet-400"
            >
              Clear
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-4 text-xs">
            <div>
              <p className="font-semibold mb-1">Products ({searchResults.products.length})</p>
              {searchResults.products.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => openProductDetail(p)}
                  className="block text-left text-[#57524C] dark:text-zinc-400 hover:text-violet-700 py-0.5"
                >
                  {p.name} · ₹{p.priceInr.toLocaleString('en-IN')}
                </button>
              ))}
            </div>
            <div>
              <p className="font-semibold mb-1">Looks ({searchResults.posts.length})</p>
              {searchResults.posts.map((post) => (
                <p key={post.id} className="text-[#57524C] dark:text-zinc-400 py-0.5">
                  {post.title} · {post.category}
                </p>
              ))}
            </div>
            <div>
              <p className="font-semibold mb-1">Creators &amp; Users ({searchResults.creators.length})</p>
              {searchResults.creators.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onSelectUsername(c.username)}
                  className="block text-left text-violet-700 dark:text-violet-400 hover:underline py-0.5"
                >
                  {c.displayName} (@{c.username})
                </button>
              ))}
            </div>
            <div>
              <p className="font-semibold mb-1">Brands ({searchResults.brands.length})</p>
              {searchResults.brands.map((b) => (
                <p key={b.id} className="text-[#57524C] dark:text-zinc-400 py-0.5">
                  {b.name} · {b.category}
                </p>
              ))}
            </div>
            <div>
              <p className="font-semibold mb-1">
                Communities ({searchResults.communities?.length || 0})
              </p>
              {(searchResults.communities || []).map((comm) => (
                <p key={comm.id} className="text-[#57524C] dark:text-zinc-400 py-0.5">
                  {comm.name} · {comm.membersCount} members
                </p>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Sub-navigation */}
      <div className="inline-flex flex-wrap items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg">
        {(
          [
            { id: 'products', label: 'Product Catalog' },
            { id: 'creators', label: 'Creator Directory' },
            { id: 'brands', label: 'Fashion Houses' },
            { id: 'visual-search', label: 'AI Visual Search' },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id)}
            className={`px-4 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
              subTab === t.id
                ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                : 'text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Products Grid */}
      {subTab === 'products' && (
        <div className="space-y-6">
          {onOpenAssistant && (
            <button
              type="button"
              onClick={onOpenAssistant}
              className="w-full flex items-center gap-3 text-left rounded-2xl p-4 bg-gradient-to-r from-violet-600 via-fuchsia-600 to-amber-500 text-white hover:opacity-95"
            >
              <span className="shrink-0 w-10 h-10 rounded-xl bg-white/20 flex items-center justify-center">
                <WandSparkles className="w-5 h-5" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block font-semibold">Not sure what to buy? Ask the Shopping Assistant</span>
                <span className="block text-sm text-white/85">Describe what you need and it narrows the catalogue to the few pieces that fit.</span>
              </span>
              <ArrowRight className="w-5 h-5 shrink-0" />
            </button>
          )}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex gap-2 overflow-x-auto pb-1 min-w-0 [scrollbar-width:thin]">
              {['All', 'Ethnic Wear', 'Sarees', 'Dresses', 'Tops', 'Shirts', 'Trousers', 'Jeans', 'Jackets', 'Coats', 'Footwear', 'Bags', 'Jewellery', 'Accessories'].map((cat) => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCategoryFilter(cat)}
                  className={`shrink-0 px-3 py-1.5 text-xs font-medium rounded-md border ${
                    categoryFilter === cat
                      ? 'border-violet-700 bg-violet-700 text-white'
                      : 'border-[#E7E2DA] dark:border-zinc-800 text-[#57524C] dark:text-zinc-400'
                  }`}
                >
                  {cat}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={colorFilter}
                onChange={(e) => setColorFilter(e.target.value)}
                className="px-3 py-1.5 rounded-md border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418]"
              >
                <option value="All">All Colors</option>
                <option value="Sand">Sand</option>
                <option value="Black">Black</option>
                <option value="Ivory">Ivory</option>
                <option value="Crimson">Crimson</option>
                <option value="Emerald">Emerald</option>
                <option value="Slate">Slate</option>
                <option value="Navy">Navy</option>
              </select>
              <select
                value={brandFilter}
                onChange={(e) => setBrandFilter(e.target.value)}
                className="px-3 py-1.5 rounded-md border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418]"
              >
                <option value="">All Fashion Houses</option>
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
              <select
                value={maxPriceInr}
                onChange={(e) => setMaxPriceInr(Number(e.target.value))}
                className="px-3 py-1.5 rounded-md border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418]"
              >
                <option value={0}>Any Budget</option>
                <option value={10000}>Under ₹10,000</option>
                <option value={20000}>Under ₹20,000</option>
              </select>
              <select
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value as typeof sortOrder)}
                className="px-3 py-1.5 rounded-md border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418]"
              >
                <option value="popular">Sort: Popular</option>
                <option value="price-asc">Price: Low to High</option>
                <option value="price-desc">Price: High to Low</option>
              </select>
              <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418] cursor-pointer">
                <input
                  type="checkbox"
                  checked={wishlistOnly}
                  onChange={(e) => setWishlistOnly(e.target.checked)}
                />
                <span>Wishlist Only</span>
              </label>
            </div>
          </div>

          {compareProductIds.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-md border border-violet-300 dark:border-violet-800 bg-violet-50/70 dark:bg-violet-950/30 text-xs">
              <span>
                {compareProductIds.length} piece{compareProductIds.length > 1 ? 's' : ''} selected for side-by-side comparison (max 3).
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowCompareModal(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-violet-700 text-white font-medium rounded"
                >
                  <ArrowLeftRight className="w-3.5 h-3.5" />
                  Compare Selected ({compareProductIds.length})
                </button>
                <button
                  type="button"
                  onClick={() => setCompareProductIds([])}
                  className="px-2.5 py-1.5 text-[#57524C] dark:text-zinc-300 underline"
                >
                  Clear
                </button>
              </div>
            </div>
          )}

          {affiliateNotice && (
            <div
              className={`flex items-center justify-between gap-4 p-3 rounded-md border text-xs ${
                affiliateNotice.type === 'success'
                  ? 'border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300'
                  : 'border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/30 text-red-700 dark:text-red-300'
              }`}
            >
              <span>{affiliateNotice.message}</span>
              <button
                type="button"
                onClick={() => setAffiliateNotice(null)}
                className="font-medium underline shrink-0"
              >
                Dismiss
              </button>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
            {filteredSortedProducts.map((product) => (
              <div
                key={product.id}
                className="flex flex-col bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden"
              >
                <button
                  type="button"
                  onClick={() => openProductDetail(product)}
                  className="aspect-[4/3] w-full overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900 text-left"
                >
                  <MediaImage
                    src={product.imageUrl}
                    alt={product.name}
                    className="w-full h-full object-cover"
                  />
                </button>
                <div className="p-5 flex-1 flex flex-col justify-between space-y-4">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                      <span>
                        {product.brandName} · {product.category}
                      </span>
                      <span className="tabular-nums">{product.clicksCount} clicks</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => openProductDetail(product)}
                      className="text-base font-semibold text-left hover:text-violet-700 dark:hover:text-violet-400"
                    >
                      {product.name}
                    </button>
                    <p className="text-xs text-[#57524C] dark:text-zinc-400 line-clamp-2">
                      {product.description}
                    </p>
                  </div>

                  <div className="space-y-3 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-sm font-semibold tabular-nums">
                        ₹{product.priceInr.toLocaleString('en-IN')}
                        {product.discountPct > 0 ? ` (${product.discountPct}% off)` : ''}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => toggleCompareProduct(product.id)}
                          className={`px-2 py-1 text-[11px] border rounded ${
                            compareProductIds.includes(product.id)
                              ? 'border-violet-700 bg-violet-700 text-white'
                              : 'border-[#E7E2DA] dark:border-zinc-700 hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                          }`}
                        >
                          {compareProductIds.includes(product.id) ? 'Comparing' : 'Compare'}
                        </button>
                        <button
                          type="button"
                          onClick={() => openProductDetail(product)}
                          className="px-2 py-1 text-[11px] border border-[#E7E2DA] dark:border-zinc-700 rounded hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                        >
                          Reviews
                        </button>
                        <button
                          type="button"
                          onClick={() => handleWishlist(product.id)}
                          className={`p-1.5 rounded-md border ${
                            product.inWishlist
                              ? 'border-violet-700 text-violet-700 dark:text-violet-400'
                              : 'border-[#E7E2DA] dark:border-zinc-700 text-[#6E6963]'
                          }`}
                          aria-label="Save to wishlist"
                        >
                          <Heart className={`w-4 h-4 ${product.inWishlist ? 'fill-current' : ''}`} />
                        </button>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleMerchantClick(product)}
                        className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md transition-colors"
                      >
                        Shop at Merchant
                        <ExternalLink className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleCreateAffiliateLink(product.id)}
                        className="px-3 py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                      >
                        Affiliate Link
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Creators Directory */}
      {subTab === 'creators' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 max-w-2xl">
            <div>
              <label className="block text-xs font-medium mb-1">Filter by Niche</label>
              <input
                type="text"
                value={nicheQuery}
                onChange={(e) => setNicheQuery(e.target.value)}
                placeholder="e.g. Streetwear, Couture..."
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Minimum Audience Size</label>
              <select
                value={minFollowers}
                onChange={(e) => setMinFollowers(Number(e.target.value))}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
              >
                <option value={0}>Any Audience Size</option>
                <option value={10000}>10,000+ Followers</option>
                <option value={100000}>100,000+ Followers</option>
                <option value={200000}>200,000+ Followers</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {creators.map((c) => {
              const isSelf = currentUser?.id === c.userId;
              return (
                <div
                  key={c.userId}
                  className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4"
                >
                  <div className="flex items-start justify-between gap-3">
                    <button
                      type="button"
                      onClick={() => onSelectUsername(c.username)}
                      className="flex items-start gap-4 text-left group min-w-0"
                    >
                      <div className="w-16 h-16 rounded-full overflow-hidden shrink-0 bg-[#EFEAE2] dark:bg-zinc-800">
                        <MediaImage
                          src={c.avatarUrl}
                          alt={c.displayName}
                          className="w-full h-full object-cover"
                        />
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                          {c.niche} · {c.location}
                        </p>
                        <h3 className="font-editorial text-2xl font-semibold group-hover:text-violet-700 dark:group-hover:text-violet-400 truncate">
                          {c.displayName}
                          {c.isVerified ? ' · Verified' : ''}
                        </h3>
                        <p className="text-xs text-[#57524C] dark:text-zinc-400">
                          @{c.username} · {c.followersCount ?? 0} followers · {c.followingCount ?? 0}{' '}
                          following
                        </p>
                      </div>
                    </button>

                    {!isSelf && (
                      <button
                        type="button"
                        onClick={() => handleToggleFollowCreator(c.userId)}
                        className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border shrink-0 transition-colors ${
                          c.isFollowing
                            ? 'border-[#D7D0C5] dark:border-zinc-700 text-[#57524C] dark:text-zinc-300'
                            : 'border-violet-700 bg-violet-700 text-white'
                        }`}
                      >
                        {c.isFollowing ? (
                          <>
                            <UserCheck className="w-3.5 h-3.5" />
                            Following
                          </>
                        ) : (
                          <>
                            <UserPlus className="w-3.5 h-3.5" />
                            Follow
                          </>
                        )}
                      </button>
                    )}
                  </div>

                  <p className="text-sm text-[#57524C] dark:text-zinc-300">
                    {c.mediaKitSummary || c.bio}
                  </p>

                  <div className="flex items-center justify-between gap-4 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs">
                    <div className="grid grid-cols-3 gap-4 flex-1">
                      <div>
                        <p className="text-[#6E6963] dark:text-zinc-400">Audience</p>
                        <p className="font-mono font-semibold tabular-nums mt-0.5">
                          {c.audienceSize.toLocaleString('en-IN')}
                        </p>
                      </div>
                      <div>
                        <p className="text-[#6E6963] dark:text-zinc-400">Engagement</p>
                        <p className="font-mono font-semibold tabular-nums mt-0.5">
                          {c.engagementRatePct}%
                        </p>
                      </div>
                      <div>
                        <p className="text-[#6E6963] dark:text-zinc-400">Base Rate</p>
                        <p className="font-mono font-semibold tabular-nums mt-0.5">
                          ₹{c.ratePerPostInr.toLocaleString('en-IN')}
                        </p>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => onSelectUsername(c.username)}
                      className="px-3 py-1.5 border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900 shrink-0"
                    >
                      View Profile
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Brands Directory */}
      {subTab === 'brands' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {brands.map((brand) => (
            <div
              key={brand.id}
              className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
            >
              <div className="flex items-center justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                <span>
                  {brand.category}
                  {brand.isVerified ? ' · Verified House' : ''}
                </span>
                <span className="inline-flex items-center gap-1 tabular-nums">
                  <Users className="w-3.5 h-3.5" />
                  {brand.followersCount.toLocaleString('en-IN')} followers
                </span>
              </div>
              <h3 className="font-editorial text-2xl font-semibold">{brand.name}</h3>
              <p className="text-sm text-[#57524C] dark:text-zinc-300">{brand.description}</p>
              <div className="pt-2 flex items-center justify-between">
                <button
                  type="button"
                  onClick={() => handleToggleFollowBrand(brand.id)}
                  className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-md border transition-colors ${
                    brand.isFollowing
                      ? 'border-[#D7D0C5] dark:border-zinc-700 text-[#57524C] dark:text-zinc-300'
                      : 'border-violet-700 bg-violet-700 text-white'
                  }`}
                >
                  {brand.isFollowing ? 'Following House' : 'Follow House'}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* AI Visual Search */}
      {subTab === 'visual-search' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleRunVisualSearch}
            className="lg:col-span-5 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <div className="space-y-1">
              <h3 className="font-editorial text-2xl font-semibold">AI Visual Fashion Search</h3>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                Upload an inspiration photo or describe a garment silhouette to match similar catalog pieces.
              </p>
            </div>

            <div>
              <label className="block text-xs font-medium mb-1">Upload Inspiration Image (Optional)</label>
              <label className="flex items-center justify-center gap-2 px-4 py-6 border border-dashed border-[#D7D0C5] dark:border-zinc-700 rounded-md cursor-pointer hover:bg-[#FAF8F5] dark:hover:bg-zinc-900 text-xs">
                <Camera className="w-4 h-4" />
                <span>{visualFileData ? 'Image selected for visual matching' : 'Choose JPG or PNG lookbook photo'}</span>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handleVisualFileChange}
                  className="hidden"
                />
              </label>
            </div>

            <div>
              <label className="block text-xs font-medium mb-1">Visual Description / Attributes</label>
              <textarea
                rows={3}
                value={visualPrompt}
                onChange={(e) => setVisualPrompt(e.target.value)}
                placeholder="e.g. Oversized sand trench coat with structured black leather bag for studio wear"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>

            {visualError && (
              <p className="text-xs text-red-600 dark:text-red-400">{visualError}</p>
            )}

            <button
              type="submit"
              disabled={visualLoading}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md disabled:opacity-60"
            >
              <Sparkles className="w-4 h-4" />
              {visualLoading ? 'Matching Aesthetics...' : 'Find Visually Similar Pieces (1 Credit)'}
            </button>
          </form>

          <div className="lg:col-span-7 space-y-6">
            {visualResult ? (
              <>
                <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2">
                  <p className="text-xs text-violet-700 dark:text-violet-400 font-medium">
                    Detected Aesthetic: {visualResult.analysis.detectedAesthetic}
                  </p>
                  <p className="text-sm text-[#57524C] dark:text-zinc-300">
                    {visualResult.analysis.matchReasoning}
                  </p>
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    Palette: {visualResult.analysis.dominantColors.join(' · ')}
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                  {visualResult.matchedProducts.map((p) => (
                    <div
                      key={p.id}
                      className="bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden"
                    >
                      <div className="aspect-[4/3]">
                        <MediaImage src={p.imageUrl} alt={p.name} className="w-full h-full object-cover" />
                      </div>
                      <div className="p-4 space-y-1">
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400">{p.category}</p>
                        <h4 className="font-semibold text-sm">{p.name}</h4>
                        <p className="font-mono text-xs tabular-nums">
                          ₹{p.priceInr.toLocaleString('en-IN')}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">Upload or describe a look</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Gemini visual analysis matches silhouettes, fabrics, and palettes against verified brand catalogs.
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Product Detail & Verified Reviews Modal */}
      {detailProduct && (() => {
        const avg = detailReviews.length
          ? detailReviews.reduce((sum, r) => sum + r.rating, 0) / detailReviews.length
          : 0;
        const myReview = currentUser ? detailReviews.find((r) => r.userId === currentUser.id) : undefined;
        const merchantUrl = safeMerchantUrl(detailProduct.merchantUrl);
        const discounted =
          detailProduct.discountPct > 0
            ? Math.round(detailProduct.priceInr * (1 - detailProduct.discountPct / 100))
            : null;
        return (
        <div
          className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={closeProductDetail}
          role="dialog"
          aria-modal="true"
          aria-label={detailProduct.name}
        >
          <div
            ref={detailScrollRef}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-3xl bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-5 max-h-[90vh] overflow-y-auto"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  {detailProduct.brandName} · {detailProduct.category}
                </p>
                <h3 className="font-editorial text-2xl font-semibold">{detailProduct.name}</h3>
                {detailReviews.length > 0 && (
                  <p className="mt-1 flex items-center gap-1 text-xs text-[#6E6963] dark:text-zinc-400">
                    <Star className="w-3.5 h-3.5 text-amber-500 fill-current" />
                    <span className="font-semibold text-[#141312] dark:text-white">{avg.toFixed(1)}</span>
                    <span>
                      ({detailReviews.length} review{detailReviews.length === 1 ? '' : 's'})
                    </span>
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={closeProductDetail}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
                aria-label="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] gap-6">
              <div className="aspect-[4/3] sm:aspect-[3/4] rounded-md overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900 sm:sticky sm:top-0 self-start">
                <MediaImage
                  src={detailProduct.imageUrl}
                  alt={detailProduct.name}
                  className="w-full h-full object-cover"
                />
              </div>
              <div className="space-y-3 text-xs">
                <p className="text-sm text-[#57524C] dark:text-zinc-300">{detailProduct.description}</p>
                <p className="font-mono text-lg font-semibold tabular-nums flex items-baseline gap-2">
                  ₹{(discounted ?? detailProduct.priceInr).toLocaleString('en-IN')}
                  {discounted !== null && (
                    <>
                      <span className="text-xs text-[#6E6963] line-through">
                        ₹{detailProduct.priceInr.toLocaleString('en-IN')}
                      </span>
                      <span className="text-xs text-emerald-600">{detailProduct.discountPct}% off</span>
                    </>
                  )}
                </p>
                {detailProduct.attributes && Object.keys(detailProduct.attributes).length > 0 && (
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[#6E6963] dark:text-zinc-400" data-testid="product-attributes">
                    {(['fabric', 'fit', 'pattern', 'occasion', 'neckline', 'sleeve', 'length', 'care'] as const)
                      .filter((k) => detailProduct.attributes?.[k] && String(detailProduct.attributes[k]).length > 0)
                      .map((k) => {
                        const v = detailProduct.attributes![k];
                        return (
                          <div key={k} className="flex gap-1 min-w-0">
                            <dt className="capitalize shrink-0">{k}:</dt>
                            <dd className="text-[#141312] dark:text-zinc-200 capitalize truncate" title={Array.isArray(v) ? v.join(', ') : v}>
                              {Array.isArray(v) ? v.join(', ') : v}
                            </dd>
                          </div>
                        );
                      })}
                  </dl>
                )}
                {detailProduct.colors && detailProduct.colors.length > 0 && (
                  <p className="text-[#6E6963] dark:text-zinc-400">
                    Colors: {detailProduct.colors.join(', ')}
                  </p>
                )}
                {detailProduct.sizes && detailProduct.sizes.length > 0 && fitPanelStatus !== 'ready' && (
                  <p className="text-[#6E6963] dark:text-zinc-400">
                    Sizes: {detailProduct.sizes.join(', ')}
                  </p>
                )}
                {/* One size widget: the body-area panel when the fit engine has a prediction, else the Fit Score card. */}
                {fitPanelStatus === 'fallback' && (
                  <FitScoreCard
                    productId={detailProduct.id}
                    currentUser={currentUser}
                    onRequireSignIn={onRequireSignIn}
                    refreshKey={fitRefreshKey}
                    onProfileSaved={() => setFitRefreshKey((n) => n + 1)}
                  />
                )}
                <FitIntelligencePanel
                  key={detailProduct.id}
                  productId={detailProduct.id}
                  currentUser={currentUser}
                  onRequireSignIn={onRequireSignIn}
                  refreshKey={fitRefreshKey}
                  onProfileSaved={() => setFitRefreshKey((n) => n + 1)}
                  onStatus={setFitPanelStatus}
                />
                {detailProduct.inStock === false && <p className="text-red-600 font-medium">Currently out of stock</p>}
                <button
                  type="button"
                  onClick={() => handleMerchantClick(detailProduct)}
                  disabled={!merchantUrl}
                  className="w-full inline-flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 disabled:opacity-50 text-white rounded-md"
                >
                  Shop at Merchant
                  <ExternalLink className="w-3.5 h-3.5" />
                </button>
                {merchantUrl && (
                  <p className="text-[11px] text-[#6E6963] dark:text-zinc-500 truncate">
                    Opens {new URL(merchantUrl).hostname} in a new tab
                  </p>
                )}
              </div>
            </div>

            {/* Reviews */}
            <div className="pt-4 border-t border-[#E7E2DA] dark:border-zinc-800 space-y-4">
              <h4 className="font-editorial text-xl font-semibold">
                Customer Fit &amp; Quality Reviews ({detailReviews.length})
              </h4>

              {currentUser ? (
                <form onSubmit={handleSubmitReview} className="space-y-2.5">
                  <div className="flex items-center gap-2 text-xs">
                    <span>{myReview ? 'Your rating:' : 'Rating:'}</span>
                    {[1, 2, 3, 4, 5].map((star) => (
                      <button
                        key={star}
                        type="button"
                        onClick={() => setReviewRating(star)}
                        className={star <= reviewRating ? 'text-amber-500' : 'text-zinc-400'}
                        aria-label={`${star} star${star === 1 ? '' : 's'}`}
                        aria-pressed={star <= reviewRating}
                      >
                        <Star className={`w-5 h-5 ${star <= reviewRating ? 'fill-current' : ''}`} />
                      </button>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                      maxLength={600}
                      placeholder="Share sizing, fabric drape, and stitching notes..."
                      className="flex-1 px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                    <button
                      type="submit"
                      disabled={reviewBusy}
                      className="px-4 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 disabled:opacity-60 text-white rounded-md whitespace-nowrap"
                    >
                      {reviewBusy ? 'Posting…' : myReview ? 'Update Review' : 'Post Review'}
                    </button>
                  </div>
                  <div className="flex flex-col sm:flex-row sm:items-end gap-2.5 text-xs">
                    {detailProduct.sizes && detailProduct.sizes.length > 0 && (
                      <label className="space-y-1 sm:w-36 shrink-0">
                        <span className="block text-[#6E6963] dark:text-zinc-400">Size you bought</span>
                        <select
                          value={reviewSize}
                          onChange={(e) => setReviewSize(e.target.value)}
                          className="w-full px-2.5 py-1.5 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                        >
                          <option value="">Prefer not to say</option>
                          {detailProduct.sizes.map((s) => (
                            <option key={s} value={s}>{s}</option>
                          ))}
                        </select>
                      </label>
                    )}
                    <div className="space-y-1 flex-1 min-w-0">
                      <span className="block text-[#6E6963] dark:text-zinc-400" id="review-fit-label">How did it fit?</span>
                      <div className="grid grid-cols-3 gap-1 p-0.5 rounded-md bg-[#F3EFE9] dark:bg-zinc-900" role="radiogroup" aria-labelledby="review-fit-label">
                        {FIT_FEEDBACK_OPTIONS.map((opt) => (
                          <button
                            key={opt.value}
                            type="button"
                            role="radio"
                            aria-checked={reviewFit === opt.value}
                            onClick={() => setReviewFit((cur) => (cur === opt.value ? '' : opt.value))}
                            className={`px-1.5 py-1.5 rounded text-[11px] font-medium whitespace-nowrap transition-colors ${
                              reviewFit === opt.value
                                ? 'bg-white dark:bg-zinc-700 text-violet-700 dark:text-white shadow-sm'
                                : 'text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
                            }`}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                  {reviewError && <p className="text-xs text-red-600" role="alert">{reviewError}</p>}
                  {reviewNotice && <p className="text-xs text-emerald-700 dark:text-emerald-400">{reviewNotice}</p>}
                </form>
              ) : (
                <div className="flex items-center justify-between gap-3 p-3 rounded-md bg-[#FAF8F5] dark:bg-zinc-900 text-xs">
                  <span>Sign in to rate and review this piece.</span>
                  <button
                    type="button"
                    onClick={onRequireSignIn}
                    className="px-3 py-1.5 font-medium bg-violet-700 text-white rounded-md"
                  >
                    Log in
                  </button>
                </div>
              )}

              <div className="space-y-2.5 max-h-60 overflow-y-auto">
                {detailReviews.length === 0 ? (
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">No reviews yet. Be the first to share how it fits.</p>
                ) : (
                  detailReviews.map((r) => (
                    <div
                      key={r.id}
                      className="p-3 rounded-md border border-[#EFEAE2] dark:border-zinc-800 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            closeProductDetail();
                            onSelectUsername(r.authorUsername);
                          }}
                          className="font-semibold hover:text-violet-700 dark:hover:text-violet-400 truncate"
                        >
                          {r.authorName} (@{r.authorUsername})
                        </button>
                        <span className="flex items-center gap-0.5 text-amber-500 shrink-0" aria-label={`${r.rating} out of 5`}>
                          {[1, 2, 3, 4, 5].map((n) => (
                            <Star key={n} className={`w-3 h-3 ${n <= r.rating ? 'fill-current' : 'text-zinc-300 dark:text-zinc-600'}`} />
                          ))}
                        </span>
                      </div>
                      {(r.sizePurchased || r.fitFeedback) && (
                        <p className="flex flex-wrap gap-1.5 text-[11px]">
                          {r.sizePurchased && (
                            <span className="px-1.5 py-0.5 rounded bg-[#F3EFE9] dark:bg-zinc-800 text-[#57524C] dark:text-zinc-300">
                              Bought {r.sizePurchased}
                            </span>
                          )}
                          {r.fitFeedback && (
                            <span className="px-1.5 py-0.5 rounded bg-violet-50 dark:bg-violet-950/50 text-violet-700 dark:text-violet-300">
                              {FIT_FEEDBACK_OPTIONS.find((o) => o.value === r.fitFeedback)?.label}
                            </span>
                          )}
                        </p>
                      )}
                      <p className="text-[#57524C] dark:text-zinc-300">{r.comment}</p>
                      <div className="flex items-center justify-between text-[11px] text-[#6E6963] dark:text-zinc-500">
                        <span>{new Date(r.createdAt).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}</span>
                        {currentUser && r.userId === currentUser.id && (
                          <button type="button" onClick={handleDeleteReview} className="text-red-600 hover:underline">
                            Delete
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {(() => {
              const similar = products
                .filter((p) => p.id !== detailProduct.id && p.category === detailProduct.category)
                .slice(0, 3);
              const fallback = similar.length > 0 ? similar : products.filter((p) => p.id !== detailProduct.id).slice(0, 3);
              if (fallback.length === 0) return null;
              return (
                <div className="pt-4 border-t border-[#E7E2DA] dark:border-zinc-800 space-y-3">
                  <h4 className="font-editorial text-xl font-semibold">
                    Similar Pieces in {detailProduct.category}
                  </h4>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    {fallback.map((sp) => (
                      <button
                        key={sp.id}
                        type="button"
                        onClick={() => openProductDetail(sp)}
                        className="text-left border border-[#EFEAE2] dark:border-zinc-800 rounded-md overflow-hidden hover:border-violet-700 transition-colors"
                      >
                        <div className="aspect-[4/3] bg-[#EFEAE2] dark:bg-zinc-900">
                          <MediaImage src={sp.imageUrl} alt={sp.name} className="w-full h-full object-cover" />
                        </div>
                        <div className="p-2.5 text-xs space-y-0.5">
                          <p className="font-semibold truncate">{sp.name}</p>
                          <p className="font-mono text-[#6E6963] dark:text-zinc-400">
                            ₹{sp.priceInr.toLocaleString('en-IN')}
                          </p>
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              );
            })()}
          </div>
        </div>
        );
      })()}

      {/* Side-by-Side Product Comparison Modal */}
      {showCompareModal && compareProductIds.length > 0 && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-4xl bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="font-editorial text-2xl font-semibold">Side-by-Side Catalog Comparison</h3>
              <button
                type="button"
                onClick={() => setShowCompareModal(false)}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {compareProductIds
                .map((id) => products.find((p) => p.id === id))
                .filter((p): p is Product => Boolean(p))
                .map((p) => (
                  <div
                    key={p.id}
                    className="border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden flex flex-col"
                  >
                    <div className="aspect-[4/3] bg-[#EFEAE2] dark:bg-zinc-900">
                      <MediaImage src={p.imageUrl} alt={p.name} className="w-full h-full object-cover" />
                    </div>
                    <div className="p-4 space-y-2 text-xs">
                      <p className="text-[#6E6963] dark:text-zinc-400">
                        {p.brandName} · {p.category}
                      </p>
                      <h4 className="font-semibold text-sm">{p.name}</h4>
                      <p className="font-mono font-semibold text-base">
                        ₹{p.priceInr.toLocaleString('en-IN')}
                        {p.discountPct > 0 ? ` (${p.discountPct}% off)` : ''}
                      </p>
                      <div className="pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-1">
                        <p>Colors: {p.colors?.join(', ') || 'Standard'}</p>
                        <p>Sizes: {p.sizes?.join(', ') || 'Standard'}</p>
                        <p>Availability: {p.inStock === false ? 'Waitlist' : 'In Stock'}</p>
                        <p>Popularity: {p.clicksCount} merchant clicks</p>
                      </div>
                    </div>
                  </div>
                ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
