import { useEffect, useState, type ComponentType } from 'react';
import {
  Compass,
  Home,
  LogIn,
  Menu,
  MessageCircle,
  Moon,
  PlusSquare,
  Settings,
  CalendarHeart,
  Recycle,
  Shirt,
  ShoppingBag,
  Sparkles,
  Sun,
  User,
  WandSparkles,
} from 'lucide-react';
import { authFetch, getToken, logOut, onSessionChange } from './lib/auth.ts';
import type { UserProfile } from './types/fashionverse.ts';
import { FeedView } from './components/FeedView.tsx';
import { DiscoverView } from './components/DiscoverView.tsx';
import { WardrobeView } from './components/WardrobeView.tsx';
import { AiStylistView } from './components/AiStylistView.tsx';
import { MarketplacePortalsView } from './components/MarketplacePortalsView.tsx';
import { AccountModal } from './components/AccountModal.tsx';
import { UserProfileView } from './components/UserProfileView.tsx';
import { OnboardingModal } from './components/OnboardingModal.tsx';
import { MediaImage } from './components/MediaImage.tsx';
import { MessagesView } from './components/MessagesView.tsx';
import { AuthModal } from './components/AuthModal.tsx';
import { ResaleView } from './components/ResaleView.tsx';
import { OccasionPlannerView } from './components/OccasionPlannerView.tsx';
import { ShoppingAssistantView } from './components/ShoppingAssistantView.tsx';

type SectionId = 'feed' | 'discover' | 'wardrobe' | 'ai-stylist' | 'marketplace' | 'messages' | 'profile' | 'resale' | 'occasions' | 'assistant';
type Portal = 'creator' | 'brand' | 'stylists' | 'community' | 'messages' | 'admin';

interface NavEntry {
  key: string;
  label: string;
  icon: ComponentType<{ className?: string; strokeWidth?: number }>;
  active: boolean;
  onClick: () => void;
}

export default function App() {
  const [section, setSection] = useState<SectionId>('feed');
  const [viewedUsername, setViewedUsername] = useState<string>('ananyamehta');
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);
  const [subscription, setSubscription] = useState({
    planName: 'Free Explorer',
    planSlug: 'free',
    aiCreditsMonthly: 25,
  });
  const [aiCreditsBalance, setAiCreditsBalance] = useState(25);
  const [authReady, setAuthReady] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [authOpen, setAuthOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const [marketplacePortal, setMarketplacePortal] = useState<Portal>('creator');
  const [portalKey, setPortalKey] = useState(0);
  const [messageRecipientId, setMessageRecipientId] = useState<number | null>(null);
  const [composeRequest, setComposeRequest] = useState(0);
  const [moreOpen, setMoreOpen] = useState(false);
  const [authError, setAuthError] = useState('');
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    return typeof window !== 'undefined' && localStorage.getItem('fv_theme') === 'dark';
  });

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle('dark', darkMode);
    localStorage.setItem('fv_theme', darkMode ? 'dark' : 'light');
  }, [darkMode]);

  const loadAccount = async () => {
    try {
      const res = await authFetch('/api/v1/auth/me');
      if (res.ok) {
        const data = await res.json();
        setCurrentUser(data.user);
        if (data.user && !data.user.onboardingCompleted) {
          setOnboardingOpen(true);
        }
        if (data.subscription) setSubscription(data.subscription);
        if (data.aiCredits) setAiCreditsBalance(data.aiCredits.balance);
      }
    } catch (err) {
      console.error('Failed to sync account:', err);
    }
  };

  useEffect(() => {
    if (getToken()) void loadAccount().finally(() => setAuthReady(true));
    else setAuthReady(true);
    return onSessionChange((signedIn) => {
      if (signedIn) void loadAccount();
      else setCurrentUser(null);
    });
  }, []);

  const handleSignIn = async () => {
    setAuthError('');
    setAuthOpen(true);
  };

  const handleSignOut = async () => {
    await logOut();
    setCurrentUser(null);
    setAccountOpen(false);
    setOnboardingOpen(false);
    setMoreOpen(false);
  };

  const go = (next: SectionId) => {
    setSection(next);
    setMoreOpen(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const openUserProfile = (username: string) => {
    setViewedUsername(username);
    go('profile');
  };

  const openPortal = (portal: Portal) => {
    setMarketplacePortal(portal);
    setPortalKey((k) => k + 1); // remount so the portal switch takes effect even when already on the page
    go('marketplace');
  };

  const handleMessageUser = (userId: number) => {
    if (!currentUser) {
      void handleSignIn();
      return;
    }
    setMessageRecipientId(userId);
    go('messages');
  };

  const handleCreate = () => {
    if (!currentUser) {
      void handleSignIn();
      return;
    }
    go('feed');
    setComposeRequest((n) => n + 1);
  };

  const ownProfile = () => {
    // Without sign-in there is no "own" profile to show; ask to sign in instead of opening a demo account.
    if (!currentUser) {
      void handleSignIn();
      return;
    }
    openUserProfile(currentUser.username);
  };
  const onMessages = section === 'messages';
  const onOwnProfile = section === 'profile' && Boolean(currentUser) && viewedUsername === currentUser?.username;

  const primaryNav: NavEntry[] = [
    { key: 'home', label: 'Home', icon: Home, active: section === 'feed', onClick: () => go('feed') },
    { key: 'explore', label: 'Explore', icon: Compass, active: section === 'discover', onClick: () => go('discover') },
    { key: 'assistant', label: 'Shop Assistant', icon: WandSparkles, active: section === 'assistant', onClick: () => go('assistant') },
    { key: 'stylist', label: 'AI Stylist', icon: Sparkles, active: section === 'ai-stylist', onClick: () => go('ai-stylist') },
    { key: 'messages', label: 'Messages', icon: MessageCircle, active: onMessages, onClick: () => go('messages') },
    { key: 'wardrobe', label: 'Wardrobe', icon: Shirt, active: section === 'wardrobe', onClick: () => go('wardrobe') },
    { key: 'occasions', label: 'Occasions', icon: CalendarHeart, active: section === 'occasions', onClick: () => go('occasions') },
    { key: 'resale', label: 'Pre-loved', icon: Recycle, active: section === 'resale', onClick: () => go('resale') },
    {
      key: 'market',
      label: 'Marketplace',
      icon: ShoppingBag,
      active: section === 'marketplace',
      onClick: () => openPortal('creator'),
    },
    { key: 'create', label: 'Create', icon: PlusSquare, active: false, onClick: handleCreate },
  ];

  const avatar = (size: string, ring: boolean) =>
    currentUser ? (
      <span
        className={`${size} inline-block rounded-full overflow-hidden shrink-0 bg-neutral-200 dark:bg-neutral-800 ${
          ring ? 'ring-2 ring-offset-2 ring-neutral-900 dark:ring-white ring-offset-white dark:ring-offset-black' : ''
        }`}
      >
        <MediaImage
          src={currentUser.avatarUrl}
          alt={currentUser.displayName}
          className="w-full h-full object-cover"
          fallbackLabel={currentUser.displayName[0]}
          variant="avatar"
        />
      </span>
    ) : (
      <User className={size} strokeWidth={onOwnProfile ? 2.6 : 1.8} />
    );

  const navButton = (item: NavEntry) => {
    const Icon = item.icon;
    return (
      <button
        key={item.key}
        type="button"
        onClick={item.onClick}
        className={`group w-full flex items-center gap-4 p-3 rounded-lg transition-colors hover:bg-neutral-100 dark:hover:bg-neutral-900 ${
          item.active ? 'font-bold' : 'font-normal'
        }`}
        aria-current={item.active ? 'page' : undefined}
        title={item.label}
      >
        <Icon
          className="w-6 h-6 shrink-0 transition-transform group-hover:scale-105"
          strokeWidth={item.active ? 2.6 : 1.8}
        />
        <span className="hidden xl:inline text-[15px]">{item.label}</span>
      </button>
    );
  };

  return (
    <div className="min-h-screen bg-white text-neutral-900 dark:bg-black dark:text-neutral-100 transition-colors">
      {/* Desktop / tablet sidebar: icons on md, icons + labels on xl */}
      <aside className="hidden md:flex fixed inset-y-0 left-0 z-40 w-[72px] xl:w-[244px] flex-col border-r border-neutral-200 dark:border-neutral-800 bg-white dark:bg-black px-3 pt-6 pb-5">
        <button type="button" onClick={() => go('feed')} className="px-3 mb-8 h-10 flex items-center text-left">
          <span className="hidden xl:inline font-editorial text-[28px] font-semibold tracking-tight leading-none">
            FashionVerse
          </span>
          <span className="xl:hidden font-editorial text-[28px] font-bold leading-none">F</span>
        </button>

        <nav className="flex-1 space-y-1">
          {primaryNav.map(navButton)}
          <button
            type="button"
            onClick={ownProfile}
            className={`group w-full flex items-center gap-4 p-3 rounded-lg transition-colors hover:bg-neutral-100 dark:hover:bg-neutral-900 ${
              onOwnProfile ? 'font-bold' : ''
            }`}
            title="Profile"
          >
            {avatar('w-6 h-6', onOwnProfile && Boolean(currentUser))}
            <span className="hidden xl:inline text-[15px]">Profile</span>
          </button>
        </nav>

        <div className="relative">
          {moreOpen && (
            <div className="absolute bottom-14 left-0 w-64 rounded-2xl shadow-xl border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-900 p-2 text-sm">
              {currentUser && (
                <button
                  type="button"
                  onClick={() => {
                    setAccountOpen(true);
                    setMoreOpen(false);
                  }}
                  className="w-full flex items-center gap-3 p-3 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800"
                >
                  <Settings className="w-5 h-5" strokeWidth={1.8} /> Settings &amp; studio
                </button>
              )}
              <button
                type="button"
                onClick={() => setDarkMode((d) => !d)}
                className="w-full flex items-center gap-3 p-3 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800"
              >
                {darkMode ? <Sun className="w-5 h-5" strokeWidth={1.8} /> : <Moon className="w-5 h-5" strokeWidth={1.8} />}
                Switch appearance
              </button>
              <div className="my-1 h-px bg-neutral-200 dark:bg-neutral-800" />
              {currentUser ? (
                <button
                  type="button"
                  onClick={handleSignOut}
                  className="w-full text-left p-3 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800"
                >
                  Log out
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSignIn}
                  className="w-full text-left p-3 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800"
                >
                  Log in
                </button>
              )}
            </div>
          )}
          {authReady && !currentUser && (
            <button
              type="button"
              onClick={handleSignIn}
              className="w-full mb-2 flex items-center justify-center xl:justify-start gap-3 p-3 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-semibold"
              title="Log in"
            >
              <LogIn className="w-5 h-5" />
              <span className="hidden xl:inline">Log in</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setMoreOpen((o) => !o)}
            className={`w-full flex items-center gap-4 p-3 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-900 ${
              moreOpen ? 'font-bold' : ''
            }`}
            title="More"
          >
            <Menu className="w-6 h-6" strokeWidth={moreOpen ? 2.6 : 1.8} />
            <span className="hidden xl:inline text-[15px]">More</span>
          </button>
        </div>
      </aside>

      {/* Mobile top bar */}
      <header className="md:hidden sticky top-0 z-40 h-14 px-4 flex items-center justify-between bg-white/95 dark:bg-black/95 backdrop-blur border-b border-neutral-200 dark:border-neutral-800">
        <button type="button" onClick={() => go('feed')} className="font-editorial text-2xl font-semibold tracking-tight">
          FashionVerse
        </button>
        <div className="flex items-center gap-5">
          <button type="button" onClick={() => setMobileNavOpen(true)} aria-label="All sections">
            <Menu className="w-6 h-6" strokeWidth={1.8} />
          </button>
          <button type="button" onClick={() => setDarkMode((d) => !d)} aria-label="Switch appearance">
            {darkMode ? <Sun className="w-6 h-6" strokeWidth={1.8} /> : <Moon className="w-6 h-6" strokeWidth={1.8} />}
          </button>
          <button type="button" onClick={() => go('messages')} aria-label="Messages">
            <MessageCircle className="w-6 h-6" strokeWidth={onMessages ? 2.6 : 1.8} />
          </button>
          {currentUser ? (
            <button type="button" onClick={() => setAccountOpen(true)} aria-label="Settings">
              <Settings className="w-6 h-6" strokeWidth={1.8} />
            </button>
          ) : (
            authReady && (
              <button type="button" onClick={handleSignIn} className="text-sm font-semibold text-violet-600">
                Log in
              </button>
            )
          )}
        </div>
      </header>

      <div className="md:pl-[72px] xl:pl-[244px] pb-16 md:pb-0">
        {authError && (
          <div className="max-w-5xl mx-auto px-4 pt-4">
            <div className="p-3 text-xs rounded-lg bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300">
              {authError}
            </div>
          </div>
        )}

        <main
          className={`mx-auto w-full ${
            section === 'feed' ? 'max-w-[1010px]' : section === 'messages' ? 'max-w-[1100px]' : 'max-w-[975px]'
          } ${section === 'messages' ? 'px-0 md:px-4 py-0 md:py-8' : 'px-0 sm:px-4 lg:px-6 py-4 sm:py-8'}`}
        >
          {section === 'feed' && (
            <FeedView
              currentUser={currentUser}
              onRequireSignIn={handleSignIn}
              onOpenDiscover={() => go('discover')}
              onOpenAiStylist={() => go('ai-stylist')}
              onSelectUsername={openUserProfile}
              composeRequest={composeRequest}
            />
          )}

          {section === 'messages' && (
            <MessagesView
              currentUser={currentUser}
              onRequireSignIn={handleSignIn}
              onSelectUsername={openUserProfile}
              initialRecipientId={messageRecipientId}
              onClearInitialRecipient={() => setMessageRecipientId(null)}
            />
          )}

          {section !== 'feed' && section !== 'messages' && (
            <div className="px-4 sm:px-0">
              {section === 'discover' && (
                <DiscoverView
                  currentUser={currentUser}
                  onRequireSignIn={handleSignIn}
                  onSelectUsername={openUserProfile}
                  onOpenAssistant={() => go('assistant')}
                />
              )}

              {section === 'wardrobe' && <WardrobeView currentUser={currentUser} onRequireSignIn={handleSignIn} />}

              {section === 'occasions' && (
                <OccasionPlannerView currentUser={currentUser} onRequireSignIn={handleSignIn} onSelectUsername={openUserProfile} />
              )}

              {section === 'resale' && (
                <ResaleView
                  currentUser={currentUser}
                  onRequireSignIn={handleSignIn}
                  onSelectUsername={openUserProfile}
                  onOpenMessages={handleMessageUser}
                />
              )}

              {section === 'assistant' && <ShoppingAssistantView currentUser={currentUser} onRequireSignIn={handleSignIn} />}

              {section === 'ai-stylist' && <AiStylistView currentUser={currentUser} onRequireSignIn={handleSignIn} />}

              {section === 'marketplace' && (
                <MarketplacePortalsView
                  key={portalKey}
                  currentUser={currentUser}
                  onRequireSignIn={handleSignIn}
                  onSelectUsername={openUserProfile}
                  initialPortal={marketplacePortal}
                />
              )}

              {section === 'profile' && (
                <UserProfileView
                  username={viewedUsername}
                  currentUser={currentUser}
                  onRequireSignIn={handleSignIn}
                  onSelectUsername={openUserProfile}
                  onBackToFeed={() => go('feed')}
                  onOpenAccountSettings={() => setAccountOpen(true)}
                  onMessageUser={handleMessageUser}
                  onProfileUpdated={loadAccount}
                />
              )}
            </div>
          )}
        </main>
      </div>

      {/* Mobile bottom tab bar */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-40 h-14 flex items-center justify-around border-t border-neutral-200 dark:border-neutral-800 bg-white dark:bg-black">
        {[
          { key: 'home', icon: Home, active: section === 'feed', onClick: () => go('feed'), label: 'Home' },
          { key: 'explore', icon: Compass, active: section === 'discover', onClick: () => go('discover'), label: 'Explore' },
          { key: 'create', icon: PlusSquare, active: false, onClick: handleCreate, label: 'Create' },
          { key: 'stylist', icon: Sparkles, active: section === 'ai-stylist', onClick: () => go('ai-stylist'), label: 'AI Stylist' },
        ].map(({ key, icon: Icon, active, onClick, label }) => (
          <button key={key} type="button" onClick={onClick} className="p-2" aria-label={label}>
            <Icon className="w-6 h-6" strokeWidth={active ? 2.6 : 1.8} />
          </button>
        ))}
        <button type="button" onClick={ownProfile} className="p-2" aria-label="Profile">
          {avatar('w-6 h-6', onOwnProfile && Boolean(currentUser))}
        </button>
      </nav>

      {mobileNavOpen && (
        <div className="md:hidden fixed inset-0 z-[60] bg-black/50" onClick={() => setMobileNavOpen(false)}>
          <nav
            className="absolute inset-x-0 bottom-0 rounded-t-2xl bg-white dark:bg-neutral-900 p-3 pb-6"
            onClick={(e) => e.stopPropagation()}
            aria-label="All sections"
          >
            <span className="block mx-auto mb-3 h-1 w-10 rounded-full bg-neutral-300 dark:bg-neutral-700" />
            <div className="grid grid-cols-3 gap-2">
              {primaryNav.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => {
                      setMobileNavOpen(false);
                      item.onClick();
                    }}
                    className={`flex flex-col items-center gap-1.5 py-3 rounded-xl text-xs ${
                      item.active ? 'bg-neutral-100 dark:bg-neutral-800 font-semibold' : 'hover:bg-neutral-50 dark:hover:bg-neutral-800'
                    }`}
                  >
                    <Icon className="w-6 h-6" strokeWidth={item.active ? 2.4 : 1.8} />
                    {item.label}
                  </button>
                );
              })}
            </div>
          </nav>
        </div>
      )}

      <AuthModal
        open={authOpen && !currentUser}
        onClose={() => setAuthOpen(false)}
        onSignedIn={() => setAuthOpen(false)}
      />

      {currentUser && (
        <>
          <AccountModal
            open={accountOpen}
            onClose={() => setAccountOpen(false)}
            currentUser={currentUser}
            currentSubscription={subscription}
            aiCreditsBalance={aiCreditsBalance}
            darkMode={darkMode}
            onToggleTheme={() => setDarkMode((d) => !d)}
            onSignOut={handleSignOut}
            onRefreshAccount={loadAccount}
            onOpenPublicProfile={() => openUserProfile(currentUser.username)}
            onOpenOnboarding={() => setOnboardingOpen(true)}
          />

          <OnboardingModal
            open={onboardingOpen}
            currentUser={currentUser}
            onClose={() => setOnboardingOpen(false)}
            onCompleted={loadAccount}
          />
        </>
      )}
    </div>
  );
}
