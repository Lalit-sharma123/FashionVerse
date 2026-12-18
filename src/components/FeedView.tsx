import { useEffect, useRef, useState } from 'react';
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
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type { FeedPost, Product, UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';
import { ShopTheLook } from './ShopTheLook.tsx';
import { StoriesBar } from './Stories.tsx';
import { StylePollsStrip } from './StylePolls.tsx';
import { LookComposer } from './LookComposer.tsx';
import {
  COMMENT_PROMPTS,
  colorSwatch,
  FASHION_REACTIONS,
  LOOK_TYPES,
  OCCASIONS,
  STYLE_CATEGORIES,
} from '../lib/fashionSocial.ts';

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

const CATEGORIES = ['All', ...STYLE_CATEGORIES];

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
  const [lookFilter, setLookFilter] = useState<string>('all');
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
  const [shopLookPost, setShopLookPost] = useState<FeedPost | null>(null);

  // Composer modal
  const [composerOpen, setComposerOpen] = useState(false);
  useEffect(() => {
    if (composeRequest > 0 && currentUser) setComposerOpen(true);
  }, [composeRequest]); // eslint-disable-line react-hooks/exhaustive-deps

  // Collection bookmark modal
  const [bookmarkTargetPost, setBookmarkTargetPost] = useState<FeedPost | null>(null);
  const [bookmarkCollectionInput, setBookmarkCollectionInput] = useState('Saved Looks');

  // Edit post modal
  const [editingPost, setEditingPost] = useState<FeedPost | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editCaption, setEditCaption] = useState('');
  const [editCategory, setEditCategory] = useState('Streetwear');
  const [editLookType, setEditLookType] = useState('ootd');
  const [editOccasion, setEditOccasion] = useState('');
  const [editHashtags, setEditHashtags] = useState('');
  const [editStatus, setEditStatus] = useState<'published' | 'draft'>('published');
  const [savingEdit, setSavingEdit] = useState(false);

  // Comments drawer
  const [activeCommentPost, setActiveCommentPost] = useState<FeedPost | null>(null);
  const [comments, setComments] = useState<FeedCommentItem[]>([]);
  const [commentText, setCommentText] = useState('');
  const commentInputRef = useRef<HTMLInputElement>(null);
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
        lookType: lookFilter,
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
  }, [tab, category, lookFilter, activeHashtag, currentUser?.id]);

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
        // Tapping the filled bookmark unsaves; otherwise save to the chosen collection.
        body: JSON.stringify(
          post.isBookmarked && !chosenCollection ? { remove: true } : { collectionName: chosenCollection || 'Saved Looks' },
        ),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setNotice(data.error || 'Could not update your saved looks.');
        return;
      }
      {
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
    setEditCategory(
      STYLE_CATEGORIES.find((c) => c.toLowerCase() === post.category.toLowerCase()) ?? 'Streetwear',
    );
    setEditLookType(post.lookType || 'ootd');
    setEditOccasion(post.occasion || '');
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
          lookType: editLookType,
          occasion: editOccasion,
          hashtags,
          status: editStatus,
        }),
      });
      if (res.ok) {
        setEditingPost(null);
        setNotice('Look updated.');
        await loadFeed();
      } else {
        const data = await res.json().catch(() => ({}));
        setError(data.error || 'Could not update the look.');
        setEditingPost(null);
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

  const handleLookPublished = async (status: 'published' | 'draft' | 'scheduled') => {
    setComposerOpen(false);
    setNotice(
      status === 'draft'
        ? 'Look saved to your drafts.'
        : status === 'scheduled'
        ? 'Look scheduled. It will appear in the feed at the time you picked.'
        : 'Your look is live (+25 style points).',
    );
    if (status === 'published') {
      if (tab === 'drafts') setTab('latest');
      else await loadFeed(false);
    } else {
      setTab('drafts');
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
        <StoriesBar
          currentUser={currentUser}
          onRequireSignIn={onRequireSignIn}
          onSelectUsername={onSelectUsername}
          onOpenShop={onOpenDiscover}
        />
        <StylePollsStrip currentUser={currentUser} onRequireSignIn={onRequireSignIn} onSelectUsername={onSelectUsername} />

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
          <div className="flex gap-2 overflow-x-auto no-scrollbar" role="group" aria-label="Filter by look type">
            {[{ id: 'all', label: 'All looks', emoji: '' }, ...LOOK_TYPES].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setLookFilter(t.id)}
                aria-pressed={lookFilter === t.id}
                className={`px-3.5 py-1.5 text-[13px] font-medium rounded-full whitespace-nowrap border transition-colors ${
                  lookFilter === t.id
                    ? 'bg-violet-700 border-violet-700 text-white'
                    : 'border-neutral-200 dark:border-neutral-800 hover:bg-neutral-100 dark:hover:bg-neutral-900'
                }`}
              >
                {t.emoji && <span className="mr-1">{t.emoji}</span>}
                {t.label}
              </button>
            ))}
          </div>
          <div className="flex gap-2 overflow-x-auto no-scrollbar" role="group" aria-label="Filter by style">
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
                #{activeHashtag.replace(/^#/, '')}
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
              <p className="text-xl font-bold mb-1">No looks here yet</p>
              <p className="text-sm text-neutral-500 mb-5">Follow creators, change the filters, or share your first look.</p>
              <button
                type="button"
                onClick={() => {
                  setTab('for-you');
                  setCategory('All');
                  setLookFilter('all');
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
              const slides = [...new Set([post.imageUrl, ...(post.mediaUrls || [])].filter(Boolean))];
              const activeSlide = Math.min(carouselIdx[post.id] || 0, Math.max(0, slides.length - 1));
              const reactionTotal = Object.values(post.reactionsSummary || {}).reduce((a, b) => a + b, 0);
              const lookMeta = LOOK_TYPES.find((t) => t.id === post.lookType);
              const pieces = post.wornPieces ?? [];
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
                          : [post.category, post.occasion, post.location].filter(Boolean).join(' · ')}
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
                    <div className="absolute top-3 left-3 flex gap-1.5 pointer-events-none">
                      {lookMeta && (
                        <span className="px-2.5 py-1 text-xs font-semibold rounded-full bg-white/90 text-neutral-900 shadow-sm">
                          {lookMeta.emoji} {lookMeta.label}
                        </span>
                      )}
                      {(post.status === 'draft' || post.status === 'scheduled') && (
                        <span className="px-2.5 py-1 text-xs font-semibold rounded-full bg-black/70 text-white capitalize">
                          {post.status}
                        </span>
                      )}
                    </div>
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
                    <button
                      type="button"
                      onClick={() => setShopLookPost(post)}
                      onDoubleClick={(e) => e.stopPropagation()}
                      className={`absolute ${post.videoUrl ? 'bottom-14' : 'bottom-3'} left-3 inline-flex items-center gap-1.5 pl-2 pr-2.5 py-1 rounded-full bg-black/70 hover:bg-black/80 text-white text-xs font-semibold backdrop-blur-sm`}
                      aria-label={`Shop the look: ${post.title}`}
                    >
                      <ShoppingBag className="w-3.5 h-3.5" />
                      Shop the look
                    </button>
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
                              onClick={() => setActiveHashtag(tag.replace(/^#/, ''))}
                              className="mr-1.5 text-sky-800 dark:text-sky-300 hover:underline"
                            >
                              #{tag.replace(/^#/, '')}
                            </button>
                          ))}
                        </span>
                      )}
                    </div>

                    {/* What they're wearing */}
                    {pieces.length > 0 && (
                      <div className="mt-2.5">
                        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-neutral-500 mb-1">Wearing</p>
                        <ul className="flex flex-wrap gap-1.5">
                          {pieces.map((piece, i) => (
                            <li
                              key={`${piece.name}-${i}`}
                              className="inline-flex max-w-full items-center gap-1 px-2.5 py-1 rounded-full bg-neutral-100 dark:bg-neutral-900 text-xs"
                            >
                              {piece.color && (
                                <span
                                  className="w-2.5 h-2.5 rounded-full ring-1 ring-black/10 dark:ring-white/40 shrink-0"
                                  style={{ background: colorSwatch(piece.color) }}
                                  aria-hidden="true"
                                />
                              )}
                              <span className="font-medium truncate">{piece.name}</span>
                              {piece.brand && <span className="text-neutral-500 whitespace-nowrap">· {piece.brand}</span>}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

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
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5" role="group" aria-label="Rate this look">
                      {FASHION_REACTIONS.map(({ emoji, label }) => {
                        const count = post.reactionsSummary?.[emoji] || 0;
                        const active = post.myReaction === emoji;
                        return (
                          <button
                            key={emoji}
                            type="button"
                            onClick={() => handleReact(post.id, emoji)}
                            aria-pressed={active}
                            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs border transition-colors ${
                              active
                                ? 'bg-violet-50 border-violet-300 text-violet-900 font-semibold dark:bg-violet-950/60 dark:border-violet-700 dark:text-violet-100'
                                : 'border-neutral-200 dark:border-neutral-800 hover:bg-neutral-100 dark:hover:bg-neutral-900'
                            }`}
                          >
                            <span aria-hidden="true">{emoji}</span>
                            {label}
                            {count > 0 && <span className="tabular-nums text-neutral-500">{count}</span>}
                          </button>
                        );
                      })}
                      {reactionTotal > 0 && (
                        <span className="sr-only">{reactionTotal} style reactions</span>
                      )}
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
                    #{item.tag}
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

      {composerOpen && currentUser && (
        <LookComposer
          currentUser={currentUser}
          products={products}
          onClose={() => setComposerOpen(false)}
          onPublished={(status) => void handleLookPublished(status)}
        />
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
                  aria-label="Style" 
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  {STYLE_CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                <select
                  value={editLookType}
                  onChange={(e) => setEditLookType(e.target.value)}
                  aria-label="Look type"
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  {LOOK_TYPES.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.emoji} {t.label}
                    </option>
                  ))}
                </select>
                <select
                  value={editOccasion}
                  onChange={(e) => setEditOccasion(e.target.value)}
                  aria-label="Occasion"
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  <option value="">Any occasion</option>
                  {OCCASIONS.map((o) => (
                    <option key={o} value={o}>
                      {o}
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
            <div className="flex items-start gap-3">
              <span className="w-12 h-[60px] rounded-md overflow-hidden bg-neutral-100 dark:bg-zinc-800 shrink-0">
                <MediaImage src={activeCommentPost.imageUrl} alt="" className="w-full h-full object-cover" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-violet-700 dark:text-violet-400">
                  Style talk
                  {LOOK_TYPES.find((t) => t.id === activeCommentPost.lookType)
                    ? ` · ${LOOK_TYPES.find((t) => t.id === activeCommentPost.lookType)!.label}`
                    : ''}
                </p>
                <h3 className="font-editorial text-xl font-semibold leading-tight truncate">{activeCommentPost.title}</h3>
                <p className="text-xs text-neutral-500 truncate">@{activeCommentPost.authorUsername}</p>
              </div>
              <button
                type="button"
                onClick={() => setActiveCommentPost(null)}
                className="p-1.5 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-800"
                aria-label="Close comments"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {(activeCommentPost.wornPieces?.length ?? 0) > 0 && (
              <div>
                <p className="text-[11px] text-neutral-500 mb-1">Ask about a piece</p>
                <div className="flex gap-1.5 overflow-x-auto no-scrollbar">
                  {activeCommentPost.wornPieces!.map((piece, i) => (
                    <button
                      key={`${piece.name}-${i}`}
                      type="button"
                      onClick={() => {
                        setCommentText(`Where is the ${piece.name.toLowerCase()} from?`);
                        commentInputRef.current?.focus();
                      }}
                      className="shrink-0 px-2.5 py-1 rounded-full bg-neutral-100 dark:bg-zinc-900 text-xs hover:bg-violet-50 dark:hover:bg-violet-950/50"
                    >
                      {piece.name}
                      {piece.brand ? ` · ${piece.brand}` : ''}
                    </button>
                  ))}
                </div>
              </div>
            )}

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

            <form onSubmit={handleAddComment} className="space-y-2">
              <div className="flex gap-2">
                <input
                  ref={commentInputRef}
                  type="text"
                  value={commentText}
                  onChange={(e) => setCommentText(e.target.value)}
                  maxLength={600}
                  aria-label="Your comment"
                  placeholder={
                    replyToComment
                      ? `Reply to @${replyToComment.authorUsername}…`
                      : activeCommentPost.lookType === 'fit_check'
                      ? 'Give honest fit feedback: proportions, colours, shoes…'
                      : 'Ask about the look or share a styling idea…'
                  }
                  className="flex-1 px-3 py-2 text-sm rounded-full border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <button
                  type="submit"
                  disabled={!commentText.trim()}
                  className="px-4 py-2 text-sm font-semibold bg-violet-700 text-white rounded-full shrink-0 disabled:opacity-40"
                >
                  Post
                </button>
              </div>
              {!commentText && !replyToComment && (
                <div className="flex gap-1.5 overflow-x-auto no-scrollbar">
                  {COMMENT_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => {
                        setCommentText(prompt);
                        commentInputRef.current?.focus();
                      }}
                      className="shrink-0 px-2.5 py-1 rounded-full border border-[#E7E2DA] dark:border-zinc-800 text-xs hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              )}
            </form>

            <div className="flex-1 overflow-y-auto space-y-3 pt-2">
              {topLevelComments.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400 py-6 text-center">
                  No comments yet. Ask where something is from, or share how you would style it.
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

      {shopLookPost && (
        <ShopTheLook
          post={shopLookPost}
          currentUser={currentUser}
          onClose={() => setShopLookPost(null)}
        />
      )}
    </div>
  );
}
