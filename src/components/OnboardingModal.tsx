import { useState } from 'react';
import { Sparkles, X } from 'lucide-react';
import { authFetch } from '../lib/firebase.ts';
import type { UserProfile } from '../types/fashionverse.ts';

interface OnboardingModalProps {
  open: boolean;
  currentUser: UserProfile;
  onClose: () => void;
  onCompleted: () => Promise<void>;
}

const AVATAR_PRESETS = [
  { label: 'Street Tailoring', url: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg' },
  { label: 'Heritage Silk', url: '/src/assets/images/look_festive_silk_1797397570962.jpg' },
  { label: 'Monochrome Studio', url: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg' },
];

export function OnboardingModal({
  open,
  currentUser,
  onClose,
  onCompleted,
}: OnboardingModalProps) {
  const [displayName, setDisplayName] = useState(currentUser.displayName);
  const [username, setUsername] = useState(currentUser.username);
  const [bio, setBio] = useState(currentUser.bio || '');
  const [avatarUrl, setAvatarUrl] = useState(currentUser.avatarUrl || AVATAR_PRESETS[0].url);
  const [location, setLocation] = useState(currentUser.location || 'Mumbai, India');
  const [genderPreference, setGenderPreference] = useState(currentUser.genderPreference || 'All Styles');
  const [interests, setInterests] = useState(
    currentUser.fashionInterests.join(', ') || 'Minimalist, Streetwear, Handloom',
  );
  const [categories, setCategories] = useState(
    (currentUser.preferredCategories || []).join(', ') || 'Jackets, Coats, Trousers, Ethnic Wear',
  );
  const [favoriteBrands, setFavoriteBrands] = useState(
    (currentUser.favoriteBrands || []).join(', ') || 'Kora Atelier',
  );
  const [favoriteStyles, setFavoriteStyles] = useState(
    (currentUser.favoriteStyles || []).join(', ') || 'Architectural Capsule, Modern Heritage',
  );
  const [preferredColors, setPreferredColors] = useState(
    currentUser.preferredColors.join(', ') || 'Ivory, Slate, Midnight Black',
  );
  const [accountType, setAccountType] = useState<'user' | 'creator' | 'brand' | 'stylist'>(
    currentUser.role === 'creator' || currentUser.role === 'brand' || currentUser.role === 'stylist'
      ? currentUser.role
      : 'user',
  );
  const [privacyPrivate, setPrivacyPrivate] = useState(currentUser.privacyPrivate);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  if (!open) return null;

  const splitCsv = (v: string) =>
    v
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      const res = await authFetch('/api/v1/auth/me/onboarding', {
        method: 'PUT',
        body: JSON.stringify({
          displayName,
          username,
          bio,
          avatarUrl,
          location,
          genderPreference,
          fashionInterests: splitCsv(interests),
          preferredCategories: splitCsv(categories),
          favoriteBrands: splitCsv(favoriteBrands),
          favoriteStyles: splitCsv(favoriteStyles),
          preferredColors: splitCsv(preferredColors),
          accountType,
          privacyPrivate,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Could not save onboarding profile.');
      await onCompleted();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Onboarding failed.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-2xl bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-5 max-h-[90vh] overflow-y-auto">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-xs uppercase tracking-widest text-violet-700 dark:text-violet-400 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5" />
              Style Onboarding
            </p>
            <h2 className="font-editorial text-2xl sm:text-3xl font-semibold mt-0.5">
              Personalize Your FashionVerse Profile
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div className="p-3 text-xs border border-red-300 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-red-700 dark:text-red-300 rounded">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">Full Name</label>
              <input
                type="text"
                required
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Username</label>
              <input
                type="text"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium mb-1">Editorial Bio</label>
            <textarea
              rows={2}
              value={bio}
              onChange={(e) => setBio(e.target.value)}
              placeholder="Share your wardrobe aesthetic, city, or creative focus..."
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">Account Type</label>
              <select
                value={accountType}
                onChange={(e) =>
                  setAccountType(e.target.value as 'user' | 'creator' | 'brand' | 'stylist')
                }
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                <option value="user">Fashion Enthusiast</option>
                <option value="creator">Fashion Creator</option>
                <option value="brand">Fashion Brand</option>
                <option value="stylist">Professional Stylist</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Location (Optional)</label>
              <input
                type="text"
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Gender Fit Preference</label>
              <select
                value={genderPreference}
                onChange={(e) => setGenderPreference(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                <option value="All Styles">All / Fluid</option>
                <option value="Womenswear">Womenswear</option>
                <option value="Menswear">Menswear</option>
              </select>
            </div>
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
              <label className="block text-xs font-medium mb-1">Preferred Categories</label>
              <input
                type="text"
                value={categories}
                onChange={(e) => setCategories(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Style Preferences</label>
              <input
                type="text"
                value={favoriteStyles}
                onChange={(e) => setFavoriteStyles(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Favorite Brands</label>
              <input
                type="text"
                value={favoriteBrands}
                onChange={(e) => setFavoriteBrands(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">Preferred Colors</label>
              <input
                type="text"
                value={preferredColors}
                onChange={(e) => setPreferredColors(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Profile Portrait</label>
              <select
                value={avatarUrl}
                onChange={(e) => setAvatarUrl(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                {AVATAR_PRESETS.map((p) => (
                  <option key={p.url} value={p.url}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <label className="flex items-center gap-2 text-xs text-[#57524C] dark:text-zinc-300">
            <input
              type="checkbox"
              checked={privacyPrivate}
              onChange={(e) => setPrivacyPrivate(e.target.checked)}
            />
            <span>Make my profile private (only approved followers see my looks &amp; wardrobe)</span>
          </label>

          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
            >
              Skip for now
            </button>
            <button
              type="submit"
              disabled={saving}
              className="px-5 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md disabled:opacity-60"
            >
              {saving ? 'Saving Profile...' : 'Complete Setup'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
