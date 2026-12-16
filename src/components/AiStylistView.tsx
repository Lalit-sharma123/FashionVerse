import { useEffect, useState } from 'react';
import { BookmarkPlus, Camera, Clock, Sparkles, Wand2 } from 'lucide-react';
import { authFetch } from '../lib/firebase.ts';
import type { Product, UserProfile } from '../types/fashionverse.ts';

interface AiStylistViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
}

interface AiHistoryEntry {
  id: number;
  feature: string;
  promptSummary: string;
  creditsUsed: number;
  createdAt: string;
}

export function AiStylistView({ currentUser, onRequireSignIn }: AiStylistViewProps) {
  const [mode, setMode] = useState<'chat' | 'generator' | 'analyzer' | 'tryon'>('chat');
  const [creditsBalance, setCreditsBalance] = useState<number>(25);
  const [aiHistory, setAiHistory] = useState<AiHistoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [savingAction, setSavingAction] = useState(false);
  const [savedNotice, setSavedNotice] = useState('');
  const [error, setError] = useState('');

  // Chat
  const [chatPrompt, setChatPrompt] = useState('');
  const [chatResult, setChatResult] = useState<{
    headline: string;
    advice: string;
    recommendedColors: string[];
    outfitPieces: string[];
    footwearAndAccessories: string[];
    stylingTips: string[];
  } | null>(null);

  // Generator
  const [occasion, setOccasion] = useState('Evening Art Gallery Opening');
  const [style, setStyle] = useState('Minimalist Tailoring');
  const [budgetInr, setBudgetInr] = useState('18000');
  const [weather, setWeather] = useState('Warm 27°C · Light Breeze');
  const [colorPreference, setColorPreference] = useState('Ivory, Slate, Charcoal');
  const [genResult, setGenResult] = useState<{
    lookTitle: string;
    primaryOutfit: string;
    colorPalette: string[];
    footwear: string;
    accessories: string[];
    alternativeLook: string;
    stylingNotes: string;
    matchedProductNames: string[];
  } | null>(null);

  // Analyzer & Try-on
  const [photoDescription, setPhotoDescription] = useState('');
  const [photoData, setPhotoData] = useState<{ base64: string; mimeType: string } | null>(null);
  const [analysisResult, setAnalysisResult] = useState<{
    detectedItems: string[];
    mainColors: string[];
    patternInfo: string;
    styleCategory: string;
    accessories: string[];
    constructiveSuggestions: string[];
  } | null>(null);

  // Virtual Try-On
  const [products, setProducts] = useState<Product[]>([]);
  const [selectedProductId, setSelectedProductId] = useState<number>(0);
  const [consentAccepted, setConsentAccepted] = useState(false);
  const [tryOnNotes, setTryOnNotes] = useState('');
  const [tryOnResult, setTryOnResult] = useState<{
    product: Product;
    previewGuidance: {
      detectedItems: string[];
      mainColors: string[];
      constructiveSuggestions: string[];
    };
    disclaimer: string;
  } | null>(null);

  const refreshCreditsAndHistory = () => {
    if (!currentUser) return;
    authFetch('/api/v1/ai/credits')
      .then((r) => r.json())
      .then((d) => {
        if (d.credits) setCreditsBalance(d.credits.balance);
        if (Array.isArray(d.history)) setAiHistory(d.history);
      })
      .catch(() => {});
  };

  useEffect(() => {
    fetch('/api/v1/products')
      .then((r) => r.json())
      .then((d) => {
        const list = d.products || [];
        setProducts(list);
        if (list[0]) setSelectedProductId(list[0].id);
      })
      .catch(() => {});

    refreshCreditsAndHistory();
  }, [currentUser?.id]);

  const handlePhotoUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || '');
      setPhotoData({ base64: res.split(',')[1] || '', mimeType: file.type || 'image/jpeg' });
    };
    reader.readAsDataURL(file);
  };

  const handleTopUp = async () => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setLoading(true);
    try {
      const res = await authFetch('/api/v1/ai/credits/topup', { method: 'POST' });
      const data = await res.json();
      if (data.credits) setCreditsBalance(data.credits.balance);
    } finally {
      setLoading(false);
    }
  };

  const handleChatSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setLoading(true);
    setError('');
    try {
      const res = await authFetch('/api/v1/ai/stylist/chat', {
        method: 'POST',
        body: JSON.stringify({ message: chatPrompt }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'AI Stylist error.');
      setChatResult(data.result);
      if (typeof data.remainingCredits === 'number') setCreditsBalance(data.remainingCredits);
      refreshCreditsAndHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleGenerateOutfit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setLoading(true);
    setError('');
    setSavedNotice('');
    try {
      const res = await authFetch('/api/v1/ai/outfits/generate', {
        method: 'POST',
        body: JSON.stringify({
          occasion,
          style,
          budgetInr: Number(budgetInr),
          weather,
          colorPreference,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Outfit generator failed.');
      setGenResult(data.result);
      if (typeof data.remainingCredits === 'number') setCreditsBalance(data.remainingCredits);
      refreshCreditsAndHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveGenLookToStudio = async () => {
    if (!genResult) return;
    setSavingAction(true);
    setSavedNotice('');
    try {
      const res = await authFetch('/api/v1/outfits', {
        method: 'POST',
        body: JSON.stringify({
          title: genResult.lookTitle,
          occasion,
          season: weather,
          itemIds: [],
          notes: `${genResult.primaryOutfit} · Footwear: ${genResult.footwear} · Accessories: ${genResult.accessories.join(', ')} · ${genResult.stylingNotes}`,
        }),
      });
      if (res.ok) {
        setSavedNotice('Look saved to Wardrobe -> Outfit Studio.');
      }
    } finally {
      setSavingAction(false);
    }
  };

  const handleAnalyzeOutfit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setLoading(true);
    setError('');
    try {
      const res = await authFetch('/api/v1/ai/outfits/analyze', {
        method: 'POST',
        body: JSON.stringify({
          base64Image: photoData?.base64,
          mimeType: photoData?.mimeType,
          description: photoDescription,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Outfit analysis failed.');
      setAnalysisResult(data.result);
      if (typeof data.remainingCredits === 'number') setCreditsBalance(data.remainingCredits);
      refreshCreditsAndHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleVirtualTryOn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setLoading(true);
    setError('');
    setSavedNotice('');
    try {
      const res = await authFetch('/api/v1/ai/virtual-tryon', {
        method: 'POST',
        body: JSON.stringify({
          productId: selectedProductId,
          consentAccepted,
          bodyNotes: tryOnNotes,
          base64Image: photoData?.base64,
          mimeType: photoData?.mimeType,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Virtual try-on failed.');
      setTryOnResult(data);
      if (typeof data.remainingCredits === 'number') setCreditsBalance(data.remainingCredits);
      refreshCreditsAndHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveTryOnDraft = async () => {
    if (!tryOnResult) return;
    setSavingAction(true);
    setSavedNotice('');
    try {
      const res = await authFetch('/api/v1/posts', {
        method: 'POST',
        body: JSON.stringify({
          title: `Try-On Note: ${tryOnResult.product.name}`,
          caption: `${tryOnNotes ? `${tryOnNotes}\n\n` : ''}${tryOnResult.previewGuidance.constructiveSuggestions.join(' ')}`,
          imageUrl: tryOnResult.product.imageUrl,
          category: tryOnResult.product.category || 'Minimal',
          status: 'draft',
          taggedBrandNames: [tryOnResult.product.brandName].filter(Boolean),
        }),
      });
      if (res.ok) {
        setSavedNotice('Try-on styling notes saved as a Draft Look in your Feed studio.');
      }
    } finally {
      setSavingAction(false);
    }
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-[#E7E2DA] dark:border-zinc-800 pb-6">
        <div>
          <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
            Gemini Styling Intelligence
          </p>
          <h2 className="font-editorial text-3xl sm:text-4xl font-semibold mt-1">
            AI Personal Stylist &amp; Virtual Try-On
          </h2>
        </div>

        <div className="flex items-center gap-3">
          <span className="text-xs font-mono tabular-nums text-[#57524C] dark:text-zinc-300">
            AI Credits: {creditsBalance}
          </span>
          <button
            type="button"
            onClick={handleTopUp}
            disabled={loading}
            className="px-3.5 py-1.5 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-900 whitespace-nowrap shrink-0"
          >
            +50 Credits (₹299)
          </button>
        </div>
      </div>

      <div className="inline-flex flex-wrap items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg">
        {(
          [
            { id: 'chat', label: 'Stylist Chat' },
            { id: 'generator', label: 'Outfit Generator' },
            { id: 'analyzer', label: 'Outfit Photo Analysis' },
            { id: 'tryon', label: 'Virtual Try-On Studio' },
          ] as const
        ).map((m) => (
          <button
            key={m.id}
            type="button"
            onClick={() => setMode(m.id)}
            className={`px-4 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
              mode === m.id
                ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                : 'text-[#6E6963] dark:text-zinc-400'
            }`}
          >
            {m.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="p-4 border border-red-300 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-sm text-red-800 dark:text-red-300 rounded-md">
          {error}
        </div>
      )}

      {savedNotice && (
        <div className="p-3 border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/30 text-xs text-emerald-800 dark:text-emerald-300 rounded-md">
          {savedNotice}
        </div>
      )}

      {/* STYLIST CHAT */}
      {mode === 'chat' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleChatSubmit}
            className="lg:col-span-5 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">Ask Your Personal Stylist</h3>
            <p className="text-xs text-[#6E6963] dark:text-zinc-400">
              Your digital wardrobe items and color preferences are automatically factored into every recommendation.
            </p>
            <textarea
              rows={4}
              required
              value={chatPrompt}
              onChange={(e) => setChatPrompt(e.target.value)}
              placeholder="e.g. How should I style an ivory silk jacket for a Jaipur twilight wedding reception without looking overdressed?"
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <button
              type="submit"
              disabled={loading}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md disabled:opacity-60"
            >
              <Sparkles className="w-4 h-4" />
              {loading ? 'Styling...' : 'Get Styling Advice (1 Credit)'}
            </button>
          </form>

          <div className="lg:col-span-7">
            {chatResult ? (
              <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-5">
                <div>
                  <h4 className="font-editorial text-2xl font-semibold">{chatResult.headline}</h4>
                  <p className="text-sm text-[#57524C] dark:text-zinc-300 mt-2 leading-relaxed">
                    {chatResult.advice}
                  </p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-4 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs">
                  <div>
                    <p className="font-semibold mb-1.5">Recommended Pieces</p>
                    <ul className="space-y-1 text-[#57524C] dark:text-zinc-300">
                      {chatResult.outfitPieces.map((item, i) => (
                        <li key={i}>· {item}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <p className="font-semibold mb-1.5">Footwear &amp; Accessories</p>
                    <ul className="space-y-1 text-[#57524C] dark:text-zinc-300">
                      {chatResult.footwearAndAccessories.map((item, i) => (
                        <li key={i}>· {item}</li>
                      ))}
                    </ul>
                  </div>
                </div>
                <div className="pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs space-y-1">
                  <p className="font-semibold">Color Harmony: {chatResult.recommendedColors.join(' · ')}</p>
                  {chatResult.stylingTips.map((tip, i) => (
                    <p key={i} className="text-[#6E6963] dark:text-zinc-400">
                      · {tip}
                    </p>
                  ))}
                </div>
              </div>
            ) : (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">Wardrobe-aware fashion counsel</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Ask about wedding dress codes, monsoon layering, capsule tailoring, or color pairing.
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* OUTFIT GENERATOR */}
      {mode === 'generator' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleGenerateOutfit}
            className="lg:col-span-5 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">AI Outfit Generator</h3>
            <div>
              <label className="block text-xs font-medium mb-1">Occasion</label>
              <input
                type="text"
                value={occasion}
                onChange={(e) => setOccasion(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Style Aesthetic</label>
                <input
                  type="text"
                  value={style}
                  onChange={(e) => setStyle(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Budget (₹)</label>
                <input
                  type="number"
                  value={budgetInr}
                  onChange={(e) => setBudgetInr(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Weather</label>
                <input
                  type="text"
                  value={weather}
                  onChange={(e) => setWeather(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Preferred Colors</label>
                <input
                  type="text"
                  value={colorPreference}
                  onChange={(e) => setColorPreference(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md disabled:opacity-60"
            >
              <Wand2 className="w-4 h-4" />
              {loading ? 'Generating Look...' : 'Generate Complete Look (1 Credit)'}
            </button>
          </form>

          <div className="lg:col-span-7">
            {genResult ? (
              <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4">
                <p className="text-xs text-violet-700 dark:text-violet-400">
                  Palette: {genResult.colorPalette.join(' · ')}
                </p>
                <h4 className="font-editorial text-2xl font-semibold">{genResult.lookTitle}</h4>
                <p className="text-sm text-[#57524C] dark:text-zinc-300">{genResult.primaryOutfit}</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs">
                  <div>
                    <p className="font-semibold">Footwear</p>
                    <p className="text-[#57524C] dark:text-zinc-300 mt-1">{genResult.footwear}</p>
                  </div>
                  <div>
                    <p className="font-semibold">Accessories</p>
                    <p className="text-[#57524C] dark:text-zinc-300 mt-1">
                      {genResult.accessories.join(', ')}
                    </p>
                  </div>
                </div>
                <div className="pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs space-y-2">
                  <p>
                    <span className="font-semibold">Alternative Silhouette:</span>{' '}
                    {genResult.alternativeLook}
                  </p>
                  <p className="text-[#6E6963] dark:text-zinc-400">{genResult.stylingNotes}</p>
                </div>
                <div className="pt-3 border-t border-[#EFEAE2] dark:border-zinc-800">
                  <button
                    type="button"
                    disabled={savingAction}
                    onClick={handleSaveGenLookToStudio}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium bg-violet-700 text-white rounded-md disabled:opacity-60"
                  >
                    <BookmarkPlus className="w-3.5 h-3.5" />
                    Save to Outfit Studio
                  </button>
                </div>
              </div>
            ) : (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">Occasion-calibrated lookbooks</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Specify your weather, budget, and occasion to generate cohesive primary and alternative outfits.
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* OUTFIT PHOTO ANALYZER */}
      {mode === 'analyzer' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleAnalyzeOutfit}
            className="lg:col-span-5 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">AI Outfit Photo Analysis</h3>
            <label className="flex items-center justify-center gap-2 px-4 py-6 border border-dashed border-[#D7D0C5] dark:border-zinc-700 rounded-md cursor-pointer text-xs">
              <Camera className="w-4 h-4" />
              <span>{photoData ? 'Outfit photo ready for analysis' : 'Upload an outfit photo'}</span>
              <input type="file" accept="image/*" onChange={handlePhotoUpload} className="hidden" />
            </label>
            <textarea
              rows={3}
              value={photoDescription}
              onChange={(e) => setPhotoDescription(e.target.value)}
              placeholder="Optional context (e.g. Wearing this to a studio dinner—how can I elevate accessories?)"
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <button
              type="submit"
              disabled={loading}
              className="w-full px-4 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md disabled:opacity-60"
            >
              {loading ? 'Analyzing Garments...' : 'Analyze Look (1 Credit)'}
            </button>
          </form>

          <div className="lg:col-span-7">
            {analysisResult ? (
              <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4">
                <p className="text-xs text-violet-700 dark:text-violet-400">
                  Style Category: {analysisResult.styleCategory} · Pattern: {analysisResult.patternInfo}
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                  <div>
                    <p className="font-semibold mb-1">Detected Garments</p>
                    {analysisResult.detectedItems.map((g, i) => (
                      <p key={i}>· {g}</p>
                    ))}
                  </div>
                  <div>
                    <p className="font-semibold mb-1">Dominant Colors</p>
                    <p>{analysisResult.mainColors.join(' · ')}</p>
                  </div>
                </div>
                <div className="pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs space-y-1">
                  <p className="font-semibold">Constructive Elevation Tips</p>
                  {analysisResult.constructiveSuggestions.map((s, i) => (
                    <p key={i} className="text-[#57524C] dark:text-zinc-300">
                      · {s}
                    </p>
                  ))}
                </div>
              </div>
            ) : (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">Objective silhouette &amp; color breakdown</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Upload any look to receive constructive feedback on layering, texture contrast, and accessories.
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* VIRTUAL TRY-ON STUDIO */}
      {mode === 'tryon' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <form
            onSubmit={handleVirtualTryOn}
            className="lg:col-span-5 p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4 self-start"
          >
            <h3 className="font-editorial text-2xl font-semibold">Virtual Try-On Preview Studio</h3>
            <div>
              <label className="block text-xs font-medium mb-1">Select Catalog Piece</label>
              <select
                value={selectedProductId}
                onChange={(e) => setSelectedProductId(Number(e.target.value))}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} — ₹{p.priceInr.toLocaleString('en-IN')}
                  </option>
                ))}
              </select>
            </div>

            <label className="flex items-center justify-center gap-2 px-4 py-5 border border-dashed border-[#D7D0C5] dark:border-zinc-700 rounded-md cursor-pointer text-xs">
              <Camera className="w-4 h-4" />
              <span>{photoData ? 'Reference photo uploaded' : 'Upload full-length photo (optional)'}</span>
              <input type="file" accept="image/*" onChange={handlePhotoUpload} className="hidden" />
            </label>

            <div>
              <label className="block text-xs font-medium mb-1">Styling &amp; Layering Preference</label>
              <input
                type="text"
                value={tryOnNotes}
                onChange={(e) => setTryOnNotes(e.target.value)}
                placeholder="e.g. Wearing over monochrome wide-leg trousers"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>

            <label className="flex items-start gap-2 text-xs text-[#57524C] dark:text-zinc-300">
              <input
                type="checkbox"
                checked={consentAccepted}
                onChange={(e) => setConsentAccepted(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                I consent to temporary AI processing of my styling input. Previews evaluate silhouette harmony only and do not guarantee exact garment sizing.
              </span>
            </label>

            <button
              type="submit"
              disabled={loading || !consentAccepted}
              className="w-full px-4 py-2.5 text-xs font-medium bg-violet-700 text-white rounded-md disabled:opacity-50"
            >
              {loading ? 'Generating Preview Guidance...' : 'Run Virtual Try-On Preview (2 Credits)'}
            </button>
          </form>

          <div className="lg:col-span-7">
            {tryOnResult ? (
              <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4">
                <h4 className="font-editorial text-2xl font-semibold">
                  Preview Assessment: {tryOnResult.product.name}
                </h4>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Color Palette Match: {tryOnResult.previewGuidance.mainColors.join(' · ')}
                </p>
                <div className="space-y-1.5 text-sm">
                  {tryOnResult.previewGuidance.constructiveSuggestions.map((s, i) => (
                    <p key={i}>· {s}</p>
                  ))}
                </div>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800">
                  {tryOnResult.disclaimer}
                </p>
                <div className="pt-2">
                  <button
                    type="button"
                    disabled={savingAction}
                    onClick={handleSaveTryOnDraft}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium bg-violet-700 text-white rounded-md disabled:opacity-60"
                  >
                    <BookmarkPlus className="w-3.5 h-3.5" />
                    Save Try-On Notes as Draft Look
                  </button>
                </div>
              </div>
            ) : (
              <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-1">Consent-first garment preview</p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Select a piece, confirm processing consent, and receive tailored drape and proportion guidance.
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Recent AI Styling History */}
      {currentUser && aiHistory.length > 0 && (
        <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-violet-700 dark:text-violet-400" />
            <h3 className="font-editorial text-xl font-semibold">Recent AI Styling History</h3>
          </div>
          <div className="divide-y divide-[#EFEAE2] dark:divide-zinc-800 text-xs">
            {aiHistory.map((item) => (
              <div key={item.id} className="py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <span className="font-mono text-[11px] text-violet-700 dark:text-violet-400 mr-2">
                    {item.feature}
                  </span>
                  <span className="text-[#57524C] dark:text-zinc-300">{item.promptSummary}</span>
                </div>
                <span className="font-mono text-[11px] text-[#6E6963] dark:text-zinc-400 shrink-0">
                  -{item.creditsUsed} credit{item.creditsUsed > 1 ? 's' : ''} ·{' '}
                  {new Date(item.createdAt).toLocaleDateString('en-IN')}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
