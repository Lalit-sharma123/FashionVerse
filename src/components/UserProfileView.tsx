import { useEffect, useRef, useState } from 'react';
import { colorSwatch, styleMatch } from '../lib/fashionSocial.ts';
import {
  Award,
  BadgeCheck,
  Bookmark,
  Camera,
  Edit3,
  Grid3x3,
  Heart,
  Loader2,
  MessageCircle,
  Plus,
  Shirt,
  Lock,
  MapPin,
  Search,
  ShieldAlert,
  Sparkles,
  Trash2,
  UserCheck,
  UserPlus,
  Users,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { UserProfile, UserSummaryCard, WardrobeItem } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';
import { uploadImage } from '../lib/uploads.ts';

interface UserProfileViewProps {
  username: string;
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  onBackToFeed: () => void;
  onOpenAccountSettings: () => void;
  onMessageUser: (userId: number) => void;
  onProfileUpdated: () => Promise<void>;
}

interface ProfileDetailPayload {
  profile: {
    id: number;
    username: string;
    displayName: string;
    bio: string;
    avatarUrl: string;
    coverUrl: string;
    role: string;
    isVerified: boolean;
    fashionInterests: string[];
    preferredCategories: string[];
    favoriteBrands: string[];
    favoriteStyles: string[];
    preferredColors: string[];
    location: string;
    privacyPrivate: boolean;
    points: number;
    streakDays: number;
    followersCount: number;
    followingCount: number;
    postsCount: number;
    isFollowing: boolean;
    isFollowedBy: boolean;
    isBlocked: boolean;
    canViewPrivate: boolean;
    badges: string[];
  };
  posts: Array<{
    id: number;
    authorId: number;
    title: string;
    caption: string;
    imageUrl: string;
    category: string;
    hashtags: string[];
    status: string;
    likesCount: number;
    commentsCount: number;
    savesCount: number;
    createdAt: string;
  }>;
  creatorProfile: {
    niche: string;
    audienceSize: number;
    engagementRatePct: number;
    ratePerPostInr: number;
    availabilityStatus: string;
    mediaKitSummary: string;
  } | null;
  brands: Array<{
    id: number;
    name: string;
    category: string;
    description: string;
    isVerified: boolean;
    followersCount: number;
  }>;
  stylistProfile: {
    id: number;
    specialty: string;
    experienceYears: number;
    bio: string;
    hourlyRateInr: number;
    ratingAvg: number;
    reviewsCount: number;
    services: Array<{
      id: number;
      title: string;
      durationMinutes: number;
      priceInr: number;
      deliveryMode: string;
    }>;
  } | null;
  joinedCommunities: Array<{
    id: number;
    name: string;
    slug: string;
    category: string;
    membersCount: number;
  }>;
  savedCollections: Array<{
    id: number;
    title: string;
    imageUrl: string;
    category: string;
    collectionName: string;
  }>;
  wardrobePreview: WardrobeItem[];
}

export function UserProfileView({
  username,
  currentUser,
  onRequireSignIn,
  onSelectUsername,
  onBackToFeed,
  onOpenAccountSettings,
  onMessageUser,
  onProfileUpdated,
}: UserProfileViewProps) {
  const [data, setData] = useState<ProfileDetailPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [activeTab, setActiveTab] = useState<
    'posts' | 'followers' | 'following' | 'wardrobe' | 'saved' | 'showcase' | 'directory'
  >('posts');

  const [followersList, setFollowersList] = useState<UserSummaryCard[]>([]);
  const [followingList, setFollowingList] = useState<UserSummaryCard[]>([]);
  const [directoryList, setDirectoryList] = useState<UserSummaryCard[]>([]);
  const [listFilter, setListFilter] = useState('');
  const [notice, setNotice] = useState('');
  const [avatarBusy, setAvatarBusy] = useState(false);
  const avatarInputRef = useRef<HTMLInputElement>(null);
  const [personalAnalytics, setPersonalAnalytics] = useState<{
    followersCount: number;
    followingCount: number;
    postsCount: number;
    totalViews: number;
    totalLikes: number;
    totalSaves: number;
    totalComments: number;
  } | null>(null);

  // Edit post state
  const [editingPostId, setEditingPostId] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editCaption, setEditCaption] = useState('');

  const loadProfile = async () => {
    setLoading(true);
    setError('');
    try {
      const [profRes, flwrRes, flwgRes, dirRes] = await Promise.all([
        optionalAuthFetch(`/api/v1/profiles/${encodeURIComponent(username)}`),
        optionalAuthFetch(`/api/v1/profiles/${encodeURIComponent(username)}/followers`),
        optionalAuthFetch(`/api/v1/profiles/${encodeURIComponent(username)}/following`),
        optionalAuthFetch('/api/v1/users/directory'),
      ]);

      const profJson = await profRes.json();
      if (!profRes.ok) throw new Error(profJson.error || 'Could not load profile.');
      setData(profJson);

      if (flwrRes.ok) setFollowersList((await flwrRes.json()).users || []);
      if (flwgRes.ok) setFollowingList((await flwgRes.json()).users || []);
      if (dirRes.ok) setDirectoryList((await dirRes.json()).users || []);

      if (currentUser && currentUser.username.toLowerCase() === username.toLowerCase()) {
        const aRes = await authFetch('/api/v1/profiles/me/analytics');
        if (aRes.ok) setPersonalAnalytics(await aRes.json());
      } else {
        setPersonalAnalytics(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load profile.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setActiveTab('posts');
    setListFilter('');
    void loadProfile();
  }, [username, currentUser?.id]);

  const handleToggleFollow = async (targetUserId: number, isMainProfile = false) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    const res = await authFetch(`/api/v1/users/${targetUserId}/follow`, { method: 'POST' });
    const json = await res.json();
    if (!res.ok) {
      setError(json.error || 'Failed to update follow status.');
      return;
    }

    if (isMainProfile && data) {
      setData({
        ...data,
        profile: {
          ...data.profile,
          isFollowing: json.following,
          followersCount: json.targetFollowersCount ?? data.profile.followersCount,
        },
      });
      await loadProfile();
    } else {
      const updater = (arr: UserSummaryCard[]) =>
        arr.map((u) =>
          u.id === targetUserId
            ? {
                ...u,
                isFollowing: json.following,
                followersCount: json.targetFollowersCount ?? u.followersCount,
              }
            : u,
        );
      setFollowersList(updater);
      setFollowingList(updater);
      setDirectoryList(updater);
      await loadProfile();
    }
    await onProfileUpdated();
  };

  const handleAvatarFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setAvatarBusy(true);
    try {
      const avatarUrl = await uploadImage(file);
      const res = await authFetch('/api/v1/me/avatar', { method: 'PUT', body: JSON.stringify({ avatarUrl }) });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json.error || 'Could not update the profile picture.');
      setNotice('Profile picture updated.');
      await Promise.all([loadProfile(), onProfileUpdated()]);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Could not update the profile picture.');
    } finally {
      setAvatarBusy(false);
    }
  };

  const handleToggleBlock = async () => {
    if (!currentUser || !data) return onRequireSignIn();
    const res = await authFetch(`/api/v1/users/${data.profile.id}/block`, { method: 'POST' });
    const json = await res.json();
    if (res.ok) {
      setNotice(json.blocked ? `Blocked @${data.profile.username}.` : `Unblocked @${data.profile.username}.`);
      await loadProfile();
    }
  };

  const handleSavePostEdit = async (postId: number) => {
    const res = await authFetch(`/api/v1/posts/${postId}`, {
      method: 'PUT',
      body: JSON.stringify({ title: editTitle, caption: editCaption }),
    });
    if (res.ok) {
      setEditingPostId(null);
      setNotice('Look updated.');
      await loadProfile();
    }
  };

  const handleDeletePost = async (postId: number) => {
    const res = await authFetch(`/api/v1/posts/${postId}`, { method: 'DELETE' });
    if (res.ok) {
      setNotice('Post removed.');
      await loadProfile();
    }
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="h-56 rounded-lg bg-[#EFEAE2] dark:bg-zinc-900 animate-pulse" />
        <div className="h-40 rounded-lg bg-[#EFEAE2] dark:bg-zinc-900 animate-pulse" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418] space-y-4">
        <p className="font-editorial text-2xl font-semibold">{error || 'Profile unavailable'}</p>
        <button
          type="button"
          onClick={onBackToFeed}
          className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
        >
          Return to Feed
        </button>
      </div>
    );
  }

  const { profile } = data;
  const isOwnProfile = currentUser?.id === profile.id;
  const hasShowcase = Boolean(data.creatorProfile || data.brands.length > 0 || data.stylistProfile);

  const renderUserCardList = (list: UserSummaryCard[], emptyMessage: string) => {
    const filtered = list.filter((u) => {
      const q = listFilter.trim().toLowerCase();
      if (!q) return true;
      return (
        u.displayName.toLowerCase().includes(q) ||
        u.username.toLowerCase().includes(q) ||
        (u.bio || '').toLowerCase().includes(q)
      );
    });

    if (filtered.length === 0) {
      return (
        <div className="p-10 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
          <p className="text-sm text-[#6E6963] dark:text-zinc-400">{emptyMessage}</p>
        </div>
      );
    }

    return (
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {filtered.map((person) => (
          <div
            key={person.id}
            className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex items-center justify-between gap-3"
          >
            <button
              type="button"
              onClick={() => onSelectUsername(person.username)}
              className="flex items-center gap-3 min-w-0 text-left group"
            >
              <div className="w-12 h-12 rounded-full overflow-hidden bg-[#EFEAE2] dark:bg-zinc-800 shrink-0">
                <MediaImage
                  src={person.avatarUrl}
                  alt={person.displayName}
                  className="w-full h-full object-cover"
                  fallbackLabel={person.displayName[0]}
                />
              </div>
              <div className="min-w-0">
                <p className="text-sm font-semibold truncate group-hover:text-violet-700 dark:group-hover:text-violet-400">
                  {person.displayName}
                  {person.isVerified ? ' · Verified' : ''}
                </p>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400 truncate">
                  @{person.username} · {person.role}
                  {typeof person.followersCount === 'number'
                    ? ` · ${person.followersCount} followers`
                    : ''}
                </p>
                {person.bio && (
                  <p className="text-xs text-[#57524C] dark:text-zinc-400 line-clamp-1 mt-0.5">
                    {person.bio}
                  </p>
                )}
              </div>
            </button>

            {currentUser?.id !== person.id && (
              <button
                type="button"
                onClick={() => handleToggleFollow(person.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border shrink-0 transition-colors ${
                  person.isFollowing
                    ? 'border-[#D7D0C5] dark:border-zinc-700 text-[#57524C] dark:text-zinc-300'
                    : 'border-violet-700 bg-violet-700 text-white hover:bg-violet-800'
                }`}
              >
                {person.isFollowing ? (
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
        ))}
      </div>
    );
  };

  return (
    <div className="max-w-[935px] mx-auto">
      {notice && (
        <div className="mb-4 px-4 py-3 rounded-xl bg-neutral-100 dark:bg-neutral-900 text-[13px]">{notice}</div>
      )}

      {/* Header */}
      <header className="flex gap-6 sm:gap-20 px-0 sm:px-10 pt-2 sm:pt-6 pb-6">
        <div className="shrink-0 sm:flex-1 sm:max-w-[290px] flex justify-center">
          <div className="relative w-20 h-20 sm:w-[150px] sm:h-[150px]">
            <button
              type="button"
              disabled={!isOwnProfile || avatarBusy}
              onClick={() => avatarInputRef.current?.click()}
              className={`block w-full h-full rounded-full p-[3px] ${
                profile.postsCount > 0 ? 'bg-gradient-to-tr from-amber-400 via-rose-500 to-violet-600' : ''
              } ${isOwnProfile ? 'cursor-pointer' : 'cursor-default'}`}
              aria-label={isOwnProfile ? 'Change profile picture' : undefined}
              title={isOwnProfile ? 'Change profile picture' : undefined}
            >
              <span className="block w-full h-full rounded-full p-[3px] bg-white dark:bg-black">
                <span className="relative block w-full h-full rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800">
                  <MediaImage
                    src={profile.avatarUrl}
                    alt={profile.displayName}
                    className="w-full h-full object-cover"
                    fallbackLabel={profile.displayName[0]}
                    variant="avatar"
                  />
                  {avatarBusy && (
                    <span className="absolute inset-0 flex items-center justify-center bg-black/50">
                      <Loader2 className="w-6 h-6 text-white animate-spin" />
                    </span>
                  )}
                </span>
              </span>
            </button>
            {isOwnProfile && (
              <>
                <input
                  ref={avatarInputRef}
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={handleAvatarFile}
                />
                <button
                  type="button"
                  disabled={avatarBusy}
                  onClick={() => avatarInputRef.current?.click()}
                  className="absolute bottom-0.5 right-0.5 sm:bottom-2 sm:right-2 w-6 h-6 sm:w-8 sm:h-8 rounded-full bg-violet-600 hover:bg-violet-700 text-white flex items-center justify-center ring-[3px] ring-white dark:ring-black"
                  aria-label="Change profile picture"
                >
                  <Plus className="w-3.5 h-3.5 sm:w-4.5 sm:h-4.5" strokeWidth={3} />
                </button>
              </>
            )}
          </div>
        </div>

        <section className="min-w-0 flex-1 space-y-4 sm:space-y-5">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
            <h1 className="flex items-center gap-1.5 text-xl font-normal font-sans truncate">
              {profile.username}
              {profile.isVerified && <BadgeCheck className="w-5 h-5 text-white fill-sky-500 shrink-0" />}
            </h1>
            <div className="flex flex-wrap items-center gap-2">
              {isOwnProfile ? (
                <button
                  type="button"
                  onClick={onOpenAccountSettings}
                  className="px-4 py-1.5 text-sm font-semibold rounded-lg bg-neutral-100 hover:bg-neutral-200 dark:bg-neutral-800 dark:hover:bg-neutral-700"
                >
                  Edit profile
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => handleToggleFollow(profile.id, true)}
                    className={`px-5 py-1.5 text-sm font-semibold rounded-lg transition-colors ${
                      profile.isFollowing
                        ? 'bg-neutral-100 hover:bg-neutral-200 dark:bg-neutral-800 dark:hover:bg-neutral-700'
                        : 'bg-violet-600 hover:bg-violet-700 text-white'
                    }`}
                  >
                    {profile.isFollowing ? 'Following' : profile.isFollowedBy ? 'Follow back' : 'Follow'}
                  </button>
                  <button
                    type="button"
                    onClick={() => (currentUser ? onMessageUser(profile.id) : onRequireSignIn())}
                    className="px-4 py-1.5 text-sm font-semibold rounded-lg bg-neutral-100 hover:bg-neutral-200 dark:bg-neutral-800 dark:hover:bg-neutral-700"
                  >
                    Message
                  </button>
                  <button
                    type="button"
                    onClick={handleToggleBlock}
                    className="px-3 py-1.5 text-sm font-semibold rounded-lg bg-neutral-100 hover:bg-neutral-200 dark:bg-neutral-800 dark:hover:bg-neutral-700"
                    title={profile.isBlocked ? 'Unblock user' : 'Block user'}
                  >
                    {profile.isBlocked ? 'Unblock' : <ShieldAlert className="w-4 h-4" />}
                  </button>
                </>
              )}
            </div>
          </div>

          {/* Stats (desktop) */}
          <div className="hidden sm:flex items-center gap-10 text-base">
            <button type="button" onClick={() => setActiveTab('posts')}>
              <span className="font-semibold tabular-nums">{profile.postsCount.toLocaleString('en-IN')}</span> posts
            </button>
            <button type="button" onClick={() => setActiveTab('followers')}>
              <span className="font-semibold tabular-nums">{profile.followersCount.toLocaleString('en-IN')}</span>{' '}
              followers
            </button>
            <button type="button" onClick={() => setActiveTab('following')}>
              <span className="font-semibold tabular-nums">{profile.followingCount.toLocaleString('en-IN')}</span>{' '}
              following
            </button>
          </div>

          <div className="text-sm leading-snug space-y-0.5">
            <p className="font-semibold">{profile.displayName}</p>
            <p className="text-neutral-500 capitalize">
              {profile.role}
              {profile.privacyPrivate && (
                <span className="inline-flex items-center gap-1 ml-2 normal-case">
                  <Lock className="w-3 h-3" /> Private
                </span>
              )}
              {profile.isFollowedBy && !isOwnProfile && <span className="ml-2 normal-case">· Follows you</span>}
            </p>
            {profile.bio && <p className="whitespace-pre-line">{profile.bio}</p>}
            {profile.location && (
              <p className="inline-flex items-center gap-1 text-neutral-500">
                <MapPin className="w-3.5 h-3.5" />
                {profile.location}
              </p>
            )}
            <p className="text-neutral-500">
              <span className="font-semibold text-neutral-900 dark:text-neutral-100 tabular-nums">
                {profile.points.toLocaleString('en-IN')}
              </span>{' '}
              style points · {profile.streakDays}-day streak
            </p>
          </div>

          <StyleDna profile={profile} viewer={isOwnProfile ? null : currentUser} />

          {profile.badges.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {profile.badges.map((b) => (
                <span
                  key={b}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-neutral-100 dark:bg-neutral-900 text-xs font-medium"
                >
                  <Award className="w-3 h-3 text-violet-600 dark:text-violet-400" />
                  {b}
                </span>
              ))}
            </div>
          )}
        </section>
      </header>

      {/* Stats (mobile) */}
      <div className="sm:hidden grid grid-cols-3 border-y border-neutral-200 dark:border-neutral-800 py-3 text-center text-sm">
        <button type="button" onClick={() => setActiveTab('posts')}>
          <span className="block font-semibold tabular-nums">{profile.postsCount.toLocaleString('en-IN')}</span>
          <span className="text-neutral-500">posts</span>
        </button>
        <button type="button" onClick={() => setActiveTab('followers')}>
          <span className="block font-semibold tabular-nums">{profile.followersCount.toLocaleString('en-IN')}</span>
          <span className="text-neutral-500">followers</span>
        </button>
        <button type="button" onClick={() => setActiveTab('following')}>
          <span className="block font-semibold tabular-nums">{profile.followingCount.toLocaleString('en-IN')}</span>
          <span className="text-neutral-500">following</span>
        </button>
      </div>

      {isOwnProfile && personalAnalytics && (
        <div className="my-4 sm:mx-10 px-4 py-3 rounded-xl bg-neutral-50 dark:bg-neutral-900 flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold">Professional dashboard</p>
            <p className="text-xs text-neutral-500">How your looks performed</p>
          </div>
          <div className="flex gap-6 text-center">
            {[
              { label: 'Views', value: personalAnalytics.totalViews },
              { label: 'Likes', value: personalAnalytics.totalLikes },
              { label: 'Saves', value: personalAnalytics.totalSaves },
              { label: 'Comments', value: personalAnalytics.totalComments },
            ].map((m) => (
              <div key={m.label}>
                <p className="text-sm font-semibold tabular-nums">{m.value.toLocaleString('en-IN')}</p>
                <p className="text-[11px] text-neutral-500">{m.label}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="flex justify-center gap-8 sm:gap-14 border-t border-neutral-200 dark:border-neutral-800 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {(
          [
            { id: 'posts', label: 'Posts', icon: Grid3x3 },
            { id: 'wardrobe', label: 'Wardrobe', icon: Shirt },
            { id: 'saved', label: 'Saved', icon: Bookmark },
            ...(hasShowcase ? [{ id: 'showcase' as const, label: 'Portfolio', icon: Sparkles }] : []),
            { id: 'directory', label: 'People', icon: Users },
          ] as const
        ).map((t) => {
          const Icon = t.icon;
          const active = activeTab === t.id || (t.id === 'directory' && (activeTab === 'followers' || activeTab === 'following'));
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setActiveTab(t.id)}
              className={`-mt-px flex items-center gap-1.5 py-4 text-xs font-semibold uppercase tracking-wider border-t whitespace-nowrap ${
                active
                  ? 'border-neutral-900 dark:border-white text-neutral-900 dark:text-white'
                  : 'border-transparent text-neutral-500 hover:text-neutral-900 dark:hover:text-white'
              }`}
            >
              <Icon className="w-4 h-4 sm:w-3 sm:h-3" />
              <span className="hidden sm:inline">{t.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB: POSTS */}
      {activeTab === 'posts' && (
        <>
          {!profile.canViewPrivate ? (
            <div className="py-16 text-center border-t border-neutral-200 dark:border-neutral-800 space-y-2">
              <div className="mx-auto w-16 h-16 rounded-full border-2 border-neutral-900 dark:border-white flex items-center justify-center">
                <Lock className="w-7 h-7" strokeWidth={1.5} />
              </div>
              <p className="text-base font-semibold">This account is private</p>
              <p className="text-sm text-neutral-500">Follow to see their photos and videos.</p>
            </div>
          ) : data.posts.length === 0 ? (
            <div className="py-16 text-center space-y-2">
              <div className="mx-auto w-16 h-16 rounded-full border-2 border-neutral-900 dark:border-white flex items-center justify-center">
                <Camera className="w-7 h-7" strokeWidth={1.5} />
              </div>
              <p className="text-2xl font-extrabold">{isOwnProfile ? 'Share looks' : 'No posts yet'}</p>
              {isOwnProfile && (
                <p className="text-sm text-neutral-500">When you share looks, they will appear on your profile.</p>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-3 gap-0.5 sm:gap-1">
              {data.posts.map((post) => (
                <div key={post.id} className="group relative aspect-square overflow-hidden bg-neutral-100 dark:bg-neutral-900">
                  <MediaImage src={post.imageUrl} alt={post.title} className="w-full h-full object-cover" />
                  {post.status === 'draft' && (
                    <span className="absolute top-2 left-2 px-2 py-0.5 text-[10px] font-semibold rounded-full bg-black/70 text-white">
                      Draft
                    </span>
                  )}
                  <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center gap-6 text-white font-bold text-sm">
                    <span className="inline-flex items-center gap-1.5">
                      <Heart className="w-5 h-5 fill-white" /> {post.likesCount.toLocaleString('en-IN')}
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <MessageCircle className="w-5 h-5 fill-white -scale-x-100" /> {(post.commentsCount ?? 0).toLocaleString('en-IN')}
                    </span>
                    {isOwnProfile && (
                      <span className="absolute bottom-2 right-2 flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingPostId(post.id);
                            setEditTitle(post.title);
                            setEditCaption(post.caption);
                          }}
                          className="p-1.5 rounded-full bg-white/90 text-black hover:bg-white"
                          aria-label="Edit post"
                        >
                          <Edit3 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeletePost(post.id)}
                          className="p-1.5 rounded-full bg-white/90 text-red-600 hover:bg-white"
                          aria-label="Delete post"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {editingPostId !== null && (
            <div
              className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4"
              onClick={() => setEditingPostId(null)}
            >
              <div
                className="w-full max-w-md rounded-xl bg-white dark:bg-neutral-900 overflow-hidden"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="px-4 py-3 border-b border-neutral-200 dark:border-neutral-800 flex items-center justify-between">
                  <button type="button" onClick={() => setEditingPostId(null)} className="text-sm">
                    Cancel
                  </button>
                  <p className="text-base font-semibold">Edit info</p>
                  <button
                    type="button"
                    onClick={() => handleSavePostEdit(editingPostId)}
                    className="text-sm font-semibold text-violet-600 dark:text-violet-400"
                  >
                    Done
                  </button>
                </div>
                <div className="p-4 space-y-3">
                  <input
                    type="text"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    placeholder="Title"
                    className="w-full px-3 py-2 text-sm rounded-lg bg-neutral-100 dark:bg-neutral-800 outline-none"
                  />
                  <textarea
                    rows={4}
                    value={editCaption}
                    onChange={(e) => setEditCaption(e.target.value)}
                    placeholder="Write a caption…"
                    className="w-full px-3 py-2 text-sm rounded-lg bg-neutral-100 dark:bg-neutral-800 outline-none resize-none"
                  />
                </div>
              </div>
            </div>
          )}
        </>
      )}

      <div className="mt-6 space-y-8">
      {/* TAB: FOLLOWERS / FOLLOWING / DIRECTORY */}
      {(activeTab === 'followers' || activeTab === 'following' || activeTab === 'directory') && (
        <div className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <h3 className="font-editorial text-2xl font-semibold">
              {activeTab === 'followers'
                ? `Followers of ${profile.displayName}`
                : activeTab === 'following'
                  ? `Accounts ${profile.displayName} Follows`
                  : 'FashionVerse Member & Creator Directory'}
            </h3>
            <div className="relative w-full sm:w-72">
              <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-[#6E6963]" />
              <input
                type="text"
                value={listFilter}
                onChange={(e) => setListFilter(e.target.value)}
                placeholder="Filter by name or @username..."
                className="w-full pl-9 pr-3 py-1.5 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
              />
            </div>
          </div>

          {activeTab === 'followers' &&
            renderUserCardList(
              followersList,
              'No followers yet. Share looks in the editorial feed to connect with enthusiasts.',
            )}
          {activeTab === 'following' &&
            renderUserCardList(
              followingList,
              'Not following anyone yet. Switch to Discover People to follow creators and stylists.',
            )}
          {activeTab === 'directory' &&
            renderUserCardList(directoryList, 'No matching members found.')}
        </div>
      )}

      {/* TAB: WARDROBE & STYLES */}
      {activeTab === 'wardrobe' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-1">
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Fashion Interests</p>
              <p className="text-sm font-medium">
                {profile.fashionInterests.length > 0
                  ? profile.fashionInterests.join(' · ')
                  : 'Not specified yet'}
              </p>
            </div>
            <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-1">
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Favorite Styles</p>
              <p className="text-sm font-medium">
                {profile.favoriteStyles?.length
                  ? profile.favoriteStyles.join(' · ')
                  : 'Editorial Contemporary'}
              </p>
            </div>
            <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-1">
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Preferred Palette</p>
              <p className="text-sm font-medium">
                {profile.preferredColors.length > 0
                  ? profile.preferredColors.join(' · ')
                  : 'Neutral Ivory & Charcoal'}
              </p>
            </div>
            <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-1">
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Favorite Houses</p>
              <p className="text-sm font-medium">
                {profile.favoriteBrands?.length
                  ? profile.favoriteBrands.join(' · ')
                  : 'Independent Indian Ateliers'}
              </p>
            </div>
          </div>

          <div className="space-y-3">
            <h3 className="font-editorial text-2xl font-semibold">Personal Wardrobe Highlights</h3>
            {data.wardrobePreview.length === 0 ? (
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                No wardrobe pieces shared publicly yet.
              </p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
                {data.wardrobePreview.map((item) => (
                  <div
                    key={item.id}
                    className="bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden"
                  >
                    <div className="aspect-[4/3] bg-[#EFEAE2] dark:bg-zinc-900">
                      <MediaImage
                        src={item.imageUrl}
                        alt={item.name}
                        className="w-full h-full object-cover"
                      />
                    </div>
                    <div className="p-3.5 space-y-0.5 text-xs">
                      <p className="text-[#6E6963] dark:text-zinc-400">
                        {item.category} · {item.color}
                      </p>
                      <p className="font-semibold text-sm">{item.name}</p>
                      <p className="text-[#57524C] dark:text-zinc-400">
                        {item.brand} · Worn {item.wearCount}x
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB: SAVED COLLECTIONS & COMMUNITIES */}
      {activeTab === 'saved' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
          <div className="space-y-3">
            <h3 className="font-editorial text-2xl font-semibold flex items-center gap-2">
              <Bookmark className="w-4 h-4 text-violet-700 dark:text-violet-400" />
              Saved Collections ({data.savedCollections.length})
            </h3>
            {data.savedCollections.length === 0 ? (
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                No saved outfit collections yet.
              </p>
            ) : (
              <div className="space-y-2.5">
                {data.savedCollections.map((s) => (
                  <div
                    key={s.id}
                    className="p-3 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex items-center gap-3 text-xs"
                  >
                    <div className="w-12 h-12 rounded overflow-hidden shrink-0 bg-[#EFEAE2]">
                      <MediaImage src={s.imageUrl} alt={s.title} className="w-full h-full object-cover" />
                    </div>
                    <div>
                      <p className="text-violet-700 dark:text-violet-400 font-medium">
                        {s.collectionName} · {s.category}
                      </p>
                      <p className="font-semibold text-sm">{s.title}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-3">
            <h3 className="font-editorial text-2xl font-semibold flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-violet-700 dark:text-violet-400" />
              Joined Communities ({data.joinedCommunities.length})
            </h3>
            {data.joinedCommunities.length === 0 ? (
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                Not a member of any fashion community yet.
              </p>
            ) : (
              <div className="space-y-2.5">
                {data.joinedCommunities.map((c) => (
                  <div
                    key={c.id}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex items-center justify-between text-xs"
                  >
                    <div>
                      <p className="text-[#6E6963] dark:text-zinc-400">{c.category}</p>
                      <p className="font-semibold text-sm">{c.name}</p>
                    </div>
                    <span className="font-mono tabular-nums text-[#6E6963]">
                      {c.membersCount.toLocaleString('en-IN')} members
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB: CREATOR / BRAND / STYLIST SHOWCASE */}
      {activeTab === 'showcase' && (
        <div className="space-y-6">
          {data.creatorProfile && (
            <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-xs uppercase tracking-wider text-violet-700 dark:text-violet-400">
                    Creator Media Kit &amp; Collaborations
                  </p>
                  <h3 className="font-editorial text-2xl font-semibold mt-0.5">
                    {data.creatorProfile.niche}
                  </h3>
                </div>
                <span className="text-xs font-medium capitalize text-emerald-700 dark:text-emerald-400">
                  Availability: {data.creatorProfile.availabilityStatus}
                </span>
              </div>
              <p className="text-sm text-[#57524C] dark:text-zinc-300">
                {data.creatorProfile.mediaKitSummary}
              </p>
              <div className="grid grid-cols-3 gap-4 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs">
                <div>
                  <p className="text-[#6E6963]">Total Reach</p>
                  <p className="font-mono text-base font-semibold tabular-nums">
                    {data.creatorProfile.audienceSize.toLocaleString('en-IN')}
                  </p>
                </div>
                <div>
                  <p className="text-[#6E6963]">Avg Engagement</p>
                  <p className="font-mono text-base font-semibold tabular-nums">
                    {data.creatorProfile.engagementRatePct}%
                  </p>
                </div>
                <div>
                  <p className="text-[#6E6963]">Base Rate / Campaign</p>
                  <p className="font-mono text-base font-semibold tabular-nums">
                    ₹{data.creatorProfile.ratePerPostInr.toLocaleString('en-IN')}
                  </p>
                </div>
              </div>
            </div>
          )}

          {data.brands.map((brand) => (
            <div
              key={brand.id}
              className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2"
            >
              <p className="text-xs text-[#6E6963]">
                Brand House · {brand.category} · {brand.followersCount.toLocaleString('en-IN')} followers
              </p>
              <h3 className="font-editorial text-2xl font-semibold">{brand.name}</h3>
              <p className="text-sm text-[#57524C] dark:text-zinc-300">{brand.description}</p>
            </div>
          ))}

          {data.stylistProfile && (
            <div className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4">
              <div>
                <p className="text-xs text-violet-700 dark:text-violet-400">
                  Stylist Practice · {data.stylistProfile.experienceYears} yrs ·{' '}
                  {data.stylistProfile.ratingAvg}.0/5 ({data.stylistProfile.reviewsCount} reviews)
                </p>
                <h3 className="font-editorial text-2xl font-semibold">
                  {data.stylistProfile.specialty}
                </h3>
                <p className="text-sm text-[#57524C] dark:text-zinc-300 mt-1">
                  {data.stylistProfile.bio}
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2">
                {data.stylistProfile.services.map((srv) => (
                  <div
                    key={srv.id}
                    className="p-3.5 rounded-md border border-[#EFEAE2] dark:border-zinc-800 text-xs"
                  >
                    <p className="font-semibold text-sm">{srv.title}</p>
                    <p className="text-[#6E6963] mt-0.5">
                      {srv.durationMinutes} min · {srv.deliveryMode.replace('_', ' ')} · ₹
                      {srv.priceInr.toLocaleString('en-IN')}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
      </div>
    </div>
  );
}

/** A profile's fashion identity at a glance, plus how closely it matches the viewer's taste. */
function StyleDna({
  profile,
  viewer,
}: {
  profile: { fashionInterests: string[]; favoriteStyles?: string[]; preferredColors: string[]; favoriteBrands?: string[] };
  viewer: UserProfile | null;
}) {
  const styles = [...new Set([...(profile.favoriteStyles ?? []), ...profile.fashionInterests])].slice(0, 5);
  const colors = profile.preferredColors.slice(0, 6);
  const brands = (profile.favoriteBrands ?? []).slice(0, 3);
  if (!styles.length && !colors.length && !brands.length) return null;

  const match = viewer
    ? styleMatch(
        { styles: [...(viewer.favoriteStyles ?? []), ...viewer.fashionInterests], colors: viewer.preferredColors, brands: viewer.favoriteBrands },
        { styles, colors: profile.preferredColors, brands: profile.favoriteBrands },
      )
    : null;

  return (
    <div className="rounded-2xl border border-neutral-200 dark:border-neutral-800 p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-violet-700 dark:text-violet-400">Style DNA</p>
        {match !== null && (
          <span
            className="px-2 py-0.5 rounded-full bg-violet-50 dark:bg-violet-950/60 text-violet-800 dark:text-violet-200 text-xs font-semibold tabular-nums"
            title="How much your styles, colours and favourite brands overlap"
          >
            {match}% style match
          </span>
        )}
      </div>
      {styles.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {styles.map((st) => (
            <span key={st} className="px-2.5 py-0.5 rounded-full bg-neutral-100 dark:bg-neutral-900 text-xs font-medium">
              {st}
            </span>
          ))}
        </div>
      )}
      {(colors.length > 0 || brands.length > 0) && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-neutral-500">
          {colors.length > 0 && (
            <span className="inline-flex items-center gap-1.5">
              <span className="flex -space-x-1">
                {colors.map((c) => (
                  <span
                    key={c}
                    title={c}
                    className="w-4 h-4 rounded-full ring-2 ring-white dark:ring-black"
                    style={{ background: colorSwatch(c) }}
                  />
                ))}
              </span>
              Palette
            </span>
          )}
          {brands.length > 0 && <span>Loves {brands.join(', ')}</span>}
        </div>
      )}
    </div>
  );
}
