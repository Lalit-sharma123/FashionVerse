import { useEffect, useState } from 'react';
import {
  BadgeCheck,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Edit3,
  Flag,
  Heart,
  Megaphone,
  MessageCircle,
  MoreHorizontal,
  Plus,
  Repeat2,
  Send,
  ShoppingBag,
  Trash2,
  UserCheck,
  VolumeX,
  X,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/firebase.ts';
import type { FeedPost, Product, UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

interface FeedViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onOpenDiscover: () => void;
  onOpenAiStylist: () => void;
  onSelectUsername: (username: string) => void;
  /** Incremented by the app shell's "Create" button to open the composer. */
  composeRequest?: number;
}

interface FeedCommentItem {
  id: number;
  content: string;
  parentId?: number | null;
  authorDisplayName: string;
  authorUsername: string;
  createdAt: string;
}

interface RecommendedCreator {
  id: number;
  username: string;
  displayName: string;
  avatarUrl: string;
  role: string;
  isVerified: boolean;
  location: string;
  followersCount: number;
  isFollowing: boolean;
}

const CATEGORIES = ['All', 'Streetwear', 'Minimalist', 'Ethnic Couture', 'Tailoring', 'Sustainable'];

/** 1234 -> "1,234", 15300 -> "15.3K", 2100000 -> "2.1M" */
function compact(n: number | undefined): string {
  const v = n ?? 0;
  if (v < 10_000) return v.toLocaleString('en-IN');
  if (v < 1_000_000) return `${(v / 1000).toFixed(v < 100_000 ? 1 : 0).replace(/\.0$/, '')}K`;
  return `${(v / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`;
}

/** Short relative time: "now", "5m", "3h", "2d", "4w", or a date for older posts. */
function timeAgo(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '';
  const s = Math.max(0, (Date.now() - then) / 1000);
  if (s < 60) return 'now';
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86_400) return `${Math.floor(s / 3600)}h`;
  if (s < 604_800) return `${Math.floor(s / 86_400)}d`;
  if (s < 2_419_200) return `${Math.floor(s / 604_800)}w`;
  return new Date(then).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

/** Carousel position dots shown between the action icons. */
function dotsFor(count: number, active: number, video?: string) {
  if (video || count < 2) return null;
  return (
    <div className="flex items-center gap-1" aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <span
          key={i}
          className={`w-1.5 h-1.5 rounded-full ${i === active ? 'bg-violet-600' : 'bg-neutral-300 dark:bg-neutral-700'}`}
        />
      ))}
    </div>
  );
}

const PRESET_LOOK_IMAGES = [
  { label: 'Heritage Silk Drape', url: '/src/assets/images/look_festive_silk_1797397570962.jpg' },
  { label: 'Bandra Street Tailoring', url: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg' },
  { label: 'Monochrome Studio Edit', url: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg' },
];

export function FeedView({
  currentUser,
  onRequireSignIn,
  onOpenDiscover,
  onOpenAiStylist,
  onSelectUsername,
  composeRequest = 0,
}: FeedViewProps) {
  const [menuPostId, setMenuPostId] = useState<number | null>(null);
  const [heartBurst, setHeartBurst] = useState<number | null>(null);
  const [expandedCaptions, setExpandedCaptions] = useState<Record<number, boolean>>({});
  const [tab, setTab] = useState<'for-you' | 'following' | 'trending' | 'latest' | 'drafts'>('for-you');
  const [category, setCategory] = useState('All');
  const [activeHashtag, setActiveHashtag] = useState('');
  const [posts, setPosts] = useState<FeedPost[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [trendingHashtags, setTrendingHashtags] = useState<Array<{ tag: string; count: number }>>([]);
  const [recommendedCreators, setRecommendedCreators] = useState<RecommendedCreator[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [announcement, setAnnouncement] = useState('');
  const [carouselIdx, setCarouselIdx] = useState<Record<number, number>>({});

  // Composer modal
  const [composerOpen, setComposerOpen] = useState(false);
  useEffect(() => {
    if (composeRequest > 0 && currentUser) setComposerOpen(true);
  }, [composeRequest]); // eslint-disable-line react-hooks/exhaustive-deps
  const [newTitle, setNewTitle] = useState('');
  const [newCaption, setNewCaption] = useState('');
  const [newCategory, setNewCategory] = useState('Streetwear');
  const [newImageUrl, setNewImageUrl] = useState(PRESET_LOOK_IMAGES[0].url);
  const [newGalleryUrls, setNewGalleryUrls] = useState('');
  const [newVideoUrl, setNewVideoUrl] = useState('');
  const [newHashtags, setNewHashtags] = useState('#EditorialEdit, #FashionVerse');
  const [newMentions, setNewMentions] = useState('');
  const [newLocation, setNewLocation] = useState('');
  const [newVisibility, setNewVisibility] = useState<'public' | 'private'>('public');
  const [newStatus, setNewStatus] = useState<'published' | 'draft' | 'scheduled'>('published');
  const [newScheduledAt, setNewScheduledAt] = useState('');
  const [selectedProductIds, setSelectedProductIds] = useState<number[]>([]);
  const [isSponsored, setIsSponsored] = useState(false);
  const [sponsorBrandName, setSponsorBrandName] = useState('');
  const [submittingPost, setSubmittingPost] = useState(false);

  // Collection bookmark modal
  const [bookmarkTargetPost, setBookmarkTargetPost] = useState<FeedPost | null>(null);
  const [bookmarkCollectionInput, setBookmarkCollectionInput] = useState('Saved Looks');

  // Edit post modal
  const [editingPost, setEditingPost] = useState<FeedPost | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editCaption, setEditCaption] = useState('');
  const [editCategory, setEditCategory] = useState('Streetwear');
  const [editHashtags, setEditHashtags] = useState('');
  const [editStatus, setEditStatus] = useState<'published' | 'draft'>('published');
  const [savingEdit, setSavingEdit] = useState(false);

  // Comments drawer
  const [activeCommentPost, setActiveCommentPost] = useState<FeedPost | null>(null);
  const [comments, setComments] = useState<FeedCommentItem[]>([]);
  const [commentText, setCommentText] = useState('');
  const [replyToComment, setReplyToComment] = useState<FeedCommentItem | null>(null);

  // Report modal
  const [reportPost, setReportPost] = useState<FeedPost | null>(null);
  const [reportCommentTarget, setReportCommentTarget] = useState<FeedCommentItem | null>(null);
  const [reportReason, setReportReason] = useState('');

  const loadFeed = async (append = false) => {
    if (append) {
      setLoadingMore(true);
    } else {
      setLoading(true);
    }
    setError('');
    try {
      const offset = append ? posts.length : 0;
      const qs = new URLSearchParams({
        tab: tab === 'drafts' && !currentUser ? 'for-you' : tab,
        category,
        limit: '10',
        offset: String(offset),
      });
      if (activeHashtag) qs.set('hashtag', activeHashtag.replace(/^#/, ''));

      const [feedRes, prodRes] = await Promise.all([
        optionalAuthFetch(`/api/v1/feed?${qs.toString()}`),
        optionalAuthFetch('/api/v1/products'),
      ]);
      const feedData = await feedRes.json();
      const prodData = await prodRes.json();
      if (!feedRes.ok) throw new Error(feedData.error || 'Failed to load feed.');
      setPosts((prev) => (append ? [...prev, ...(feedData.posts || [])] : feedData.posts || []));
      setHasMore(Boolean(feedData.hasMore));
      setTrendingHashtags(feedData.trendingHashtags || []);
      setRecommendedCreators(feedData.recommendedCreators || []);
      setAnnouncement(feedData.announcement || '');
      setProducts(prodData.products || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load fashion feed.');
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  };

  useEffect(() => {
    if (tab === 'drafts' && !currentUser) {
      setTab('for-you');
      return;
    }
    void loadFeed(false);
  }, [tab, category, activeHashtag, currentUser?.id]);

  const handleLike = async (postId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    try {
      const res = await authFetch(`/api/v1/posts/${postId}/like`, { method: 'POST' });
      const data = await res.json();
      if (res.ok) {
        setPosts((prev) =>
          prev.map((p) =>
            p.id === postId ? { ...p, isLiked: data.liked, likesCount: data.likesCount } : p,
          ),
        );
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleReact = async (postId: number, emoji: string) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    try {
      const res = await authFetch(`/api/v1/posts/${postId}/react`, {
        method: 'POST',
        body: JSON.stringify({ emoji }),
      });
      const data = await res.json();
      if (res.ok) {
        setPosts((prev) =>
          prev.map((p) =>
            p.id === postId
              ? { ...p, myReaction: data.myReaction, reactionsSummary: data.reactionsSummary }
              : p,
          ),
        );
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleBookmark = async (post: FeedPost, chosenCollection?: string) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    if (!post.isBookmarked && !chosenCollection) {
      setBookmarkTargetPost(post);
      setBookmarkCollectionInput('Saved Looks');
      return;
    }
    try {
      const res = await authFetch(`/api/v1/posts/${post.id}/bookmark`, {
        method: 'POST',
        body: JSON.stringify({ collectionName: chosenCollection || 'Saved Looks' }),
      });
      const data = await res.json();
      if (res.ok) {
        setPosts((prev) =>
          prev.map((p) =>
            p.id === post.id ? { ...p, isBookmarked: data.bookmarked, savesCount: data.savesCount } : p,
          ),
        );
        setBookmarkTargetPost(null);
        setNotice(
          data.bookmarked
            ? `Saved look to "${data.collectionName || 'Saved Looks'}" collection.`
            : 'Removed from saved looks.',
        );
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleSharePost = async (post: FeedPost, repost: boolean) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    try {
      const res = await authFetch(`/api/v1/posts/${post.id}/share`, {
        method: 'POST',
        body: JSON.stringify({ repost }),
      });
      const data = await res.json();
      if (res.ok) {
        setPosts((prev) =>
          prev.map((p) =>
            p.id === post.id ? { ...p, sharesCount: data.sharesCount ?? (p.sharesCount || 0) + 1 } : p,
          ),
        );
        setNotice(
          repost
            ? `Reposted "${post.title}" to your followers.`
            : `Recorded share for "${post.title}".`,
        );
        if (repost) {
          await loadFeed();
        }
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleFollow = async (targetUserId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    try {
      const res = await authFetch(`/api/v1/users/${targetUserId}/follow`, { method: 'POST' });
      const data = await res.json();
      if (res.ok) {
        setPosts((prev) =>
          prev.map((p) =>
            p.authorId === targetUserId ? { ...p, isFollowingAuthor: data.following } : p,
          ),
        );
        setRecommendedCreators((prev) =>
          prev.map((c) =>
            c.id === targetUserId
              ? {
                  ...c,
                  isFollowing: data.following,
                  followersCount: data.targetFollowersCount ?? c.followersCount,
                }
              : c,
          ),
        );
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleMuteAuthor = async (authorId: number, authorName: string) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    try {
      const res = await authFetch(`/api/v1/users/${authorId}/mute`, { method: 'POST' });
      const data = await res.json();
      if (res.ok && data.muted) {
        setPosts((prev) => prev.filter((p) => p.authorId !== authorId));
        setRecommendedCreators((prev) => prev.filter((c) => c.id !== authorId));
        setNotice(`Muted ${authorName}. You can manage muted accounts in Account → Privacy & Safety.`);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const openEditModal = (post: FeedPost) => {
    setEditingPost(post);
    setEditTitle(post.title);
    setEditCaption(post.caption);
    setEditCategory(post.category);
    setEditHashtags((post.hashtags || []).join(', '));
    setEditStatus(post.status === 'draft' ? 'draft' : 'published');
  };

  const handleSaveEditPost = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingPost) return;
    setSavingEdit(true);
    try {
      const hashtags = editHashtags
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .map((s) => (s.startsWith('#') ? s : `#${s}`));
      const res = await authFetch(`/api/v1/posts/${editingPost.id}`, {
        method: 'PUT',
        body: JSON.stringify({
          title: editTitle,
          caption: editCaption,
          category: editCategory,
          hashtags,
          status: editStatus,
        }),
      });
      if (res.ok) {
        setEditingPost(null);
        setNotice('Look updated.');
        await loadFeed();
      }
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDeletePost = async (postId: number) => {
    const res = await authFetch(`/api/v1/posts/${postId}`, { method: 'DELETE' });
    if (res.ok) {
      setPosts((prev) => prev.filter((p) => p.id !== postId));
      setNotice('Look removed from feed.');
    }
  };

  const openComments = async (post: FeedPost) => {
    setActiveCommentPost(post);
    setReplyToComment(null);
    const res = await fetch(`/api/v1/posts/${post.id}/comments`);
    const data = await res.json();
    setComments(data.comments || []);
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    if (!activeCommentPost || !commentText.trim()) return;
    const res = await authFetch(`/api/v1/posts/${activeCommentPost.id}/comments`, {
      method: 'POST',
      body: JSON.stringify({
        content: commentText,
        parentId: replyToComment ? replyToComment.id : null,
      }),
    });
    const data = await res.json();
    if (res.ok && data.comment) {
      setComments((prev) => [data.comment, ...prev]);
      setCommentText('');
      setReplyToComment(null);
      setPosts((prev) =>
        prev.map((p) =>
          p.id === activeCommentPost.id ? { ...p, commentsCount: p.commentsCount + 1 } : p,
        ),
      );
    }
  };

  const handleCreatePost = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setSubmittingPost(true);
    try {
      const hashtags = newHashtags
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
        .map((s) => (s.startsWith('#') ? s : `#${s}`));

      const mediaUrls = newGalleryUrls
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);

      const taggedCreatorUsernames = newMentions
        .split(',')
        .map((s) => s.trim().replace(/^@/, ''))
        .filter(Boolean);

      const res = await authFetch('/api/v1/posts', {
        method: 'POST',
        body: JSON.stringify({
          title: newTitle,
          caption: newCaption,
          category: newCategory,
          imageUrl: newImageUrl,
          mediaUrls,
          videoUrl: newVideoUrl.trim(),
          hashtags,
          taggedCreatorUsernames,
          taggedProductIds: selectedProductIds,
          isSponsored,
          sponsorBrandName,
          location: newLocation || currentUser.location,
          visibility: newVisibility,
          scheduledAt: newStatus === 'scheduled' && newScheduledAt ? newScheduledAt : null,
          status: newStatus,
        }),
      });
      if (!res.ok) {
        const d = await res.json();
        throw new Error(d.error || 'Could not publish look.');
      }
      setComposerOpen(false);
      setNewTitle('');
      setNewCaption('');
      setNewGalleryUrls('');
      setNewVideoUrl('');
      setNewMentions('');
      setNewLocation('');
      setNewScheduledAt('');
      setSelectedProductIds([]);
      setNotice(
        newStatus === 'draft'
          ? 'Saved look as draft.'
          : newStatus === 'scheduled'
          ? 'Look scheduled for upcoming publication.'
          : 'Look published to feed (+25 style points).',
      );
      if (newStatus === 'draft' || newStatus === 'scheduled') {
        setTab('drafts');
      } else {
        await loadFeed(false);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to publish post.');
    } finally {
      setSubmittingPost(false);
    }
  };

  const handleTrackProductClick = async (product: Product) => {
    try {
      await fetch(`/api/v1/products/${product.id}/click`, { method: 'POST' });
    } catch {
      // ignore non-blocking click tracking error
    }
    onOpenDiscover();
  };

  const handleSubmitReport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser || !reportReason.trim()) return;
    if (!reportPost && !reportCommentTarget) return;
    await authFetch('/api/v1/reports', {
      method: 'POST',
      body: JSON.stringify({
        targetType: reportCommentTarget ? 'comment' : 'post',
        targetId: reportCommentTarget ? reportCommentTarget.id : reportPost!.id,
        reason: reportReason,
      }),
    });
    setReportPost(null);
    setReportCommentTarget(null);
    setReportReason('');
    setNotice('Report submitted to moderation staff.');
  };

  // Organize comments into top-level and nested replies
  const topLevelComments = comments.filter((c) => !c.parentId);
  const repliesByParent = new Map<number, FeedCommentItem[]>();
  for (const c of comments) {
    if (c.parentId) {
      const list = repliesByParent.get(c.parentId) || [];
      list.push(c);
      repliesByParent.set(c.parentId, list);
    }
  }

  return (
    <div>
    <div className="flex justify-center gap-16">
      {/* Main column */}
      <div className="w-full max-w-[630px] min-w-0">
        {/* Stories row: creators to discover */}
        <div className="flex gap-4 overflow-x-auto px-4 sm:px-0 pb-4 mb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {currentUser && (
            <button
              type="button"
              onClick={() => setComposerOpen(true)}
              className="flex flex-col items-center gap-1.5 w-[72px] shrink-0"
            >
              <span className="relative w-[66px] h-[66px] rounded-full p-[3px]">
                <span className="block w-full h-full rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800">
                  <MediaImage
                    src={currentUser.avatarUrl}
                    alt={currentUser.displayName}
                    className="w-full h-full object-cover"
                    fallbackLabel={currentUser.displayName[0]}
                  />
                </span>
                <span className="absolute bottom-0.5 right-0.5 w-5 h-5 rounded-full bg-violet-600 text-white flex items-center justify-center ring-2 ring-white dark:ring-black">
                  <Plus className="w-3.5 h-3.5" strokeWidth={3} />
                </span>
              </span>
              <span className="text-xs text-neutral-500 truncate w-full text-center">Your look</span>
            </button>
          )}
          {recommendedCreators.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => onSelectUsername(c.username)}
              className="flex flex-col items-center gap-1.5 w-[72px] shrink-0"
            >
              <span
                className={`w-[66px] h-[66px] rounded-full p-[2.5px] ${
                  c.isFollowing
                    ? 'bg-neutral-300 dark:bg-neutral-700'
                    : 'bg-gradient-to-tr from-amber-400 via-rose-500 to-violet-600'
                }`}
              >
                <span className="block w-full h-full rounded-full p-[2.5px] bg-white dark:bg-black">
                  <span className="block w-full h-full rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800">
                    <MediaImage
                      src={c.avatarUrl}
                      alt={c.displayName}
                      className="w-full h-full object-cover"
                      fallbackLabel={c.displayName[0]}
                    />
                  </span>
                </span>
              </span>
              <span className="text-xs truncate w-full text-center">{c.username}</span>
            </button>
          ))}
        </div>

        {/* Feed tabs + filters */}
        <div className="px-4 sm:px-0 mb-4 space-y-3">
          <div className="flex items-center gap-6 border-b border-neutral-200 dark:border-neutral-800">
            {(
              [
                { id: 'for-you', label: 'For you' },
                { id: 'following', label: 'Following' },
                { id: 'trending', label: 'Trending' },
                { id: 'latest', label: 'Latest' },
                ...(currentUser ? [{ id: 'drafts', label: 'Drafts' }] : []),
              ] as Array<{ id: typeof tab; label: string }>
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`-mb-px py-2.5 text-sm border-b-2 transition-colors whitespace-nowrap ${
                  tab === t.id
                    ? 'border-neutral-900 dark:border-white font-semibold'
                    : 'border-transparent text-neutral-500 hover:text-neutral-900 dark:hover:text-white'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
          <div className="flex gap-2 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategory(cat)}
                className={`px-3.5 py-1.5 text-[13px] font-medium rounded-lg whitespace-nowrap transition-colors ${
                  category === cat
                    ? 'bg-neutral-900 text-white dark:bg-white dark:text-black'
                    : 'bg-neutral-100 dark:bg-neutral-900 hover:bg-neutral-200 dark:hover:bg-neutral-800'
                }`}
              >
                {cat}
              </button>
            ))}
            {activeHashtag && (
              <button
                type="button"
                onClick={() => setActiveHashtag('')}
                className="inline-flex items-center gap-1 px-3.5 py-1.5 text-[13px] font-medium rounded-lg bg-violet-600 text-white whitespace-nowrap"
              >
                {activeHashtag}
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>

        {announcement && (
          <div className="mx-4 sm:mx-0 mb-4 flex items-center justify-between gap-3 px-4 py-3 rounded-xl bg-violet-50 dark:bg-violet-950/40 text-[13px] text-violet-900 dark:text-violet-200">
            <span className="flex items-center gap-2">
              <Megaphone className="w-4 h-4 shrink-0" />
              {announcement}
            </span>
            <button type="button" onClick={() => setAnnouncement('')} aria-label="Dismiss announcement">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}
        {notice && (
          <div className="mx-4 sm:mx-0 mb-4 flex items-center justify-between gap-3 px-4 py-3 rounded-xl bg-neutral-100 dark:bg-neutral-900 text-[13px]">
            <span>{notice}</span>
            <button type="button" onClick={() => setNotice('')} aria-label="Dismiss">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}
        {error && (
          <div className="mx-4 sm:mx-0 mb-4 px-4 py-3 rounded-xl bg-red-50 dark:bg-red-950/40 text-[13px] text-red-700 dark:text-red-300">
            {error}
          </div>
        )}

        {/* Posts */}
        <div className="mx-auto max-w-[470px]">
          {loading ? (
            <div className="space-y-8">
              {[1, 2].map((idx) => (
                <div key={idx} className="animate-pulse">
                  <div className="flex items-center gap-3 px-4 sm:px-0 pb-3">
                    <div className="w-8 h-8 rounded-full bg-neutral-200 dark:bg-neutral-800" />
                    <div className="h-3 w-32 rounded bg-neutral-200 dark:bg-neutral-800" />
                  </div>
                  <div className="aspect-[4/5] sm:rounded-md bg-neutral-200 dark:bg-neutral-900" />
                </div>
              ))}
            </div>
          ) : posts.length === 0 ? (
            <div className="py-20 px-6 text-center">
              <div className="mx-auto mb-4 w-16 h-16 rounded-full border-2 border-neutral-900 dark:border-white flex items-center justify-center">
                <Plus className="w-8 h-8" strokeWidth={1.5} />
              </div>
              <p className="text-xl font-bold mb-1">No posts yet</p>
              <p className="text-sm text-neutral-500 mb-5">Follow creators, change the filters, or share your first look.</p>
              <button
                type="button"
                onClick={() => {
                  setTab('for-you');
                  setCategory('All');
                  setActiveHashtag('');
                }}
                className="text-sm font-semibold text-violet-600 hover:text-violet-800 dark:text-violet-400"
              >
                Reset filters
              </button>
            </div>
          ) : (
            posts.map((post) => {
              const isOwner = currentUser?.id === post.authorId;
              const slides = [post.imageUrl, ...(post.mediaUrls || [])].filter(Boolean);
              const activeSlide = Math.min(carouselIdx[post.id] || 0, Math.max(0, slides.length - 1));
              const reactionTotal = Object.values(post.reactionsSummary || {}).reduce((a, b) => a + b, 0);
              return (
                <article key={post.id} className="pb-5 mb-5 border-b border-neutral-200 dark:border-neutral-800">
                  {/* Header */}
                  <div className="flex items-center gap-3 px-4 sm:px-0 pb-3">
                    <button
                      type="button"
                      onClick={() => onSelectUsername(post.authorUsername)}
                      className="w-8 h-8 rounded-full p-[1.5px] bg-gradient-to-tr from-amber-400 via-rose-500 to-violet-600 shrink-0"
                      aria-label={`Open ${post.authorUsername}'s profile`}
                    >
                      <span className="block w-full h-full rounded-full p-[1.5px] bg-white dark:bg-black">
                        <span className="block w-full h-full rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800">
                          <MediaImage
                            src={post.authorAvatarUrl}
                            alt={post.authorDisplayName}
                            className="w-full h-full object-cover"
                            fallbackLabel={post.authorDisplayName[0]}
                          />
                        </span>
                      </span>
                    </button>
                    <div className="min-w-0 flex-1 leading-tight">
                      <div className="flex items-center gap-1 text-sm">
                        <button
                          type="button"
                          onClick={() => onSelectUsername(post.authorUsername)}
                          className="font-semibold truncate hover:opacity-60"
                        >
                          {post.authorUsername}
                        </button>
                        {post.authorVerified && <BadgeCheck className="w-4 h-4 text-white fill-sky-500 shrink-0" />}
                        <span className="text-neutral-500 shrink-0">• {timeAgo(post.createdAt)}</span>
                        {!isOwner && !post.isFollowingAuthor && (
                          <>
                            <span className="text-neutral-500">•</span>
                            <button
                              type="button"
                              onClick={() => handleFollow(post.authorId)}
                              className="font-semibold text-violet-600 hover:text-violet-800 dark:text-violet-400 shrink-0"
                            >
                              Follow
                            </button>
                          </>
                        )}
                      </div>
                      <p className="text-xs text-neutral-500 truncate">
                        {post.isSponsored && post.sponsorBrandName
                          ? `Paid partnership with ${post.sponsorBrandName}`
                          : post.location || post.category}
                        {post.visibility === 'private' ? ' · Followers only' : ''}
                      </p>
                    </div>
                    <div className="relative shrink-0">
                      <button
                        type="button"
                        onClick={() => setMenuPostId(menuPostId === post.id ? null : post.id)}
                        className="p-1 hover:opacity-60"
                        aria-label="More options"
                      >
                        <MoreHorizontal className="w-5 h-5" />
                      </button>
                      {menuPostId === post.id && (
                        <div className="absolute right-0 top-8 z-20 w-56 overflow-hidden rounded-xl border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-neutral-900 shadow-xl text-sm">
                          {isOwner ? (
                            <>
                              <button
                                type="button"
                                onClick={() => {
                                  setMenuPostId(null);
                                  openEditModal(post);
                                }}
                                className="w-full flex items-center gap-3 px-4 py-3 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                              >
                                <Edit3 className="w-4 h-4" /> Edit
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setMenuPostId(null);
                                  void handleDeletePost(post.id);
                                }}
                                className="w-full flex items-center gap-3 px-4 py-3 font-semibold text-red-600 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                              >
                                <Trash2 className="w-4 h-4" /> Delete
                              </button>
                            </>
                          ) : (
                            <>
                              {post.isFollowingAuthor && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setMenuPostId(null);
                                    void handleFollow(post.authorId);
                                  }}
                                  className="w-full flex items-center gap-3 px-4 py-3 font-semibold text-red-600 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                                >
                                  <UserCheck className="w-4 h-4" /> Unfollow
                                </button>
                              )}
                              {currentUser && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setMenuPostId(null);
                                    void handleMuteAuthor(post.authorId, post.authorDisplayName);
                                  }}
                                  className="w-full flex items-center gap-3 px-4 py-3 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                                >
                                  <VolumeX className="w-4 h-4" /> Mute
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => {
                                  setMenuPostId(null);
                                  if (!currentUser) return onRequireSignIn();
                                  setReportCommentTarget(null);
                                  setReportPost(post);
                                }}
                                className="w-full flex items-center gap-3 px-4 py-3 font-semibold text-red-600 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                              >
                                <Flag className="w-4 h-4" /> Report
                              </button>
                            </>
                          )}
                          <button
                            type="button"
                            onClick={() => {
                              setMenuPostId(null);
                              void handleSharePost(post, true);
                            }}
                            className="w-full flex items-center gap-3 px-4 py-3 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                          >
                            <Repeat2 className="w-4 h-4" /> Repost to followers
                          </button>
                          <button
                            type="button"
                            onClick={() => setMenuPostId(null)}
                            className="w-full px-4 py-3 border-t border-neutral-200 dark:border-neutral-800 hover:bg-neutral-100 dark:hover:bg-neutral-800"
                          >
                            Cancel
                          </button>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Media */}
                  <div
                    className="relative aspect-[4/5] w-full overflow-hidden bg-neutral-100 dark:bg-neutral-900 sm:rounded-md sm:border border-neutral-200 dark:border-neutral-800 select-none"
                    onDoubleClick={() => {
                      if (!post.isLiked) void handleLike(post.id);
                      setHeartBurst(post.id);
                      window.setTimeout(() => setHeartBurst((id) => (id === post.id ? null : id)), 800);
                    }}
                  >
                    {post.videoUrl ? (
                      <video
                        src={post.videoUrl}
                        poster={post.imageUrl}
                        controls
                        playsInline
                        className="w-full h-full object-cover"
                      />
                    ) : (
                      <MediaImage
                        src={slides[activeSlide] || post.imageUrl}
                        alt={post.title}
                        className="w-full h-full object-cover"
                      />
                    )}
                    {heartBurst === post.id && (
                      <Heart className="absolute inset-0 m-auto w-24 h-24 text-white fill-white drop-shadow-lg animate-ping pointer-events-none" />
                    )}
                    {(post.status === 'draft' || post.status === 'scheduled') && (
                      <span className="absolute top-3 left-3 px-2.5 py-1 text-xs font-semibold rounded-full bg-black/70 text-white capitalize">
                        {post.status}
                      </span>
                    )}
                    {!post.videoUrl && slides.length > 1 && (
                      <>
                        <span className="absolute top-3 right-3 px-2 py-0.5 text-xs font-medium rounded-full bg-black/60 text-white">
                          {activeSlide + 1}/{slides.length}
                        </span>
                        {activeSlide > 0 && (
                          <button
                            type="button"
                            onClick={() => setCarouselIdx((prev) => ({ ...prev, [post.id]: activeSlide - 1 }))}
                            className="absolute left-2 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-white/85 text-black flex items-center justify-center shadow"
                            aria-label="Previous photo"
                          >
                            <ChevronLeft className="w-4 h-4" />
                          </button>
                        )}
                        {activeSlide < slides.length - 1 && (
                          <button
                            type="button"
                            onClick={() => setCarouselIdx((prev) => ({ ...prev, [post.id]: activeSlide + 1 }))}
                            className="absolute right-2 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-white/85 text-black flex items-center justify-center shadow"
                            aria-label="Next photo"
                          >
                            <ChevronRight className="w-4 h-4" />
                          </button>
                        )}
                      </>
                    )}
                    {post.taggedProducts && post.taggedProducts.length > 0 && (
                      <span className="absolute bottom-3 left-3 w-7 h-7 rounded-full bg-black/70 text-white flex items-center justify-center">
                        <ShoppingBag className="w-3.5 h-3.5" />
                      </span>
                    )}
                  </div>

                  {/* Actions */}
                  <div className="px-4 sm:px-0 pt-3">
                    <div className="flex items-center">
                      <div className="flex items-center gap-4 flex-1">
                        <button
                          type="button"
                          onClick={() => handleLike(post.id)}
                          className="hover:opacity-60 transition-transform active:scale-90"
                          aria-label={post.isLiked ? 'Unlike' : 'Like'}
                        >
                          <Heart className={`w-6 h-6 ${post.isLiked ? 'text-rose-500 fill-rose-500' : ''}`} strokeWidth={1.8} />
                        </button>
                        <button type="button" onClick={() => openComments(post)} className="hover:opacity-60" aria-label="Comment">
                          <MessageCircle className="w-6 h-6 -scale-x-100" strokeWidth={1.8} />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSharePost(post, false)}
                          className="hover:opacity-60"
                          aria-label="Share"
                        >
                          <Send className="w-6 h-6" strokeWidth={1.8} />
                        </button>
                      </div>
                      {dotsFor(slides.length, activeSlide, post.videoUrl)}
                      <div className="flex-1 flex justify-end">
                        <button
                          type="button"
                          onClick={() => handleBookmark(post)}
                          className="hover:opacity-60"
                          aria-label={post.isBookmarked ? 'Remove from saved' : 'Save'}
                        >
                          <Bookmark className={`w-6 h-6 ${post.isBookmarked ? 'fill-current' : ''}`} strokeWidth={1.8} />
                        </button>
                      </div>
                    </div>

                    <p className="mt-2.5 text-sm font-semibold tabular-nums">
                      {compact(post.likesCount)} {post.likesCount === 1 ? 'like' : 'likes'}
                    </p>

                    {/* Caption */}
                    <div className="mt-1 text-sm leading-snug">
                      <button
                        type="button"
                        onClick={() => onSelectUsername(post.authorUsername)}
                        className="font-semibold mr-1.5 hover:opacity-60"
                      >
                        {post.authorUsername}
                      </button>
                      {post.title && <span className="font-medium">{post.title}</span>}
                      {post.title && post.caption ? ' — ' : ''}
                      <span className={expandedCaptions[post.id] ? '' : 'line-clamp-2 inline'}>{post.caption}</span>
                      {!expandedCaptions[post.id] && post.caption.length > 110 && (
                        <button
                          type="button"
                          onClick={() => setExpandedCaptions((prev) => ({ ...prev, [post.id]: true }))}
                          className="ml-1 text-neutral-500"
                        >
                          more
                        </button>
                      )}
                      {(post.hashtags?.length > 0 || (post.taggedCreatorUsernames?.length ?? 0) > 0) && (
                        <span className="block mt-0.5">
                          {post.taggedCreatorUsernames?.map((handle) => (
                            <button
                              key={handle}
                              type="button"
                              onClick={() => onSelectUsername(handle)}
                              className="mr-1.5 text-sky-800 dark:text-sky-300 hover:underline"
                            >
                              @{handle}
                            </button>
                          ))}
                          {post.hashtags?.map((tag) => (
                            <button
                              key={tag}
                              type="button"
                              onClick={() => setActiveHashtag(tag)}
                              className="mr-1.5 text-sky-800 dark:text-sky-300 hover:underline"
                            >
                              {tag}
                            </button>
                          ))}
                        </span>
                      )}
                    </div>

                    {/* Shop the look */}
                    {post.taggedProducts && post.taggedProducts.length > 0 && (
                      <div className="mt-3 flex gap-2 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                        {post.taggedProducts.map((prod) => (
                          <button
                            key={prod.id}
                            type="button"
                            onClick={() => handleTrackProductClick(prod)}
                            className="flex items-center gap-2 shrink-0 max-w-[220px] pl-1 pr-3 py-1 rounded-lg border border-neutral-200 dark:border-neutral-800 hover:bg-neutral-50 dark:hover:bg-neutral-900"
                          >
                            <span className="w-9 h-9 rounded-md overflow-hidden bg-neutral-100 dark:bg-neutral-800 shrink-0">
                              <MediaImage src={prod.imageUrl} alt={prod.name} className="w-full h-full object-cover" />
                            </span>
                            <span className="min-w-0 text-left">
                              <span className="block text-xs font-semibold truncate">{prod.name}</span>
                              <span className="block text-xs text-neutral-500 tabular-nums">
                                ₹{prod.priceInr.toLocaleString('en-IN')}
                              </span>
                            </span>
                          </button>
                        ))}
                      </div>
                    )}

                    {/* Reactions */}
                    <div className="mt-2 flex items-center gap-1">
                      {['🔥', '✨', '💜', '👏'].map((emoji) => {
                        const count = post.reactionsSummary?.[emoji] || 0;
                        const active = post.myReaction === emoji;
                        return (
                          <button
                            key={emoji}
                            type="button"
                            onClick={() => handleReact(post.id, emoji)}
                            className={`px-2 py-0.5 rounded-full text-xs transition-colors ${
                              active
                                ? 'bg-violet-100 dark:bg-violet-950/60 font-semibold'
                                : 'hover:bg-neutral-100 dark:hover:bg-neutral-900'
                            }`}
                            aria-label={`React ${emoji}`}
                          >
                            {emoji}
                            {count > 0 && <span className="ml-0.5 tabular-nums text-neutral-500">{count}</span>}
                          </button>
                        );
                      })}
                      {reactionTotal > 0 && <span className="text-xs text-neutral-500 ml-1">{reactionTotal} reactions</span>}
                    </div>

                    {post.commentsCount > 0 ? (
                      <button
                        type="button"
                        onClick={() => openComments(post)}
                        className="mt-1 block text-sm text-neutral-500"
                      >
                        View all {compact(post.commentsCount)} comments
                      </button>
                    ) : (
                      <button type="button" onClick={() => openComments(post)} className="mt-1 block text-sm text-neutral-500">
                        Add a comment…
                      </button>
                    )}
                    <p className="mt-1 text-[11px] uppercase tracking-wide text-neutral-400 tabular-nums">
                      {compact(post.impressionsCount)} views
                    </p>
                  </div>
                </article>
              );
            })
          )}

          {hasMore && !loading && (
            <div className="py-6 text-center">
              <button
                type="button"
                disabled={loadingMore}
                onClick={() => loadFeed(true)}
                className="text-sm font-semibold text-violet-600 hover:text-violet-800 dark:text-violet-400 disabled:opacity-50"
              >
                {loadingMore ? 'Loading…' : 'Load more posts'}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Right column: account + suggestions */}
      <aside className="hidden lg:block w-[320px] shrink-0 pt-6">
        <div className="sticky top-8 space-y-6">
          {currentUser ? (
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => onSelectUsername(currentUser.username)}
                className="w-11 h-11 rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800 shrink-0"
              >
                <MediaImage
                  src={currentUser.avatarUrl}
                  alt={currentUser.displayName}
                  className="w-full h-full object-cover"
                  fallbackLabel={currentUser.displayName[0]}
                />
              </button>
              <div className="min-w-0 flex-1 leading-tight">
                <button
                  type="button"
                  onClick={() => onSelectUsername(currentUser.username)}
                  className="block text-sm font-semibold truncate"
                >
                  {currentUser.username}
                </button>
                <p className="text-sm text-neutral-500 truncate">{currentUser.displayName}</p>
              </div>
              <button
                type="button"
                onClick={onOpenAiStylist}
                className="text-xs font-semibold text-violet-600 hover:text-violet-800 dark:text-violet-400 shrink-0"
              >
                AI Stylist
              </button>
            </div>
          ) : (
            <div className="rounded-xl border border-neutral-200 dark:border-neutral-800 p-4">
              <p className="text-sm font-semibold">Join FashionVerse</p>
              <p className="mt-1 text-xs text-neutral-500">Share looks, build your wardrobe and get AI styling.</p>
              <button
                type="button"
                onClick={onRequireSignIn}
                className="mt-3 w-full py-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 text-white text-sm font-semibold"
              >
                Log in
              </button>
            </div>
          )}

          <div>
            <div className="flex items-center justify-between mb-3">
              <p className="text-sm font-semibold text-neutral-500">Suggested for you</p>
              <button type="button" onClick={onOpenDiscover} className="text-xs font-semibold hover:opacity-60">
                See all
              </button>
            </div>
            {recommendedCreators.length === 0 ? (
              <p className="text-xs text-neutral-500">You're all caught up.</p>
            ) : (
              <div className="space-y-3">
                {recommendedCreators.slice(0, 5).map((c) => (
                  <div key={c.id} className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => onSelectUsername(c.username)}
                      className="w-11 h-11 rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800 shrink-0"
                    >
                      <MediaImage
                        src={c.avatarUrl}
                        alt={c.displayName}
                        className="w-full h-full object-cover"
                        fallbackLabel={c.displayName[0]}
                      />
                    </button>
                    <div className="min-w-0 flex-1 leading-tight">
                      <button
                        type="button"
                        onClick={() => onSelectUsername(c.username)}
                        className="flex items-center gap-1 text-sm font-semibold truncate"
                      >
                        <span className="truncate">{c.username}</span>
                        {c.isVerified && <BadgeCheck className="w-3.5 h-3.5 text-white fill-sky-500 shrink-0" />}
                      </button>
                      <p className="text-xs text-neutral-500 truncate">
                        {c.location ? `${c.location} · ` : ''}
                        {compact(c.followersCount)} followers
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleFollow(c.id)}
                      className={`text-xs font-semibold shrink-0 ${
                        c.isFollowing ? 'text-neutral-500' : 'text-violet-600 hover:text-violet-800 dark:text-violet-400'
                      }`}
                    >
                      {c.isFollowing ? 'Following' : 'Follow'}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {trendingHashtags.length > 0 && (
            <div>
              <p className="text-sm font-semibold text-neutral-500 mb-3">Trending</p>
              <div className="flex flex-wrap gap-x-3 gap-y-1.5">
                {trendingHashtags.map((item) => (
                  <button
                    key={item.tag}
                    type="button"
                    onClick={() => setActiveHashtag(activeHashtag === item.tag ? '' : item.tag)}
                    className={`text-sm ${
                      activeHashtag === item.tag
                        ? 'font-semibold text-violet-600 dark:text-violet-400'
                        : 'text-sky-800 dark:text-sky-300 hover:underline'
                    }`}
                  >
                    {item.tag}
                    <span className="ml-1 text-xs text-neutral-400 tabular-nums">{compact(item.count)}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          <p className="text-[11px] text-neutral-400 leading-relaxed">
            About · Help · Privacy · Terms · Creators · Brands
            <br />© {new Date().getFullYear()} FASHIONVERSE
          </p>
        </div>
      </aside>
    </div>

      {/* Create Post Modal */}
      {composerOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-xl bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-5 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h2 className="font-editorial text-2xl font-semibold">Publish Fashion Look</h2>
              <button
                type="button"
                onClick={() => setComposerOpen(false)}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCreatePost} className="space-y-4">
              <div>
                <label className="block text-xs font-medium mb-1">Look Title</label>
                <input
                  type="text"
                  required
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g. Tailored Sand Trench for Monsoon Evenings"
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>

              <div>
                <label className="block text-xs font-medium mb-1">Editorial Caption</label>
                <textarea
                  required
                  rows={3}
                  value={newCaption}
                  onChange={(e) => setNewCaption(e.target.value)}
                  placeholder="Describe styling proportions, fabrics, and layering notes..."
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium mb-1">Fashion Category</label>
                  <select
                    value={newCategory}
                    onChange={(e) => setNewCategory(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                  >
                    {CATEGORIES.filter((c) => c !== 'All').map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-medium mb-1">Editorial Look Image</label>
                  <select
                    value={newImageUrl}
                    onChange={(e) => setNewImageUrl(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                  >
                    {PRESET_LOOK_IMAGES.map((img) => (
                      <option key={img.url} value={img.url}>
                        {img.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium mb-1">Hashtags (comma-separated)</label>
                  <input
                    type="text"
                    value={newHashtags}
                    onChange={(e) => setNewHashtags(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Tag Creators (@usernames)</label>
                  <input
                    type="text"
                    value={newMentions}
                    onChange={(e) => setNewMentions(e.target.value)}
                    placeholder="@aanya_k, @rohan_mehta"
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium mb-1">Location Tag (Optional)</label>
                  <input
                    type="text"
                    value={newLocation}
                    onChange={(e) => setNewLocation(e.target.value)}
                    placeholder={currentUser?.location || 'Mumbai, India'}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">Extra Gallery Image URLs (Optional)</label>
                  <input
                    type="text"
                    value={newGalleryUrls}
                    onChange={(e) => setNewGalleryUrls(e.target.value)}
                    placeholder="Comma-separated image URLs"
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium mb-1">Lookbook Video URL (Optional MP4 / Reel)</label>
                <input
                  type="url"
                  value={newVideoUrl}
                  onChange={(e) => setNewVideoUrl(e.target.value)}
                  placeholder="https://example.com/runway-reel.mp4"
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>

              {products.length > 0 && (
                <div>
                  <label className="block text-xs font-medium mb-1.5">Tag Shoppable Products</label>
                  <div className="flex flex-wrap gap-2">
                    {products.map((prod) => {
                      const active = selectedProductIds.includes(prod.id);
                      return (
                        <button
                          key={prod.id}
                          type="button"
                          onClick={() =>
                            setSelectedProductIds((prev) =>
                              active ? prev.filter((id) => id !== prod.id) : [...prev, prod.id],
                            )
                          }
                          className={`px-2.5 py-1 text-xs rounded-md border transition-colors ${
                            active
                              ? 'border-violet-700 bg-violet-700 text-white'
                              : 'border-[#D7D0C5] dark:border-zinc-700'
                          }`}
                        >
                          {prod.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <label className="inline-flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    checked={isSponsored}
                    onChange={(e) => setIsSponsored(e.target.checked)}
                  />
                  Disclose as Sponsored Partnership
                </label>

                <div className="flex items-center gap-2">
                  <select
                    value={newVisibility}
                    onChange={(e) => setNewVisibility(e.target.value as 'public' | 'private')}
                    className="px-2.5 py-1.5 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                  >
                    <option value="public">Public</option>
                    <option value="private">Followers Only</option>
                  </select>

                  <select
                    value={newStatus}
                    onChange={(e) => setNewStatus(e.target.value as 'published' | 'draft' | 'scheduled')}
                    className="px-3 py-1.5 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                  >
                    <option value="published">Publish Now</option>
                    <option value="draft">Save as Draft</option>
                    <option value="scheduled">Schedule Post</option>
                  </select>
                </div>
              </div>

              {newStatus === 'scheduled' && (
                <div>
                  <label className="block text-xs font-medium mb-1">Scheduled Publish Date &amp; Time</label>
                  <input
                    type="datetime-local"
                    required
                    value={newScheduledAt}
                    onChange={(e) => setNewScheduledAt(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
              )}

              {isSponsored && (
                <div>
                  <label className="block text-xs font-medium mb-1">Sponsor Brand Name</label>
                  <input
                    type="text"
                    required
                    value={sponsorBrandName}
                    onChange={(e) => setSponsorBrandName(e.target.value)}
                    placeholder="e.g. Kora Atelier"
                    className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                </div>
              )}

              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setComposerOpen(false)}
                  className="px-4 py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submittingPost}
                  className="px-5 py-2 text-xs font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md disabled:opacity-60"
                >
                  {submittingPost
                    ? 'Saving...'
                    : newStatus === 'draft'
                    ? 'Save Draft'
                    : newStatus === 'scheduled'
                    ? 'Schedule Look'
                    : 'Publish Look'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Collection Bookmark Picker Modal */}
      {bookmarkTargetPost && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-editorial text-xl font-semibold">Save to Collection</h3>
              <button
                type="button"
                onClick={() => setBookmarkTargetPost(null)}
                className="p-1 rounded hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {['Saved Looks', 'Wedding Edits', 'Monsoon Capsule', 'Work Tailoring'].map((col) => (
                <button
                  key={col}
                  type="button"
                  onClick={() => setBookmarkCollectionInput(col)}
                  className={`px-2.5 py-1 text-xs rounded border ${
                    bookmarkCollectionInput === col
                      ? 'border-violet-700 bg-violet-700 text-white'
                      : 'border-[#D7D0C5] dark:border-zinc-700'
                  }`}
                >
                  {col}
                </button>
              ))}
            </div>
            <input
              type="text"
              value={bookmarkCollectionInput}
              onChange={(e) => setBookmarkCollectionInput(e.target.value)}
              placeholder="Custom collection name..."
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setBookmarkTargetPost(null)}
                className="px-3 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleBookmark(bookmarkTargetPost, bookmarkCollectionInput || 'Saved Looks')}
                className="px-4 py-1.5 text-xs font-medium bg-violet-700 text-white rounded-md"
              >
                Save Look
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit Post Modal */}
      {editingPost && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-editorial text-2xl font-semibold">Edit Look</h3>
              <button
                type="button"
                onClick={() => setEditingPost(null)}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={handleSaveEditPost} className="space-y-3">
              <input
                type="text"
                required
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <textarea
                rows={3}
                required
                value={editCaption}
                onChange={(e) => setEditCaption(e.target.value)}
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="grid grid-cols-2 gap-3">
                <select
                  value={editCategory}
                  onChange={(e) => setEditCategory(e.target.value)}
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  {CATEGORIES.filter((c) => c !== 'All').map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value as 'published' | 'draft')}
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  <option value="published">Published</option>
                  <option value="draft">Draft</option>
                </select>
              </div>
              <input
                type="text"
                value={editHashtags}
                onChange={(e) => setEditHashtags(e.target.value)}
                placeholder="#EditorialEdit, #FashionVerse"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingPost(null)}
                  className="px-4 py-2 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="px-4 py-2 text-xs bg-violet-700 text-white rounded-md"
                >
                  {savingEdit ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Comments Drawer with Nested Replies */}
      {activeCommentPost && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-4 max-h-[85vh] flex flex-col">
            <div className="flex items-center justify-between">
              <h3 className="font-editorial text-xl font-semibold truncate">
                Comments · {activeCommentPost.title}
              </h3>
              <button
                type="button"
                onClick={() => setActiveCommentPost(null)}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {replyToComment && (
              <div className="flex items-center justify-between px-3 py-1.5 text-xs bg-[#FAF8F5] dark:bg-zinc-900 rounded border border-[#E7E2DA] dark:border-zinc-800">
                <span>Replying to @{replyToComment.authorUsername}</span>
                <button
                  type="button"
                  onClick={() => setReplyToComment(null)}
                  className="text-violet-700 dark:text-violet-400 underline"
                >
                  Cancel
                </button>
              </div>
            )}

            <form onSubmit={handleAddComment} className="flex gap-2">
              <input
                type="text"
                value={commentText}
                onChange={(e) => setCommentText(e.target.value)}
                placeholder={
                  replyToComment
                    ? `Reply to @${replyToComment.authorUsername}...`
                    : 'Share styling feedback...'
                }
                className="flex-1 px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <button
                type="submit"
                className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md shrink-0"
              >
                Post
              </button>
            </form>

            <div className="flex-1 overflow-y-auto space-y-3 pt-2">
              {topLevelComments.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400 py-6 text-center">
                  No comments yet. Start the styling conversation.
                </p>
              ) : (
                topLevelComments.map((c) => {
                  const childReplies = repliesByParent.get(c.id) || [];
                  return (
                    <div
                      key={c.id}
                      className="p-3 rounded-md border border-[#EFEAE2] dark:border-zinc-800 space-y-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setActiveCommentPost(null);
                            onSelectUsername(c.authorUsername);
                          }}
                          className="text-xs font-semibold hover:text-violet-700 dark:hover:text-violet-400 text-left"
                        >
                          {c.authorDisplayName}{' '}
                          <span className="font-normal text-[#6E6963] dark:text-zinc-400">
                            @{c.authorUsername}
                          </span>
                        </button>
                        <div className="flex items-center gap-2.5">
                          <button
                            type="button"
                            onClick={() => setReplyToComment(c)}
                            className="text-[11px] text-violet-700 dark:text-violet-400 hover:underline"
                          >
                            Reply
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (!currentUser) return onRequireSignIn();
                              setReportPost(null);
                              setReportCommentTarget(c);
                            }}
                            className="text-[11px] text-[#6E6963] hover:text-red-600"
                            title="Report comment"
                          >
                            Report
                          </button>
                        </div>
                      </div>
                      <p className="text-sm">{c.content}</p>

                      {childReplies.length > 0 && (
                        <div className="pl-4 border-l-2 border-[#E7E2DA] dark:border-zinc-700 space-y-2 pt-1">
                          {childReplies.map((r) => (
                            <div key={r.id} className="space-y-0.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setActiveCommentPost(null);
                                  onSelectUsername(r.authorUsername);
                                }}
                                className="text-xs font-semibold hover:text-violet-700 dark:hover:text-violet-400"
                              >
                                {r.authorDisplayName}{' '}
                                <span className="font-normal text-[#6E6963] dark:text-zinc-400">
                                  @{r.authorUsername}
                                </span>
                              </button>
                              <p className="text-xs text-[#57524C] dark:text-zinc-300">{r.content}</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {/* Report Modal */}
      {(reportPost || reportCommentTarget) && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-6 space-y-4">
            <h3 className="font-editorial text-xl font-semibold">Report Content</h3>
            <p className="text-xs text-[#6E6963] dark:text-zinc-400">
              {reportCommentTarget
                ? `Reporting comment by @${reportCommentTarget.authorUsername}.`
                : `Reporting "${reportPost?.title}".`}{' '}
              Moderation staff will review this submission.
            </p>
            <form onSubmit={handleSubmitReport} className="space-y-4">
              <textarea
                required
                rows={3}
                value={reportReason}
                onChange={(e) => setReportReason(e.target.value)}
                placeholder="Reason (e.g. undisclosed sponsorship, harassment, spam)"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setReportPost(null);
                    setReportCommentTarget(null);
                  }}
                  className="px-4 py-2 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 text-xs bg-red-600 text-white rounded-md"
                >
                  Submit Report
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
