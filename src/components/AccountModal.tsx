import { useEffect, useState } from 'react';
import { LogOut, Moon, Shield, Sparkles, Sun, User, X } from 'lucide-react';
import { authFetch } from '../lib/firebase.ts';
import type { SubscriptionPlan, UserProfile } from '../types/fashionverse.ts';

interface AccountModalProps {
  open: boolean;
  onClose: () => void;
  currentUser: UserProfile;
  currentSubscription: { planName: string; planSlug: string; aiCreditsMonthly: number };
  aiCreditsBalance: number;
  darkMode: boolean;
  onToggleTheme: () => void;
  onSignOut: () => void;
  onRefreshAccount: () => Promise<void>;
  onOpenPublicProfile: () => void;
  onOpenOnboarding: () => void;
}

export function AccountModal({
  open,
  onClose,
  currentUser,
  currentSubscription,
  aiCreditsBalance,
  darkMode,
  onToggleTheme,
  onSignOut,
  onRefreshAccount,
  onOpenPublicProfile,
  onOpenOnboarding,
}: AccountModalProps) {
  const [tab, setTab] = useState<'profile' | 'verify' | 'plans' | 'saved' | 'privacy'>('profile');
  const [displayName, setDisplayName] = useState(currentUser.displayName);
  const [bio, setBio] = useState(currentUser.bio);
  const [location, setLocation] = useState(currentUser.location);
  const [interests, setInterests] = useState(currentUser.fashionInterests.join(', '));
  const [colors, setColors] = useState(currentUser.preferredColors.join(', '));
  const [privacyPrivate, setPrivacyPrivate] = useState(currentUser.privacyPrivate);

  // Role verification application
  const [targetRole, setTargetRole] = useState<'creator' | 'brand' | 'stylist'>('creator');
  const [businessName, setBusinessName] = useState('');
  const [portfolioUrl, setPortfolioUrl] = useState('');
  const [notes, setNotes] = useState('');

  // Plans & Saved
  const [plans, setPlans] = useState<SubscriptionPlan[]>([]);
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'yearly'>('monthly');
  const [bookmarks, setBookmarks] = useState<
    Array<{ id: number; title: string; category: string; authorDisplayName: string }>
  >([]);

  // Notification prefs & blocked users & deactivate confirmation
  const [notifPrefs, setNotifPrefs] = useState({
    emailFollows: true,
    emailComments: true,
    emailCampaigns: true,
    pushMessages: true,
  });
  const [blockedUsers, setBlockedUsers] = useState<
    Array<{ id: number; username: string; displayName: string; avatarUrl: string }>
  >([]);
  const [confirmDeactivate, setConfirmDeactivate] = useState(false);

  const [feedback, setFeedback] = useState('');

  useEffect(() => {
    setDisplayName(currentUser.displayName);
    setBio(currentUser.bio);
    setLocation(currentUser.location);
    setInterests(currentUser.fashionInterests.join(', '));
    setColors(currentUser.preferredColors.join(', '));
    setPrivacyPrivate(currentUser.privacyPrivate);
  }, [currentUser]);

  useEffect(() => {
    if (!open) return;
    fetch('/api/v1/subscriptions/plans')
      .then((r) => r.json())
      .then((d) => setPlans(d.plans || []))
      .catch(() => {});

    authFetch('/api/v1/bookmarks')
      .then((r) => r.json())
      .then((d) => setBookmarks(d.bookmarks || []))
      .catch(() => {});

    authFetch('/api/v1/auth/me/notification-preferences')
      .then((r) => r.json())
      .then((d) => {
        if (d.preferences) {
          setNotifPrefs({
            emailFollows: Boolean(d.preferences.emailFollows),
            emailComments: Boolean(d.preferences.emailComments),
            emailCampaigns: Boolean(d.preferences.emailCampaigns),
            pushMessages: Boolean(d.preferences.pushMessages),
          });
        }
      })
      .catch(() => {});

    authFetch('/api/v1/auth/me/blocked')
      .then((r) => r.json())
      .then((d) => setBlockedUsers(d.blockedUsers || []))
      .catch(() => {});
  }, [open]);

  if (!open) return null;

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await authFetch('/api/v1/auth/me/onboarding', {
      method: 'PUT',
      body: JSON.stringify({
        displayName,
        bio,
        location,
        privacyPrivate,
        fashionInterests: interests
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        preferredColors: colors
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
      }),
    });
    if (res.ok) {
      setFeedback('Profile & style preferences updated.');
      await onRefreshAccount();
    }
  };

  const handleSavePrivacyPrefs = async () => {
    const [profRes, prefRes] = await Promise.all([
      authFetch('/api/v1/auth/me/onboarding', {
        method: 'PUT',
        body: JSON.stringify({ privacyPrivate }),
      }),
      authFetch('/api/v1/auth/me/notification-preferences', {
        method: 'PUT',
        body: JSON.stringify(notifPrefs),
      }),
    ]);
    if (profRes.ok && prefRes.ok) {
      setFeedback('Privacy and notification settings saved.');
      await onRefreshAccount();
    }
  };

  const handleUnblockUser = async (userId: number) => {
    const res = await authFetch(`/api/v1/auth/users/${userId}/block`, { method: 'POST' });
    if (res.ok) {
      setBlockedUsers((prev) => prev.filter((u) => u.id !== userId));
      setFeedback('Account unblocked.');
    }
  };

  const handleDeactivateAccount = async () => {
    const res = await authFetch('/api/v1/auth/me/deactivate', { method: 'POST' });
    if (res.ok) {
      setConfirmDeactivate(false);
      onSignOut();
    }
  };

  const handleApplyVerification = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await authFetch('/api/v1/auth/verifications', {
      method: 'POST',
      body: JSON.stringify({ targetRole, businessName, portfolioUrl, notes }),
    });
    if (res.ok) {
      setFeedback(`Submitted ${targetRole} verification request.`);
      setBusinessName('');
      setNotes('');
      await onRefreshAccount();
    }
  };

  const handleSubscribe = async (planSlug: string) => {
    const res = await authFetch('/api/v1/subscriptions/checkout', {
      method: 'POST',
      body: JSON.stringify({ planSlug, billingCycle }),
    });
    if (res.ok) {
      setFeedback(`Subscribed to ${planSlug} (${billingCycle}).`);
      await onRefreshAccount();
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-2xl bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-5 max-h-[90vh] overflow-y-auto">
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-1">
            <p className="text-xs text-[#6E6963] dark:text-zinc-400">
              @{currentUser.username} · Role: {currentUser.role} ·{' '}
              <span className="font-semibold text-[#141312] dark:text-white">
                {currentUser.followersCount ?? 0} followers
              </span>{' '}
              ·{' '}
              <span className="font-semibold text-[#141312] dark:text-white">
                {currentUser.followingCount ?? 0} following
              </span>{' '}
              · {currentUser.points} pts · {aiCreditsBalance} AI credits
            </p>
            <h2 className="font-editorial text-2xl font-semibold">{currentUser.displayName}</h2>
            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenPublicProfile();
                }}
                className="inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium bg-violet-700 text-white rounded-md"
              >
                <User className="w-3.5 h-3.5" />
                View Public Profile &amp; Followers
              </button>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenOnboarding();
                }}
                className="inline-flex items-center gap-1.5 px-3 py-1 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Open Onboarding Wizard
              </button>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onToggleTheme}
              className="p-2 border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
              aria-label="Toggle light or dark theme"
            >
              {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={onSignOut}
              className="inline-flex items-center gap-1.5 px-3 py-2 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
            >
              <LogOut className="w-3.5 h-3.5" />
              Sign out
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-2 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="inline-flex flex-wrap items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg">
          {(
            [
              { id: 'profile', label: 'Style Profile' },
              { id: 'verify', label: 'Verification' },
              { id: 'plans', label: 'Plans & Billing' },
              { id: 'saved', label: 'Saved Looks' },
              { id: 'privacy', label: 'Privacy & Safety' },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap shrink-0 ${
                tab === t.id
                  ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                  : 'text-[#6E6963] dark:text-zinc-400'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {feedback && (
          <div className="p-3 text-xs border border-emerald-300 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded">
            {feedback}
          </div>
        )}

        {tab === 'profile' && (
          <form onSubmit={handleSaveProfile} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Display Name</label>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Location</label>
                <input
                  type="text"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Bio</label>
              <textarea
                rows={2}
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium mb-1">Fashion Interests</label>
                <input
                  type="text"
                  value={interests}
                  onChange={(e) => setInterests(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Preferred Colors</label>
                <input
                  type="text"
                  value={colors}
                  onChange={(e) => setColors(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
            </div>
            <button
              type="submit"
              className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              Save Preferences
            </button>
          </form>
        )}

        {tab === 'verify' && (
          <form onSubmit={handleApplyVerification} className="space-y-4">
            <p className="text-xs text-[#6E6963] dark:text-zinc-400">
              Apply for Creator, Brand, or Stylist verification without losing your existing account history.
            </p>
            <select
              value={targetRole}
              onChange={(e) => setTargetRole(e.target.value as 'creator' | 'brand' | 'stylist')}
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
            >
              <option value="creator">Fashion Creator</option>
              <option value="brand">Fashion Brand / Label</option>
              <option value="stylist">Professional Stylist</option>
            </select>
            <input
              type="text"
              required
              value={businessName}
              onChange={(e) => setBusinessName(e.target.value)}
              placeholder="Studio / Brand / Creator Display Name"
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <input
              type="text"
              value={portfolioUrl}
              onChange={(e) => setPortfolioUrl(e.target.value)}
              placeholder="Portfolio or Website URL"
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Niche, aesthetic focus, or GST/business details..."
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <button
              type="submit"
              className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              Submit Verification Application
            </button>
          </form>
        )}

        {tab === 'plans' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                Current Plan:{' '}
                <span className="font-semibold text-[#141312] dark:text-white">
                  {currentSubscription.planName}
                </span>
              </p>
              <div className="inline-flex p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-md text-xs">
                <button
                  type="button"
                  onClick={() => setBillingCycle('monthly')}
                  className={`px-2.5 py-1 rounded ${billingCycle === 'monthly' ? 'bg-white dark:bg-zinc-800 shadow-xs' : ''}`}
                >
                  Monthly
                </button>
                <button
                  type="button"
                  onClick={() => setBillingCycle('yearly')}
                  className={`px-2.5 py-1 rounded ${billingCycle === 'yearly' ? 'bg-white dark:bg-zinc-800 shadow-xs' : ''}`}
                >
                  Yearly
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {plans.map((p) => {
                const price = billingCycle === 'yearly' ? p.yearlyPriceInr : p.monthlyPriceInr;
                const isCurrent = currentSubscription.planSlug === p.slug;
                return (
                  <div
                    key={p.id}
                    className="p-4 border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2.5 flex flex-col justify-between"
                  >
                    <div className="space-y-1">
                      <p className="text-xs text-[#6E6963] dark:text-zinc-400 uppercase">
                        For {p.targetAudience}s
                      </p>
                      <h4 className="font-editorial text-xl font-semibold">{p.name}</h4>
                      <p className="font-mono text-lg font-semibold tabular-nums">
                        ₹{price.toLocaleString('en-IN')} / {billingCycle === 'yearly' ? 'yr' : 'mo'}
                      </p>
                      <ul className="text-xs text-[#57524C] dark:text-zinc-300 space-y-1 pt-1">
                        {p.features.map((f, idx) => (
                          <li key={idx}>· {f}</li>
                        ))}
                      </ul>
                    </div>
                    <button
                      type="button"
                      disabled={isCurrent}
                      onClick={() => handleSubscribe(p.slug)}
                      className={`w-full py-2 text-xs font-medium rounded-md ${
                        isCurrent
                          ? 'bg-[#EFEAE2] dark:bg-zinc-900 text-[#6E6963]'
                          : 'bg-violet-700 text-white'
                      }`}
                    >
                      {isCurrent ? 'Active Plan' : 'Select Plan'}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {tab === 'saved' && (
          <div className="space-y-3">
            {bookmarks.length === 0 ? (
              <p className="text-xs text-[#6E6963] dark:text-zinc-400 py-6 text-center">
                No saved looks yet. Bookmark looks from the Feed to build your collections.
              </p>
            ) : (
              bookmarks.map((b) => (
                <div
                  key={b.id}
                  className="p-3 border border-[#E7E2DA] dark:border-zinc-800 rounded-md flex justify-between text-xs"
                >
                  <span className="font-medium">{b.title}</span>
                  <span className="text-[#6E6963]">
                    {b.category} · {b.authorDisplayName}
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'privacy' && (
          <div className="space-y-5 text-xs">
            <div className="p-4 border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h4 className="font-semibold text-sm flex items-center gap-1.5">
                <Shield className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                Visibility &amp; Notification Preferences
              </h4>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={privacyPrivate}
                  onChange={(e) => setPrivacyPrivate(e.target.checked)}
                />
                <span>Private Account (only approved followers can view your looks and wardrobe)</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={notifPrefs.emailFollows}
                  onChange={(e) => setNotifPrefs({ ...notifPrefs, emailFollows: e.target.checked })}
                />
                <span>Notify me when someone follows my profile</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={notifPrefs.emailComments}
                  onChange={(e) => setNotifPrefs({ ...notifPrefs, emailComments: e.target.checked })}
                />
                <span>Notify me about look comments and replies</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={notifPrefs.emailCampaigns}
                  onChange={(e) => setNotifPrefs({ ...notifPrefs, emailCampaigns: e.target.checked })}
                />
                <span>Receive creator campaign &amp; styling booking updates</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={notifPrefs.pushMessages}
                  onChange={(e) => setNotifPrefs({ ...notifPrefs, pushMessages: e.target.checked })}
                />
                <span>Enable real-time direct message alerts</span>
              </label>
              <button
                type="button"
                onClick={handleSavePrivacyPrefs}
                className="px-4 py-2 font-medium bg-violet-700 text-white rounded-md"
              >
                Save Privacy &amp; Notifications
              </button>
            </div>

            <div className="p-4 border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2.5">
              <h4 className="font-semibold text-sm">Blocked Accounts ({blockedUsers.length})</h4>
              {blockedUsers.length === 0 ? (
                <p className="text-[#6E6963] dark:text-zinc-400">
                  You have not blocked any accounts.
                </p>
              ) : (
                blockedUsers.map((u) => (
                  <div
                    key={u.id}
                    className="flex items-center justify-between p-2 border border-[#EFEAE2] dark:border-zinc-800 rounded"
                  >
                    <span>
                      {u.displayName} (@{u.username})
                    </span>
                    <button
                      type="button"
                      onClick={() => handleUnblockUser(u.id)}
                      className="text-violet-700 dark:text-violet-400 font-medium hover:underline"
                    >
                      Unblock
                    </button>
                  </div>
                ))
              )}
            </div>

            <div className="p-4 border border-red-200 dark:border-red-900/50 rounded-lg space-y-2">
              <h4 className="font-semibold text-sm text-red-700 dark:text-red-400">
                Account Deactivation
              </h4>
              <p className="text-[#6E6963] dark:text-zinc-400">
                Temporarily hide your profile from public feeds and directories.
              </p>
              {!confirmDeactivate ? (
                <button
                  type="button"
                  onClick={() => setConfirmDeactivate(true)}
                  className="px-3.5 py-1.5 border border-red-400 text-red-700 dark:text-red-400 rounded-md"
                >
                  Deactivate Account
                </button>
              ) : (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleDeactivateAccount}
                    className="px-3.5 py-1.5 bg-red-600 text-white rounded-md"
                  >
                    Confirm Deactivation &amp; Sign Out
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmDeactivate(false)}
                    className="px-3 py-1.5 border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
