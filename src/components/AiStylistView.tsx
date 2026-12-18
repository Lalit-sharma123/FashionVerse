import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookmarkPlus,
  Camera,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Footprints,
  Gem,
  ImagePlus,
  Info,
  Lightbulb,
  Loader2,
  MessageCircle,
  Plus,
  RefreshCw,
  ShieldCheck,
  Shirt,
  ShoppingBag,
  Shuffle,
  Sparkles,
  TrendingUp,
  Wand2,
  X,
} from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import type { Product, UserProfile } from '../types/fashionverse.ts';

interface AiStylistViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
}

interface AiHistoryEntry {
  id: number;
  feature: string;
  promptSummary: string;
  creditsSpent: number;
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
  const chatInputRef = useRef<HTMLTextAreaElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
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

  const handleGenerateOutfit = async (e?: React.FormEvent) => {
    e?.preventDefault();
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
          lookType: 'fit_check',
          status: 'draft',
          taggedProductIds: [tryOnResult.product.id],
          taggedBrandNames: [tryOnResult.product.brandName].filter(Boolean),
        }),
      });
      if (res.ok) {
        setSavedNotice('Try-on styling notes saved as a Draft Look in your Feed studio.');
      } else {
        const data = await res.json().catch(() => ({}));
        setError(data.error || 'Could not save the draft look.');
      }
    } finally {
      setSavingAction(false);
    }
  };

  // On phones the answer renders below the form: bring it into view when it arrives.
  useEffect(() => {
    if (!chatResult && !genResult && !analysisResult && !tryOnResult) return;
    if (typeof window === 'undefined' || window.innerWidth >= 1024) return;
    resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [chatResult, genResult, analysisResult, tryOnResult]);

  const photoPreview = photoData ? `data:${photoData.mimeType};base64,${photoData.base64}` : '';
  const selectedProduct = products.find((p) => p.id === selectedProductId) ?? null;

  const askExample = (text: string) => {
    setChatPrompt(text);
    chatInputRef.current?.focus();
  };

  const tabs = [
    { id: 'chat', label: 'Ask a stylist', icon: MessageCircle },
    { id: 'generator', label: 'Build an outfit', icon: Wand2 },
    { id: 'analyzer', label: 'Rate my outfit', icon: Camera },
    { id: 'tryon', label: 'Try it on', icon: Shirt },
  ] as const;

  return (
    <div className="space-y-6 sm:space-y-8">
      {/* Header */}
      <header className="space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">
              AI Stylist
            </p>
            <h2 className="font-editorial text-3xl sm:text-[2.6rem] leading-tight font-semibold mt-1">
              Your personal stylist
            </h2>
            <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1.5 max-w-xl">
              Honest, wardrobe-aware advice on what to wear, what goes together and what to buy next.
            </p>
          </div>

          <div className="flex items-center gap-2 self-start sm:self-end">
            <span
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-violet-50 dark:bg-violet-950/40 text-violet-800 dark:text-violet-300 text-xs font-medium"
              title="Each answer uses 1 credit; a try-on uses 2"
            >
              <Sparkles className="w-3.5 h-3.5" aria-hidden />
              <span className="tabular-nums">{creditsBalance}</span> credits
            </span>
            <button
              type="button"
              onClick={handleTopUp}
              disabled={loading}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-full border border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#F4F0EA] dark:hover:bg-zinc-900 disabled:opacity-60 whitespace-nowrap"
            >
              <Plus className="w-3.5 h-3.5" aria-hidden />
              50 for ₹299
            </button>
          </div>
        </div>

        <nav
          aria-label="Stylist tools"
          className="sticky top-14 md:top-0 z-20 -mx-4 sm:mx-0 bg-white/90 dark:bg-black/85 backdrop-blur border-b border-[#E7E2DA] dark:border-zinc-800"
        >
          <div className="flex gap-1 overflow-x-auto no-scrollbar px-4 sm:px-0" role="tablist">
            {tabs.map((t) => {
              const Icon = t.icon;
              const active = mode === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => {
                    setMode(t.id);
                    setError('');
                    setSavedNotice('');
                  }}
                  className={`relative inline-flex items-center gap-2 px-3 sm:px-4 py-3 text-sm whitespace-nowrap shrink-0 transition-colors ${
                    active
                      ? 'text-[#141312] dark:text-white font-semibold'
                      : 'text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
                  }`}
                >
                  <Icon className={`w-4 h-4 ${active ? 'text-violet-700 dark:text-violet-400' : ''}`} aria-hidden />
                  {t.label}
                  {active && (
                    <span className="absolute left-2 right-2 -bottom-px h-0.5 rounded-full bg-violet-700 dark:bg-violet-400" />
                  )}
                </button>
              );
            })}
          </div>
        </nav>
      </header>

      {error && (
        <div role="alert" className="flex items-start gap-2.5 p-3.5 text-sm border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-red-800 dark:text-red-300 rounded-xl">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
          <p className="flex-1">{error}</p>
          <button type="button" onClick={() => setError('')} aria-label="Dismiss error" className="opacity-70 hover:opacity-100">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {savedNotice && (
        <div role="status" className="flex items-start gap-2.5 p-3.5 text-sm border border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded-xl">
          <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
          <p className="flex-1">{savedNotice}</p>
          <button type="button" onClick={() => setSavedNotice('')} aria-label="Dismiss message" className="opacity-70 hover:opacity-100">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* ASK A STYLIST */}
      {mode === 'chat' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <form onSubmit={handleChatSubmit} className={`lg:col-span-5 ${CARD} p-5 sm:p-6 space-y-4 lg:sticky lg:top-20`}>
            <div>
              <h3 className="font-editorial text-2xl font-semibold">What are you dressing for?</h3>
              <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">
                Tell me the piece, the place and the vibe. I'll work with what's already in your wardrobe.
              </p>
            </div>
            <div className="relative">
              <textarea
                ref={chatInputRef}
                rows={5}
                required
                value={chatPrompt}
                onChange={(e) => setChatPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    e.currentTarget.form?.requestSubmit();
                  }
                }}
                maxLength={1000}
                placeholder="e.g. How do I style an ivory jacket for a casual Sunday brunch in Mumbai?"
                className={`${INPUT} resize-none leading-relaxed`}
              />
              <span className="absolute right-3 bottom-2.5 text-[10px] text-[#A39D95] tabular-nums">{chatPrompt.length}/1000</span>
            </div>
            <div>
              <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400 mb-2">Try asking</p>
              <div className="flex flex-wrap gap-2">
                {CHAT_EXAMPLES.map((ex) => (
                  <button
                    key={ex.label}
                    type="button"
                    onClick={() => askExample(ex.prompt)}
                    className="px-3 py-1.5 text-xs rounded-full border border-[#E7E2DA] dark:border-zinc-700 hover:border-violet-400 hover:text-violet-700 dark:hover:text-violet-300 transition-colors"
                  >
                    {ex.label}
                  </button>
                ))}
              </div>
            </div>
            <SubmitButton loading={loading} icon={Sparkles} loadingText="Styling your look…" cost={1}>
              Get styling advice
            </SubmitButton>
            <p className="text-[11px] text-center text-[#A39D95]">Press Ctrl + Enter to send</p>
          </form>

          <div ref={resultRef} className="lg:col-span-7 scroll-mt-28" aria-live="polite">
            {loading ? (
              <LoadingCard text="Putting your look together…" />
            ) : chatResult ? (
              <article className={`${CARD} overflow-hidden`}>
                <div className="p-5 sm:p-7 bg-gradient-to-br from-[#F6F2EC] to-white dark:from-violet-950/30 dark:to-[#141418] border-b border-[#EFEAE2] dark:border-zinc-800">
                  <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">Your look</p>
                  <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-1 leading-snug">{chatResult.headline}</h3>
                  <p className="text-[15px] text-[#3F3A35] dark:text-zinc-300 mt-3 leading-relaxed">{chatResult.advice}</p>
                  {chatResult.recommendedColors.length > 0 && (
                    <div className="mt-5">
                      <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400 mb-2">Colours that work</p>
                      <Palette colors={chatResult.recommendedColors} />
                    </div>
                  )}
                </div>

                <div className="p-5 sm:p-7 space-y-6">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                    <ResultSection icon={Shirt} title="The outfit" items={chatResult.outfitPieces} />
                    <ResultSection icon={Gem} title="Shoes & accessories" items={chatResult.footwearAndAccessories} />
                  </div>
                  {chatResult.stylingTips.length > 0 && (
                    <div className="rounded-xl bg-[#F8F5F0] dark:bg-zinc-900/60 p-4 sm:p-5">
                      <p className="flex items-center gap-2 text-sm font-semibold">
                        <Lightbulb className="w-4 h-4 text-amber-600" aria-hidden />
                        Stylist tips
                      </p>
                      <ol className="mt-3 space-y-2.5">
                        {chatResult.stylingTips.map((tip, i) => (
                          <li key={i} className="flex gap-3 text-sm text-[#3F3A35] dark:text-zinc-300 leading-relaxed">
                            <span className="w-5 h-5 rounded-full bg-white dark:bg-zinc-800 border border-[#E7E2DA] dark:border-zinc-700 text-[11px] font-semibold flex items-center justify-center shrink-0 mt-0.5">
                              {i + 1}
                            </span>
                            <span>{tip}</span>
                          </li>
                        ))}
                      </ol>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => {
                        setChatPrompt('');
                        chatInputRef.current?.focus();
                      }}
                      className={GHOST_BTN}
                    >
                      <MessageCircle className="w-3.5 h-3.5" aria-hidden />
                      Ask something else
                    </button>
                    <CopyButton
                      text={[
                        chatResult.headline,
                        chatResult.advice,
                        `Outfit: ${chatResult.outfitPieces.join('; ')}`,
                        `Shoes & accessories: ${chatResult.footwearAndAccessories.join('; ')}`,
                        `Colours: ${chatResult.recommendedColors.join(', ')}`,
                        ...chatResult.stylingTips.map((t) => `- ${t}`),
                      ].join('\n\n')}
                    />
                  </div>
                </div>
              </article>
            ) : (
              <EmptyState
                icon={Sparkles}
                title="Ask me anything about style"
                text="Dress codes, what to wear with a piece you own, colours that suit you, packing for a trip. Here are a few to start with:"
              >
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-5 text-left">
                  {CHAT_EXAMPLES.map((ex) => (
                    <button
                      key={ex.label}
                      type="button"
                      onClick={() => askExample(ex.prompt)}
                      className="p-3 rounded-xl border border-[#E7E2DA] dark:border-zinc-800 hover:border-violet-400 hover:bg-violet-50/50 dark:hover:bg-violet-950/20 text-sm transition-colors"
                    >
                      “{ex.prompt}”
                    </button>
                  ))}
                </div>
              </EmptyState>
            )}
          </div>
        </div>
      )}

      {/* BUILD AN OUTFIT */}
      {mode === 'generator' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <form onSubmit={handleGenerateOutfit} className={`lg:col-span-5 ${CARD} p-5 sm:p-6 space-y-4 lg:sticky lg:top-20`}>
            <div>
              <h3 className="font-editorial text-2xl font-semibold">Build a complete outfit</h3>
              <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">
                Head-to-toe look with shoes, accessories and a backup option.
              </p>
            </div>
            <Field label="Occasion">
              <input type="text" required value={occasion} onChange={(e) => setOccasion(e.target.value)} className={INPUT} />
              <div className="flex flex-wrap gap-1.5 mt-2">
                {OCCASION_PRESETS.map((o) => (
                  <button
                    key={o}
                    type="button"
                    onClick={() => setOccasion(o)}
                    className={`px-2.5 py-1 text-[11px] rounded-full border transition-colors ${
                      occasion === o
                        ? 'border-violet-600 bg-violet-50 text-violet-800 dark:bg-violet-950/40 dark:text-violet-300'
                        : 'border-[#E7E2DA] dark:border-zinc-700 text-[#6E6963] dark:text-zinc-400 hover:border-violet-400'
                    }`}
                  >
                    {o}
                  </button>
                ))}
              </div>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Style">
                <input type="text" value={style} onChange={(e) => setStyle(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Budget (₹)">
                <input type="number" min={0} step={500} value={budgetInr} onChange={(e) => setBudgetInr(e.target.value)} className={INPUT} />
              </Field>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Weather">
                <input type="text" value={weather} onChange={(e) => setWeather(e.target.value)} className={INPUT} />
              </Field>
              <Field label="Colours you like">
                <input type="text" value={colorPreference} onChange={(e) => setColorPreference(e.target.value)} className={INPUT} />
              </Field>
            </div>
            <SubmitButton loading={loading} icon={Wand2} loadingText="Building your look…" cost={1}>
              Build my outfit
            </SubmitButton>
          </form>

          <div ref={resultRef} className="lg:col-span-7 scroll-mt-28" aria-live="polite">
            {loading ? (
              <LoadingCard text="Building your outfit…" />
            ) : genResult ? (
              <article className={`${CARD} overflow-hidden`}>
                <div className="p-5 sm:p-7 bg-gradient-to-br from-[#F6F2EC] to-white dark:from-violet-950/30 dark:to-[#141418] border-b border-[#EFEAE2] dark:border-zinc-800">
                  <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">
                    {occasion}
                  </p>
                  <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-1 leading-snug">{genResult.lookTitle}</h3>
                  <p className="text-[15px] text-[#3F3A35] dark:text-zinc-300 mt-3 leading-relaxed">{genResult.primaryOutfit}</p>
                  {genResult.colorPalette.length > 0 && (
                    <div className="mt-5">
                      <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400 mb-2">Palette</p>
                      <Palette colors={genResult.colorPalette} />
                    </div>
                  )}
                </div>
                <div className="p-5 sm:p-7 space-y-6">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                    <ResultSection icon={Footprints} title="Shoes" items={[genResult.footwear]} />
                    <ResultSection icon={Gem} title="Accessories" items={genResult.accessories} />
                  </div>
                  {genResult.alternativeLook && (
                    <div className="rounded-xl border border-dashed border-[#D7D0C5] dark:border-zinc-700 p-4">
                      <p className="flex items-center gap-2 text-sm font-semibold">
                        <Shuffle className="w-4 h-4 text-violet-700 dark:text-violet-400" aria-hidden />
                        Plan B
                      </p>
                      <p className="text-sm text-[#3F3A35] dark:text-zinc-300 mt-1.5 leading-relaxed">{genResult.alternativeLook}</p>
                    </div>
                  )}
                  {genResult.stylingNotes && (
                    <div className="rounded-xl bg-[#F8F5F0] dark:bg-zinc-900/60 p-4">
                      <p className="flex items-center gap-2 text-sm font-semibold">
                        <Lightbulb className="w-4 h-4 text-amber-600" aria-hidden />
                        Stylist notes
                      </p>
                      <p className="text-sm text-[#3F3A35] dark:text-zinc-300 mt-1.5 leading-relaxed">{genResult.stylingNotes}</p>
                    </div>
                  )}
                  {genResult.matchedProductNames?.length > 0 && (
                    <div>
                      <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400 mb-2">Shop similar on FashionVerse</p>
                      <div className="flex flex-wrap gap-2">
                        {genResult.matchedProductNames.map((n) => (
                          <span key={n} className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-full bg-[#F4F0EA] dark:bg-zinc-800">
                            <ShoppingBag className="w-3.5 h-3.5" aria-hidden />
                            {n}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <button type="button" disabled={savingAction} onClick={handleSaveGenLookToStudio} className={PRIMARY_SMALL_BTN}>
                      <BookmarkPlus className="w-3.5 h-3.5" aria-hidden />
                      {savingAction ? 'Saving…' : 'Save to Outfit Studio'}
                    </button>
                    <button type="button" onClick={() => void handleGenerateOutfit()} disabled={loading} className={GHOST_BTN}>
                      <RefreshCw className="w-3.5 h-3.5" aria-hidden />
                      Try another look
                    </button>
                  </div>
                </div>
              </article>
            ) : (
              <EmptyState
                icon={Wand2}
                title="A full look, planned for you"
                text="Pick an occasion, set your budget and the weather, and get a head-to-toe outfit with shoes, accessories and a plan B."
              />
            )}
          </div>
        </div>
      )}

      {/* RATE MY OUTFIT */}
      {mode === 'analyzer' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <form onSubmit={handleAnalyzeOutfit} className={`lg:col-span-5 ${CARD} p-5 sm:p-6 space-y-4 lg:sticky lg:top-20`}>
            <div>
              <h3 className="font-editorial text-2xl font-semibold">Get feedback on an outfit</h3>
              <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">
                Upload a photo. You'll get what's working and how to take it up a notch.
              </p>
            </div>
            <PhotoPicker preview={photoPreview} onChange={handlePhotoUpload} onClear={() => setPhotoData(null)} label="Upload an outfit photo" />
            <Field label="Anything I should know? (optional)">
              <textarea
                rows={3}
                value={photoDescription}
                onChange={(e) => setPhotoDescription(e.target.value)}
                placeholder="e.g. Wearing this to a studio dinner. How can I make the accessories better?"
                className={`${INPUT} resize-none`}
              />
            </Field>
            <SubmitButton loading={loading} icon={Camera} loadingText="Looking at your outfit…" cost={1} disabled={!photoData && !photoDescription.trim()}>
              Rate my outfit
            </SubmitButton>
          </form>

          <div ref={resultRef} className="lg:col-span-7 scroll-mt-28" aria-live="polite">
            {loading ? (
              <LoadingCard text="Studying the silhouette and colours…" />
            ) : analysisResult ? (
              <article className={`${CARD} overflow-hidden`}>
                <div className="flex flex-col sm:flex-row gap-5 p-5 sm:p-7 border-b border-[#EFEAE2] dark:border-zinc-800">
                  {photoPreview && (
                    <img src={photoPreview} alt="Your outfit" className="w-full sm:w-40 aspect-[3/4] object-cover rounded-xl bg-[#EFEAE2]" />
                  )}
                  <div className="flex-1 min-w-0 space-y-4">
                    <div className="flex flex-wrap gap-2">
                      {analysisResult.styleCategory && <Tag>{analysisResult.styleCategory}</Tag>}
                      {analysisResult.patternInfo && <Tag>{analysisResult.patternInfo}</Tag>}
                    </div>
                    <ResultSection icon={Shirt} title="What I can see" items={analysisResult.detectedItems} />
                    {analysisResult.mainColors.length > 0 && (
                      <div>
                        <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400 mb-2">Main colours</p>
                        <Palette colors={analysisResult.mainColors} />
                      </div>
                    )}
                    {analysisResult.accessories?.length > 0 && (
                      <ResultSection icon={Gem} title="Accessories" items={analysisResult.accessories} />
                    )}
                  </div>
                </div>
                <div className="p-5 sm:p-7">
                  <div className="rounded-xl bg-[#F8F5F0] dark:bg-zinc-900/60 p-4 sm:p-5">
                    <p className="flex items-center gap-2 text-sm font-semibold">
                      <TrendingUp className="w-4 h-4 text-violet-700 dark:text-violet-400" aria-hidden />
                      How to take it further
                    </p>
                    <ol className="mt-3 space-y-2.5">
                      {analysisResult.constructiveSuggestions.map((s, i) => (
                        <li key={i} className="flex gap-3 text-sm text-[#3F3A35] dark:text-zinc-300 leading-relaxed">
                          <span className="w-5 h-5 rounded-full bg-white dark:bg-zinc-800 border border-[#E7E2DA] dark:border-zinc-700 text-[11px] font-semibold flex items-center justify-center shrink-0 mt-0.5">
                            {i + 1}
                          </span>
                          <span>{s}</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                </div>
              </article>
            ) : (
              <EmptyState
                icon={Camera}
                title="A second opinion, any time"
                text="Upload a mirror selfie or a street-style shot. You'll get a breakdown of the pieces and colours, plus specific ways to improve the fit, layering and accessories."
              />
            )}
          </div>
        </div>
      )}

      {/* TRY IT ON */}
      {mode === 'tryon' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
          <form onSubmit={handleVirtualTryOn} className={`lg:col-span-5 ${CARD} p-5 sm:p-6 space-y-4 lg:sticky lg:top-20`}>
            <div>
              <h3 className="font-editorial text-2xl font-semibold">See how a piece suits you</h3>
              <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">
                Choose something from the shop and get advice on drape, proportion and what to wear it with.
              </p>
            </div>
            <Field label="Piece to try">
              <div className="flex items-center gap-3">
                {selectedProduct?.imageUrl ? (
                  <img src={selectedProduct.imageUrl} alt="" className="w-12 h-14 rounded-lg object-cover bg-[#EFEAE2] shrink-0" />
                ) : (
                  <span className="w-12 h-14 rounded-lg bg-[#EFEAE2] dark:bg-zinc-800 shrink-0" />
                )}
                <select
                  value={selectedProductId}
                  onChange={(e) => setSelectedProductId(Number(e.target.value))}
                  className={`${INPUT} bg-white dark:bg-zinc-900`}
                >
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} · ₹{p.priceInr.toLocaleString('en-IN')}
                    </option>
                  ))}
                </select>
              </div>
            </Field>
            <PhotoPicker preview={photoPreview} onChange={handlePhotoUpload} onClear={() => setPhotoData(null)} label="Add a full-length photo (optional)" />
            <Field label="How would you wear it? (optional)">
              <input
                type="text"
                value={tryOnNotes}
                onChange={(e) => setTryOnNotes(e.target.value)}
                placeholder="e.g. Over black wide-leg trousers"
                className={INPUT}
              />
            </Field>
            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-[#F8F5F0] dark:bg-zinc-900/60 text-xs text-[#57524C] dark:text-zinc-300 cursor-pointer">
              <input
                type="checkbox"
                checked={consentAccepted}
                onChange={(e) => setConsentAccepted(e.target.checked)}
                className="mt-0.5 accent-violet-700"
              />
              <span>
                <ShieldCheck className="inline w-3.5 h-3.5 mr-1 -mt-0.5 text-emerald-600" aria-hidden />
                I agree to my photo and notes being processed by AI for this preview only. It's styling advice, not an exact size or fit guarantee.
              </span>
            </label>
            <SubmitButton loading={loading} icon={Shirt} loadingText="Preparing your preview…" cost={2} disabled={!consentAccepted || !selectedProductId}>
              Try it on
            </SubmitButton>
          </form>

          <div ref={resultRef} className="lg:col-span-7 scroll-mt-28" aria-live="polite">
            {loading ? (
              <LoadingCard text="Checking drape and proportions…" />
            ) : tryOnResult ? (
              <article className={`${CARD} overflow-hidden`}>
                <div className="flex flex-col sm:flex-row gap-5 p-5 sm:p-7 border-b border-[#EFEAE2] dark:border-zinc-800">
                  <div className="flex gap-3 sm:flex-col shrink-0">
                    {tryOnResult.product.imageUrl && (
                      <img src={tryOnResult.product.imageUrl} alt={tryOnResult.product.name} className="w-28 sm:w-40 aspect-[3/4] object-cover rounded-xl bg-[#EFEAE2]" />
                    )}
                    {photoPreview && (
                      <img src={photoPreview} alt="You" className="w-28 sm:w-40 aspect-[3/4] object-cover rounded-xl bg-[#EFEAE2]" />
                    )}
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">Try-on</p>
                    <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-1 leading-snug">{tryOnResult.product.name}</h3>
                    <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1">
                      {[tryOnResult.product.brandName, `₹${tryOnResult.product.priceInr.toLocaleString('en-IN')}`].filter(Boolean).join(' · ')}
                    </p>
                    {tryOnResult.previewGuidance.mainColors.length > 0 && (
                      <div className="mt-4">
                        <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400 mb-2">Colours in play</p>
                        <Palette colors={tryOnResult.previewGuidance.mainColors} />
                      </div>
                    )}
                    <ol className="mt-5 space-y-2.5">
                      {tryOnResult.previewGuidance.constructiveSuggestions.map((s, i) => (
                        <li key={i} className="flex gap-3 text-sm text-[#3F3A35] dark:text-zinc-300 leading-relaxed">
                          <CheckCircle2 className="w-4 h-4 text-violet-700 dark:text-violet-400 shrink-0 mt-0.5" aria-hidden />
                          <span>{s}</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                </div>
                <div className="p-5 sm:p-7 space-y-4">
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400 flex gap-2">
                    <Info className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden />
                    {tryOnResult.disclaimer}
                  </p>
                  <button type="button" disabled={savingAction} onClick={handleSaveTryOnDraft} className={PRIMARY_SMALL_BTN}>
                    <BookmarkPlus className="w-3.5 h-3.5" aria-hidden />
                    {savingAction ? 'Saving…' : 'Save as a draft post'}
                  </button>
                </div>
              </article>
            ) : (
              <EmptyState
                icon={Shirt}
                title="Try before you buy"
                text="Pick a piece, add a photo if you like, and see how it works with your proportions and what to pair it with. Your photo is used only for this preview."
              />
            )}
          </div>
        </div>
      )}

      {/* History */}
      {currentUser && aiHistory.length > 0 && (
        <section className={`${CARD} p-5 sm:p-6`}>
          <div className="flex items-center gap-2 mb-3">
            <Clock className="w-4 h-4 text-violet-700 dark:text-violet-400" aria-hidden />
            <h3 className="font-editorial text-xl font-semibold">Recent requests</h3>
          </div>
          <ul className="divide-y divide-[#EFEAE2] dark:divide-zinc-800">
            {aiHistory.map((item) => (
              <li key={item.id} className="py-3 flex items-center gap-3">
                <span className="px-2 py-0.5 rounded-full bg-violet-50 dark:bg-violet-950/40 text-[11px] font-medium text-violet-800 dark:text-violet-300 shrink-0">
                  {FEATURE_LABELS[item.feature] ?? item.feature.replace(/_/g, ' ')}
                </span>
                <span className="flex-1 min-w-0 text-sm text-[#3F3A35] dark:text-zinc-300 truncate">{item.promptSummary}</span>
                <span className="text-[11px] text-[#6E6963] dark:text-zinc-400 shrink-0 tabular-nums">
                  {item.creditsSpent} credit{item.creditsSpent === 1 ? '' : 's'} · {new Date(item.createdAt).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/* ---------- presentation helpers ---------- */

const CARD = 'bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-2xl';
const INPUT =
  'w-full px-3.5 py-2.5 text-sm rounded-xl border border-[#D7D0C5] dark:border-zinc-700 bg-transparent placeholder:text-[#A39D95] focus:outline-none focus:ring-2 focus:ring-violet-500/40 focus:border-violet-500';
const GHOST_BTN =
  'inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium rounded-full border border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#F4F0EA] dark:hover:bg-zinc-900 disabled:opacity-60';
const PRIMARY_SMALL_BTN =
  'inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium rounded-full bg-violet-700 hover:bg-violet-800 text-white disabled:opacity-60';

const CHAT_EXAMPLES = [
  { label: 'Ivory jacket', prompt: 'How should I style an ivory jacket for a casual day out?' },
  { label: 'Wedding guest', prompt: "What should I wear as a guest to an evening wedding without looking overdressed?" },
  { label: 'Monsoon office', prompt: 'Give me office outfits that survive the monsoon and still look sharp.' },
  { label: 'First date', prompt: 'What is a relaxed but put-together first-date outfit for a rooftop café?' },
];

const OCCASION_PRESETS = ['Office day', 'Wedding guest', 'Date night', 'Weekend brunch', 'Festive dinner', 'Travel day'];

const FEATURE_LABELS: Record<string, string> = {
  stylist_chat: 'Stylist',
  outfit_generate: 'Outfit',
  outfit_analyze: 'Rating',
  virtual_tryon: 'Try-on',
  visual_search: 'Photo search',
  wardrobe_classify: 'Wardrobe',
  listing_assistant: 'Listing',
};

/** Best-effort CSS colour for a fashion colour name like "Midnight Black" or "Sand". */
const NAMED_COLOURS: Record<string, string> = {
  ivory: '#F6F1E3', cream: '#F3E9D2', ecru: '#E6DCC3', sand: '#D8C3A0', beige: '#D9C7A7', camel: '#C19A6B', taupe: '#8B7D6B',
  stone: '#A8A29E', oatmeal: '#D9CBB0', nude: '#E3BC9A', blush: '#E8B4B8', rust: '#B7472A', terracotta: '#C8644A', mustard: '#D4A52C',
  olive: '#6B7A3A', sage: '#9CAF88', emerald: '#1F7A5A', teal: '#1F6F6F', navy: '#1F2A44', cobalt: '#2E4FA8', indigo: '#3F3D8F',
  burgundy: '#6E1E2E', wine: '#5E1A2C', maroon: '#6A1B24', plum: '#5D3954', lilac: '#C3B1E1', lavender: '#B8A9D9', mauve: '#B784A7',
  charcoal: '#36393D', slate: '#5B6573', graphite: '#43464B', gray: '#8A8D91', grey: '#8A8D91', silver: '#C0C0C0', gold: '#C9A44C',
  black: '#151515', white: '#FAFAFA', denim: '#4A6A8F', khaki: '#BDAE7F', chocolate: '#5A3A29', brown: '#6F4E37', coffee: '#6F4E37',
  tan: '#C8A27C', mint: '#B5DCC6', coral: '#F08A72', peach: '#F5C0A0', pink: '#E7A1B0', red: '#B3261E', orange: '#E07A2E',
  yellow: '#E8C547', green: '#4E7A4A', blue: '#3B5B92', purple: '#6B3FA0', fuchsia: '#C2378A', magenta: '#B0307A',
};
function colourFor(name: string): string | null {
  const words = name.toLowerCase().replace(/\(.*?\)/g, '').split(/[^a-z]+/).filter(Boolean);
  for (let i = words.length - 1; i >= 0; i--) if (NAMED_COLOURS[words[i]]) return NAMED_COLOURS[words[i]];
  if (typeof CSS !== 'undefined' && CSS.supports?.('color', words.join(''))) return words.join('');
  return null;
}

function Palette({ colors }: { colors: string[] }) {
  return (
    <div className="flex flex-wrap gap-2">
      {colors.map((c) => {
        const swatch = colourFor(c);
        return (
          <span
            key={c}
            className="inline-flex items-center gap-2 pl-1.5 pr-3 py-1 rounded-full bg-white dark:bg-zinc-900 border border-[#E7E2DA] dark:border-zinc-700 text-xs"
          >
            <span
              className={`w-5 h-5 rounded-full border ${swatch ? 'border-black/10 dark:border-white/15' : 'border-dashed border-[#A39D95]'}`}
              style={swatch ? { background: swatch } : undefined}
              aria-hidden
            />
            {c.replace(/\s*\(.*?\)\s*/g, ' ').trim()}
          </span>
        );
      })}
    </div>
  );
}

/** Lists like "Top: black tee…" render the part before the colon as a small label. */
function ResultSection({ icon: Icon, title, items }: { icon: typeof Sparkles; title: string; items: string[] }) {
  if (!items?.length) return null;
  return (
    <div>
      <p className="flex items-center gap-2 text-sm font-semibold mb-3">
        <span className="w-7 h-7 rounded-lg bg-violet-50 dark:bg-violet-950/40 text-violet-700 dark:text-violet-400 flex items-center justify-center">
          <Icon className="w-3.5 h-3.5" aria-hidden />
        </span>
        {title}
      </p>
      <ul className="space-y-3">
        {items.map((raw, i) => {
          const text = raw.replace(/^[\s·•\-–]+/, '');
          const m = text.match(/^([^:]{2,28}):\s*(.+)$/);
          return (
            <li key={i} className="text-sm leading-relaxed text-[#3F3A35] dark:text-zinc-300">
              {m ? (
                <>
                  <span className="block text-[11px] font-semibold uppercase tracking-wider text-[#6E6963] dark:text-zinc-400">{m[1]}</span>
                  {m[2]}
                </>
              ) : (
                text
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-[#57524C] dark:text-zinc-300 mb-1.5">{label}</span>
      {children}
    </label>
  );
}

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="px-2.5 py-1 rounded-full bg-violet-50 dark:bg-violet-950/40 text-xs font-medium text-violet-800 dark:text-violet-300">
      {children}
    </span>
  );
}

function SubmitButton({
  loading,
  icon: Icon,
  loadingText,
  cost,
  disabled,
  children,
}: {
  loading: boolean;
  icon: typeof Sparkles;
  loadingText: string;
  cost: number;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="submit"
      disabled={loading || disabled}
      className="w-full inline-flex items-center justify-center gap-2 px-4 py-3 text-sm font-semibold rounded-xl bg-violet-700 hover:bg-violet-800 text-white shadow-sm shadow-violet-700/20 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
    >
      {loading ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden /> : <Icon className="w-4 h-4" aria-hidden />}
      {loading ? loadingText : children}
      {!loading && (
        <span className="ml-1 px-2 py-0.5 rounded-full bg-white/15 text-[11px] font-medium">
          {cost} credit{cost === 1 ? '' : 's'}
        </span>
      )}
    </button>
  );
}

function PhotoPicker({
  preview,
  onChange,
  onClear,
  label,
}: {
  preview: string;
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onClear: () => void;
  label: string;
}) {
  if (preview) {
    return (
      <div className="relative flex items-center gap-3 p-2.5 rounded-xl border border-[#E7E2DA] dark:border-zinc-700">
        <img src={preview} alt="Selected" className="w-14 h-16 rounded-lg object-cover" />
        <div className="flex-1 min-w-0 text-sm">
          <p className="font-medium">Photo added</p>
          <label className="text-xs text-violet-700 dark:text-violet-400 cursor-pointer hover:underline">
            Change photo
            <input type="file" accept="image/*" onChange={onChange} className="sr-only" />
          </label>
        </div>
        <button type="button" onClick={onClear} aria-label="Remove photo" className="p-1.5 rounded-full hover:bg-[#F4F0EA] dark:hover:bg-zinc-800">
          <X className="w-4 h-4" />
        </button>
      </div>
    );
  }
  return (
    <label className="flex flex-col items-center justify-center gap-2 px-4 py-7 rounded-xl border-2 border-dashed border-[#D7D0C5] dark:border-zinc-700 cursor-pointer hover:border-violet-400 hover:bg-violet-50/40 dark:hover:bg-violet-950/20 transition-colors text-center">
      <span className="w-10 h-10 rounded-full bg-[#F4F0EA] dark:bg-zinc-800 flex items-center justify-center">
        <ImagePlus className="w-5 h-5 text-[#6E6963]" aria-hidden />
      </span>
      <span className="text-sm font-medium">{label}</span>
      <span className="text-[11px] text-[#A39D95]">JPG or PNG, good light, full outfit in frame</span>
      <input type="file" accept="image/*" onChange={onChange} className="sr-only" />
    </label>
  );
}

function EmptyState({
  icon: Icon,
  title,
  text,
  children,
}: {
  icon: typeof Sparkles;
  title: string;
  text: string;
  children?: React.ReactNode;
}) {
  return (
    <div className={`${CARD} p-8 sm:p-12 text-center bg-gradient-to-b from-[#FBF9F6] to-white dark:from-[#141418] dark:to-[#141418]`}>
      <span className="mx-auto w-14 h-14 rounded-2xl bg-violet-50 dark:bg-violet-950/40 text-violet-700 dark:text-violet-400 flex items-center justify-center">
        <Icon className="w-6 h-6" aria-hidden />
      </span>
      <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-4">{title}</h3>
      <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-2 max-w-md mx-auto leading-relaxed">{text}</p>
      {children}
    </div>
  );
}

function LoadingCard({ text }: { text: string }) {
  return (
    <div className={`${CARD} p-6 sm:p-7 space-y-5`} role="status">
      <p className="flex items-center gap-2 text-sm font-medium text-violet-700 dark:text-violet-400">
        <Loader2 className="w-4 h-4 animate-spin" aria-hidden />
        {text}
      </p>
      <div className="space-y-3 animate-pulse">
        <div className="h-7 w-2/3 rounded-lg bg-[#EFEAE2] dark:bg-zinc-800" />
        <div className="h-3.5 w-full rounded bg-[#F4F0EA] dark:bg-zinc-800/70" />
        <div className="h-3.5 w-11/12 rounded bg-[#F4F0EA] dark:bg-zinc-800/70" />
        <div className="h-3.5 w-4/5 rounded bg-[#F4F0EA] dark:bg-zinc-800/70" />
        <div className="flex gap-2 pt-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-7 w-20 rounded-full bg-[#EFEAE2] dark:bg-zinc-800" />
          ))}
        </div>
        <div className="grid grid-cols-2 gap-4 pt-3">
          <div className="h-24 rounded-xl bg-[#F4F0EA] dark:bg-zinc-800/70" />
          <div className="h-24 rounded-xl bg-[#F4F0EA] dark:bg-zinc-800/70" />
        </div>
      </div>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1800);
        });
      }}
      className={GHOST_BTN}
    >
      {copied ? <Check className="w-3.5 h-3.5" aria-hidden /> : <Copy className="w-3.5 h-3.5" aria-hidden />}
      {copied ? 'Copied' : 'Copy advice'}
    </button>
  );
}
