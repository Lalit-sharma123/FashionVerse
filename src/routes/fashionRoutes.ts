import { Router } from 'express';
import { isUploadUrl } from '../services/uploadService.ts';

/** Wardrobe photos must be the user's own upload or one of the bundled sample images. */
function safeWardrobeImage(url: unknown): string {
  if (isUploadUrl(url)) return url;
  if (typeof url === 'string' && /^\/src\/assets\/images\/[\w.-]+\.(jpe?g|png|webp)$/.test(url)) return url;
  return '';
}
import { and, desc, eq, inArray, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import {
  battleVotes,
  communities,
  communityEventRsvps,
  communityEvents,
  communityJoinRequests,
  communityMembers,
  communityPosts,
  communityVotes,
  fashionBattles,
  fashionChallenges,
  notifications,
  outfitCalendar,
  outfits,
  posts,
  users,
  wardrobeItems,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { ensureSeeded } from '../services/seedService.ts';
import { validateIdParams } from '../middleware/params.ts';
import { randomBytes } from 'crypto';

/** Whole rupees from 0 to 10,00,00,000, or null for anything else. */
function cleanPrice(v: unknown): number | null {
  const n = typeof v === 'number' ? v : typeof v === 'string' && v.trim() ? Number(v) : NaN;
  if (!Number.isFinite(n) || n < 0 || n > 100_000_000) return null;
  return Math.round(n);
}
const shortText = (v: unknown, max: number): string | null => (typeof v === 'string' ? v.trim().slice(0, max) : null);

/**
 * Loads a community and the caller's standing in it. Private communities are readable and writable
 * only by members, the creator and staff.
 */
async function communityAccess(communityId: number, user: AuthRequest['dbUser']) {
  const [community] = await db.select().from(communities).where(eq(communities.id, communityId)).limit(1);
  if (!community) return null;
  const isStaff = user?.role === 'admin' || user?.role === 'moderator';
  const isMod = Boolean(user && (community.creatorId === user.id || isStaff));
  let isMember = false;
  if (user) {
    const [m] = await db
      .select({ id: communityMembers.id })
      .from(communityMembers)
      .where(and(eq(communityMembers.communityId, communityId), eq(communityMembers.userId, user.id)))
      .limit(1);
    isMember = Boolean(m);
  }
  return { community, isMod, isMember, canParticipate: !community.isPrivate || isMember || isMod };
}

export const fashionRouter = validateIdParams(Router());

// --- DIGITAL WARDROBE ---

fashionRouter.get('/wardrobe', requireAuth, async (req: AuthRequest, res) => {
  try {
    const items = await db
      .select()
      .from(wardrobeItems)
      .where(eq(wardrobeItems.userId, req.dbUser!.id))
      .orderBy(desc(wardrobeItems.createdAt));
    res.json({ items });
  } catch (err) {
    console.error('Wardrobe fetch failed:', err);
    res.status(500).json({ error: 'Failed to load wardrobe.' });
  }
});

fashionRouter.post('/wardrobe/items', requireAuth, async (req: AuthRequest, res) => {
  try {
    const {
      name,
      category,
      brand,
      color,
      size,
      priceInr,
      imageUrl,
      tags,
      purchaseDate,
      collectionName,
      aiClassified,
      isAvailable,
    } = req.body ?? {};
    const cleanName = shortText(name, 120);
    const cleanCategory = shortText(category, 40);
    if (!cleanName || !cleanCategory) {
      res.status(400).json({ error: 'Item name and category are required.' });
      return;
    }
    const price = priceInr === undefined || priceInr === null || priceInr === '' ? 0 : cleanPrice(priceInr);
    if (price === null) {
      res.status(400).json({ error: 'Enter the price as a whole number of rupees.' });
      return;
    }
    const [created] = await db
      .insert(wardrobeItems)
      .values({
        userId: req.dbUser!.id,
        name: cleanName,
        category: cleanCategory,
        brand: String(brand || 'Personal Piece').slice(0, 80),
        color: String(color || 'Neutral').slice(0, 40),
        size: String(size || 'M').slice(0, 20),
        priceInr: price,
        imageUrl: safeWardrobeImage(imageUrl),
        tags: Array.isArray(tags) ? tags.slice(0, 8).map((t) => String(t).slice(0, 30)) : [],
        purchaseDate: String(purchaseDate || '').slice(0, 30),
        collectionName: String(collectionName || 'Main Closet').slice(0, 60),
        aiClassified: Boolean(aiClassified),
        isAvailable: isAvailable !== false,
      })
      .returning();
    res.status(201).json({ item: created });
  } catch (err) {
    console.error('Add wardrobe item error:', err);
    res.status(500).json({ error: 'Failed to save wardrobe item.' });
  }
});

fashionRouter.patch('/wardrobe/items/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    const {
      isFavorite,
      incrementWear,
      isAvailable,
      category,
      color,
      name,
      brand,
      size,
      priceInr,
      collectionName,
      imageUrl,
    } = req.body ?? {};
    const [existing] = await db
      .select()
      .from(wardrobeItems)
      .where(and(eq(wardrobeItems.id, id), eq(wardrobeItems.userId, req.dbUser!.id)))
      .limit(1);

    if (!existing) {
      res.status(404).json({ error: 'Wardrobe item not found.' });
      return;
    }
    let nextPrice = existing.priceInr;
    if (priceInr !== undefined) {
      const p = cleanPrice(priceInr);
      if (p === null) {
        res.status(400).json({ error: 'Enter the price as a whole number of rupees.' });
        return;
      }
      nextPrice = p;
    }

    const [updated] = await db
      .update(wardrobeItems)
      .set({
        isFavorite: typeof isFavorite === 'boolean' ? isFavorite : existing.isFavorite,
        isAvailable: typeof isAvailable === 'boolean' ? isAvailable : existing.isAvailable,
        // SQL increment so two quick "wore it" taps both count.
        wearCount: incrementWear ? sql`${wardrobeItems.wearCount} + 1` : existing.wearCount,
        category: shortText(category, 40) || existing.category,
        color: shortText(color, 40) || existing.color,
        name: shortText(name, 120) || existing.name,
        brand: typeof brand === 'string' ? brand.slice(0, 80) : existing.brand,
        size: typeof size === 'string' ? size.slice(0, 20) : existing.size,
        priceInr: nextPrice,
        collectionName: typeof collectionName === 'string' ? collectionName.slice(0, 60) : existing.collectionName,
        imageUrl: imageUrl === undefined ? existing.imageUrl : safeWardrobeImage(imageUrl) || existing.imageUrl,
      })
      .where(and(eq(wardrobeItems.id, id), eq(wardrobeItems.userId, req.dbUser!.id)))
      .returning();

    res.json({ item: updated });
  } catch (err) {
    console.error('Update wardrobe item error:', err);
    res.status(500).json({ error: 'Failed to update wardrobe item.' });
  }
});

fashionRouter.delete('/wardrobe/items/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    await db
      .delete(wardrobeItems)
      .where(and(eq(wardrobeItems.id, id), eq(wardrobeItems.userId, req.dbUser!.id)));
    res.json({ deleted: true });
  } catch (err) {
    console.error('Delete wardrobe item error:', err);
    res.status(500).json({ error: 'Failed to delete wardrobe item.' });
  }
});

// --- OUTFIT CREATOR & PLANNER ---

fashionRouter.get('/outfits', requireAuth, async (req: AuthRequest, res) => {
  try {
    const list = await db
      .select()
      .from(outfits)
      .where(eq(outfits.userId, req.dbUser!.id))
      .orderBy(desc(outfits.createdAt));
    res.json({ outfits: list });
  } catch (err) {
    console.error('Outfits fetch error:', err);
    res.status(500).json({ error: 'Failed to load saved outfits.' });
  }
});

fashionRouter.post('/outfits', requireAuth, async (req: AuthRequest, res) => {
  try {
    const { title, occasion, season, itemIds, notes, collageLayout, isPublished } = req.body ?? {};
    const cleanTitle = shortText(title, 120);
    if (!cleanTitle) {
      res.status(400).json({ error: 'Outfit title is required.' });
      return;
    }
    // Only pieces from the caller's own closet can go into an outfit.
    const requested = Array.isArray(itemIds)
      ? [...new Set(itemIds.map(Number).filter((n) => Number.isInteger(n) && n > 0 && n <= 2147483647))].slice(0, 20)
      : [];
    const owned = requested.length
      ? await db
          .select({ id: wardrobeItems.id })
          .from(wardrobeItems)
          .where(and(eq(wardrobeItems.userId, req.dbUser!.id), inArray(wardrobeItems.id, requested)))
      : [];
    const ownedIds = new Set(owned.map((o) => o.id));
    const layout = Array.isArray(collageLayout)
      ? collageLayout
          .slice(0, 20)
          .filter((l): l is Record<string, unknown> => Boolean(l) && typeof l === 'object' && !Array.isArray(l))
          .map((l) => ({
            itemId: Number(l.itemId) || 0,
            x: Math.max(0, Math.min(100, Number(l.x) || 0)),
            y: Math.max(0, Math.min(100, Number(l.y) || 0)),
            scale: Math.max(0.1, Math.min(5, Number(l.scale) || 1)),
          }))
      : [];
    const [created] = await db
      .insert(outfits)
      .values({
        userId: req.dbUser!.id,
        title: cleanTitle,
        occasion: shortText(occasion, 60) || 'Casual',
        season: shortText(season, 40) || 'All Season',
        itemIds: requested.filter((id) => ownedIds.has(id)),
        notes: typeof notes === 'string' ? notes.slice(0, 500) : '',
        collageLayout: layout,
        isPublished: false,
      })
      .returning();

    res.status(201).json({ outfit: created });
  } catch (err) {
    console.error('Save outfit error:', err);
    res.status(500).json({ error: 'Failed to save outfit.' });
  }
});

fashionRouter.post('/outfits/:id/publish', requireAuth, async (req: AuthRequest, res) => {
  try {
    const outfitId = Number(req.params.id);
    const user = req.dbUser!;
    const [outfit] = await db
      .select()
      .from(outfits)
      .where(and(eq(outfits.id, outfitId), eq(outfits.userId, user.id)))
      .limit(1);

    if (!outfit) {
      res.status(404).json({ error: 'Outfit not found.' });
      return;
    }
    // Claim the publish so a double click can't create two feed posts.
    const [claimed] = await db
      .update(outfits)
      .set({ isPublished: true })
      .where(and(eq(outfits.id, outfitId), eq(outfits.userId, user.id), eq(outfits.isPublished, false)))
      .returning({ id: outfits.id });
    if (!claimed) {
      res.status(409).json({ error: 'This outfit is already on your feed.' });
      return;
    }

    const userCloset = await db.select().from(wardrobeItems).where(eq(wardrobeItems.userId, user.id));
    const chosen = userCloset.filter((i) => (outfit.itemIds || []).includes(i.id));
    const coverImg =
      chosen.find((c) => c.imageUrl)?.imageUrl || '/src/assets/images/look_minimal_monochrome_1797397571025.jpg';

    const pieceLine = chosen.length > 0 ? chosen.map((c) => `${c.name} (${c.brand})`).join(' + ') : 'Curated studio capsule';
    const [createdPost] = await db
      .insert(posts)
      .values({
        authorId: user.id,
        title: outfit.title,
        caption: `${outfit.occasion} · ${outfit.season} Lookbook — Styled from my Wardrobe: ${pieceLine}. ${outfit.notes}`,
        imageUrl: coverImg,
        mediaUrls: chosen.map((c) => c.imageUrl).filter(Boolean).slice(0, 4),
        category: outfit.occasion === 'Streetwear' ? 'Streetwear' : 'Minimalist',
        hashtags: ['#OutfitStudio', `#${outfit.occasion.replace(/\s+/g, '')}`],
        location: user.location,
        status: 'published',
      })
      .returning();

    const [updatedOutfit] = await db
      .update(outfits)
      .set({ isPublished: true })
      .where(eq(outfits.id, outfitId))
      .returning();

    res.status(201).json({ outfit: updatedOutfit, post: createdPost });
  } catch (err) {
    console.error('Publish outfit error:', err);
    res.status(500).json({ error: 'Failed to publish outfit to feed.' });
  }
});

fashionRouter.delete('/outfits/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    await db.delete(outfits).where(and(eq(outfits.id, id), eq(outfits.userId, req.dbUser!.id)));
    res.json({ deleted: true });
  } catch (err) {
    console.error('Delete outfit error:', err);
    res.status(500).json({ error: 'Failed to delete outfit.' });
  }
});

fashionRouter.get('/calendar', requireAuth, async (req: AuthRequest, res) => {
  try {
    const rows = await db
      .select({
        id: outfitCalendar.id,
        plannedDate: outfitCalendar.plannedDate,
        eventName: outfitCalendar.eventName,
        weatherNote: outfitCalendar.weatherNote,
        outfitId: outfitCalendar.outfitId,
        outfitTitle: outfits.title,
        outfitOccasion: outfits.occasion,
      })
      .from(outfitCalendar)
      // Only join the user's own outfits, so a planned entry never exposes someone else's outfit.
      .leftJoin(outfits, and(eq(outfitCalendar.outfitId, outfits.id), eq(outfits.userId, req.dbUser!.id)))
      .where(eq(outfitCalendar.userId, req.dbUser!.id))
      .orderBy(desc(outfitCalendar.plannedDate));

    res.json({ entries: rows });
  } catch (err) {
    console.error('Calendar fetch error:', err);
    res.status(500).json({ error: 'Failed to load outfit calendar.' });
  }
});

fashionRouter.post('/calendar', requireAuth, async (req: AuthRequest, res) => {
  try {
    const { outfitId, plannedDate, eventName, weatherNote } = req.body ?? {};
    const date = typeof plannedDate === 'string' ? plannedDate.trim() : '';
    const name = typeof eventName === 'string' ? eventName.trim() : '';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || Number.isNaN(Date.parse(`${date}T00:00:00Z`)) || !name) {
      res.status(400).json({ error: 'Send a planned date (YYYY-MM-DD) and an event name.' });
      return;
    }
    let ownOutfitId: number | null = null;
    if (outfitId !== undefined && outfitId !== null && outfitId !== '') {
      const oid = Number(outfitId);
      const [own] = Number.isInteger(oid) && oid > 0 && oid <= 2147483647
        ? await db.select({ id: outfits.id }).from(outfits).where(and(eq(outfits.id, oid), eq(outfits.userId, req.dbUser!.id))).limit(1)
        : [];
      if (!own) {
        res.status(404).json({ error: 'Outfit not found in your closet.' });
        return;
      }
      ownOutfitId = own.id;
    }
    const [created] = await db
      .insert(outfitCalendar)
      .values({
        userId: req.dbUser!.id,
        outfitId: ownOutfitId,
        plannedDate: date,
        eventName: name.slice(0, 120),
        weatherNote: String(weatherNote || '').slice(0, 120),
      })
      .returning();

    res.status(201).json({ entry: created });
  } catch (err) {
    console.error('Calendar create error:', err);
    res.status(500).json({ error: 'Failed to schedule outfit.' });
  }
});

fashionRouter.delete('/calendar/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    await db
      .delete(outfitCalendar)
      .where(and(eq(outfitCalendar.id, id), eq(outfitCalendar.userId, req.dbUser!.id)));
    res.json({ deleted: true });
  } catch (err) {
    console.error('Delete calendar entry error:', err);
    res.status(500).json({ error: 'Failed to remove calendar plan.' });
  }
});

// --- COMMUNITIES & FASHION BATTLES ---

fashionRouter.get('/communities', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const list = await db.select().from(communities).orderBy(desc(communities.membersCount));

    let joinedIds = new Set<number>();
    let pendingReqCommunityIds = new Set<number>();
    let myVotesMap = new Map<number, string>();
    let myRsvpEventIds = new Set<number>();

    if (req.dbUser) {
      const [memberships, votes, myJoinReqs, myRsvps] = await Promise.all([
        db
          .select({ communityId: communityMembers.communityId })
          .from(communityMembers)
          .where(eq(communityMembers.userId, req.dbUser.id)),
        db
          .select({ communityPostId: communityVotes.communityPostId, choice: communityVotes.choice })
          .from(communityVotes)
          .where(eq(communityVotes.userId, req.dbUser.id)),
        db
          .select({ communityId: communityJoinRequests.communityId })
          .from(communityJoinRequests)
          .where(
            and(
              eq(communityJoinRequests.userId, req.dbUser.id),
              eq(communityJoinRequests.status, 'pending'),
            ),
          ),
        db
          .select({ eventId: communityEventRsvps.eventId })
          .from(communityEventRsvps)
          .where(eq(communityEventRsvps.userId, req.dbUser.id)),
      ]);
      joinedIds = new Set(memberships.map((m) => m.communityId));
      myVotesMap = new Map(votes.map((v) => [v.communityPostId, v.choice]));
      pendingReqCommunityIds = new Set(myJoinReqs.map((r) => r.communityId));
      myRsvpEventIds = new Set(myRsvps.map((r) => r.eventId));
    }

    const [discussions, events, pendingReqs] = await Promise.all([
      db
        .select({
          id: communityPosts.id,
          communityId: communityPosts.communityId,
          title: communityPosts.title,
          content: communityPosts.content,
          postType: communityPosts.postType,
          votesA: communityPosts.votesA,
          votesB: communityPosts.votesB,
          createdAt: communityPosts.createdAt,
          authorName: users.displayName,
          authorUsername: users.username,
        })
        .from(communityPosts)
        .innerJoin(users, eq(communityPosts.authorId, users.id))
        .orderBy(desc(communityPosts.createdAt))
        .limit(40),
      db.select().from(communityEvents).orderBy(desc(communityEvents.createdAt)),
      req.dbUser
        ? db
            .select({
              id: communityJoinRequests.id,
              communityId: communityJoinRequests.communityId,
              userId: communityJoinRequests.userId,
              message: communityJoinRequests.message,
              status: communityJoinRequests.status,
              createdAt: communityJoinRequests.createdAt,
              username: users.username,
              displayName: users.displayName,
            })
            .from(communityJoinRequests)
            .innerJoin(users, eq(communityJoinRequests.userId, users.id))
            .where(eq(communityJoinRequests.status, 'pending'))
        : Promise.resolve([]),
    ]);

    // Discussions and events of a private community are visible only to its members and moderators.
    const isStaffViewer = req.dbUser?.role === 'admin' || req.dbUser?.role === 'moderator';
    const readable = new Set(
      list
        .filter((c) => !c.isPrivate || joinedIds.has(c.id) || isStaffViewer || (req.dbUser && c.creatorId === req.dbUser.id))
        .map((c) => c.id),
    );

    res.json({
      communities: list.map((c) => {
        const canManage =
          Boolean(req.dbUser) &&
          (c.creatorId === req.dbUser!.id ||
            req.dbUser!.role === 'admin' ||
            req.dbUser!.role === 'moderator');
        return {
          ...c,
          isMember: joinedIds.has(c.id),
          hasPendingRequest: pendingReqCommunityIds.has(c.id),
          events: events
            .filter((e) => e.communityId === c.id && readable.has(c.id))
            .map((e) => ({ ...e, myRsvped: myRsvpEventIds.has(e.id) })),
          pendingRequests: canManage ? pendingReqs.filter((r) => r.communityId === c.id) : [],
        };
      }),
      discussions: discussions
        .filter((d) => readable.has(d.communityId))
        .map((d) => ({ ...d, myVote: myVotesMap.get(d.id) ?? null })),
    });
  } catch (err) {
    console.error('Communities fetch error:', err);
    res.status(500).json({ error: 'Failed to load communities.' });
  }
});

fashionRouter.post('/communities', requireAuth, async (req: AuthRequest, res) => {
  try {
    const { name, description, category, isPrivate, rules } = req.body ?? {};
    const cleanName = typeof name === 'string' ? name.trim() : '';
    const cleanDescription = typeof description === 'string' ? description.trim() : '';
    if (cleanName.length < 3 || !cleanDescription) {
      res.status(400).json({ error: 'Community name (3+ characters) and description are required.' });
      return;
    }
    const base = cleanName.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 50) || 'community';
    const slug = `${base}-${randomBytes(3).toString('hex')}`;
    const created = await db.transaction(async (tx) => {
      const [row] = await tx
        .insert(communities)
        .values({
          slug,
          name: cleanName.slice(0, 80),
          description: cleanDescription.slice(0, 300),
          category: typeof category === 'string' && category.trim() ? category.trim().slice(0, 40) : 'Streetwear',
          rules: (typeof rules === 'string' && rules.trim() ? rules.trim() : 'Be respectful, constructive, and credit original creators.').slice(0, 400),
          isPrivate: isPrivate === true,
          creatorId: req.dbUser!.id,
          membersCount: 1,
        })
        .returning();
      await tx.insert(communityMembers).values({ communityId: row.id, userId: req.dbUser!.id, role: 'moderator' });
      return row;
    });

    res.status(201).json({ community: { ...created, isMember: true, events: [], pendingRequests: [] } });
  } catch (err) {
    console.error('Create community error:', err);
    res.status(500).json({ error: 'Failed to create community.' });
  }
});

fashionRouter.post('/communities/:id/join', requireAuth, async (req: AuthRequest, res) => {
  try {
    const communityId = Number(req.params.id);
    const user = req.dbUser!;
    const [community] = await db
      .select()
      .from(communities)
      .where(eq(communities.id, communityId))
      .limit(1);

    if (!community) {
      res.status(404).json({ error: 'Community not found.' });
      return;
    }

    const existing = await db
      .select()
      .from(communityMembers)
      .where(
        and(eq(communityMembers.communityId, communityId), eq(communityMembers.userId, user.id)),
      )
      .limit(1);

    if (existing.length > 0) {
      if (community.creatorId === user.id) {
        res.status(400).json({ error: 'The creator cannot leave their own community.' });
        return;
      }
      await db.transaction(async (tx) => {
        const removed = await tx
          .delete(communityMembers)
          .where(and(eq(communityMembers.communityId, communityId), eq(communityMembers.userId, user.id)))
          .returning({ id: communityMembers.id });
        if (removed.length) {
          await tx
            .update(communities)
            .set({ membersCount: sql`GREATEST(0, ${communities.membersCount} - 1)` })
            .where(eq(communities.id, communityId));
        }
      });
      res.json({ joined: false, pending: false });
      return;
    }

    if (community.isPrivate && community.creatorId !== user.id && user.role !== 'admin') {
      await db
        .insert(communityJoinRequests)
        .values({
          communityId,
          userId: user.id,
          message: String(req.body?.message || 'Would love to join and contribute looks.').slice(0, 300),
          status: 'pending',
        })
        .onConflictDoUpdate({
          target: [communityJoinRequests.communityId, communityJoinRequests.userId],
          set: { status: 'pending' },
        });
      if (community.creatorId) {
        await db.insert(notifications).values({
          userId: community.creatorId,
          type: 'community',
          title: 'Private Community Join Request',
          body: `${user.displayName} requested to join "${community.name}".`,
        });
      }
      res.json({ joined: false, pending: true });
      return;
    }

    await db.transaction(async (tx) => {
      const added = await tx
        .insert(communityMembers)
        .values({ communityId, userId: user.id })
        .onConflictDoNothing()
        .returning({ id: communityMembers.id });
      if (added.length) {
        await tx
          .update(communities)
          .set({ membersCount: sql`${communities.membersCount} + 1` })
          .where(eq(communities.id, communityId));
      }
    });
    res.json({ joined: true, pending: false });
  } catch (err) {
    console.error('Join community error:', err);
    res.status(500).json({ error: 'Failed to update membership.' });
  }
});

fashionRouter.post('/communities/:id/requests/:reqId/decide', requireAuth, async (req: AuthRequest, res) => {
  try {
    const communityId = Number(req.params.id);
    const reqId = Number(req.params.reqId);
    const user = req.dbUser!;
    const decision = req.body?.decision === 'approved' ? 'approved' : 'rejected';

    const [community] = await db
      .select()
      .from(communities)
      .where(eq(communities.id, communityId))
      .limit(1);
    if (!community) {
      res.status(404).json({ error: 'Community not found.' });
      return;
    }
    const isMod =
      community.creatorId === user.id || user.role === 'admin' || user.role === 'moderator';
    if (!isMod) {
      res.status(403).json({ error: 'Only community moderators or admins can review requests.' });
      return;
    }

    const [joinReq] = await db
      .select()
      .from(communityJoinRequests)
      .where(and(eq(communityJoinRequests.id, reqId), eq(communityJoinRequests.communityId, communityId)))
      .limit(1);
    if (!joinReq) {
      res.status(404).json({ error: 'Join request not found.' });
      return;
    }

    const decided = await db.transaction(async (tx) => {
      const [claimed] = await tx
        .update(communityJoinRequests)
        .set({ status: decision, reviewedByUserId: user.id })
        .where(and(eq(communityJoinRequests.id, reqId), eq(communityJoinRequests.status, 'pending')))
        .returning({ id: communityJoinRequests.id });
      if (!claimed) return false;
      if (decision === 'approved') {
        const added = await tx
          .insert(communityMembers)
          .values({ communityId, userId: joinReq.userId, role: 'member' })
          .onConflictDoNothing()
          .returning({ id: communityMembers.id });
        if (added.length) {
          await tx
            .update(communities)
            .set({ membersCount: sql`${communities.membersCount} + 1` })
            .where(eq(communities.id, communityId));
        }
      }
      return true;
    });
    if (!decided) {
      res.status(409).json({ error: 'This request was already reviewed.' });
      return;
    }

    if (decision === 'approved') {
      await db.insert(notifications).values({
        userId: joinReq.userId,
        type: 'community',
        title: 'Community Access Approved',
        body: `You have been accepted into "${community.name}".`,
      });
    }

    res.json({ status: decision });
  } catch (err) {
    console.error('Decide community join request error:', err);
    res.status(500).json({ error: 'Failed to process join request.' });
  }
});

fashionRouter.post('/communities/:id/events', requireAuth, async (req: AuthRequest, res) => {
  try {
    const communityId = Number(req.params.id);
    const { title, description, eventDate, location } = req.body ?? {};
    if (!title || !description || !eventDate) {
      res.status(400).json({ error: 'Event title, description, and date are required.' });
      return;
    }
    const access = await communityAccess(communityId, req.dbUser);
    if (!access) {
      res.status(404).json({ error: 'Community not found.' });
      return;
    }
    if (!access.isMember && !access.isMod) {
      res.status(403).json({ error: 'Join the community to host an event.' });
      return;
    }
    const [created] = await db
      .insert(communityEvents)
      .values({
        communityId,
        creatorId: req.dbUser!.id,
        title: String(title).slice(0, 120),
        description: String(description).slice(0, 500),
        eventDate: String(eventDate).slice(0, 60),
        location: String(location || 'Online Showcase').slice(0, 120),
        rsvpCount: 1,
      })
      .returning();

    await db
      .insert(communityEventRsvps)
      .values({ eventId: created.id, userId: req.dbUser!.id })
      .onConflictDoNothing();

    res.status(201).json({ event: { ...created, myRsvped: true } });
  } catch (err) {
    console.error('Create community event error:', err);
    res.status(500).json({ error: 'Failed to host community event.' });
  }
});

fashionRouter.post('/community-events/:eventId/rsvp', requireAuth, async (req: AuthRequest, res) => {
  try {
    const eventId = Number(req.params.eventId);
    const userId = req.dbUser!.id;
    const [event] = await db.select().from(communityEvents).where(eq(communityEvents.id, eventId)).limit(1);
    const access = event ? await communityAccess(event.communityId, req.dbUser) : null;
    if (!event || !access || !access.canParticipate) {
      res.status(404).json({ error: 'Event not found.' });
      return;
    }

    const result = await db.transaction(async (tx) => {
      const removed = await tx
        .delete(communityEventRsvps)
        .where(and(eq(communityEventRsvps.eventId, eventId), eq(communityEventRsvps.userId, userId)))
        .returning({ id: communityEventRsvps.id });
      if (removed.length) {
        const [u] = await tx
          .update(communityEvents)
          .set({ rsvpCount: sql`GREATEST(0, ${communityEvents.rsvpCount} - 1)` })
          .where(eq(communityEvents.id, eventId))
          .returning({ rsvpCount: communityEvents.rsvpCount });
        return { rsvped: false, rsvpCount: u?.rsvpCount ?? 0 };
      }
      const added = await tx
        .insert(communityEventRsvps)
        .values({ eventId, userId })
        .onConflictDoNothing()
        .returning({ id: communityEventRsvps.id });
      const [u] = added.length
        ? await tx
            .update(communityEvents)
            .set({ rsvpCount: sql`${communityEvents.rsvpCount} + 1` })
            .where(eq(communityEvents.id, eventId))
            .returning({ rsvpCount: communityEvents.rsvpCount })
        : await tx.select({ rsvpCount: communityEvents.rsvpCount }).from(communityEvents).where(eq(communityEvents.id, eventId));
      return { rsvped: true, rsvpCount: u?.rsvpCount ?? 1 };
    });
    res.json(result);
  } catch (err) {
    console.error('Event RSVP toggle error:', err);
    res.status(500).json({ error: 'Failed to update event RSVP.' });
  }
});

fashionRouter.post('/communities/:id/posts', requireAuth, async (req: AuthRequest, res) => {
  try {
    const communityId = Number(req.params.id);
    const { title, content, postType } = req.body ?? {};
    if (!title || !content) {
      res.status(400).json({ error: 'Title and content are required.' });
      return;
    }
    const access = await communityAccess(communityId, req.dbUser);
    if (!access) {
      res.status(404).json({ error: 'Community not found.' });
      return;
    }
    if (!access.canParticipate) {
      res.status(403).json({ error: 'Join this private community to post.' });
      return;
    }
    const [created] = await db
      .insert(communityPosts)
      .values({
        communityId,
        authorId: req.dbUser!.id,
        title: String(title).slice(0, 140),
        content: String(content).slice(0, 800),
        postType: ['poll', 'rate_my_outfit'].includes(String(postType)) ? String(postType) : 'discussion',
      })
      .returning();

    res.status(201).json({
      discussion: {
        ...created,
        authorName: req.dbUser!.displayName,
        authorUsername: req.dbUser!.username,
        myVote: null,
      },
    });
  } catch (err) {
    console.error('Create community post error:', err);
    res.status(500).json({ error: 'Failed to publish community discussion.' });
  }
});

fashionRouter.post('/community-posts/:id/vote', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = Number(req.params.id);
    const choice = String(req.body?.choice || '');
    if (choice !== 'A' && choice !== 'B') {
      res.status(400).json({ error: 'Choice must be A or B.' });
      return;
    }

    const [thread] = await db.select().from(communityPosts).where(eq(communityPosts.id, postId)).limit(1);
    const access = thread ? await communityAccess(thread.communityId, req.dbUser) : null;
    if (!thread || !access || !access.canParticipate) {
      res.status(404).json({ error: 'Thread not found.' });
      return;
    }

    const updated = await db.transaction(async (tx) => {
      const added = await tx
        .insert(communityVotes)
        .values({ communityPostId: postId, userId: req.dbUser!.id, choice })
        .onConflictDoNothing()
        .returning({ id: communityVotes.id });
      if (!added.length) return null;
      const [row] = await tx
        .update(communityPosts)
        .set(
          choice === 'A'
            ? { votesA: sql`${communityPosts.votesA} + 1` }
            : { votesB: sql`${communityPosts.votesB} + 1` },
        )
        .where(eq(communityPosts.id, postId))
        .returning();
      return row;
    });
    if (!updated) {
      res.status(409).json({ error: 'You already voted on this thread.' });
      return;
    }

    res.json({ discussion: updated, myVote: choice });
  } catch (err) {
    console.error('Community poll vote error:', err);
    res.status(500).json({ error: 'Failed to record vote.' });
  }
});

fashionRouter.get('/battles', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const battles = await db.select().from(fashionBattles).orderBy(desc(fashionBattles.createdAt)).limit(100);
    const contenderIds = [...new Set(battles.flatMap((b) => [b.contenderAPostId, b.contenderBPostId]))];
    const allPosts = contenderIds.length
      ? await db
          .select({
            id: posts.id,
            title: posts.title,
            imageUrl: posts.imageUrl,
            category: posts.category,
            authorDisplayName: users.displayName,
            authorUsername: users.username,
          })
          .from(posts)
          .innerJoin(users, eq(posts.authorId, users.id))
          .where(inArray(posts.id, contenderIds))
      : [];

    const postMap = new Map(allPosts.map((p) => [p.id, p]));
    let myVotes = new Map<number, string>();
    if (req.dbUser) {
      const votes = await db
        .select()
        .from(battleVotes)
        .where(eq(battleVotes.userId, req.dbUser.id));
      myVotes = new Map(votes.map((v) => [v.battleId, v.choice]));
    }

    res.json({
      battles: battles.map((b) => ({
        ...b,
        // A battle past its end date is closed even if no job has flipped its status yet.
        status: b.status === 'active' && new Date(b.endsAt) <= new Date() ? 'ended' : b.status,
        contenderA: postMap.get(b.contenderAPostId) ?? null,
        contenderB: postMap.get(b.contenderBPostId) ?? null,
        myVote: myVotes.get(b.id) ?? null,
      })),
    });
  } catch (err) {
    console.error('Battles fetch error:', err);
    res.status(500).json({ error: 'Failed to load fashion battles.' });
  }
});

fashionRouter.post('/battles', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const allowed =
      user.role === 'admin' || user.role === 'moderator' || (user.role === 'creator' && user.isVerified);
    if (!allowed) {
      res.status(403).json({ error: 'Only verified creators, moderators, or admins can launch style battles.' });
      return;
    }
    const { title, theme, contenderAPostId, contenderBPostId } = req.body ?? {};
    if (!title || !theme) {
      res.status(400).json({ error: 'Battle title and theme are required.' });
      return;
    }

    const eligible = and(eq(posts.status, 'published'), eq(posts.visibility, 'public'));
    let postAId: number;
    let postBId: number;
    if (contenderAPostId || contenderBPostId) {
      postAId = Number(contenderAPostId);
      postBId = Number(contenderBPostId);
      const valid = [postAId, postBId].every((n) => Number.isInteger(n) && n > 0 && n <= 2147483647);
      if (!valid || postAId === postBId) {
        res.status(400).json({ error: 'Pick two different looks for the battle.' });
        return;
      }
      const found = await db.select({ id: posts.id }).from(posts).where(and(eligible, inArray(posts.id, [postAId, postBId])));
      if (found.length !== 2) {
        res.status(400).json({ error: 'Both contenders must be published public looks.' });
        return;
      }
    } else {
      // No picks: match two of the most-liked recent public looks, varied per battle.
      const pool = await db
        .select({ id: posts.id })
        .from(posts)
        .where(eligible)
        .orderBy(desc(posts.likesCount), desc(posts.createdAt))
        .limit(20);
      if (pool.length < 2) {
        res.status(400).json({ error: 'At least two published posts are required for a battle.' });
        return;
      }
      const shuffled = [...pool].sort(() => Math.random() - 0.5);
      postAId = shuffled[0].id;
      postBId = shuffled[1].id;
    }

    const [created] = await db
      .insert(fashionBattles)
      .values({
        title: String(title).slice(0, 120),
        theme: String(theme).slice(0, 120),
        contenderAPostId: postAId,
        contenderBPostId: postBId,
        status: 'active',
        endsAt: new Date(Date.now() + 7 * 24 * 60 * 60 * 1000),
      })
      .returning();

    res.status(201).json({ battle: created });
  } catch (err) {
    console.error('Create battle error:', err);
    res.status(500).json({ error: 'Failed to launch battle.' });
  }
});

fashionRouter.post('/battles/:id/vote', requireAuth, async (req: AuthRequest, res) => {
  try {
    const battleId = Number(req.params.id);
    const choice = String(req.body?.choice || '');
    if (choice !== 'A' && choice !== 'B') {
      res.status(400).json({ error: 'Vote choice must be A or B.' });
      return;
    }

    const [battle] = await db.select().from(fashionBattles).where(eq(fashionBattles.id, battleId)).limit(1);
    if (!battle) {
      res.status(404).json({ error: 'Battle not found.' });
      return;
    }
    if (battle.status !== 'active' || new Date(battle.endsAt) <= new Date()) {
      res.status(409).json({ error: 'Voting for this battle has closed.' });
      return;
    }

    const updated = await db.transaction(async (tx) => {
      const added = await tx
        .insert(battleVotes)
        .values({ battleId, userId: req.dbUser!.id, choice })
        .onConflictDoNothing()
        .returning({ id: battleVotes.id });
      if (!added.length) return null;
      const [row] = await tx
        .update(fashionBattles)
        .set(
          choice === 'A'
            ? { votesA: sql`${fashionBattles.votesA} + 1` }
            : { votesB: sql`${fashionBattles.votesB} + 1` },
        )
        .where(eq(fashionBattles.id, battleId))
        .returning();
      await tx
        .update(users)
        .set({ points: sql`${users.points} + 10` })
        .where(eq(users.id, req.dbUser!.id));
      return row;
    });
    if (!updated) {
      res.status(409).json({ error: 'You have already voted in this battle.' });
      return;
    }

    res.json({ battle: updated, myVote: choice });
  } catch (err) {
    console.error('Battle vote error:', err);
    res.status(500).json({ error: 'Failed to record vote.' });
  }
});

// --- FASHION CHALLENGES & GAMIFICATION LEADERBOARD ---

fashionRouter.get('/challenges', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const { challengeParticipants } = await import('../db/schema.ts');
    const [allChallenges, allEntries, leaderboard] = await Promise.all([
      db.select().from(fashionChallenges).orderBy(desc(fashionChallenges.createdAt)),
      db.select().from(challengeParticipants),
      db
        .select({
          id: users.id,
          username: users.username,
          displayName: users.displayName,
          avatarUrl: users.avatarUrl,
          role: users.role,
          points: users.points,
          streakDays: users.streakDays,
        })
        .from(users)
        .where(and(eq(users.isSuspended, false), eq(users.isActive, true)))
        .orderBy(desc(users.points))
        .limit(10),
    ]);

    const countMap = new Map<number, number>();
    const joinedSet = new Set<number>();
    for (const e of allEntries) {
      countMap.set(e.challengeId, (countMap.get(e.challengeId) || 0) + 1);
      if (req.dbUser && e.userId === req.dbUser.id) joinedSet.add(e.challengeId);
    }

    res.json({
      challenges: allChallenges.map((c) => ({
        ...c,
        participantsCount: countMap.get(c.id) || 0,
        hasJoined: joinedSet.has(c.id),
      })),
      leaderboard,
    });
  } catch (err) {
    console.error('Challenges fetch error:', err);
    res.status(500).json({ error: 'Failed to load fashion challenges.' });
  }
});

fashionRouter.post('/challenges', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const allowed =
      user.role === 'admin' || user.role === 'moderator' || (user.role === 'creator' && user.isVerified);
    if (!allowed) {
      res.status(403).json({ error: 'Only verified creators, moderators, or admins can launch challenges.' });
      return;
    }
    const { title, description, category, frequency, rewardPoints } = req.body ?? {};
    if (!title || !description) {
      res.status(400).json({ error: 'Challenge title and description are required.' });
      return;
    }

    const [created] = await db
      .insert(fashionChallenges)
      .values({
        title: String(title).slice(0, 120),
        description: String(description).slice(0, 400),
        category: String(category || 'Styling').slice(0, 60),
        frequency: ['daily', 'weekly', 'monthly'].includes(String(frequency)) ? String(frequency) : 'weekly',
        rewardPoints: Math.max(25, Math.min(2000, Math.round(Number(rewardPoints)) || 150)),
        endsAt: new Date(Date.now() + 7 * 24 * 60 * 60 * 1000),
      })
      .returning();

    res.status(201).json({ challenge: { ...created, participantsCount: 0, hasJoined: false } });
  } catch (err) {
    console.error('Create challenge error:', err);
    res.status(500).json({ error: 'Failed to launch fashion challenge.' });
  }
});

fashionRouter.post('/challenges/:id/join', requireAuth, async (req: AuthRequest, res) => {
  try {
    const challengeId = Number(req.params.id);
    const { challengeParticipants } = await import('../db/schema.ts');
    const [challenge] = await db
      .select()
      .from(fashionChallenges)
      .where(eq(fashionChallenges.id, challengeId))
      .limit(1);

    if (!challenge) {
      res.status(404).json({ error: 'Challenge not found.' });
      return;
    }
    if (new Date(challenge.endsAt) <= new Date()) {
      res.status(409).json({ error: 'This challenge has ended.' });
      return;
    }

    const entry = await db.transaction(async (tx) => {
      const [row] = await tx
        .insert(challengeParticipants)
        .values({
          challengeId,
          userId: req.dbUser!.id,
          entryNote: String(req.body?.entryNote || 'Joined challenge!').slice(0, 300),
          score: 25,
        })
        .onConflictDoNothing()
        .returning();
      if (!row) return null;
      await tx
        .update(users)
        .set({ points: sql`${users.points} + 25`, streakDays: sql`${users.streakDays} + 1` })
        .where(eq(users.id, req.dbUser!.id));
      return row;
    });
    if (!entry) {
      res.status(409).json({ error: 'You have already joined this challenge.' });
      return;
    }

    res.status(201).json({ entry, pointsAwarded: 25 });
  } catch (err) {
    console.error('Join challenge error:', err);
    res.status(500).json({ error: 'Failed to join challenge.' });
  }
});

// --- RULE-BASED & WEIGHTED RECOMMENDATION ENGINE ---

fashionRouter.get('/recommendations', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const { follows, products } = await import('../db/schema.ts');
    const userInterests = new Set((req.dbUser?.fashionInterests || []).map((i) => i.toLowerCase()));

    const [allUsers, allFollows, allProducts, allCommunities] = await Promise.all([
      db.select().from(users).orderBy(desc(users.points)).limit(20),
      db.select().from(follows),
      db.select().from(products).orderBy(desc(products.clicksCount)).limit(10),
      db.select().from(communities).orderBy(desc(communities.membersCount)).limit(6),
    ]);

    const myFollowing = new Set(
      req.dbUser ? allFollows.filter((f) => f.followerId === req.dbUser!.id).map((f) => f.followingId) : [],
    );

    const recommendedUsers = allUsers
      .filter((u) => !req.dbUser || u.id !== req.dbUser.id)
      .map((u) => {
        const overlap = (u.fashionInterests || []).filter((i) => userInterests.has(i.toLowerCase()));
        return {
          id: u.id,
          username: u.username,
          displayName: u.displayName,
          avatarUrl: u.avatarUrl,
          role: u.role,
          isVerified: u.isVerified,
          isFollowing: myFollowing.has(u.id),
          reason:
            overlap.length > 0
              ? `Matches your interest in ${overlap[0]}`
              : `Trending ${u.role} in ${u.location}`,
        };
      })
      .slice(0, 4);

    res.json({
      recommendedUsers,
      recommendedProducts: allProducts.slice(0, 4),
      recommendedCommunities: allCommunities.slice(0, 3),
    });
  } catch (err) {
    console.error('Recommendations error:', err);
    res.status(500).json({ error: 'Failed to load recommendations.' });
  }
});

