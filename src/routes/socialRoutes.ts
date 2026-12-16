import { Router } from 'express';
import { and, desc, eq, ilike, inArray, or, sql } from 'drizzle-orm';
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

export const socialRouter = Router();

socialRouter.get('/feed', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const tab = String(req.query.tab || 'for-you');
    const category = String(req.query.category || 'All');
    const hashtag = String(req.query.hashtag || '').trim().toLowerCase();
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
      })
      .from(posts)
      .innerJoin(users, eq(posts.authorId, users.id))
      .where(
        wantDrafts
          ? and(eq(posts.authorId, req.dbUser!.id), inArray(posts.status, ['draft', 'scheduled']))
          : inArray(posts.status, ['published', 'scheduled']),
      )
      .orderBy(desc(posts.createdAt))
      .limit(100);

    // Exclude blocked/muted users and un-triggered scheduled or private posts
    let blockedSet = new Set<number>();
    let mutedSet = new Set<number>();
    let followingIds = new Set<number>();
    if (req.dbUser) {
      const [blocks, mutes, fRows] = await Promise.all([
        db
          .select({ blockedId: blockedUsers.blockedId })
          .from(blockedUsers)
          .where(eq(blockedUsers.blockerId, req.dbUser.id)),
        db
          .select({ mutedId: mutedUsers.mutedId })
          .from(mutedUsers)
          .where(eq(mutedUsers.muterId, req.dbUser.id)),
        db
          .select({ followingId: follows.followingId })
          .from(follows)
          .where(eq(follows.followerId, req.dbUser.id)),
      ]);
      blockedSet = new Set(blocks.map((b) => b.blockedId));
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
          p.visibility === 'private' &&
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
        const bucket = reactionCountsMap.get(r.postId) || {};
        bucket[r.emoji] = (bucket[r.emoji] || 0) + 1;
        reactionCountsMap.set(r.postId, bucket);
        if (req.dbUser && r.userId === req.dbUser.id) {
          myReactionsMap.set(r.postId, r.emoji);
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
      for (const h of p.hashtags || []) {
        hashtagCounts.set(h, (hashtagCounts.get(h) || 0) + 1);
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

    if (!title || !caption) {
      res.status(400).json({ error: 'Title and caption are required.' });
      return;
    }

    const postStatus =
      status === 'draft' ? 'draft' : status === 'scheduled' && scheduledAt ? 'scheduled' : 'published';

    const [created] = await db
      .insert(posts)
      .values({
        authorId: user.id,
        title: String(title).slice(0, 140),
        caption: String(caption).slice(0, 1000),
        imageUrl: String(imageUrl || '/src/assets/images/look_minimal_monochrome_1797397571025.jpg'),
        mediaUrls: Array.isArray(mediaUrls) ? mediaUrls.slice(0, 5).map(String) : [],
        videoUrl: typeof videoUrl === 'string' ? videoUrl.slice(0, 300) : '',
        category: String(category || 'Streetwear'),
        hashtags: Array.isArray(hashtags) ? hashtags.slice(0, 8) : [],
        taggedProductIds: Array.isArray(taggedProductIds) ? taggedProductIds.map(Number) : [],
        taggedCreatorUsernames: Array.isArray(taggedCreatorUsernames)
          ? taggedCreatorUsernames.slice(0, 8).map((u) => String(u).replace(/^@/, '').trim())
          : [],
        taggedBrandNames: Array.isArray(taggedBrandNames)
          ? taggedBrandNames.slice(0, 8).map(String)
          : [],
        isSponsored: Boolean(isSponsored),
        sponsorBrandName: isSponsored ? String(sponsorBrandName || '').slice(0, 80) : '',
        location: String(location || user.location || '').slice(0, 80),
        visibility: visibility === 'private' ? 'private' : 'public',
        scheduledAt: scheduledAt ? new Date(String(scheduledAt)) : null,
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

    const { title, caption, category, hashtags, status, taggedProductIds, visibility } = req.body ?? {};
    const [updated] = await db
      .update(posts)
      .set({
        title: typeof title === 'string' && title.trim() ? title.slice(0, 140) : existing.title,
        caption: typeof caption === 'string' && caption.trim() ? caption.slice(0, 1000) : existing.caption,
        category: typeof category === 'string' ? category : existing.category,
        hashtags: Array.isArray(hashtags) ? hashtags.slice(0, 8) : existing.hashtags,
        taggedProductIds: Array.isArray(taggedProductIds) ? taggedProductIds.map(Number) : existing.taggedProductIds,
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

    const [original] = await db.select().from(posts).where(eq(posts.id, postId)).limit(1);
    if (!original) {
      res.status(404).json({ error: 'Post not found.' });
      return;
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
          category: original.category,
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

socialRouter.post('/posts/:id/like', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;

    const existing = await db
      .select()
      .from(postLikes)
      .where(and(eq(postLikes.postId, postId), eq(postLikes.userId, user.id)))
      .limit(1);

    if (existing.length > 0) {
      await db
        .delete(postLikes)
        .where(and(eq(postLikes.postId, postId), eq(postLikes.userId, user.id)));
      const [updated] = await db
        .update(posts)
        .set({ likesCount: sql`GREATEST(0, ${posts.likesCount} - 1)` })
        .where(eq(posts.id, postId))
        .returning();
      res.json({ liked: false, likesCount: updated?.likesCount ?? 0 });
      return;
    }

    await db.insert(postLikes).values({ postId, userId: user.id });
    const [updated] = await db
      .update(posts)
      .set({ likesCount: sql`${posts.likesCount} + 1` })
      .where(eq(posts.id, postId))
      .returning();

    if (updated && updated.authorId !== user.id) {
      await db.insert(notifications).values({
        userId: updated.authorId,
        type: 'like',
        title: 'New Like on Your Look',
        body: `${user.displayName} liked "${updated.title}"`,
      });
    }

    res.json({ liked: true, likesCount: updated?.likesCount ?? 1 });
  } catch (err) {
    console.error('Like error:', err);
    res.status(500).json({ error: 'Failed to update like.' });
  }
});

socialRouter.post('/posts/:id/react', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;
    const emoji = String(req.body?.emoji || '').trim();
    const allowed = ['🔥', '✨', '💜', '👏'];
    if (!allowed.includes(emoji)) {
      res.status(400).json({ error: 'Choose a valid fashion reaction emoji.' });
      return;
    }

    const existing = await db
      .select()
      .from(postReactions)
      .where(and(eq(postReactions.postId, postId), eq(postReactions.userId, user.id)))
      .limit(1);

    let myReaction: string | null = emoji;
    if (existing.length > 0 && existing[0].emoji === emoji) {
      await db
        .delete(postReactions)
        .where(and(eq(postReactions.postId, postId), eq(postReactions.userId, user.id)));
      myReaction = null;
    } else if (existing.length > 0) {
      await db
        .update(postReactions)
        .set({ emoji })
        .where(and(eq(postReactions.postId, postId), eq(postReactions.userId, user.id)));
    } else {
      await db.insert(postReactions).values({ postId, userId: user.id, emoji });
    }

    const allReacts = await db.select().from(postReactions).where(eq(postReactions.postId, postId));
    const reactionsSummary: Record<string, number> = {};
    for (const r of allReacts) {
      reactionsSummary[r.emoji] = (reactionsSummary[r.emoji] || 0) + 1;
    }
    res.json({ myReaction, reactionsSummary });
  } catch (err) {
    console.error('Post react error:', err);
    res.status(500).json({ error: 'Failed to update reaction.' });
  }
});

socialRouter.post('/posts/:id/bookmark', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;
    const collectionName = String(req.body?.collectionName || 'Saved Looks').slice(0, 60);

    const existing = await db
      .select()
      .from(postBookmarks)
      .where(and(eq(postBookmarks.postId, postId), eq(postBookmarks.userId, user.id)))
      .limit(1);

    if (existing.length > 0) {
      if (req.body?.collectionName && existing[0].collectionName !== collectionName) {
        await db
          .update(postBookmarks)
          .set({ collectionName })
          .where(and(eq(postBookmarks.postId, postId), eq(postBookmarks.userId, user.id)));
        const [p] = await db.select().from(posts).where(eq(posts.id, postId)).limit(1);
        res.json({ bookmarked: true, savesCount: p?.savesCount ?? 1, collectionName });
        return;
      }
      await db
        .delete(postBookmarks)
        .where(and(eq(postBookmarks.postId, postId), eq(postBookmarks.userId, user.id)));
      const [updated] = await db
        .update(posts)
        .set({ savesCount: sql`GREATEST(0, ${posts.savesCount} - 1)` })
        .where(eq(posts.id, postId))
        .returning();
      res.json({ bookmarked: false, savesCount: updated?.savesCount ?? 0 });
      return;
    }

    await db.insert(postBookmarks).values({ postId, userId: user.id, collectionName });
    const [updated] = await db
      .update(posts)
      .set({ savesCount: sql`${posts.savesCount} + 1` })
      .where(eq(posts.id, postId))
      .returning();
    res.json({ bookmarked: true, savesCount: updated?.savesCount ?? 1, collectionName });
  } catch (err) {
    console.error('Bookmark error:', err);
    res.status(500).json({ error: 'Failed to update bookmark.' });
  }
});

socialRouter.get('/posts/:id/comments', async (req, res) => {
  try {
    const postId = Number(req.params.id);
    const rows = await db
      .select({
        id: postComments.id,
        postId: postComments.postId,
        content: postComments.content,
        parentId: postComments.parentId,
        createdAt: postComments.createdAt,
        authorUsername: users.username,
        authorDisplayName: users.displayName,
        authorAvatarUrl: users.avatarUrl,
      })
      .from(postComments)
      .innerJoin(users, eq(postComments.authorId, users.id))
      .where(eq(postComments.postId, postId))
      .orderBy(desc(postComments.createdAt));

    res.json({ comments: rows });
  } catch (err) {
    console.error('Comments error:', err);
    res.status(500).json({ error: 'Failed to load comments.' });
  }
});

socialRouter.post('/posts/:id/comments', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const user = req.dbUser!;
    const content = String(req.body?.content || '').trim();
    if (!content) {
      res.status(400).json({ error: 'Comment text cannot be empty.' });
      return;
    }

    const [created] = await db
      .insert(postComments)
      .values({
        postId,
        authorId: user.id,
        parentId: req.body?.parentId ? Number(req.body.parentId) : null,
        content: content.slice(0, 600),
      })
      .returning();

    const [updatedPost] = await db
      .update(posts)
      .set({ commentsCount: sql`${posts.commentsCount} + 1` })
      .where(eq(posts.id, postId))
      .returning();

    if (updatedPost && updatedPost.authorId !== user.id) {
      await db.insert(notifications).values({
        userId: updatedPost.authorId,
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

    const existing = await db
      .select()
      .from(follows)
      .where(and(eq(follows.followerId, user.id), eq(follows.followingId, targetId)))
      .limit(1);

    let following = false;
    if (existing.length > 0) {
      await db
        .delete(follows)
        .where(and(eq(follows.followerId, user.id), eq(follows.followingId, targetId)));
      following = false;
    } else {
      await db.insert(follows).values({ followerId: user.id, followingId: targetId });
      await db.insert(notifications).values({
        userId: targetId,
        type: 'follow',
        title: 'New Follower',
        body: `${user.displayName} (@${user.username}) started following you.`,
      });
      following = true;
    }

    const [targetFollowers, myFollowing] = await Promise.all([
      db.select({ id: follows.id }).from(follows).where(eq(follows.followingId, targetId)),
      db.select({ id: follows.id }).from(follows).where(eq(follows.followerId, user.id)),
    ]);

    res.json({
      following,
      targetFollowersCount: targetFollowers.length,
      myFollowingCount: myFollowing.length,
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
      .where(eq(postBookmarks.userId, user.id))
      .orderBy(desc(postBookmarks.createdAt));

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

socialRouter.get('/search', async (req, res) => {
  try {
    await ensureSeeded();
    const q = String(req.query.q || '').trim();
    if (!q) {
      res.json({ posts: [], creators: [], brands: [], products: [], communities: [] });
      return;
    }
    const pattern = `%${q}%`;

    const [matchedPosts, matchedUsers, matchedBrands, matchedProducts, matchedCommunities] =
      await Promise.all([
        db
          .select()
          .from(posts)
          .where(or(ilike(posts.title, pattern), ilike(posts.caption, pattern), ilike(posts.category, pattern)))
          .limit(10),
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
          .where(or(ilike(users.displayName, pattern), ilike(users.username, pattern), ilike(users.bio, pattern)))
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
    if (!targetType || !targetId || !reason) {
      res.status(400).json({ error: 'targetType, targetId, and reason are required.' });
      return;
    }
    const [created] = await db
      .insert(reports)
      .values({
        reporterId: req.dbUser!.id,
        targetType: String(targetType),
        targetId: Number(targetId),
        reason: String(reason).slice(0, 500),
      })
      .returning();
    res.status(201).json({ report: created });
  } catch (err) {
    console.error('Report error:', err);
    res.status(500).json({ error: 'Failed to submit report.' });
  }
});
