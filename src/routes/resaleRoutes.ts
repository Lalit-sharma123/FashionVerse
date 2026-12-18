import { Router, type Response } from 'express';
import { and, asc, desc, eq, ilike, inArray, ne, or, sql, type SQL } from 'drizzle-orm';
import { db } from '../db/index.ts';
import {
  blockedUsers,
  conversationMembers,
  conversations,
  messages,
  resaleListings,
  resaleRequests,
  users,
  wardrobeItems,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { isUploadUrl } from '../services/uploadService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const resaleRouter = validateIdParams(Router());

// ---------------------------------------------------------------------------
// Rules and constants
// ---------------------------------------------------------------------------

/** Platform commission on a completed sale (10%). */
export const SALE_COMMISSION_RATE = 0.1;
/** Platform commission on a completed rental (15%). */
export const RENTAL_COMMISSION_RATE = 0.15;

const MAX_PRICE_INR = 1_000_000;
const MAX_IMAGES = 6;
const MAX_RENT_DAYS = 30;
const MIN_OFFER_RATIO = 0.5;
const PAGE_MAX = 40;

const CONDITIONS = ['new_with_tags', 'like_new', 'good', 'fair'] as const;
const LISTING_TYPES = ['sell', 'rent', 'both'] as const;
type ListingType = (typeof LISTING_TYPES)[number];

const SEED_IMAGE_PATTERN = /^\/src\/assets\/images\/[A-Za-z0-9_\-/]+\.(?:jpe?g|png|webp|gif)$/;
const SIZE_PATTERN = /^[A-Za-z0-9 .,/()+-]{1,20}$/;
const CITY_PATTERN = /^[\p{L} .'-]{2,60}$/u;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

type Tx = Parameters<Parameters<typeof db.transaction>[0]>[0];
type ListingRow = typeof resaleListings.$inferSelect;
type RequestRow = typeof resaleRequests.$inferSelect;

class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function fail(res: Response, err: unknown, context: string, fallback: string) {
  if (err instanceof HttpError) {
    res.status(err.status).json({ error: err.message });
    return;
  }
  console.error(`${context}:`, err);
  res.status(500).json({ error: fallback });
}

function parseId(value: unknown): number | null {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 && n < 2 ** 31 ? n : null;
}

function inr(n: number): string {
  return `₹${n.toLocaleString('en-IN')}`;
}

/** Today's date in India as YYYY-MM-DD. */
function todayIst(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
}

function parseDay(value: unknown): number | null {
  if (typeof value !== 'string' || !DATE_PATTERN.test(value)) return null;
  const [y, m, d] = value.split('-').map(Number);
  const t = Date.UTC(y, m - 1, d);
  const back = new Date(t);
  if (back.getUTCFullYear() !== y || back.getUTCMonth() !== m - 1 || back.getUTCDate() !== d) return null;
  return t / 86_400_000;
}

function isAllowedImage(url: string, extraAllowed: string[] = []): boolean {
  return isUploadUrl(url) || extraAllowed.includes(url);
}

function isStaff(role: string): boolean {
  return role === 'admin' || role === 'moderator';
}

// ---------------------------------------------------------------------------
// Input validation
// ---------------------------------------------------------------------------

interface ListingFields {
  title: string;
  description: string;
  category: string;
  brand: string;
  size: string;
  color: string;
  condition: string;
  listingType: ListingType;
  priceInr: number;
  rentPerDayInr: number;
  depositInr: number;
  city: string;
  imageUrls: string[];
}

function optionalText(body: Record<string, unknown>, key: string, max: number, label: string): string | undefined {
  if (body[key] === undefined || body[key] === null) return undefined;
  if (typeof body[key] !== 'string') throw new HttpError(400, `${label} must be text.`);
  const v = (body[key] as string).trim();
  if (v.length > max) throw new HttpError(400, `${label} can be at most ${max} characters.`);
  return v;
}

function optionalPrice(body: Record<string, unknown>, key: string, label: string): number | undefined {
  const raw = body[key];
  if (raw === undefined || raw === null || raw === '') return undefined;
  const n = typeof raw === 'number' ? raw : typeof raw === 'string' && /^\d+$/.test(raw.trim()) ? Number(raw) : NaN;
  if (!Number.isInteger(n) || n < 0 || n > MAX_PRICE_INR) {
    throw new HttpError(400, `${label} must be a whole number of rupees up to ${inr(MAX_PRICE_INR)}.`);
  }
  return n;
}

/**
 * Validates the merged listing fields (defaults + body). `partial` carries the raw body; `base` the defaults
 * (from a wardrobe item on create, or the current listing on edit).
 */
function buildListingFields(
  body: Record<string, unknown>,
  base: Partial<ListingFields>,
  allowedExtraImages: string[],
): ListingFields {
  const title = optionalText(body, 'title', 100, 'Title') ?? base.title ?? '';
  if (title.length < 3) throw new HttpError(400, 'Title must be 3 to 100 characters.');

  const description = optionalText(body, 'description', 1000, 'Description') ?? base.description ?? '';

  const category = optionalText(body, 'category', 40, 'Category') ?? base.category ?? '';
  if (category.length < 2) throw new HttpError(400, 'Choose a category.');

  const brand = optionalText(body, 'brand', 60, 'Brand') ?? base.brand ?? '';
  const color = optionalText(body, 'color', 30, 'Colour') ?? base.color ?? '';

  const size = optionalText(body, 'size', 20, 'Size') ?? base.size ?? '';
  if (!SIZE_PATTERN.test(size)) throw new HttpError(400, 'Enter a size such as S, M, XL, 32 or Free size.');

  const condition = optionalText(body, 'condition', 20, 'Condition') ?? base.condition ?? '';
  if (!(CONDITIONS as readonly string[]).includes(condition)) {
    throw new HttpError(400, 'Condition must be new with tags, like new, good or fair.');
  }

  const listingType = (optionalText(body, 'listingType', 10, 'Listing type') ?? base.listingType ?? '') as ListingType;
  if (!LISTING_TYPES.includes(listingType)) throw new HttpError(400, 'Choose whether to sell, rent or both.');

  const city = optionalText(body, 'city', 60, 'City') ?? base.city ?? '';
  if (!CITY_PATTERN.test(city)) throw new HttpError(400, 'Enter your city (letters only, 2 to 60 characters).');

  let priceInr = optionalPrice(body, 'priceInr', 'Price') ?? base.priceInr ?? 0;
  let rentPerDayInr = optionalPrice(body, 'rentPerDayInr', 'Rent per day') ?? base.rentPerDayInr ?? 0;
  let depositInr = optionalPrice(body, 'depositInr', 'Deposit') ?? base.depositInr ?? 0;
  const sells = listingType === 'sell' || listingType === 'both';
  const rents = listingType === 'rent' || listingType === 'both';
  if (sells && priceInr <= 0) throw new HttpError(400, 'Set a selling price (a positive whole number of rupees).');
  if (rents && rentPerDayInr <= 0) throw new HttpError(400, 'Set a rent per day (a positive whole number of rupees).');
  if (!sells) priceInr = 0;
  if (!rents) {
    rentPerDayInr = 0;
    depositInr = 0;
  }

  let imageUrls = base.imageUrls ?? [];
  if (body.imageUrls !== undefined) {
    if (!Array.isArray(body.imageUrls)) throw new HttpError(400, 'Images must be a list of uploaded photo URLs.');
    imageUrls = body.imageUrls.map((u) => (typeof u === 'string' ? u.trim() : ''));
  }
  imageUrls = [...new Set(imageUrls)];
  if (imageUrls.length < 1 || imageUrls.length > MAX_IMAGES) {
    throw new HttpError(400, `Add 1 to ${MAX_IMAGES} photos.`);
  }
  if (!imageUrls.every((u) => isAllowedImage(u, allowedExtraImages))) {
    throw new HttpError(400, 'One of the photos is not a valid upload. Please upload it again.');
  }

  return {
    title,
    description,
    category,
    brand,
    size,
    color,
    condition,
    listingType,
    priceInr,
    rentPerDayInr,
    depositInr,
    city,
    imageUrls,
  };
}

// ---------------------------------------------------------------------------
// Shared helpers
// ---------------------------------------------------------------------------

async function isBlockedBetween(a: number, b: number, conn: typeof db | Tx = db): Promise<boolean> {
  const [row] = await conn
    .select({ id: blockedUsers.id })
    .from(blockedUsers)
    .where(
      or(
        and(eq(blockedUsers.blockerId, a), eq(blockedUsers.blockedId, b)),
        and(eq(blockedUsers.blockerId, b), eq(blockedUsers.blockedId, a)),
      ),
    )
    .limit(1);
  return Boolean(row);
}

/** Reuses the one-to-one conversation between two users, or creates it (same logic as POST /messages/conversations). */
async function getOrCreateDirectConversation(
  tx: Tx,
  a: { id: number; displayName: string },
  b: { id: number; displayName: string },
): Promise<number> {
  const shared = await tx
    .select({ id: conversations.id })
    .from(conversations)
    .innerJoin(conversationMembers, eq(conversationMembers.conversationId, conversations.id))
    .where(and(eq(conversations.isGroup, false), inArray(conversationMembers.userId, [a.id, b.id])))
    .groupBy(conversations.id)
    .having(sql`count(distinct ${conversationMembers.userId}) = 2`)
    .limit(1);
  if (shared.length) return shared[0].id;

  const [created] = await tx
    .insert(conversations)
    .values({ title: `${a.displayName} & ${b.displayName}`, isGroup: false })
    .returning({ id: conversations.id });
  await tx.insert(conversationMembers).values([
    { conversationId: created.id, userId: a.id },
    { conversationId: created.id, userId: b.id },
  ]);
  return created.id;
}

async function postAutoMessage(tx: Tx, conversationId: number | null, senderId: number, content: string) {
  if (!conversationId) return;
  await tx.insert(messages).values({ conversationId, senderId, content });
}

const sellerColumns = {
  id: users.id,
  username: users.username,
  displayName: users.displayName,
  avatarUrl: users.avatarUrl,
  isVerified: users.isVerified,
};

function describeRental(r: { rentFrom: string; rentTo: string }): string {
  const days = (parseDay(r.rentTo)! - parseDay(r.rentFrom)!) + 1;
  return `${r.rentFrom} to ${r.rentTo} (${days} day${days === 1 ? '' : 's'})`;
}

/** Excludes listings whose seller blocked the viewer or was blocked by them. */
function notBlockedWith(viewerId: number): SQL {
  return sql`not exists (select 1 from ${blockedUsers} where (${blockedUsers.blockerId} = ${viewerId} and ${blockedUsers.blockedId} = ${resaleListings.sellerId}) or (${blockedUsers.blockedId} = ${viewerId} and ${blockedUsers.blockerId} = ${resaleListings.sellerId}))`;
}

function escapeLike(s: string): string {
  return s.replace(/[\\%_]/g, (c) => `\\${c}`);
}

async function lockRequestWithListing(tx: Tx, requestId: number): Promise<{ request: RequestRow; listing: ListingRow }> {
  const [found] = await tx
    .select({ listingId: resaleRequests.listingId })
    .from(resaleRequests)
    .where(eq(resaleRequests.id, requestId))
    .limit(1);
  if (!found) throw new HttpError(404, 'Request not found.');
  // Lock the listing first, then the request, so concurrent actions on one listing are serialised.
  const [listing] = await tx
    .select()
    .from(resaleListings)
    .where(eq(resaleListings.id, found.listingId))
    .for('update')
    .limit(1);
  const [request] = await tx
    .select()
    .from(resaleRequests)
    .where(eq(resaleRequests.id, requestId))
    .for('update')
    .limit(1);
  if (!listing || !request) throw new HttpError(404, 'Request not found.');
  return { request, listing };
}

async function setRequestStatus(tx: Tx, id: number, status: string, extra: Partial<RequestRow> = {}) {
  await tx
    .update(resaleRequests)
    .set({ ...extra, status, updatedAt: new Date() })
    .where(eq(resaleRequests.id, id));
}

/** Declines the given requests and tells each buyer in their conversation. */
async function declineRequests(tx: Tx, rows: RequestRow[], sellerId: number, reason: string) {
  if (!rows.length) return;
  await tx
    .update(resaleRequests)
    .set({ status: 'declined', updatedAt: new Date() })
    .where(inArray(resaleRequests.id, rows.map((r) => r.id)));
  for (const r of rows) await postAutoMessage(tx, r.conversationId, sellerId, reason);
}

// ---------------------------------------------------------------------------
// Listings
// ---------------------------------------------------------------------------

resaleRouter.post('/resale/listings', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const body = (req.body ?? {}) as Record<string, unknown>;

    let wardrobeItemId: number | null = null;
    if (body.wardrobeItemId !== undefined && body.wardrobeItemId !== null && body.wardrobeItemId !== '') {
      wardrobeItemId = parseId(body.wardrobeItemId);
      if (!wardrobeItemId) throw new HttpError(400, 'Invalid wardrobe item.');
    }

    const listing = await db.transaction(async (tx) => {
      let base: Partial<ListingFields> = {};
      let extraImages: string[] = [];
      if (wardrobeItemId) {
        // Lock the item so two quick submits cannot both create an active listing for it.
        const [item] = await tx
          .select()
          .from(wardrobeItems)
          .where(and(eq(wardrobeItems.id, wardrobeItemId), eq(wardrobeItems.userId, user.id)))
          .for('update')
          .limit(1);
        if (!item) throw new HttpError(404, 'That wardrobe item was not found in your wardrobe.');
        const [existing] = await tx
          .select({ id: resaleListings.id })
          .from(resaleListings)
          .where(
            and(eq(resaleListings.wardrobeItemId, item.id), inArray(resaleListings.status, ['active', 'reserved'])),
          )
          .limit(1);
        if (existing) throw new HttpError(409, 'This item is already listed. Edit the existing listing instead.');

        const itemImageOk = isUploadUrl(item.imageUrl) || SEED_IMAGE_PATTERN.test(item.imageUrl);
        if (itemImageOk) extraImages = [item.imageUrl];
        base = {
          title: item.name.trim().slice(0, 100),
          category: item.category.trim().slice(0, 40),
          brand: item.brand.trim().slice(0, 60),
          size: item.size.trim().slice(0, 20),
          color: item.color.trim().slice(0, 30),
          city: user.location?.split(',')[0]?.trim() || undefined,
          imageUrls: itemImageOk ? [item.imageUrl] : [],
        };
      }

      const fields = buildListingFields(body, base, extraImages);
      const [created] = await tx
        .insert(resaleListings)
        .values({ ...fields, sellerId: user.id, wardrobeItemId })
        .returning();
      return created;
    });

    res.status(201).json({ listing });
  } catch (err) {
    fail(res, err, 'Create resale listing error', 'Could not create the listing.');
  }
});

resaleRouter.patch('/resale/listings/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid listing.');
    const body = (req.body ?? {}) as Record<string, unknown>;

    const listing = await db.transaction(async (tx) => {
      const [current] = await tx.select().from(resaleListings).where(eq(resaleListings.id, id)).for('update').limit(1);
      if (!current || (current.status === 'removed' && current.sellerId !== user.id)) {
        throw new HttpError(404, 'Listing not found.');
      }
      if (current.sellerId !== user.id) throw new HttpError(403, 'Only the seller can edit this listing.');
      if (current.status === 'sold') throw new HttpError(409, 'A sold listing can no longer be edited.');
      if (current.status === 'removed') throw new HttpError(409, 'This listing was removed.');
      // The buyer agreed to these details; changing them mid-deal would be a bait-and-switch.
      if (current.status === 'reserved') throw new HttpError(409, 'A reserved listing cannot be edited until the deal completes or is cancelled.');

      const fields = buildListingFields(body, current as Partial<ListingFields>, current.imageUrls);
      const [updated] = await tx
        .update(resaleListings)
        .set({ ...fields, updatedAt: new Date() })
        .where(eq(resaleListings.id, id))
        .returning();
      return updated;
    });

    res.json({ listing });
  } catch (err) {
    fail(res, err, 'Update resale listing error', 'Could not update the listing.');
  }
});

resaleRouter.delete('/resale/listings/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid listing.');

    await db.transaction(async (tx) => {
      const [current] = await tx.select().from(resaleListings).where(eq(resaleListings.id, id)).for('update').limit(1);
      if (!current || current.status === 'removed') throw new HttpError(404, 'Listing not found.');
      const isOwner = current.sellerId === user.id;
      if (!isOwner && !isStaff(user.role)) throw new HttpError(403, 'Only the seller can remove this listing.');
      if (current.status === 'sold' && !isStaff(user.role)) {
        throw new HttpError(409, 'A sold listing stays in your history and cannot be removed.');
      }

      await tx
        .update(resaleListings)
        .set({ status: 'removed', updatedAt: new Date() })
        .where(eq(resaleListings.id, id));
      const open = await tx
        .select()
        .from(resaleRequests)
        .where(and(eq(resaleRequests.listingId, id), inArray(resaleRequests.status, ['pending', 'accepted'])));
      await declineRequests(tx, open, current.sellerId, `"${current.title}" is no longer available, so your request was closed.`);
    });

    res.json({ success: true });
  } catch (err) {
    fail(res, err, 'Remove resale listing error', 'Could not remove the listing.');
  }
});

resaleRouter.get('/resale/listings', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const viewer = req.dbUser;
    const str = (key: string, max = 60) => {
      const v = req.query[key];
      return typeof v === 'string' ? v.trim().slice(0, max) : '';
    };
    const conditions: SQL[] = [eq(resaleListings.status, 'active'), eq(users.isSuspended, false)];

    const q = str('q', 80);
    if (q) {
      const like = `%${escapeLike(q)}%`;
      conditions.push(
        or(ilike(resaleListings.title, like), ilike(resaleListings.brand, like), ilike(resaleListings.category, like))!,
      );
    }
    const category = str('category', 40);
    if (category) conditions.push(ilike(resaleListings.category, escapeLike(category)));
    const size = str('size', 20);
    if (size) conditions.push(ilike(resaleListings.size, escapeLike(size)));
    const city = str('city', 60);
    if (city) conditions.push(ilike(resaleListings.city, `${escapeLike(city)}%`));

    const type = str('type', 10);
    if (type && type !== 'sell' && type !== 'rent') {
      throw new HttpError(400, 'Type must be sell or rent.');
    }
    if (type) conditions.push(inArray(resaleListings.listingType, [type, 'both']));

    // Price filters and sorting use the rent per day when browsing rentals, otherwise the sale price.
    const priceExpr =
      type === 'rent'
        ? sql`${resaleListings.rentPerDayInr}`
        : sql`case when ${resaleListings.listingType} = 'rent' then ${resaleListings.rentPerDayInr} else ${resaleListings.priceInr} end`;
    const minPrice = optionalPrice(req.query as Record<string, unknown>, 'minPrice', 'Minimum price');
    const maxPrice = optionalPrice(req.query as Record<string, unknown>, 'maxPrice', 'Maximum price');
    if (minPrice !== undefined) conditions.push(sql`${priceExpr} >= ${minPrice}`);
    if (maxPrice !== undefined) conditions.push(sql`${priceExpr} <= ${maxPrice}`);

    if (viewer) conditions.push(notBlockedWith(viewer.id));

    const sort = str('sort', 20) || 'newest';
    if (!['newest', 'price_asc', 'price_desc'].includes(sort)) {
      throw new HttpError(400, 'Sort must be newest, price_asc or price_desc.');
    }
    const order =
      sort === 'price_asc'
        ? [asc(priceExpr), desc(resaleListings.id)]
        : sort === 'price_desc'
          ? [desc(priceExpr), desc(resaleListings.id)]
          : [desc(resaleListings.createdAt), desc(resaleListings.id)];

    const limitRaw = Number(req.query.limit ?? 20);
    const offsetRaw = Number(req.query.offset ?? 0);
    const limit = Number.isInteger(limitRaw) ? Math.min(Math.max(limitRaw, 1), PAGE_MAX) : 20;
    const offset = Number.isInteger(offsetRaw) ? Math.min(Math.max(offsetRaw, 0), 10_000) : 0;

    const rows = await db
      .select({ listing: resaleListings, seller: sellerColumns })
      .from(resaleListings)
      .innerJoin(users, eq(users.id, resaleListings.sellerId))
      .where(and(...conditions))
      .orderBy(...order)
      .limit(limit + 1)
      .offset(offset);

    res.json({
      listings: rows.slice(0, limit).map((r) => ({ ...r.listing, seller: r.seller })),
      hasMore: rows.length > limit,
      nextOffset: offset + Math.min(rows.length, limit),
    });
  } catch (err) {
    fail(res, err, 'List resale listings error', 'Could not load listings.');
  }
});

/** One counted view per viewer per listing per hour (in memory; enough to stop refresh-inflation). */
const recentViews = new Map<string, number>();
function countView(listingId: number, viewerKey: string): boolean {
  const key = `${listingId}:${viewerKey}`;
  const now = Date.now();
  const last = recentViews.get(key);
  if (last && now - last < 60 * 60 * 1000) return false;
  if (recentViews.size > 50_000) recentViews.clear();
  recentViews.set(key, now);
  return true;
}

resaleRouter.get('/resale/listings/:id', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const viewer = req.dbUser;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid listing.');

    const [row] = await db
      .select({ listing: resaleListings, seller: sellerColumns, sellerSuspended: users.isSuspended })
      .from(resaleListings)
      .innerJoin(users, eq(users.id, resaleListings.sellerId))
      .where(eq(resaleListings.id, id))
      .limit(1);
    const isOwner = Boolean(viewer && row && row.listing.sellerId === viewer.id);
    if (!row || (!isOwner && (row.listing.status === 'removed' || row.sellerSuspended))) {
      throw new HttpError(404, 'Listing not found.');
    }
    if (viewer && !isOwner && (await isBlockedBetween(viewer.id, row.listing.sellerId))) {
      throw new HttpError(404, 'Listing not found.');
    }

    let viewsCount = row.listing.viewsCount;
    if (!isOwner && countView(id, viewer?.id ? `u${viewer.id}` : `ip${req.ip || ''}`)) {
      const [updated] = await db
        .update(resaleListings)
        .set({ viewsCount: sql`${resaleListings.viewsCount} + 1` })
        .where(eq(resaleListings.id, id))
        .returning({ viewsCount: resaleListings.viewsCount });
      viewsCount = updated?.viewsCount ?? viewsCount + 1;
    }

    const [booked, mine] = await Promise.all([
      db
        .select({ rentFrom: resaleRequests.rentFrom, rentTo: resaleRequests.rentTo })
        .from(resaleRequests)
        .where(
          and(
            eq(resaleRequests.listingId, id),
            eq(resaleRequests.requestType, 'rent'),
            inArray(resaleRequests.status, ['accepted', 'completed']),
            sql`${resaleRequests.rentTo} >= ${todayIst()}`,
          ),
        )
        .orderBy(asc(resaleRequests.rentFrom))
        .limit(50),
      viewer && !isOwner
        ? db
            .select()
            .from(resaleRequests)
            .where(
              and(
                eq(resaleRequests.listingId, id),
                eq(resaleRequests.buyerId, viewer.id),
                inArray(resaleRequests.status, ['pending', 'accepted']),
              ),
            )
            .orderBy(desc(resaleRequests.createdAt))
            .limit(5)
        : Promise.resolve([]),
    ]);

    res.json({
      listing: { ...row.listing, viewsCount, seller: row.seller },
      bookedRanges: booked,
      myRequests: mine,
      isOwner,
    });
  } catch (err) {
    fail(res, err, 'Get resale listing error', 'Could not load the listing.');
  }
});

resaleRouter.get('/resale/mine', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const listings = await db
      .select()
      .from(resaleListings)
      .where(and(eq(resaleListings.sellerId, user.id), ne(resaleListings.status, 'removed')))
      .orderBy(desc(resaleListings.createdAt))
      .limit(200);
    const ids = listings.map((l) => l.id);
    const requests = ids.length
      ? await db
          .select({ request: resaleRequests, buyer: sellerColumns })
          .from(resaleRequests)
          .innerJoin(users, eq(users.id, resaleRequests.buyerId))
          .where(
            and(
              inArray(resaleRequests.listingId, ids),
              inArray(resaleRequests.status, ['pending', 'accepted', 'completed']),
            ),
          )
          .orderBy(desc(resaleRequests.createdAt))
      : [];
    const byListing = new Map<number, unknown[]>();
    for (const r of requests) {
      const list = byListing.get(r.request.listingId) ?? [];
      list.push({ ...r.request, buyer: r.buyer });
      byListing.set(r.request.listingId, list);
    }
    res.json({ listings: listings.map((l) => ({ ...l, requests: byListing.get(l.id) ?? [] })) });
  } catch (err) {
    fail(res, err, 'My resale listings error', 'Could not load your listings.');
  }
});

resaleRouter.get('/resale/requests/mine', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const rows = await db
      .select({
        request: resaleRequests,
        listing: {
          id: resaleListings.id,
          title: resaleListings.title,
          imageUrls: resaleListings.imageUrls,
          listingType: resaleListings.listingType,
          priceInr: resaleListings.priceInr,
          rentPerDayInr: resaleListings.rentPerDayInr,
          depositInr: resaleListings.depositInr,
          city: resaleListings.city,
          status: resaleListings.status,
        },
        seller: sellerColumns,
      })
      .from(resaleRequests)
      .innerJoin(resaleListings, eq(resaleListings.id, resaleRequests.listingId))
      .innerJoin(users, eq(users.id, resaleListings.sellerId))
      .where(eq(resaleRequests.buyerId, user.id))
      .orderBy(desc(resaleRequests.createdAt))
      .limit(100);
    res.json({ requests: rows.map((r) => ({ ...r.request, listing: { ...r.listing, seller: r.seller } })) });
  } catch (err) {
    fail(res, err, 'My resale requests error', 'Could not load your requests.');
  }
});

// ---------------------------------------------------------------------------
// Requests
// ---------------------------------------------------------------------------

resaleRouter.post('/resale/listings/:id/requests', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid listing.');
    const body = (req.body ?? {}) as Record<string, unknown>;
    const requestType = body.requestType;
    if (requestType !== 'buy' && requestType !== 'rent') throw new HttpError(400, 'Request type must be buy or rent.');
    const note = optionalText(body, 'message', 500, 'Message') ?? '';

    const request = await db.transaction(async (tx) => {
      const [listing] = await tx.select().from(resaleListings).where(eq(resaleListings.id, id)).for('update').limit(1);
      if (!listing || listing.status === 'removed') throw new HttpError(404, 'Listing not found.');
      if (listing.sellerId === user.id) throw new HttpError(400, 'You cannot send a request on your own listing.');
      const [seller] = await tx.select().from(users).where(eq(users.id, listing.sellerId)).limit(1);
      if (!seller || seller.isSuspended) throw new HttpError(404, 'Listing not found.');
      if (await isBlockedBetween(user.id, seller.id, tx)) {
        throw new HttpError(403, 'You cannot send a request to this seller.');
      }
      if (listing.status !== 'active') {
        throw new HttpError(409, listing.status === 'sold' ? 'This item has already been sold.' : 'This item is reserved for another buyer.');
      }
      if (requestType === 'buy' && listing.listingType === 'rent') throw new HttpError(400, 'This item is only for rent.');
      if (requestType === 'rent' && listing.listingType === 'sell') throw new HttpError(400, 'This item is only for sale.');

      const [pending] = await tx
        .select({ id: resaleRequests.id })
        .from(resaleRequests)
        .where(
          and(
            eq(resaleRequests.listingId, id),
            eq(resaleRequests.buyerId, user.id),
            eq(resaleRequests.status, 'pending'),
          ),
        )
        .limit(1);
      if (pending) throw new HttpError(409, 'You already have a pending request on this item. Cancel it to send a new one.');

      let offerInr: number;
      let rentFrom = '';
      let rentTo = '';
      let intro: string;
      if (requestType === 'buy') {
        const offer = optionalPrice(body, 'offerInr', 'Offer');
        const min = Math.ceil(listing.priceInr * MIN_OFFER_RATIO);
        if (offer === undefined || offer < min || offer > listing.priceInr) {
          throw new HttpError(400, `Your offer must be between ${inr(min)} and ${inr(listing.priceInr)}.`);
        }
        offerInr = offer;
        intro = `Hi! I'd like to buy "${listing.title}" for ${inr(offerInr)}${offerInr < listing.priceInr ? ` (listed at ${inr(listing.priceInr)})` : ''}.`;
      } else {
        const from = parseDay(body.rentFrom);
        const to = parseDay(body.rentTo);
        if (from === null || to === null) throw new HttpError(400, 'Choose valid rental dates (YYYY-MM-DD).');
        const today = parseDay(todayIst())!;
        if (from < today) throw new HttpError(400, 'The rental cannot start in the past.');
        if (from > today + 365) throw new HttpError(400, 'Rentals can be booked up to a year ahead.');
        const days = to - from + 1;
        if (days < 1) throw new HttpError(400, 'The return date must be on or after the start date.');
        if (days > MAX_RENT_DAYS) throw new HttpError(400, `Rentals can be at most ${MAX_RENT_DAYS} days.`);
        rentFrom = body.rentFrom as string;
        rentTo = body.rentTo as string;

        const [clash] = await tx
          .select({ id: resaleRequests.id, rentFrom: resaleRequests.rentFrom, rentTo: resaleRequests.rentTo })
          .from(resaleRequests)
          .where(
            and(
              eq(resaleRequests.listingId, id),
              eq(resaleRequests.requestType, 'rent'),
              inArray(resaleRequests.status, ['accepted', 'completed']),
              sql`${resaleRequests.rentFrom} <= ${rentTo}`,
              sql`${resaleRequests.rentTo} >= ${rentFrom}`,
            ),
          )
          .limit(1);
        if (clash) {
          throw new HttpError(409, `Those dates overlap a confirmed rental (${clash.rentFrom} to ${clash.rentTo}). Pick other dates.`);
        }
        offerInr = days * listing.rentPerDayInr;
        if (offerInr > MAX_PRICE_INR * MAX_RENT_DAYS) throw new HttpError(400, 'That rental total is too large.');
        intro =
          `Hi! I'd like to rent "${listing.title}" from ${describeRental({ rentFrom, rentTo })} for ${inr(offerInr)}` +
          (listing.depositInr > 0 ? ` plus a refundable deposit of ${inr(listing.depositInr)}.` : '.');
      }

      const conversationId = await getOrCreateDirectConversation(tx, user, seller);
      const [created] = await tx
        .insert(resaleRequests)
        .values({
          listingId: id,
          buyerId: user.id,
          requestType,
          offerInr,
          rentFrom,
          rentTo,
          message: note,
          conversationId,
        })
        .returning();
      await postAutoMessage(tx, conversationId, user.id, note ? `${intro}\n${note}` : intro);
      return created;
    });

    res.status(201).json({ request });
  } catch (err) {
    fail(res, err, 'Create resale request error', 'Could not send your request.');
  }
});

resaleRouter.post('/resale/requests/:id/accept', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid request.');

    const result = await db.transaction(async (tx) => {
      const { request, listing } = await lockRequestWithListing(tx, id);
      if (listing.sellerId !== user.id) throw new HttpError(403, 'Only the seller can accept this request.');
      if (request.status !== 'pending') throw new HttpError(409, `This request is already ${request.status}.`);
      if (listing.status !== 'active') throw new HttpError(409, `This listing is ${listing.status}.`);
      if (await isBlockedBetween(user.id, request.buyerId, tx)) {
        throw new HttpError(403, 'You cannot accept a request from this account.');
      }

      let autoDeclined = 0;
      if (request.requestType === 'buy') {
        if (listing.listingType === 'rent') throw new HttpError(409, 'This listing is no longer for sale.');
        await setRequestStatus(tx, request.id, 'accepted');
        await tx
          .update(resaleListings)
          .set({ status: 'reserved', updatedAt: new Date() })
          .where(eq(resaleListings.id, listing.id));
        const others = await tx
          .select()
          .from(resaleRequests)
          .where(
            and(
              eq(resaleRequests.listingId, listing.id),
              eq(resaleRequests.requestType, 'buy'),
              eq(resaleRequests.status, 'pending'),
              ne(resaleRequests.id, request.id),
            ),
          );
        await declineRequests(tx, others, user.id, `Sorry, "${listing.title}" has been reserved for another buyer.`);
        autoDeclined = others.length;
        await postAutoMessage(
          tx,
          request.conversationId,
          user.id,
          `Accepted! "${listing.title}" is reserved for you at ${inr(request.offerInr)}. Let's agree on payment and a safe place to meet.`,
        );
      } else {
        if (listing.listingType === 'sell') throw new HttpError(409, 'This listing is no longer for rent.');
        const [clash] = await tx
          .select({ id: resaleRequests.id })
          .from(resaleRequests)
          .where(
            and(
              eq(resaleRequests.listingId, listing.id),
              eq(resaleRequests.requestType, 'rent'),
              inArray(resaleRequests.status, ['accepted', 'completed']),
              sql`${resaleRequests.rentFrom} <= ${request.rentTo}`,
              sql`${resaleRequests.rentTo} >= ${request.rentFrom}`,
            ),
          )
          .limit(1);
        if (clash) throw new HttpError(409, 'These dates overlap a rental you already accepted.');
        await setRequestStatus(tx, request.id, 'accepted');
        const overlapping = await tx
          .select()
          .from(resaleRequests)
          .where(
            and(
              eq(resaleRequests.listingId, listing.id),
              eq(resaleRequests.requestType, 'rent'),
              eq(resaleRequests.status, 'pending'),
              ne(resaleRequests.id, request.id),
              sql`${resaleRequests.rentFrom} <= ${request.rentTo}`,
              sql`${resaleRequests.rentTo} >= ${request.rentFrom}`,
            ),
          );
        await declineRequests(tx, overlapping, user.id, `Sorry, "${listing.title}" is already booked for those dates.`);
        autoDeclined = overlapping.length;
        await postAutoMessage(
          tx,
          request.conversationId,
          user.id,
          `Accepted! "${listing.title}" is booked for you from ${describeRental(request)} for ${inr(request.offerInr)}${listing.depositInr > 0 ? ` plus a ${inr(listing.depositInr)} refundable deposit` : ''}. Let's agree on pickup and return.`,
        );
      }
      return { autoDeclined };
    });

    res.json({ success: true, ...result });
  } catch (err) {
    fail(res, err, 'Accept resale request error', 'Could not accept the request.');
  }
});

resaleRouter.post('/resale/requests/:id/decline', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid request.');

    await db.transaction(async (tx) => {
      const { request, listing } = await lockRequestWithListing(tx, id);
      if (listing.sellerId !== user.id) throw new HttpError(403, 'Only the seller can decline this request.');
      if (request.status !== 'pending' && request.status !== 'accepted') {
        throw new HttpError(409, `This request is already ${request.status}.`);
      }
      await setRequestStatus(tx, request.id, 'declined');
      // Releasing an accepted purchase puts the item back on sale.
      if (request.status === 'accepted' && request.requestType === 'buy' && listing.status === 'reserved') {
        await tx
          .update(resaleListings)
          .set({ status: 'active', updatedAt: new Date() })
          .where(eq(resaleListings.id, listing.id));
      }
      await postAutoMessage(
        tx,
        request.conversationId,
        user.id,
        `Sorry, I've declined your request to ${request.requestType} "${listing.title}".`,
      );
    });

    res.json({ success: true });
  } catch (err) {
    fail(res, err, 'Decline resale request error', 'Could not decline the request.');
  }
});

resaleRouter.post('/resale/requests/:id/cancel', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid request.');

    await db.transaction(async (tx) => {
      const { request, listing } = await lockRequestWithListing(tx, id);
      if (request.buyerId !== user.id) throw new HttpError(403, 'Only the buyer can cancel this request.');
      if (request.status !== 'pending' && request.status !== 'accepted') {
        throw new HttpError(409, `This request is already ${request.status}.`);
      }
      await setRequestStatus(tx, request.id, 'cancelled');
      if (request.status === 'accepted' && request.requestType === 'buy' && listing.status === 'reserved') {
        await tx
          .update(resaleListings)
          .set({ status: 'active', updatedAt: new Date() })
          .where(eq(resaleListings.id, listing.id));
      }
      await postAutoMessage(
        tx,
        request.conversationId,
        user.id,
        `I've cancelled my request to ${request.requestType} "${listing.title}".`,
      );
    });

    res.json({ success: true });
  } catch (err) {
    fail(res, err, 'Cancel resale request error', 'Could not cancel the request.');
  }
});

resaleRouter.post('/resale/requests/:id/complete', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) throw new HttpError(400, 'Invalid request.');

    const result = await db.transaction(async (tx) => {
      const { request, listing } = await lockRequestWithListing(tx, id);
      if (listing.sellerId !== user.id) throw new HttpError(403, 'Only the seller can mark this request completed.');
      if (request.status !== 'accepted') throw new HttpError(409, 'Only an accepted request can be marked completed.');

      const rate = request.requestType === 'buy' ? SALE_COMMISSION_RATE : RENTAL_COMMISSION_RATE;
      const commissionInr = Math.round(request.offerInr * rate);
      await setRequestStatus(tx, request.id, 'completed', { commissionInr });

      if (request.requestType === 'buy') {
        await tx
          .update(resaleListings)
          .set({ status: 'sold', updatedAt: new Date() })
          .where(eq(resaleListings.id, listing.id));
        // The item is gone: close everything else still open on it.
        const open = await tx
          .select()
          .from(resaleRequests)
          .where(
            and(
              eq(resaleRequests.listingId, listing.id),
              inArray(resaleRequests.status, ['pending', 'accepted']),
              ne(resaleRequests.id, request.id),
            ),
          );
        await declineRequests(tx, open, user.id, `Sorry, "${listing.title}" has been sold.`);
        await postAutoMessage(tx, request.conversationId, user.id, `Sale of "${listing.title}" marked as completed. Thank you, enjoy it!`);
      } else {
        await postAutoMessage(
          tx,
          request.conversationId,
          user.id,
          `Rental of "${listing.title}" from ${describeRental(request)} marked as completed. Thank you!`,
        );
      }
      return { commissionInr };
    });

    res.json({ success: true, ...result });
  } catch (err) {
    fail(res, err, 'Complete resale request error', 'Could not mark the request completed.');
  }
});
