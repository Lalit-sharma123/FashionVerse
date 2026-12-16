import { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Award,
  Bookmark,
  CheckCircle2,
  Edit3,
  Lock,
  MapPin,
  MessageSquare,
  Search,
  ShieldAlert,
  Sparkles,
  Trash2,
  UserCheck,
  UserPlus,
  Users,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/firebase.ts';
import type { UserProfile, UserSummaryCard, WardrobeItem } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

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
    <div className="space-y-8">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={onBackToFeed}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to Editorial Feed
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('directory')}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-900"
        >
          <Users className="w-3.5 h-3.5" />
          Browse All Members &amp; Follow
        </button>
      </div>

      {notice && (
        <div className="p-3 text-xs border border-emerald-300 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded-md">
          {notice}
        </div>
      )}

      {/* Profile Header Card (Cover + Avatar + Bio + Followers/Following Stats) */}
      <section className="bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden">
        <div className="h-44 sm:h-56 w-full bg-[#EFEAE2] dark:bg-zinc-900 relative overflow-hidden">
          <MediaImage
            src={profile.coverUrl || '/src/assets/images/look_festive_silk_1797397570962.jpg'}
            alt={`${profile.displayName} cover`}
            className="w-full h-full object-cover object-center opacity-90"
          />
        </div>

        <div className="p-6 sm:p-8 space-y-6">
          <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 -mt-16 sm:-mt-20 relative z-10">
            <div className="flex flex-col sm:flex-row sm:items-end gap-5">
              <div className="w-24 h-24 sm:w-28 sm:h-28 rounded-full overflow-hidden border-4 border-white dark:border-[#141418] bg-[#EFEAE2] dark:bg-zinc-800 shrink-0 shadow-sm">
                <MediaImage
                  src={profile.avatarUrl}
                  alt={profile.displayName}
                  className="w-full h-full object-cover"
                  fallbackLabel={profile.displayName[0]}
                />
              </div>

              <div className="pt-2 sm:pb-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2 text-xs text-[#6E6963] dark:text-zinc-400">
                  <span className="uppercase tracking-wider font-medium text-violet-700 dark:text-violet-400">
                    {profile.role}
                  </span>
                  {profile.isVerified && (
                    <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400 font-medium">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Verified
                    </span>
                  )}
                  {profile.privacyPrivate && (
                    <span className="inline-flex items-center gap-1">
                      <Lock className="w-3 h-3" />
                      Private Account
                    </span>
                  )}
                  {profile.isFollowedBy && !isOwnProfile && <span>· Follows you</span>}
                </div>
                <h1 className="font-editorial text-3xl sm:text-4xl font-semibold">
                  {profile.displayName}
                </h1>
                <p className="text-xs text-[#6E6963] dark:text-zinc-400 flex flex-wrap items-center gap-3">
                  <span>@{profile.username}</span>
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="w-3.5 h-3.5" />
                    {profile.location}
                  </span>
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {isOwnProfile ? (
                <button
                  type="button"
                  onClick={onOpenAccountSettings}
                  className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md"
                >
                  <Edit3 className="w-3.5 h-3.5" />
                  Edit Profile &amp; Privacy
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => handleToggleFollow(profile.id, true)}
                    className={`inline-flex items-center gap-1.5 px-5 py-2 text-xs font-medium rounded-md transition-colors ${
                      profile.isFollowing
                        ? 'border border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                        : 'bg-violet-700 hover:bg-violet-800 text-white'
                    }`}
                  >
                    {profile.isFollowing ? (
                      <>
                        <UserCheck className="w-4 h-4" />
                        Following
                      </>
                    ) : (
                      <>
                        <UserPlus className="w-4 h-4" />
                        Follow
                      </>
                    )}
                  </button>

                  <button
                    type="button"
                    onClick={() => (currentUser ? onMessageUser(profile.id) : onRequireSignIn())}
                    className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                  >
                    <MessageSquare className="w-3.5 h-3.5" />
                    Message
                  </button>

                  <button
                    type="button"
                    onClick={handleToggleBlock}
                    className="inline-flex items-center gap-1 px-3 py-2 text-xs text-[#6E6963] hover:text-red-600 border border-[#E7E2DA] dark:border-zinc-800 rounded-md"
                    title={profile.isBlocked ? 'Unblock user' : 'Block user'}
                  >
                    <ShieldAlert className="w-3.5 h-3.5" />
                    {profile.isBlocked ? 'Unblock' : 'Block'}
                  </button>
                </>
              )}
            </div>
          </div>

          {profile.bio && (
            <p className="text-sm text-[#57524C] dark:text-zinc-300 max-w-3xl leading-relaxed">
              {profile.bio}
            </p>
          )}

          {/* Followers / Following / Posts / Points Interactive Strip */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-4 border-t border-[#EFEAE2] dark:border-zinc-800">
            <button
              type="button"
              onClick={() => setActiveTab('followers')}
              className="text-left p-3 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900 transition-colors"
            >
              <p className="font-mono text-2xl font-semibold tabular-nums">
                {profile.followersCount.toLocaleString('en-IN')}
              </p>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Followers (view list)</p>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('following')}
              className="text-left p-3 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900 transition-colors"
            >
              <p className="font-mono text-2xl font-semibold tabular-nums">
                {profile.followingCount.toLocaleString('en-IN')}
              </p>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Following (view list)</p>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('posts')}
              className="text-left p-3 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900 transition-colors"
            >
              <p className="font-mono text-2xl font-semibold tabular-nums">
                {profile.postsCount.toLocaleString('en-IN')}
              </p>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">Published Outfits</p>
            </button>

            <div className="p-3">
              <p className="font-mono text-2xl font-semibold tabular-nums">
                {profile.points.toLocaleString('en-IN')}
              </p>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                Style Points · {profile.streakDays}d streak
              </p>
            </div>
          </div>

          {/* Fashion Badges & Interests */}
          {profile.badges.length > 0 && (
            <div className="flex flex-wrap items-center gap-3 text-xs text-[#57524C] dark:text-zinc-300">
              <span className="inline-flex items-center gap-1 font-semibold text-violet-700 dark:text-violet-400">
                <Award className="w-3.5 h-3.5" />
                Badges:
              </span>
              {profile.badges.map((b) => (
                <span key={b}>· {b}</span>
              ))}
            </div>
          )}

          {isOwnProfile && personalAnalytics && (
            <div className="pt-4 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-2">
              <p className="text-[11px] uppercase tracking-wider font-semibold text-[#6E6963] dark:text-zinc-400">
                Personal Lookbook Analytics
              </p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                {[
                  { label: 'Total Views', value: personalAnalytics.totalViews },
                  { label: 'Total Likes', value: personalAnalytics.totalLikes },
                  { label: 'Total Saves', value: personalAnalytics.totalSaves },
                  { label: 'Total Comments', value: personalAnalytics.totalComments },
                ].map((metric) => (
                  <div
                    key={metric.label}
                    className="p-3 rounded-md bg-[#FAF8F5] dark:bg-zinc-900 border border-[#EFEAE2] dark:border-zinc-800"
                  >
                    <p className="text-[#6E6963] dark:text-zinc-400">{metric.label}</p>
                    <p className="font-mono text-lg font-semibold tabular-nums mt-0.5">
                      {metric.value.toLocaleString('en-IN')}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Profile Navigation Tabs */}
      <div className="inline-flex flex-wrap items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg">
        {(
          [
            { id: 'posts', label: `Outfit Posts (${data.posts.length})` },
            { id: 'followers', label: `Followers (${profile.followersCount})` },
            { id: 'following', label: `Following (${profile.followingCount})` },
            { id: 'wardrobe', label: 'Wardrobe & Styles' },
            { id: 'saved', label: 'Saved & Communities' },
            ...(hasShowcase ? [{ id: 'showcase' as const, label: 'Portfolio & Rates' }] : []),
            { id: 'directory', label: 'Discover People' },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`px-3.5 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
              activeTab === t.id
                ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                : 'text-[#6E6963] dark:text-zinc-400'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* TAB: OUTFIT POSTS */}
      {activeTab === 'posts' && (
        <>
          {!profile.canViewPrivate ? (
            <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418] space-y-2">
              <Lock className="w-6 h-6 mx-auto text-[#6E6963]" />
              <p className="font-editorial text-2xl font-semibold">This account is private</p>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                Follow @{profile.username} to view their outfit posts, wardrobe highlights, and saved collections.
              </p>
            </div>
          ) : data.posts.length === 0 ? (
            <div className="p-12 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
              <p className="font-editorial text-2xl mb-1">No outfit posts yet</p>
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                Published looks and drafts appear here.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
              {data.posts.map((post) => (
                <article
                  key={post.id}
                  className="bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden flex flex-col"
                >
                  <div className="aspect-[3/4] bg-[#EFEAE2] dark:bg-zinc-900">
                    <MediaImage
                      src={post.imageUrl}
                      alt={post.title}
                      className="w-full h-full object-cover object-top"
                    />
                  </div>
                  <div className="p-5 flex-1 flex flex-col justify-between space-y-3">
                    {editingPostId === post.id ? (
                      <div className="space-y-2">
                        <input
                          type="text"
                          value={editTitle}
                          onChange={(e) => setEditTitle(e.target.value)}
                          className="w-full px-2.5 py-1.5 text-sm border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                        />
                        <textarea
                          rows={2}
                          value={editCaption}
                          onChange={(e) => setEditCaption(e.target.value)}
                          className="w-full px-2.5 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                        />
                        <div className="flex gap-2">
                          <button
                            type="button"
                            onClick={() => handleSavePostEdit(post.id)}
                            className="px-3 py-1 text-xs bg-violet-700 text-white rounded"
                          >
                            Save
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingPostId(null)}
                            className="px-3 py-1 text-xs border border-[#D7D0C5] rounded"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="space-y-1.5">
                        <div className="flex justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                          <span>
                            {post.category}
                            {post.status === 'draft' ? ' · Draft' : ''}
                          </span>
                          <span className="font-mono tabular-nums">
                            {post.likesCount} likes · {post.savesCount} saves
                          </span>
                        </div>
                        <h3 className="font-editorial text-xl font-semibold">{post.title}</h3>
                        <p className="text-xs text-[#57524C] dark:text-zinc-300 line-clamp-2">
                          {post.caption}
                        </p>
                      </div>
                    )}

                    {isOwnProfile && editingPostId !== post.id && (
                      <div className="flex items-center justify-end gap-3 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingPostId(post.id);
                            setEditTitle(post.title);
                            setEditCaption(post.caption);
                          }}
                          className="inline-flex items-center gap-1 text-[#57524C] hover:text-violet-700"
                        >
                          <Edit3 className="w-3.5 h-3.5" />
                          Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeletePost(post.id)}
                          className="inline-flex items-center gap-1 text-[#6E6963] hover:text-red-600"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                          Delete
                        </button>
                      </div>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </>
      )}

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
  );
}
