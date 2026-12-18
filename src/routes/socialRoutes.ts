import { Router } from 'express';
import { and, desc, eq, ilike, inArray, notInArray, or, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import {
  blockedUsers,
  brands,
  communities,
  follows,
  mutedUsers,
  notifications,
  platformSettings,
  postBookmarks,
  postComments,
  postLikes,
  postReactions,
  posts,
  products,
  reports,
  users,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { ensureSeeded } from '../services/seedService.ts';
import { isUploadUrl } from '../services/uploadService.ts';
import {
  canonicalCategory,
  FASHION_REACTIONS,
  isFashionRelated,
  isLookType,
  normalizeReaction,
  sanitizeOccasion,
  sanitizeWornPieces,
  summarizeReactions,
} from '../lib/fashionSocial.ts';
import { validateIdParams } from '../middleware/params.ts';
import { blockedEitherWay, isBlockedEitherWay, loadVisiblePost } from '../lib/visibility.ts';

/** Post photos must be our own uploads or bundled stock looks, never arbitrary remote URLs. */
function safeLookImage(url: unknown): string | null {
  if (typeof url !== 'string') return null;
  const u = url.trim();
  if (isUploadUrl(u)) return u;
  if (/^\/src\/assets\/images\/[\w.-]+\.(jpe?g|png|webp)$/i.test(u)) return u;
  return null;
}

function safeVideoUrl(url: unknown): string {
  if (typeof url !== 'string' || !url.trim()) return '';
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === 'https:' ? parsed.toString().slice(0, 300) : '';
  } catch {
    return '';
  }
}

function cleanHashtags(v: unknown): string[] {
  if (!Array.isArray(v)) return [];
  const out = new Set<string>();
  for (const h of v) {
    const t = String(h).replace(/^#/, '').toLowerCase().replace(/[^a-z0-9_]/g, '').slice(0, 30);
    if (t) out.add(t);
    if (out.size >= 8) break;
  }
  return [...out];
}

const OFF_TOPIC_ERROR =
  'FashionVerse is all about style. Tag what you are wearing, pick a shop product, or describe the look.';

export const socialRouter = validateIdParams(Router());

socialRouter.get('/feed', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const tab = String(req.query.tab || 'for-you');
    const category = String(req.query.category || 'All');
    const hashtag = String(req.query.hashtag || '').trim().toLowerCase();
    const lookTypeFilter = String(req.query.lookType || 'all');
    const limit = Math.min(50, Math.max(1, Number(req.query.limit || 15)));
    const offset = Math.max(0, Number(req.query.offset || 0));

    const wantDrafts = tab === 'drafts' && Boolean(req.dbUser);
    const now = new Date();

    const allPosts = await db
      .select({
        id: posts.id,
        authorId: posts.authorId,
        title: posts.title,
        caption: posts.caption,
        imageUrl: posts.imageUrl,
        mediaUrls: posts.mediaUrls,
        videoUrl: posts.videoUrl,
        category: posts.category,
        lookType: posts.lookType,
        occasion: posts.occasion,
        wornPieces: posts.wornPieces,
        hashtags: posts.hashtags,
        taggedProductIds: posts.taggedProductIds,
        taggedCreatorUsernames: posts.taggedCreatorUsernames,
        taggedBrandNames: posts.taggedBrandNames,
        isSponsored: posts.isSponsored,
        sponsorBrandName: posts.sponsorBrandName,
        location: posts.location,
        repostOfPostId: posts.repostOfPostId,
        visibility: posts.visibility,
        scheduledAt: posts.scheduledAt,
        status: posts.status,
        likesCount: posts.likesCount,
        commentsCount: posts.commentsCount,
        savesCount: posts.savesCount,
        sharesCount: posts.sharesCount,
        impressionsCount: posts.impressionsCount,
        createdAt: posts.createdAt,
        authorUsername: users.username,
        authorDisplayName: users.displayName,
        authorAvatarUrl: users.avatarUrl,
        authorVerified: users.isVerified,
        authorRole: users.role,
        authorPrivate: users.privacyPrivate,
      })
      .from(posts)
      .innerJoin(users, eq(posts.authorId, users.id))
      .where(
        wantDrafts
          ? and(eq(posts.authorId, req.dbUser!.id), inArray(posts.status, ['draft', 'scheduled']))
          : and(inArray(posts.status, ['published', 'scheduled']), eq(users.isSuspended, false), eq(users.isActive, true)),
      )
      .orderBy(desc(posts.createdAt))
      // Rank within a window large enough for the requested page.
      .limit(Math.min(1000, Math.max(200, offset + limit + 100)));

    // Exclude blocked/muted users and un-triggered scheduled or private posts
    let blockedSet = new Set<number>();
    let mutedSet = new Set<number>();
    let followingIds = new Set<number>();
    if (req.dbUser) {
      const [blocks, mutes, fRows] = await Promise.all([
        db
          .select({ blockerId: blockedUsers.blockerId, blockedId: blockedUsers.blockedId })
          .from(blockedUsers)
          .where(or(eq(blockedUsers.blockerId, req.dbUser.id), eq(blockedUsers.blockedId, req.dbUser.id))),
        db
          .select({ mutedId: mutedUsers.mutedId })
          .from(mutedUsers)
          .where(eq(mutedUsers.muterId, req.dbUser.id)),
        db
          .select({ followingId: follows.followingId })
          .from(follows)
          .where(eq(follows.followerId, req.dbUser.id)),
      ]);
      const me = req.dbUser.id;
      blockedSet = new Set(blocks.map((b) => (b.blockerId === me ? b.blockedId : b.blockerId)));
      mutedSet = new Set(mutes.map((m) => m.mutedId));
      followingIds = new Set(fRows.map((f) => f.followingId));
    }

    let filtered = allPosts.filter((p) => {
      if (blockedSet.has(p.authorId) || mutedSet.has(p.authorId)) return false;
      if (!wantDrafts) {
        if (p.status === 'scheduled' && (!p.scheduledAt || new Date(p.scheduledAt) > now)) {
          return false;
        }
        if (
          (p.visibility === 'private' || p.authorPrivate) &&
          (!req.dbUser || (req.dbUser.id !== p.authorId && !followingIds.has(p.authorId) && req.dbUser.role !== 'admin'))
        ) {
          return false;
        }
      }
      return true;
    });

    if (category && category !== 'All') {
      filtered = filtered.filter((p) => p.category.toLowerCase() === category.toLowerCase());
    }

    if (isLookType(lookTypeFilter)) {
      filtered = filtered.filter((p) => p.lookType === lookTypeFilter);
    }

    if (hashtag) {
      filtered = filtered.filter((p) =>
        (p.hashtags || []).some((h) => h.toLowerCase().includes(hashtag)),
      );
    }

    if (tab === 'following' && req.dbUser) {
      const allowedAuthors = new Set(followingIds);
      allowedAuthors.add(req.dbUser.id);
      filtered = filtered.filter((p) => allowedAuthors.has(p.authorId));
    } else if (tab === 'trending') {
      filtered = [...filtered].sort(
        (a, b) =>
          b.likesCount + b.savesCount * 2 + b.sharesCount * 3 -
          (a.likesCount + a.savesCount * 2 + a.sharesCount * 3),
      );
    } else if (tab === 'latest') {
      filtered = [...filtered].sort(
        (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime(),
      );
    } else if (tab === 'for-you' && req.dbUser) {
      const interests = new Set((req.dbUser.fashionInterests || []).map((s) => s.toLowerCase()));
      filtered = [...filtered].sort((a, b) => {
        const scoreA =
          (interests.has(a.category.toLowerCase()) ? 150 : 0) + a.likesCount + a.savesCount;
        const scoreB =
          (interests.has(b.category.toLowerCase()) ? 150 : 0) + b.likesCount + b.savesCount;
        return scoreB - scoreA;
      });
    }

    const totalCount = filtered.length;
    const paged = filtered.slice(offset, offset + limit);
    const hasMore = offset + limit < totalCount;

    let likedIds = new Set<number>();
    let bookmarkedIds = new Set<number>();
    const myReactionsMap = new Map<number, string>();
    const reactionCountsMap = new Map<number, Record<string, number>>();

    if (paged.length > 0) {
      const postIds = paged.map((p) => p.id);
      const allReacts = await db
        .select({ postId: postReactions.postId, userId: postReactions.userId, emoji: postReactions.emoji })
        .from(postReactions)
        .where(inArray(postReactions.postId, postIds));

      for (const r of allReacts) {
        const emoji = normalizeReaction(r.emoji);
        if (!emoji) continue;
        const bucket = reactionCountsMap.get(r.postId) || {};
        bucket[emoji] = (bucket[emoji] || 0) + 1;
        reactionCountsMap.set(r.postId, bucket);
        if (req.dbUser && r.userId === req.dbUser.id) {
          myReactionsMap.set(r.postId, emoji);
        }
      }

      if (req.dbUser) {
        const [likes, saves] = await Promise.all([
          db
            .select({ postId: postLikes.postId })
            .from(postLikes)
            .where(and(eq(postLikes.userId, req.dbUser.id), inArray(postLikes.postId, postIds))),
          db
            .select({ postId: postBookmarks.postId })
            .from(postBookmarks)
            .where(and(eq(postBookmarks.userId, req.dbUser.id), inArray(postBookmarks.postId, postIds))),
        ]);
        likedIds = new Set(likes.map((l) => l.postId));
        bookmarkedIds = new Set(saves.map((s) => s.postId));
      }
    }

    // Trending hashtags + recommended creators for sidebar discovery
    const hashtagCounts = new Map<string, number>();
    for (const p of allPosts) {
      for (const raw of p.hashtags || []) {
        const h = raw.replace(/^#/, '').toLowerCase();
        if (h) hashtagCounts.set(h, (hashtagCounts.get(h) || 0) + 1);
      }
    }
    const trendingHashtags = [...hashtagCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8)
      .map(([tag, count]) => ({ tag, count }));

    const allCreators = await db
      .select({
        id: users.id,
        username: users.username,
        displayName: users.displayName,
        avatarUrl: users.avatarUrl,
        role: users.role,
        isVerified: users.isVerified,
        location: users.location,
        points: users.points,
      })
      .from(users)
      .where(eq(users.isActive, true))
      .orderBy(desc(users.points))
      .limit(8);

    const allFollows = await db.select().from(follows);
    const followerMap = new Map<number, number>();
    for (const f of allFollows) {
      followerMap.set(f.followingId, (followerMap.get(f.followingId) || 0) + 1);
    }

    const recommendedCreators = allCreators
      .filter((u) => !req.dbUser || u.id !== req.dbUser.id)
      .slice(0, 5)
      .map((u) => ({
        ...u,
        followersCount: followerMap.get(u.id) || 0,
        isFollowing: followingIds.has(u.id),
      }));

    const [catalog, [announcementSetting]] = await Promise.all([
      db.select().from(products),
      db
        .select()
        .from(platformSettings)
        .where(eq(platformSettings.key, 'platform_announcement'))
        .limit(1),
    ]);
    const productMap = new Map(catalog.map((p) => [p.id, p]));

    res.json({
      posts: paged.map((p) => ({
        ...p,
        isLiked: likedIds.has(p.id),
        isBookmarked: bookmarkedIds.has(p.id),
        isFollowingAuthor: followingIds.has(p.authorId),
        reactionsSummary: reactionCountsMap.get(p.id) || {},
        myReaction: myReactionsMap.get(p.id) || null,
        taggedProducts: (p.taggedProductIds || [])
          .map((pid) => productMap.get(pid))
          .filter(Boolean),
      })),
      hasMore,
      totalCount,
      trendingHashtags,
      recommendedCreators,
      announcement: announcementSetting?.value ?? '',
    });
  } catch (err) {
    console.error('Feed fetch error:', err);
    res.status(500).json({ error: 'Failed to load fashion feed.' });
  }
});

socialRouter.post('/posts', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const {
      title,
      caption,
      imageUrl,
      mediaUrls,
      videoUrl,
      category,
      lookType,
      occasion,
      wornPieces,
      hashtags,
      taggedProductIds,
      taggedCreatorUsernames,
      taggedBrandNames,
      isSponsored,
      sponsorBrandName,
      location,
      visibility,
      scheduledAt,
      status,
    } = req.body ?? {};

    const cleanTitle = typeof title === 'string' ? title.trim().slice(0, 140) : '';
    const cleanCaption = typeof caption === 'string' ? caption.trim().slice(0, 1000) : '';
    if (!cleanTitle || !cleanCaption) {
      res.status(400).json({ error: 'Give your look a title and a caption.' });
      return;
    }

    const photos = [imageUrl, ...(Array.isArray(mediaUrls) ? mediaUrls : [])]
      .map(safeLookImage)
      .filter((u): u is string => Boolean(u));
    const productIds = Array.isArray(taggedProductIds)
      ? [...new Set(taggedProductIds.map(Number).filter((n) => Number.isInteger(n) && n > 0))].slice(0, 8)
      : [];
    // A look built around a shop product may use that product's catalogue photo.
    if (!photos.length && productIds.length) {
      const [tagged] = await db
        .select({ imageUrl: products.imageUrl })
        .from(products)
        .where(eq(products.id, productIds[0]))
        .limit(1);
      if (tagged?.imageUrl) photos.push(tagged.imageUrl);
    }
    const uniquePhotos = [...new Set(photos)].slice(0, 5);
    if (!uniquePhotos.length) {
      res.status(400).json({ error: 'Add at least one photo of the look.' });
      return;
    }

    const styleCategory = category === undefined || category === '' ? 'Streetwear' : canonicalCategory(category);
    if (!styleCategory) {
      res.status(400).json({ error: 'Pick one of the FashionVerse style categories.' });
      return;
    }
    if (lookType !== undefined && !isLookType(lookType)) {
      res.status(400).json({ error: 'Pick a look type: OOTD, fit check, style tip, haul, GRWM or thrift find.' });
      return;
    }

    const pieces = sanitizeWornPieces(wornPieces);
    const tags = cleanHashtags(hashtags);
    const brandTags = Array.isArray(taggedBrandNames)
      ? taggedBrandNames.slice(0, 8).map((b) => String(b).trim().slice(0, 60)).filter(Boolean)
      : [];

    if (
      !isFashionRelated({
        title: cleanTitle,
        caption: cleanCaption,
        hashtags: tags,
        wornPieces: pieces,
        taggedProductIds: productIds,
        taggedBrandNames: brandTags,
      })
    ) {
      res.status(422).json({ error: OFF_TOPIC_ERROR, code: 'not_fashion' });
      return;
    }

    const scheduleDate = scheduledAt ? new Date(String(scheduledAt)) : null;
    const validSchedule = scheduleDate && !Number.isNaN(scheduleDate.getTime()) ? scheduleDate : null;
    const postStatus =
      status === 'draft' ? 'draft' : status === 'scheduled' && validSchedule ? 'scheduled' : 'published';

    const [created] = await db
      .insert(posts)
      .values({
        authorId: user.id,
        title: cleanTitle,
        caption: cleanCaption,
        imageUrl: uniquePhotos[0],
        mediaUrls: uniquePhotos,
        videoUrl: safeVideoUrl(videoUrl),
        category: styleCategory,
        lookType: isLookType(lookType) ? lookType : 'ootd',
        occasion: sanitizeOccasion(occasion),
        wornPieces: pieces,
        hashtags: tags,
        taggedProductIds: productIds,
        taggedCreatorUsernames: Array.isArray(taggedCreatorUsernames)
          ? taggedCreatorUsernames
              .slice(0, 8)
              .map((u) => String(u).replace(/^@/, '').trim().slice(0, 40))
              .filter(Boolean)
          : [],
        taggedBrandNames: brandTags,
        isSponsored: Boolean(isSponsored),
        sponsorBrandName: isSponsored ? String(sponsorBrandName || '').slice(0, 80) : '',
        location: String(location || user.location || '').slice(0, 80),
        visibility: visibility === 'private' ? 'private' : 'public',
        scheduledAt: postStatus === 'scheduled' ? validSchedule : null,
        status: postStatus,
      })
      .returning();

    if (postStatus === 'published') {
      await db
        .update(users)
        .set({ points: sql`${users.points} + 25` })
        .where(eq(users.id, user.id));
    }

    res.status(201).json({ post: created });
  } catch (err) {
    console.error('Create post error:', err);
    res.status(500).json({ error: 'Failed to publish post.' });
  }
});

socialRouter.put('/posts/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;
    const [existing] = await db.select().from(posts).where(eq(posts.id, postId)).limit(1);
    if (!existing) {
      res.status(404).json({ error: 'Post not found.' });
      return;
    }
    if (existing.authorId !== user.id && user.role !== 'admin') {
      res.status(403).json({ error: 'You can only edit your own posts.' });
      return;
    }

    const { title, caption, category, hashtags, status, taggedProductIds, visibility, lookType, occasion, wornPieces } =
      req.body ?? {};
    if (category !== undefined && !canonicalCategory(category)) {
      res.status(400).json({ error: 'Pick one of the FashionVerse style categories.' });
      return;
    }
    if (lookType !== undefined && !isLookType(lookType)) {
      res.status(400).json({ error: 'Pick a valid look type.' });
      return;
    }
    const [updated] = await db
      .update(posts)
      .set({
        title: typeof title === 'string' && title.trim() ? title.slice(0, 140) : existing.title,
        caption: typeof caption === 'string' && caption.trim() ? caption.slice(0, 1000) : existing.caption,
        category: canonicalCategory(category) ?? existing.category,
        lookType: isLookType(lookType) ? lookType : existing.lookType,
        occasion: occasion !== undefined ? sanitizeOccasion(occasion) : existing.occasion,
        wornPieces: wornPieces !== undefined ? sanitizeWornPieces(wornPieces) : existing.wornPieces,
        hashtags: Array.isArray(hashtags) ? cleanHashtags(hashtags) : existing.hashtags,
        taggedProductIds: Array.isArray(taggedProductIds)
          ? taggedProductIds.map(Number).filter((n) => Number.isInteger(n) && n > 0).slice(0, 8)
          : existing.taggedProductIds,
        visibility: visibility === 'private' || visibility === 'public' ? visibility : existing.visibility,
        status: status === 'draft' || status === 'published' || status === 'scheduled' ? status : existing.status,
        updatedAt: new Date(),
      })
      .where(eq(posts.id, postId))
      .returning();

    res.json({ post: updated });
  } catch (err) {
    console.error('Update post error:', err);
    res.status(500).json({ error: 'Failed to update post.' });
  }
});

socialRouter.post('/posts/:id/share', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;
    const { repost } = req.body ?? {};

    const visible = await loadVisiblePost(postId, user);
    if (!visible) {
      res.status(404).json({ error: 'Post not found.' });
      return;
    }
    const original = visible.post;
    const followersOnly = original.visibility === 'private' || visible.author.privacyPrivate;
    if (repost && (followersOnly || original.status !== 'published')) {
      res.status(403).json({ error: 'Only public looks can be reposted.' });
      return;
    }
    if (repost) {
      const [already] = await db
        .select()
        .from(posts)
        .where(and(eq(posts.authorId, user.id), eq(posts.repostOfPostId, original.id), inArray(posts.status, ['published', 'scheduled'])))
        .limit(1);
      if (already) {
        res.json({ sharesCount: original.sharesCount, repost: already, alreadyReposted: true });
        return;
      }
    }

    const [updated] = await db
      .update(posts)
      .set({ sharesCount: sql`${posts.sharesCount} + 1` })
      .where(eq(posts.id, postId))
      .returning();

    let createdRepost = null;
    if (repost) {
      const [author] = await db.select().from(users).where(eq(users.id, original.authorId)).limit(1);
      [createdRepost] = await db
        .insert(posts)
        .values({
          authorId: user.id,
          title: `Repost: ${original.title}`.slice(0, 140),
          caption: `Shared from @${author?.username || 'creator'} — ${original.caption}`.slice(0, 1000),
          imageUrl: original.imageUrl,
          mediaUrls: original.mediaUrls,
          category: original.category,
          lookType: original.lookType,
          occasion: original.occasion,
          wornPieces: original.wornPieces,
          hashtags: original.hashtags,
          taggedProductIds: original.taggedProductIds,
          repostOfPostId: original.id,
          status: 'published',
        })
        .returning();
    }

    res.json({ sharesCount: updated?.sharesCount ?? 1, repost: createdRepost });
  } catch (err) {
    console.error('Share post error:', err);
    res.status(500).json({ error: 'Failed to share post.' });
  }
});

socialRouter.delete('/posts/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;
    const [existing] = await db.select().from(posts).where(eq(posts.id, postId)).limit(1);
    if (!existing) {
      res.status(404).json({ error: 'Post not found.' });
      return;
    }
    if (existing.authorId !== user.id && user.role !== 'admin' && user.role !== 'moderator') {
      res.status(403).json({ error: 'You can only delete your own posts.' });
      return;
    }
    await db.delete(posts).where(eq(posts.id, postId));
    res.json({ deleted: true });
  } catch (err) {
    console.error('Delete post error:', err);
    res.status(500).json({ error: 'Failed to delete post.' });
  }
});

/** Viewer-scoped guard for post interactions: 404 when the post is missing or hidden from this user. */
async function requireVisiblePost(req: AuthRequest, res: import('express').Response) {
  const row = await loadVisiblePost(Number(req.params.id), req.dbUser);
  if (!row || row.post.status === 'draft') {
    res.status(404).json({ error: 'Post not found.' });
    return null;
  }
  return row.post;
}

socialRouter.post('/posts/:id/like', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const post = await requireVisiblePost(req, res);
    if (!post) return;
    const postId = post.id;

    // Insert-or-delete decides the toggle; the counter moves only when a row really changed.
    const result = await db.transaction(async (tx) => {
      const removed = await tx
        .delete(postLikes)
        .where(and(eq(postLikes.postId, postId), eq(postLikes.userId, user.id)))
        .returning({ id: postLikes.id });
      if (removed.length > 0) {
        const [u] = await tx
          .update(posts)
          .set({ likesCount: sql`GREATEST(0, ${posts.likesCount} - 1)` })
          .where(eq(posts.id, postId))
          .returning({ likesCount: posts.likesCount });
        return { liked: false, likesCount: u?.likesCount ?? 0, added: false };
      }
      const inserted = await tx
        .insert(postLikes)
        .values({ postId, userId: user.id })
        .onConflictDoNothing()
        .returning({ id: postLikes.id });
      if (inserted.length === 0) {
        const [p] = await tx.select({ likesCount: posts.likesCount }).from(posts).where(eq(posts.id, postId));
        return { liked: true, likesCount: p?.likesCount ?? 0, added: false };
      }
      const [u] = await tx
        .update(posts)
        .set({ likesCount: sql`${posts.likesCount} + 1` })
        .where(eq(posts.id, postId))
        .returning({ likesCount: posts.likesCount });
      return { liked: true, likesCount: u?.likesCount ?? 1, added: true };
    });

    if (result.added && post.authorId !== user.id) {
      await db.insert(notifications).values({
        userId: post.authorId,
        type: 'like',
        title: 'New Like on Your Look',
        body: `${user.displayName} liked "${post.title}"`,
      });
    }

    res.json({ liked: result.liked, likesCount: result.likesCount });
  } catch (err) {
    console.error('Like error:', err);
    res.status(500).json({ error: 'Failed to update like.' });
  }
});

socialRouter.post('/posts/:id/react', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const requested = String(req.body?.emoji || '').trim();
    const emoji = FASHION_REACTIONS.find((r) => r.emoji === requested)?.emoji;
    if (!emoji) {
      res.status(400).json({
        error: `Choose a fashion reaction: ${FASHION_REACTIONS.map((r) => `${r.emoji} ${r.label}`).join(', ')}.`,
      });
      return;
    }
    const post = await requireVisiblePost(req, res);
    if (!post) return;
    const postId = post.id;

    const myReaction = await db.transaction(async (tx) => {
      const [existing] = await tx
        .select()
        .from(postReactions)
        .where(and(eq(postReactions.postId, postId), eq(postReactions.userId, user.id)))
        .limit(1);
      if (existing && normalizeReaction(existing.emoji) === emoji) {
        await tx.delete(postReactions).where(eq(postReactions.id, existing.id));
        return null;
      }
      // Upsert on (postId, userId): two quick taps can't create a duplicate or a 500.
      await tx
        .insert(postReactions)
        .values({ postId, userId: user.id, emoji })
        .onConflictDoUpdate({ target: [postReactions.postId, postReactions.userId], set: { emoji } });
      return emoji;
    });

    const allReacts = await db.select({ emoji: postReactions.emoji }).from(postReactions).where(eq(postReactions.postId, postId));
    const reactionsSummary = summarizeReactions(allReacts.map((r) => r.emoji));
    res.json({ myReaction, reactionsSummary });
  } catch (err) {
    console.error('Post react error:', err);
    res.status(500).json({ error: 'Failed to update reaction.' });
  }
});

/**
 * Bookmark toggle. Body: { collectionName?, remove? }.
 * - remove: true always unsaves.
 * - Saved already and a different collectionName: moves it to that collection.
 * - Otherwise toggles.
 */
socialRouter.post('/posts/:id/bookmark', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const rawName = typeof req.body?.collectionName === 'string' ? req.body.collectionName.trim().slice(0, 60) : '';
    const collectionName = rawName || 'Saved Looks';
    const forceRemove = req.body?.remove === true;
    const post = await requireVisiblePost(req, res);
    if (!post) return;
    const postId = post.id;

    const result = await db.transaction(async (tx) => {
      const [existing] = await tx
        .select()
        .from(postBookmarks)
        .where(and(eq(postBookmarks.postId, postId), eq(postBookmarks.userId, user.id)))
        .limit(1);

      if (existing && !forceRemove && rawName && existing.collectionName !== collectionName) {
        await tx.update(postBookmarks).set({ collectionName }).where(eq(postBookmarks.id, existing.id));
        const [p] = await tx.select({ savesCount: posts.savesCount }).from(posts).where(eq(posts.id, postId));
        return { bookmarked: true, savesCount: p?.savesCount ?? 1, collectionName };
      }

      if (existing || forceRemove) {
        const removed = await tx
          .delete(postBookmarks)
          .where(and(eq(postBookmarks.postId, postId), eq(postBookmarks.userId, user.id)))
          .returning({ id: postBookmarks.id });
        const [p] = removed.length
          ? await tx
              .update(posts)
              .set({ savesCount: sql`GREATEST(0, ${posts.savesCount} - 1)` })
              .where(eq(posts.id, postId))
              .returning({ savesCount: posts.savesCount })
          : await tx.select({ savesCount: posts.savesCount }).from(posts).where(eq(posts.id, postId));
        return { bookmarked: false, savesCount: p?.savesCount ?? 0 };
      }

      const inserted = await tx
        .insert(postBookmarks)
        .values({ postId, userId: user.id, collectionName })
        .onConflictDoNothing()
        .returning({ id: postBookmarks.id });
      const [p] = inserted.length
        ? await tx
            .update(posts)
            .set({ savesCount: sql`${posts.savesCount} + 1` })
            .where(eq(posts.id, postId))
            .returning({ savesCount: posts.savesCount })
        : await tx.select({ savesCount: posts.savesCount }).from(posts).where(eq(posts.id, postId));
      return { bookmarked: true, savesCount: p?.savesCount ?? 1, collectionName };
    });
    res.json(result);
  } catch (err) {
    console.error('Bookmark error:', err);
    res.status(500).json({ error: 'Failed to update bookmark.' });
  }
});

socialRouter.get('/posts/:id/comments', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const visible = await loadVisiblePost(Number(req.params.id), req.dbUser);
    if (!visible || visible.post.status === 'draft') {
      res.status(404).json({ error: 'Post not found.' });
      return;
    }
    const postId = visible.post.id;
    const hidden = await blockedEitherWay(req.dbUser?.id);
    const rows = await db
      .select({
        id: postComments.id,
        postId: postComments.postId,
        authorId: postComments.authorId,
        content: postComments.content,
        parentId: postComments.parentId,
        createdAt: postComments.createdAt,
        authorUsername: users.username,
        authorDisplayName: users.displayName,
        authorAvatarUrl: users.avatarUrl,
      })
      .from(postComments)
      .innerJoin(users, eq(postComments.authorId, users.id))
      .where(and(eq(postComments.postId, postId), eq(users.isSuspended, false), eq(users.isActive, true)))
      .orderBy(desc(postComments.createdAt))
      .limit(500);

    res.json({
      comments: rows.filter((c) => !hidden.has(c.authorId)).map(({ authorId: _a, ...c }) => c),
    });
  } catch (err) {
    console.error('Comments error:', err);
    res.status(500).json({ error: 'Failed to load comments.' });
  }
});

socialRouter.post('/posts/:id/comments', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const content = typeof req.body?.content === 'string' ? req.body.content.trim() : '';
    if (!content) {
      res.status(400).json({ error: 'Comment text cannot be empty.' });
      return;
    }
    const post = await requireVisiblePost(req, res);
    if (!post) return;
    const postId = post.id;

    let parentId: number | null = null;
    if (req.body?.parentId !== undefined && req.body?.parentId !== null && req.body?.parentId !== '') {
      const pid = Number(req.body.parentId);
      if (!Number.isInteger(pid) || pid < 1 || pid > 2147483647) {
        res.status(400).json({ error: 'Invalid reply target.' });
        return;
      }
      const [parent] = await db
        .select({ id: postComments.id })
        .from(postComments)
        .where(and(eq(postComments.id, pid), eq(postComments.postId, postId)))
        .limit(1);
      if (!parent) {
        res.status(400).json({ error: 'You can only reply to a comment on the same look.' });
        return;
      }
      parentId = pid;
    }

    const created = await db.transaction(async (tx) => {
      const [row] = await tx
        .insert(postComments)
        .values({ postId, authorId: user.id, parentId, content: content.slice(0, 600) })
        .returning();
      await tx
        .update(posts)
        .set({ commentsCount: sql`${posts.commentsCount} + 1` })
        .where(eq(posts.id, postId));
      return row;
    });

    if (post.authorId !== user.id) {
      await db.insert(notifications).values({
        userId: post.authorId,
        type: 'comment',
        title: 'New Comment',
        body: `${user.displayName}: "${content.slice(0, 60)}"`,
      });
    }

    res.status(201).json({
      comment: {
        ...created,
        authorUsername: user.username,
        authorDisplayName: user.displayName,
        authorAvatarUrl: user.avatarUrl,
      },
    });
  } catch (err) {
    console.error('Add comment error:', err);
    res.status(500).json({ error: 'Failed to post comment.' });
  }
});

socialRouter.post('/users/:id/follow', requireAuth, async (req: AuthRequest, res) => {
  try {
    const targetId = Number(req.params.id);
    const user = req.dbUser!;
    if (targetId === user.id) {
      res.status(400).json({ error: 'You cannot follow yourself.' });
      return;
    }
    const [target] = await db
      .select({ id: users.id, isSuspended: users.isSuspended, isActive: users.isActive })
      .from(users)
      .where(eq(users.id, targetId))
      .limit(1);
    if (!target || target.isSuspended || !target.isActive) {
      res.status(404).json({ error: 'User not found.' });
      return;
    }

    const removed = await db
      .delete(follows)
      .where(and(eq(follows.followerId, user.id), eq(follows.followingId, targetId)))
      .returning({ id: follows.id });

    let following = false;
    if (removed.length === 0) {
      if (await isBlockedEitherWay(user.id, targetId)) {
        res.status(403).json({ error: 'You cannot follow this account.' });
        return;
      }
      const inserted = await db
        .insert(follows)
        .values({ followerId: user.id, followingId: targetId })
        .onConflictDoNothing()
        .returning({ id: follows.id });
      if (inserted.length > 0) {
        await db.insert(notifications).values({
          userId: targetId,
          type: 'follow',
          title: 'New Follower',
          body: `${user.displayName} (@${user.username}) started following you.`,
        });
      }
      following = true;
    }

    const [[targetFollowers], [myFollowing]] = await Promise.all([
      db.select({ n: sql<number>`count(*)::int` }).from(follows).where(eq(follows.followingId, targetId)),
      db.select({ n: sql<number>`count(*)::int` }).from(follows).where(eq(follows.followerId, user.id)),
    ]);

    res.json({
      following,
      targetFollowersCount: targetFollowers?.n ?? 0,
      myFollowingCount: myFollowing?.n ?? 0,
    });
  } catch (err) {
    console.error('Follow error:', err);
    res.status(500).json({ error: 'Failed to toggle follow.' });
  }
});

socialRouter.get('/bookmarks', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const collectionFilter = String(req.query.collection || '').trim();
    const rows = await db
      .select({
        id: posts.id,
        title: posts.title,
        caption: posts.caption,
        imageUrl: posts.imageUrl,
        category: posts.category,
        collectionName: postBookmarks.collectionName,
        authorDisplayName: users.displayName,
        authorUsername: users.username,
      })
      .from(postBookmarks)
      .innerJoin(posts, eq(postBookmarks.postId, posts.id))
      .innerJoin(users, eq(posts.authorId, users.id))
      .where(
        and(
          eq(postBookmarks.userId, user.id),
          // A saved look stays listed only while the saver can still see it.
          or(
            eq(posts.authorId, user.id),
            and(
              eq(posts.status, 'published'),
              eq(users.isSuspended, false),
              eq(users.isActive, true),
              sql`NOT EXISTS (SELECT 1 FROM blocked_users b WHERE (b.blocker_id = ${user.id} AND b.blocked_id = ${posts.authorId}) OR (b.blocker_id = ${posts.authorId} AND b.blocked_id = ${user.id}))`,
              or(
                and(eq(posts.visibility, 'public'), eq(users.privacyPrivate, false)),
                sql`EXISTS (SELECT 1 FROM follows f WHERE f.follower_id = ${user.id} AND f.following_id = ${posts.authorId})`,
              ),
            ),
          ),
        ),
      )
      .orderBy(desc(postBookmarks.createdAt))
      .limit(500);

    const collections = Array.from(new Set(rows.map((r) => r.collectionName)));
    const filtered = collectionFilter && collectionFilter !== 'All'
      ? rows.filter((r) => r.collectionName === collectionFilter)
      : rows;

    res.json({ bookmarks: filtered, collections });
  } catch (err) {
    console.error('Bookmarks error:', err);
    res.status(500).json({ error: 'Failed to load saved collections.' });
  }
});

socialRouter.get('/search', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const q = String(req.query.q || '').trim().slice(0, 80);
    if (!q) {
      res.json({ posts: [], creators: [], brands: [], products: [], communities: [] });
      return;
    }
    // Escape LIKE wildcards so "%" or "_" search for themselves.
    const pattern = `%${q.replace(/[\\%_]/g, (c) => `\\${c}`)}%`;
    const hidden = await blockedEitherWay(req.dbUser?.id);
    const hiddenIds = [...hidden];

    const [matchedPosts, matchedUsers, matchedBrands, matchedProducts, matchedCommunities] =
      await Promise.all([
        db
          .select({ post: posts })
          .from(posts)
          .innerJoin(users, eq(posts.authorId, users.id))
          .where(
            and(
              or(ilike(posts.title, pattern), ilike(posts.caption, pattern), ilike(posts.category, pattern)),
              eq(posts.status, 'published'),
              eq(posts.visibility, 'public'),
              eq(users.privacyPrivate, false),
              eq(users.isSuspended, false),
              eq(users.isActive, true),
              hiddenIds.length ? notInArray(posts.authorId, hiddenIds) : undefined,
            ),
          )
          .orderBy(desc(posts.createdAt))
          .limit(10)
          .then((rows) => rows.map((r) => r.post)),
        db
          .select({
            id: users.id,
            username: users.username,
            displayName: users.displayName,
            role: users.role,
            avatarUrl: users.avatarUrl,
            isVerified: users.isVerified,
            bio: users.bio,
          })
          .from(users)
          .where(
            and(
              or(ilike(users.displayName, pattern), ilike(users.username, pattern), ilike(users.bio, pattern)),
              eq(users.isSuspended, false),
              eq(users.isActive, true),
              hiddenIds.length ? notInArray(users.id, hiddenIds) : undefined,
            ),
          )
          .limit(12),
        db
          .select()
          .from(brands)
          .where(or(ilike(brands.name, pattern), ilike(brands.category, pattern)))
          .limit(10),
        db
          .select()
          .from(products)
          .where(or(ilike(products.name, pattern), ilike(products.category, pattern)))
          .limit(10),
        db
          .select()
          .from(communities)
          .where(or(ilike(communities.name, pattern), ilike(communities.category, pattern)))
          .limit(10),
      ]);

    res.json({
      posts: matchedPosts,
      creators: matchedUsers,
      brands: matchedBrands,
      products: matchedProducts,
      communities: matchedCommunities,
    });
  } catch (err) {
    console.error('Search error:', err);
    res.status(500).json({ error: 'Search failed.' });
  }
});

socialRouter.get('/notifications', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const rows = await db
      .select()
      .from(notifications)
      .where(eq(notifications.userId, user.id))
      .orderBy(desc(notifications.createdAt))
      .limit(40);
    const unreadCount = rows.filter((n) => !n.isRead).length;
    res.json({ notifications: rows, unreadCount });
  } catch (err) {
    console.error('Notifications error:', err);
    res.status(500).json({ error: 'Failed to load notifications.' });
  }
});

socialRouter.post('/notifications/read-all', requireAuth, async (req: AuthRequest, res) => {
  try {
    await db
      .update(notifications)
      .set({ isRead: true })
      .where(eq(notifications.userId, req.dbUser!.id));
    res.json({ ok: true });
  } catch (err) {
    console.error('Mark read error:', err);
    res.status(500).json({ error: 'Failed to update notifications.' });
  }
});

socialRouter.post('/reports', requireAuth, async (req: AuthRequest, res) => {
  try {
    const { targetType, targetId, reason } = req.body ?? {};
    const REPORT_TARGETS = ['post', 'comment', 'user', 'product', 'story', 'message', 'listing', 'community'];
    const tid = Number(targetId);
    const why = typeof reason === 'string' ? reason.trim() : '';
    if (!REPORT_TARGETS.includes(String(targetType)) || !Number.isInteger(tid) || tid < 1 || tid > 2147483647 || !why) {
      res.status(400).json({ error: `Send targetType (${REPORT_TARGETS.join(', ')}), a numeric targetId and a reason.` });
      return;
    }
    // One open report per person per target is enough for moderators.
    const [dup] = await db
      .select({ id: reports.id })
      .from(reports)
      .where(and(eq(reports.reporterId, req.dbUser!.id), eq(reports.targetType, String(targetType)), eq(reports.targetId, tid), eq(reports.status, 'open')))
      .limit(1);
    if (dup) {
      res.status(200).json({ report: dup, duplicate: true });
      return;
    }
    const [created] = await db
      .insert(reports)
      .values({
        reporterId: req.dbUser!.id,
        targetType: String(targetType),
        targetId: tid,
        reason: why.slice(0, 500),
      })
      .returning();
    res.status(201).json({ report: created });
  } catch (err) {
    console.error('Report error:', err);
    res.status(500).json({ error: 'Failed to submit report.' });
  }
});
