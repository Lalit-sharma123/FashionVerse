import { useEffect, useState } from 'react';
import {
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Edit3,
  Flag,
  Hash,
  Heart,
  MapPin,
  Megaphone,
  MessageCircle,
  Plus,
  Repeat2,
  Share2,
  ShoppingBag,
  Trash2,
  UserCheck,
  UserPlus,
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
}: FeedViewProps) {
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
    <div className="space-y-10">
      {announcement && (
        <div className="flex items-center justify-between gap-3 px-4 py-3 rounded-lg border border-violet-300 dark:border-violet-800 bg-violet-50/70 dark:bg-violet-950/30 text-xs text-violet-900 dark:text-violet-200">
          <div className="flex items-center gap-2.5">
            <Megaphone className="w-4 h-4 text-violet-700 dark:text-violet-400 shrink-0" />
            <span>{announcement}</span>
          </div>
          <button
            type="button"
            onClick={() => setAnnouncement('')}
            className="text-[11px] underline shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Editorial Hero Split */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-stretch border-b border-[#E7E2DA] dark:border-zinc-800 pb-10">
        <div className="lg:col-span-6 flex flex-col justify-between py-2 space-y-6">
          <div className="space-y-4">
            <p className="text-xs tracking-widest uppercase text-[#6E6963] dark:text-zinc-400">
              Editorial Fashion Network · Mumbai / New Delhi / Global
            </p>
            <h1 className="font-editorial text-4xl sm:text-5xl lg:text-[3.5rem] leading-[1.08] font-semibold tracking-tight text-[#141312] dark:text-[#F5F3EF]">
              Where personal wardrobes meet editorial commerce.
            </h1>
            <p className="text-base leading-relaxed text-[#57524C] dark:text-zinc-300 max-w-xl">
              Publish daily silhouettes, follow creators and fashion houses, organize your digital
              closet, and consult the Gemini AI Stylist.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-4 pt-2">
            <button
              type="button"
              onClick={() => (currentUser ? setComposerOpen(true) : onRequireSignIn())}
              className="inline-flex items-center gap-2 px-5 py-2.5 text-sm font-medium bg-violet-700 hover:bg-violet-800 text-white rounded-md transition-colors whitespace-nowrap shrink-0"
            >
              <Plus className="w-4 h-4" />
              Publish a Look
            </button>
            <button
              type="button"
              onClick={onOpenAiStylist}
              className="px-5 py-2.5 text-sm font-medium border border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#F2EDE5] dark:hover:bg-zinc-900 rounded-md transition-colors whitespace-nowrap shrink-0"
            >
              Consult AI Stylist
            </button>
          </div>
        </div>

        <div className="lg:col-span-6 min-h-[320px] lg:min-h-[400px] overflow-hidden rounded-lg border border-[#E7E2DA] dark:border-zinc-800">
          <MediaImage
            src="/src/assets/images/look_festive_silk_1797397570962.jpg"
            alt="Contemporary handloom silk editorial look"
            className="w-full h-full object-cover object-top"
          />
        </div>
      </section>

      {/* Feed Controls */}
      <section className="space-y-6">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="inline-flex flex-wrap items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg self-start">
            {(
              [
                { id: 'for-you', label: 'For You' },
                { id: 'following', label: 'Following' },
                { id: 'trending', label: 'Trending' },
                { id: 'latest', label: 'Latest' },
                ...(currentUser ? [{ id: 'drafts', label: 'My Drafts' }] : []),
              ] as Array<{ id: typeof tab; label: string }>
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`px-4 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                  tab === t.id
                    ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                    : 'text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategory(cat)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md border transition-colors whitespace-nowrap shrink-0 ${
                  category === cat
                    ? 'border-violet-700 bg-violet-700 text-white'
                    : 'border-[#E7E2DA] dark:border-zinc-800 text-[#57524C] dark:text-zinc-400 hover:border-[#C8C0B4] dark:hover:border-zinc-700'
                }`}
              >
                {cat}
              </button>
            ))}
            {activeHashtag && (
              <button
                type="button"
                onClick={() => setActiveHashtag('')}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md border border-violet-700 text-violet-700 dark:text-violet-400"
              >
                {activeHashtag}
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        </div>

        {notice && (
          <div className="flex items-center justify-between gap-3 p-3.5 border border-emerald-300 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-xs text-emerald-800 dark:text-emerald-300 rounded-md">
            <span>{notice}</span>
            <button type="button" onClick={() => setNotice('')} className="underline shrink-0">
              Dismiss
            </button>
          </div>
        )}

        {error && (
          <div className="p-4 border border-red-300 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-sm text-red-800 dark:text-red-300 rounded-md">
            {error}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          {/* Primary Feed Posts */}
          <div className="lg:col-span-8">
            {loading ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {[1, 2, 3, 4].map((idx) => (
                  <div
                    key={idx}
                    className="h-[460px] rounded-lg border border-[#E7E2DA] dark:border-zinc-800 bg-[#F2EDE5]/60 dark:bg-zinc-900/50 animate-pulse"
                  />
                ))}
              </div>
            ) : posts.length === 0 ? (
              <div className="py-16 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="font-editorial text-2xl mb-2">No looks in this view yet</p>
                <p className="text-sm text-[#6E6963] dark:text-zinc-400 mb-6">
                  Follow creators, switch categories, or publish your own look.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setTab('for-you');
                    setCategory('All');
                    setActiveHashtag('');
                  }}
                  className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
                >
                  Reset Feed Filters
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {posts.map((post) => {
                  const isOwner = currentUser?.id === post.authorId;
                  const slides = [post.imageUrl, ...(post.mediaUrls || [])].filter(Boolean);
                  const activeSlide = Math.min(
                    carouselIdx[post.id] || 0,
                    Math.max(0, slides.length - 1),
                  );
                  return (
                    <article
                      key={post.id}
                      className="flex flex-col bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden transition-transform duration-200 hover:-translate-y-0.5"
                    >
                      <div className="aspect-[3/4] w-full overflow-hidden bg-[#EFEAE2] dark:bg-zinc-900 relative">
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
                            className="w-full h-full object-cover object-top"
                          />
                        )}
                        {post.status === 'draft' && (
                          <span className="absolute top-3 left-3 px-2.5 py-1 text-[11px] font-medium bg-black/75 text-white rounded">
                            Draft
                          </span>
                        )}
                        {post.status === 'scheduled' && (
                          <span className="absolute top-3 left-3 px-2.5 py-1 text-[11px] font-medium bg-violet-700/90 text-white rounded">
                            Scheduled
                          </span>
                        )}
                        {!post.videoUrl && slides.length > 1 && (
                          <>
                            <span className="absolute top-3 right-3 px-2 py-0.5 text-[10px] font-medium bg-black/70 text-white rounded">
                              {activeSlide + 1} / {slides.length}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                setCarouselIdx((prev) => ({
                                  ...prev,
                                  [post.id]: (activeSlide - 1 + slides.length) % slides.length,
                                }))
                              }
                              className="absolute left-2 top-1/2 -translate-y-1/2 p-1.5 rounded-full bg-black/60 text-white hover:bg-black/80"
                              aria-label="Previous look slide"
                            >
                              <ChevronLeft className="w-4 h-4" />
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setCarouselIdx((prev) => ({
                                  ...prev,
                                  [post.id]: (activeSlide + 1) % slides.length,
                                }))
                              }
                              className="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 rounded-full bg-black/60 text-white hover:bg-black/80"
                              aria-label="Next look slide"
                            >
                              <ChevronRight className="w-4 h-4" />
                            </button>
                          </>
                        )}
                      </div>

                      <div className="p-5 flex-1 flex flex-col justify-between space-y-4">
                        <div className="space-y-2.5">
                          <div className="flex items-center justify-between gap-2 text-xs text-[#6E6963] dark:text-zinc-400">
                            <span className="truncate">
                              {post.category}
                              {post.visibility === 'private' ? ' · Followers Only' : ''}
                              {post.isSponsored && post.sponsorBrandName
                                ? ` · Sponsored by ${post.sponsorBrandName}`
                                : ''}
                            </span>
                            <span className="tabular-nums shrink-0">
                              {post.impressionsCount.toLocaleString('en-IN')} views
                            </span>
                          </div>

                          <h3 className="font-editorial text-xl font-semibold leading-snug text-[#141312] dark:text-[#F5F3EF]">
                            {post.title}
                          </h3>
                          <p className="text-sm text-[#57524C] dark:text-zinc-300 line-clamp-2">
                            {post.caption}
                          </p>

                          {post.taggedCreatorUsernames && post.taggedCreatorUsernames.length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {post.taggedCreatorUsernames.map((handle) => (
                                <button
                                  key={handle}
                                  type="button"
                                  onClick={() => onSelectUsername(handle)}
                                  className="text-[11px] text-[#57524C] dark:text-zinc-300 hover:text-violet-700 dark:hover:text-violet-400 underline"
                                >
                                  @{handle}
                                </button>
                              ))}
                            </div>
                          )}

                          {post.location && (
                            <p className="inline-flex items-center gap-1 text-[11px] text-[#6E6963] dark:text-zinc-400">
                              <MapPin className="w-3 h-3" />
                              {post.location}
                            </p>
                          )}

                          {post.hashtags && post.hashtags.length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {post.hashtags.map((tag) => (
                                <button
                                  key={tag}
                                  type="button"
                                  onClick={() => setActiveHashtag(tag)}
                                  className="text-xs text-violet-700 dark:text-violet-400 hover:underline"
                                >
                                  {tag}
                                </button>
                              ))}
                            </div>
                          )}

                          {/* Tagged Products */}
                          {post.taggedProducts && post.taggedProducts.length > 0 && (
                            <div className="pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-1.5">
                              {post.taggedProducts.map((prod) => (
                                <button
                                  key={prod.id}
                                  type="button"
                                  onClick={() => handleTrackProductClick(prod)}
                                  className="w-full flex items-center justify-between text-left text-xs py-1 px-2 rounded bg-[#FAF8F5] dark:bg-zinc-900 hover:bg-[#EFEAE2] dark:hover:bg-zinc-800 transition-colors"
                                >
                                  <span className="inline-flex items-center gap-1.5 truncate font-medium">
                                    <ShoppingBag className="w-3.5 h-3.5 text-violet-700 dark:text-violet-400 shrink-0" />
                                    <span className="truncate">{prod.name}</span>
                                  </span>
                                  <span className="tabular-nums font-mono text-[11px] shrink-0 ml-2">
                                    ₹{prod.priceInr.toLocaleString('en-IN')}
                                  </span>
                                </button>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="pt-3 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-3">
                          <div className="flex items-center justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => onSelectUsername(post.authorUsername)}
                              className="flex items-center gap-2.5 min-w-0 text-left group"
                            >
                              <div className="w-8 h-8 rounded-full overflow-hidden bg-[#E7E2DA] dark:bg-zinc-800 shrink-0">
                                <MediaImage
                                  src={post.authorAvatarUrl}
                                  alt={post.authorDisplayName}
                                  className="w-full h-full object-cover"
                                  fallbackLabel={post.authorDisplayName[0]}
                                />
                              </div>
                              <div className="min-w-0">
                                <p className="text-xs font-semibold truncate group-hover:text-violet-700 dark:group-hover:text-violet-400">
                                  {post.authorDisplayName}
                                  {post.authorVerified ? ' · Verified' : ''}
                                </p>
                                <p className="text-[11px] text-[#6E6963] dark:text-zinc-400 truncate">
                                  @{post.authorUsername}
                                </p>
                              </div>
                            </button>

                            {!isOwner ? (
                              <button
                                type="button"
                                onClick={() => handleFollow(post.authorId)}
                                className={`inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded-md border transition-colors whitespace-nowrap shrink-0 ${
                                  post.isFollowingAuthor
                                    ? 'border-[#D7D0C5] dark:border-zinc-700 text-[#57524C] dark:text-zinc-300'
                                    : 'border-violet-700 text-violet-700 dark:text-violet-400 hover:bg-violet-50 dark:hover:bg-violet-950/30'
                                }`}
                              >
                                {post.isFollowingAuthor ? (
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
                            ) : (
                              <div className="flex items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => openEditModal(post)}
                                  className="p-1.5 rounded border border-[#E7E2DA] dark:border-zinc-700 hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                                  title="Edit look"
                                  aria-label="Edit look"
                                >
                                  <Edit3 className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handleDeletePost(post.id)}
                                  className="p-1.5 rounded border border-[#E7E2DA] dark:border-zinc-700 text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30"
                                  title="Delete look"
                                  aria-label="Delete look"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            )}
                          </div>

                          <div className="flex items-center justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                            <div className="flex items-center gap-3.5">
                              <button
                                type="button"
                                onClick={() => handleLike(post.id)}
                                className={`inline-flex items-center gap-1 transition-colors ${
                                  post.isLiked
                                    ? 'text-violet-700 dark:text-violet-400 font-semibold'
                                    : 'hover:text-[#141312] dark:hover:text-white'
                                }`}
                                aria-label="Like look"
                              >
                                <Heart className={`w-4 h-4 ${post.isLiked ? 'fill-current' : ''}`} />
                                <span className="tabular-nums">{post.likesCount}</span>
                              </button>

                              <button
                                type="button"
                                onClick={() => openComments(post)}
                                className="inline-flex items-center gap-1 hover:text-[#141312] dark:hover:text-white transition-colors"
                                aria-label="Open comments"
                              >
                                <MessageCircle className="w-4 h-4" />
                                <span className="tabular-nums">{post.commentsCount}</span>
                              </button>

                              <button
                                type="button"
                                onClick={() => handleBookmark(post)}
                                className={`inline-flex items-center gap-1 transition-colors ${
                                  post.isBookmarked
                                    ? 'text-violet-700 dark:text-violet-400 font-semibold'
                                    : 'hover:text-[#141312] dark:hover:text-white'
                                }`}
                                aria-label="Bookmark look"
                              >
                                <Bookmark className={`w-4 h-4 ${post.isBookmarked ? 'fill-current' : ''}`} />
                                <span className="tabular-nums">{post.savesCount}</span>
                              </button>

                              <button
                                type="button"
                                onClick={() => handleSharePost(post, false)}
                                className="inline-flex items-center gap-1 hover:text-[#141312] dark:hover:text-white transition-colors"
                                title="Share look"
                                aria-label="Share look"
                              >
                                <Share2 className="w-3.5 h-3.5" />
                                <span className="tabular-nums">{post.sharesCount ?? 0}</span>
                              </button>

                              <button
                                type="button"
                                onClick={() => handleSharePost(post, true)}
                                className="inline-flex items-center gap-1 hover:text-violet-700 dark:hover:text-violet-400 transition-colors"
                                title="Repost to my followers"
                                aria-label="Repost look"
                              >
                                <Repeat2 className="w-3.5 h-3.5" />
                              </button>
                            </div>

                            <div className="flex items-center gap-1">
                              {!isOwner && currentUser && (
                                <button
                                  type="button"
                                  onClick={() => handleMuteAuthor(post.authorId, post.authorDisplayName)}
                                  className="p-1 hover:text-amber-600 transition-colors"
                                  aria-label="Mute author"
                                  title="Mute author from feed"
                                >
                                  <VolumeX className="w-3.5 h-3.5" />
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => {
                                  if (!currentUser) return onRequireSignIn();
                                  setReportCommentTarget(null);
                                  setReportPost(post);
                                }}
                                className="p-1 hover:text-red-600 transition-colors"
                                aria-label="Report post"
                                title="Report content"
                              >
                                <Flag className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>

                          {/* Style Reactions */}
                          <div className="flex items-center gap-1.5 pt-1">
                            {['🔥', '✨', '💜', '👏'].map((emoji) => {
                              const count = post.reactionsSummary?.[emoji] || 0;
                              const active = post.myReaction === emoji;
                              return (
                                <button
                                  key={emoji}
                                  type="button"
                                  onClick={() => handleReact(post.id, emoji)}
                                  className={`px-2 py-0.5 text-[11px] rounded border transition-colors ${
                                    active
                                      ? 'border-violet-700 bg-violet-50 dark:bg-violet-950/40 font-semibold'
                                      : 'border-[#E7E2DA] dark:border-zinc-800 text-[#6E6963] dark:text-zinc-400 hover:border-[#C8C0B4]'
                                  }`}
                                >
                                  {emoji} {count > 0 ? count : ''}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}

            {hasMore && !loading && (
              <div className="pt-6 text-center">
                <button
                  type="button"
                  disabled={loadingMore}
                  onClick={() => loadFeed(true)}
                  className="px-6 py-2.5 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-900 disabled:opacity-50"
                >
                  {loadingMore ? 'Loading more looks...' : 'Load More Looks'}
                </button>
              </div>
            )}
          </div>

          {/* Discovery Sidebar: Who to Follow + Trending Hashtags */}
          <aside className="lg:col-span-4 space-y-6">
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="font-editorial text-xl font-semibold">Who to Follow</h3>
                <button
                  type="button"
                  onClick={onOpenDiscover}
                  className="text-xs text-violet-700 dark:text-violet-400 hover:underline"
                >
                  Directory
                </button>
              </div>
              {recommendedCreators.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  All featured members loaded.
                </p>
              ) : (
                <div className="space-y-3">
                  {recommendedCreators.map((c) => (
                    <div
                      key={c.id}
                      className="flex items-center justify-between gap-2.5 pb-3 border-b border-[#EFEAE2] dark:border-zinc-800 last:border-none last:pb-0"
                    >
                      <button
                        type="button"
                        onClick={() => onSelectUsername(c.username)}
                        className="flex items-center gap-2.5 min-w-0 text-left group"
                      >
                        <div className="w-9 h-9 rounded-full overflow-hidden bg-[#EFEAE2] dark:bg-zinc-800 shrink-0">
                          <MediaImage
                            src={c.avatarUrl}
                            alt={c.displayName}
                            className="w-full h-full object-cover"
                            fallbackLabel={c.displayName[0]}
                          />
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-semibold truncate group-hover:text-violet-700 dark:group-hover:text-violet-400">
                            {c.displayName}
                            {c.isVerified ? ' · Verified' : ''}
                          </p>
                          <p className="text-[11px] text-[#6E6963] dark:text-zinc-400 truncate">
                            @{c.username} · {c.followersCount} followers
                          </p>
                        </div>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleFollow(c.id)}
                        className={`px-2.5 py-1 text-xs font-medium rounded-md border shrink-0 transition-colors ${
                          c.isFollowing
                            ? 'border-[#D7D0C5] dark:border-zinc-700 text-[#57524C] dark:text-zinc-300'
                            : 'border-violet-700 text-violet-700 dark:text-violet-400 hover:bg-violet-50 dark:hover:bg-violet-950/30'
                        }`}
                      >
                        {c.isFollowing ? 'Following' : 'Follow'}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h3 className="font-editorial text-xl font-semibold flex items-center gap-1.5">
                <Hash className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                Trending Hashtags
              </h3>
              <div className="flex flex-wrap gap-2">
                {trendingHashtags.map((item) => (
                  <button
                    key={item.tag}
                    type="button"
                    onClick={() => setActiveHashtag(activeHashtag === item.tag ? '' : item.tag)}
                    className={`px-2.5 py-1 text-xs rounded-md border transition-colors ${
                      activeHashtag === item.tag
                        ? 'border-violet-700 bg-violet-700 text-white'
                        : 'border-[#E7E2DA] dark:border-zinc-800 text-[#57524C] dark:text-zinc-300 hover:border-violet-700'
                    }`}
                  >
                    {item.tag} ({item.count})
                  </button>
                ))}
              </div>
            </div>
          </aside>
        </div>
      </section>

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
