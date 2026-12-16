import { useEffect, useState } from 'react';
import { onAuthStateChanged } from 'firebase/auth';
import { auth, authFetch, logOut, signInWithGoogle } from './lib/firebase.ts';
import type { UserProfile } from './types/fashionverse.ts';
import { FeedView } from './components/FeedView.tsx';
import { DiscoverView } from './components/DiscoverView.tsx';
import { WardrobeView } from './components/WardrobeView.tsx';
import { AiStylistView } from './components/AiStylistView.tsx';
import { MarketplacePortalsView } from './components/MarketplacePortalsView.tsx';
import { AccountModal } from './components/AccountModal.tsx';
import { UserProfileView } from './components/UserProfileView.tsx';
import { OnboardingModal } from './components/OnboardingModal.tsx';

type SectionId = 'feed' | 'discover' | 'wardrobe' | 'ai-stylist' | 'marketplace' | 'profile';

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
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const [marketplacePortal, setMarketplacePortal] = useState<
    'creator' | 'brand' | 'stylists' | 'community' | 'messages' | 'admin'
  >('creator');
  const [messageRecipientId, setMessageRecipientId] = useState<number | null>(null);
  const [authError, setAuthError] = useState('');
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    return typeof window !== 'undefined' && localStorage.getItem('fv_theme') === 'dark';
  });

  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) {
      root.classList.add('dark');
      localStorage.setItem('fv_theme', 'dark');
    } else {
      root.classList.remove('dark');
      localStorage.setItem('fv_theme', 'light');
    }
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
    const unsub = onAuthStateChanged(auth, async (fbUser) => {
      if (fbUser) {
        await loadAccount();
      } else {
        setCurrentUser(null);
      }
      setAuthReady(true);
    });
    return () => unsub();
  }, []);

  const handleSignIn = async () => {
    setAuthError('');
    try {
      await signInWithGoogle();
      await loadAccount();
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Sign-in was cancelled or failed.');
    }
  };

  const handleSignOut = async () => {
    await logOut();
    setCurrentUser(null);
    setAccountOpen(false);
    setOnboardingOpen(false);
  };

  const openUserProfile = (username: string) => {
    setViewedUsername(username);
    setSection('profile');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleMessageUser = (userId: number) => {
    if (!currentUser) {
      void handleSignIn();
      return;
    }
    setMessageRecipientId(userId);
    setMarketplacePortal('messages');
    setSection('marketplace');
  };

  const navItems: Array<{ id: SectionId; label: string }> = [
    { id: 'feed', label: 'Feed' },
    { id: 'discover', label: 'Discover' },
    { id: 'wardrobe', label: 'Wardrobe' },
    { id: 'ai-stylist', label: 'AI Stylist' },
    { id: 'marketplace', label: 'Marketplace' },
    { id: 'profile', label: currentUser ? 'Profile' : 'Creators' },
  ];

  return (
    <div className="min-h-screen flex flex-col bg-[#FAF8F5] text-[#141312] dark:bg-[#0B0B0D] dark:text-[#F5F3EF] transition-colors">
      {/* Strict 3-Zone Top Bar Contract */}
      <header className="sticky top-0 z-40 bg-[#FAF8F5]/95 dark:bg-[#0B0B0D]/95 backdrop-blur-sm border-b border-[#E7E2DA] dark:border-zinc-800">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-8">
          {/* Zone 1: Single-line Brand Wordmark */}
          <button
            type="button"
            onClick={() => setSection('feed')}
            className="font-editorial text-2xl font-semibold tracking-tight whitespace-nowrap shrink-0 text-left"
          >
            FashionVerse
          </button>

          {/* Zone 2: Concise single-line navigation links */}
          <nav className="hidden md:flex items-center gap-6 text-sm font-medium">
            {navItems.map((navItem) => (
              <button
                key={navItem.id}
                type="button"
                onClick={() => {
                  if (navItem.id === 'profile') {
                    openUserProfile(currentUser?.username || 'ananyamehta');
                  } else {
                    setSection(navItem.id);
                  }
                }}
                className={`py-1 border-b-2 transition-colors whitespace-nowrap shrink-0 ${
                  section === navItem.id
                    ? 'border-violet-700 text-[#141312] dark:text-white'
                    : 'border-transparent text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
                }`}
              >
                {navItem.label}
              </button>
            ))}
          </nav>

          {/* Zone 3: 1 primary action */}
          <div className="shrink-0">
            {!authReady ? (
              <span className="text-xs text-[#6E6963]">...</span>
            ) : currentUser ? (
              <button
                type="button"
                onClick={() => setAccountOpen(true)}
                className="px-4 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md transition-colors whitespace-nowrap shrink-0"
              >
                {currentUser.displayName.split(' ')[0]} · Studio
              </button>
            ) : (
              <button
                type="button"
                onClick={handleSignIn}
                className="px-4 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md transition-colors whitespace-nowrap shrink-0"
              >
                Sign in
              </button>
            )}
          </div>
        </div>

        {/* Mobile navigation row */}
        <div className="md:hidden flex items-center gap-4 overflow-x-auto px-4 py-2 border-t border-[#EFEAE2] dark:border-zinc-900 text-xs font-medium">
          {navItems.map((navItem) => (
            <button
              key={navItem.id}
              type="button"
              onClick={() => {
                if (navItem.id === 'profile') {
                  openUserProfile(currentUser?.username || 'ananyamehta');
                } else {
                  setSection(navItem.id);
                }
              }}
              className={`whitespace-nowrap shrink-0 ${
                section === navItem.id
                  ? 'text-violet-700 dark:text-violet-400 font-semibold'
                  : 'text-[#6E6963] dark:text-zinc-400'
              }`}
            >
              {navItem.label}
            </button>
          ))}
        </div>
      </header>

      {authError && (
        <div className="max-w-7xl mx-auto w-full px-4 sm:px-6 lg:px-8 pt-4">
          <div className="p-3 text-xs border border-red-300 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-red-700 dark:text-red-300 rounded-md">
            {authError}
          </div>
        </div>
      )}

      {/* Main Viewport */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8 sm:py-10">
        {section === 'feed' && (
          <FeedView
            currentUser={currentUser}
            onRequireSignIn={handleSignIn}
            onOpenDiscover={() => setSection('discover')}
            onOpenAiStylist={() => setSection('ai-stylist')}
            onSelectUsername={openUserProfile}
          />
        )}

        {section === 'discover' && (
          <DiscoverView
            currentUser={currentUser}
            onRequireSignIn={handleSignIn}
            onSelectUsername={openUserProfile}
          />
        )}

        {section === 'wardrobe' && (
          <WardrobeView currentUser={currentUser} onRequireSignIn={handleSignIn} />
        )}

        {section === 'ai-stylist' && (
          <AiStylistView currentUser={currentUser} onRequireSignIn={handleSignIn} />
        )}

        {section === 'marketplace' && (
          <MarketplacePortalsView
            currentUser={currentUser}
            onRequireSignIn={handleSignIn}
            onSelectUsername={openUserProfile}
            initialPortal={marketplacePortal}
            initialMessageRecipientId={messageRecipientId}
            onClearInitialRecipient={() => setMessageRecipientId(null)}
          />
        )}

        {section === 'profile' && (
          <UserProfileView
            username={viewedUsername}
            currentUser={currentUser}
            onRequireSignIn={handleSignIn}
            onSelectUsername={openUserProfile}
            onBackToFeed={() => setSection('feed')}
            onOpenAccountSettings={() => setAccountOpen(true)}
            onMessageUser={handleMessageUser}
            onProfileUpdated={loadAccount}
          />
        )}
      </main>

      {/* Quiet Editorial Footer */}
      <footer className="border-t border-[#E7E2DA] dark:border-zinc-800 py-8 mt-12">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-[#6E6963] dark:text-zinc-400">
          <p className="font-editorial text-base text-[#141312] dark:text-[#F5F3EF]">
            FashionVerse — Editorial Social Network &amp; Creator Commerce
          </p>
          <div className="flex items-center gap-6">
            <button type="button" onClick={() => setSection('discover')} className="hover:underline">
              Product Catalog
            </button>
            <button type="button" onClick={() => setSection('marketplace')} className="hover:underline">
              Creator Marketplace
            </button>
            <button
              type="button"
              onClick={() => openUserProfile(currentUser?.username || 'ananyamehta')}
              className="hover:underline"
            >
              Style Profiles
            </button>
            <button
              type="button"
              onClick={() => setDarkMode((d) => !d)}
              className="hover:underline"
            >
              {darkMode ? 'Light Theme' : 'Midnight Theme'}
            </button>
          </div>
        </div>
      </footer>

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
