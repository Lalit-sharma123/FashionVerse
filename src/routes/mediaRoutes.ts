import { Router } from 'express';
import { and, desc, eq, gt, inArray, or } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { blockedUsers, brands, follows, products, stories, storyViews, users } from '../db/schema.ts';
import { isStoryKind } from '../lib/fashionSocial.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { UploadError, isUploadUrl, saveImageUpload } from '../services/uploadService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const mediaRouter = validateIdParams(Router());

const STORY_LIFETIME_MS = 24 * 60 * 60 * 1000;
const MAX_ACTIVE_STORIES = 30;

/** Ids of users this user has blocked or been blocked by. */
async function blockedIdsFor(userId: number): Promise<Set<number>> {
  const rows = await db
    .select({ blockerId: blockedUsers.blockerId, blockedId: blockedUsers.blockedId })
    .from(blockedUsers)
    .where(or(eq(blockedUsers.blockerId, userId), eq(blockedUsers.blockedId, userId)));
  return new Set(rows.map((r) => (r.blockerId === userId ? r.blockedId : r.blockerId)));
}

// --- Image upload ---

mediaRouter.post('/uploads', requireAuth, async (req: AuthRequest, res) => {
  try {
    const url = await saveImageUpload(req.body?.dataUrl);
    res.status(201).json({ url });
  } catch (err) {
    if (err instanceof UploadError) {
      res.status(400).json({ error: err.message });
      return;
    }
    console.error('Upload failed:', err);
    res.status(500).json({ error: 'Upload failed.' });
  }
});

// --- Profile picture ---

mediaRouter.put('/me/avatar', requireAuth, async (req: AuthRequest, res) => {
  const avatarUrl = req.body?.avatarUrl;
  if (avatarUrl !== '' && !isUploadUrl(avatarUrl)) {
    res.status(400).json({ error: 'Upload the picture first, then send its URL.' });
    return;
  }
  try {
    const [updated] = await db
      .update(users)
      .set({ avatarUrl, updatedAt: new Date() })
      .where(eq(users.id, req.dbUser!.id))
      .returning({ id: users.id, avatarUrl: users.avatarUrl });
    res.json({ user: updated });
  } catch (err) {
    console.error('Avatar update failed:', err);
    res.status(500).json({ error: 'Could not update the profile picture.' });
  }
});

// --- Stories ---

mediaRouter.get('/stories/feed', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const viewer = req.dbUser;
    const now = new Date();

    let authorFilter;
    let blocked = new Set<number>();
    if (viewer) {
      const followed = await db
        .select({ id: follows.followingId })
        .from(follows)
        .where(eq(follows.followerId, viewer.id));
      blocked = await blockedIdsFor(viewer.id);
      authorFilter = inArray(stories.userId, [viewer.id, ...followed.map((f) => f.id)]);
    } else {
      authorFilter = eq(users.privacyPrivate, false);
    }

    const rows = await db
      .select({
        id: stories.id,
        userId: stories.userId,
        mediaUrl: stories.mediaUrl,
        caption: stories.caption,
        kind: stories.kind,
        productId: stories.productId,
        createdAt: stories.createdAt,
        expiresAt: stories.expiresAt,
        username: users.username,
        displayName: users.displayName,
        avatarUrl: users.avatarUrl,
        isVerified: users.isVerified,
      })
      .from(stories)
      .innerJoin(users, eq(stories.userId, users.id))
      .where(and(gt(stories.expiresAt, now), eq(users.isSuspended, false), authorFilter))
      .orderBy(stories.createdAt)
      .limit(500);

    const visible = rows.filter((r) => !blocked.has(r.userId));
    const productIds = [...new Set(visible.map((r) => r.productId).filter((id): id is number => id != null))];
    const productRows = productIds.length
      ? await db
          .select({
            id: products.id,
            name: products.name,
            priceInr: products.priceInr,
            imageUrl: products.imageUrl,
            brandName: brands.name,
          })
          .from(products)
          .innerJoin(brands, eq(products.brandId, brands.id))
          .where(inArray(products.id, productIds))
      : [];
    const productById = new Map(productRows.map((p) => [p.id, p]));
    const seen = new Set<number>();
    if (viewer && visible.length) {
      const views = await db
        .select({ storyId: storyViews.storyId })
        .from(storyViews)
        .where(
          and(
            eq(storyViews.viewerId, viewer.id),
            inArray(
              storyViews.storyId,
              visible.map((r) => r.id),
            ),
          ),
        );
      for (const v of views) seen.add(v.storyId);
    }

    const groups = new Map<
      number,
      {
        user: { id: number; username: string; displayName: string; avatarUrl: string; isVerified: boolean };
        stories: Array<{
          id: number;
          mediaUrl: string;
          caption: string;
          kind: string;
          product: { id: number; name: string; priceInr: number; imageUrl: string; brandName: string } | null;
          createdAt: Date;
          expiresAt: Date;
          seen: boolean;
        }>;
      }
    >();
    for (const r of visible) {
      let g = groups.get(r.userId);
      if (!g) {
        g = {
          user: {
            id: r.userId,
            username: r.username,
            displayName: r.displayName,
            avatarUrl: r.avatarUrl,
            isVerified: r.isVerified,
          },
          stories: [],
        };
        groups.set(r.userId, g);
      }
      g.stories.push({
        id: r.id,
        mediaUrl: r.mediaUrl,
        caption: r.caption,
        kind: r.kind,
        product: (r.productId != null && productById.get(r.productId)) || null,
        createdAt: r.createdAt,
        expiresAt: r.expiresAt,
        seen: viewer?.id === r.userId || seen.has(r.id),
      });
    }

    // Own stories first, then accounts with unseen stories (newest first), then fully seen ones.
    const list = [...groups.values()].map((g) => ({
      ...g,
      allSeen: g.stories.every((s) => s.seen),
      latestAt: g.stories[g.stories.length - 1].createdAt,
    }));
    list.sort((a, b) => {
      if (viewer && a.user.id === viewer.id) return -1;
      if (viewer && b.user.id === viewer.id) return 1;
      if (a.allSeen !== b.allSeen) return a.allSeen ? 1 : -1;
      return b.latestAt.getTime() - a.latestAt.getTime();
    });

    res.json({ groups: list });
  } catch (err) {
    console.error('Stories feed failed:', err);
    res.status(500).json({ error: 'Failed to load stories.' });
  }
});

mediaRouter.post('/stories', requireAuth, async (req: AuthRequest, res) => {
  const { mediaUrl, caption, kind, productId } = req.body ?? {};
  if (!isUploadUrl(mediaUrl)) {
    res.status(400).json({ error: 'Upload the photo first, then send its URL.' });
    return;
  }
  if (kind !== undefined && !isStoryKind(kind)) {
    res.status(400).json({ error: 'Pick a story type: OOTD, fit check, new in, style tip or behind the seams.' });
    return;
  }
  try {
    const user = req.dbUser!;
    const active = await db
      .select({ id: stories.id })
      .from(stories)
      .where(and(eq(stories.userId, user.id), gt(stories.expiresAt, new Date())));
    if (active.length >= MAX_ACTIVE_STORIES) {
      res.status(429).json({ error: `You can have at most ${MAX_ACTIVE_STORIES} active stories.` });
      return;
    }
    let taggedProductId: number | null = null;
    if (productId !== undefined && productId !== null && productId !== '') {
      const pid = Number(productId);
      const [found] = Number.isInteger(pid)
        ? await db.select({ id: products.id }).from(products).where(eq(products.id, pid)).limit(1)
        : [];
      if (!found) {
        res.status(400).json({ error: 'That product is no longer in the shop.' });
        return;
      }
      taggedProductId = found.id;
    }
    const [story] = await db
      .insert(stories)
      .values({
        userId: user.id,
        mediaUrl,
        caption: typeof caption === 'string' ? caption.trim().slice(0, 200) : '',
        kind: isStoryKind(kind) ? kind : 'ootd',
        productId: taggedProductId,
        expiresAt: new Date(Date.now() + STORY_LIFETIME_MS),
      })
      .returning();
    res.status(201).json({ story });
  } catch (err) {
    console.error('Story create failed:', err);
    res.status(500).json({ error: 'Could not share the story.' });
  }
});

mediaRouter.delete('/stories/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = Number(req.params.id);
    const [story] = await db.select().from(stories).where(eq(stories.id, id)).limit(1);
    if (!story) {
      res.status(404).json({ error: 'Story not found.' });
      return;
    }
    if (story.userId !== user.id && !['admin', 'moderator'].includes(user.role)) {
      res.status(403).json({ error: 'You can only delete your own stories.' });
      return;
    }
    await db.delete(stories).where(eq(stories.id, id));
    res.json({ deleted: true });
  } catch (err) {
    console.error('Story delete failed:', err);
    res.status(500).json({ error: 'Could not delete the story.' });
  }
});

mediaRouter.post('/stories/:id/view', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = Number(req.params.id);
    const [story] = await db
      .select({ userId: stories.userId })
      .from(stories)
      .where(and(eq(stories.id, id), gt(stories.expiresAt, new Date())))
      .limit(1);
    if (!story || (await blockedIdsFor(user.id)).has(story.userId)) {
      res.status(404).json({ error: 'Story not found.' });
      return;
    }
    if (story.userId !== user.id) {
      await db.insert(storyViews).values({ storyId: id, viewerId: user.id }).onConflictDoNothing();
    }
    res.json({ viewed: true });
  } catch (err) {
    console.error('Story view failed:', err);
    res.status(500).json({ error: 'Could not record the view.' });
  }
});

mediaRouter.get('/stories/:id/viewers', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    const [story] = await db.select({ userId: stories.userId }).from(stories).where(eq(stories.id, id)).limit(1);
    if (!story || story.userId !== req.dbUser!.id) {
      res.status(404).json({ error: 'Story not found.' });
      return;
    }
    const viewers = await db
      .select({
        id: users.id,
        username: users.username,
        displayName: users.displayName,
        avatarUrl: users.avatarUrl,
        viewedAt: storyViews.viewedAt,
      })
      .from(storyViews)
      .innerJoin(users, eq(storyViews.viewerId, users.id))
      .where(eq(storyViews.storyId, id))
      .orderBy(desc(storyViews.viewedAt));
    res.json({ viewers });
  } catch (err) {
    console.error('Story viewers failed:', err);
    res.status(500).json({ error: 'Could not load viewers.' });
  }
});
