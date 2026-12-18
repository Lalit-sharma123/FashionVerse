/**
 * AI Listing Assistant API (brand owners and admins only).
 *
 *   GET  /brands/:id/listing-health          score every product of a brand, weakest first
 *   POST /products/:id/listing-suggestions   audit one listing and suggest improvements (nothing is saved)
 *   POST /products/:id/listing-apply         publish the changes the seller approved (records a revision)
 *   POST /products/:id/listing-undo          restore the listing as it was before the last published change
 *   GET  /products/:id/listing-revisions     recent published changes
 *   POST /listing-assistant/draft            new product: upload a photo and details, get suggestions (nothing is saved)
 *   POST /listing-assistant/products         new product: publish the approved draft
 */
import { Router } from 'express';
import { and, desc, eq } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { brands, listingRevisions, products } from '../db/schema.ts';
import { requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { createRateLimiter } from '../middleware/rateLimit.ts';
import { applySuggestions, auditListing, cleanAttributes, cleanTags, type ListingInput } from '../lib/listingQuality.ts';
import {
  ListingInputError,
  brandListingHealth,
  loadListing,
  snapshot,
  suggestListing,
  syncFitSpec,
  toListing,
  validateChanges,
  restoreSnapshot,
  type ListingChanges,
} from '../services/listingAssistantService.ts';
import { UploadError, isUploadUrl, saveImageUpload } from '../services/uploadService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const listingRouter = validateIdParams(Router());

const suggestLimiter = createRateLimiter({ name: 'listing_assistant', windowMs: 60_000, maxRequests: 15 });

const parseId = (v: unknown) => {
  const n = Number(v);
  return Number.isInteger(n) && n > 0 ? n : null;
};

const canManage = (req: AuthRequest, ownerUserId: number | null) => req.dbUser!.role === 'admin' || ownerUserId === req.dbUser!.id;

async function ownedListing(req: AuthRequest, res: import('express').Response) {
  const id = parseId(req.params.id);
  const loaded = id ? await loadListing(id) : null;
  if (!loaded) {
    res.status(404).json({ error: 'Product not found.' });
    return null;
  }
  if (!canManage(req, loaded.brand.ownerUserId)) {
    res.status(403).json({ error: 'Only the brand that sells this product can use the Listing Assistant on it.' });
    return null;
  }
  return loaded;
}

listingRouter.get('/brands/:id/listing-health', requireAuth, async (req: AuthRequest, res) => {
  try {
    const brandId = parseId(req.params.id);
    const [brand] = brandId ? await db.select().from(brands).where(eq(brands.id, brandId)).limit(1) : [];
    if (!brand) {
      res.status(404).json({ error: 'Brand not found.' });
      return;
    }
    if (!canManage(req, brand.ownerUserId)) {
      res.status(403).json({ error: 'Only the brand owner can see its listing health.' });
      return;
    }
    res.json({ brandId: brand.id, brandName: brand.name, ...(await brandListingHealth(brand.id)) });
  } catch (err) {
    console.error('Listing health error:', err);
    res.status(500).json({ error: 'Could not check your listings.' });
  }
});

listingRouter.post('/products/:id/listing-suggestions', requireAuth, suggestLimiter, async (req: AuthRequest, res) => {
  try {
    const loaded = await ownedListing(req, res);
    if (!loaded) return;
    const notes = typeof req.body?.notes === 'string' ? req.body.notes : '';
    const result = await suggestListing({ listing: loaded.listing, userId: req.dbUser!.id, notes, useModel: req.body?.useModel !== false });
    res.json({
      productId: loaded.product.id,
      current: currentFields(loaded.listing),
      hasSizeChart: Boolean(loaded.listing.sizeChart && Object.keys(loaded.listing.sizeChart).length),
      ...result,
    });
  } catch (err) {
    console.error('Listing suggestions error:', err);
    res.status(500).json({ error: 'Could not analyse this listing.' });
  }
});

listingRouter.post('/products/:id/listing-apply', requireAuth, async (req: AuthRequest, res) => {
  try {
    const loaded = await ownedListing(req, res);
    if (!loaded) return;
    const changes = validateChanges(req.body?.changes);
    const keys = Object.keys(changes) as (keyof ListingChanges)[];
    if (keys.length === 0) {
      res.status(400).json({ error: 'Choose at least one change to publish.' });
      return;
    }
    const scoreBefore = auditListing(loaded.listing).score;
    const nextListing: ListingInput = applySuggestions(loaded.listing, changes);
    if (changes.attributes) nextListing.attributes = changes.attributes; // published attributes replace the old set
    const scoreAfter = auditListing(nextListing).score;
    const source = ['model', 'rules', 'manual'].includes(req.body?.source) ? String(req.body.source) : 'manual';

    const updated = await db.transaction(async (tx) => {
      const [row] = await tx.update(products).set(changes).where(eq(products.id, loaded.product.id)).returning();
      await tx.insert(listingRevisions).values({
        productId: loaded.product.id,
        userId: req.dbUser!.id,
        before: snapshot(loaded.product, keys),
        after: snapshot(row, keys),
        source,
        scoreBefore,
        scoreAfter,
      });
      return row;
    });
    await syncFitSpec(loaded.product.id, changes.attributes);
    res.json({ product: updated, scoreBefore, scoreAfter });
  } catch (err) {
    if (err instanceof ListingInputError) {
      res.status(400).json({ error: err.message });
      return;
    }
    console.error('Listing apply error:', err);
    res.status(500).json({ error: 'Could not publish the changes.' });
  }
});

listingRouter.post('/products/:id/listing-undo', requireAuth, async (req: AuthRequest, res) => {
  try {
    const loaded = await ownedListing(req, res);
    if (!loaded) return;
    const [last] = await db
      .select()
      .from(listingRevisions)
      .where(eq(listingRevisions.productId, loaded.product.id))
      .orderBy(desc(listingRevisions.createdAt), desc(listingRevisions.id))
      .limit(1);
    if (!last) {
      res.status(404).json({ error: 'There is no published change to undo.' });
      return;
    }
    const restore = restoreSnapshot(last.before);
    if (Object.keys(restore).length === 0) {
      res.status(409).json({ error: 'That change cannot be undone.' });
      return;
    }
    const updated = await db.transaction(async (tx) => {
      const [row] = await tx.update(products).set(restore).where(eq(products.id, loaded.product.id)).returning();
      await tx.delete(listingRevisions).where(and(eq(listingRevisions.id, last.id), eq(listingRevisions.productId, loaded.product.id)));
      return row;
    });
    if (restore.attributes) await syncFitSpec(loaded.product.id, restore.attributes);
    res.json({ product: updated, restored: Object.keys(restore) });
  } catch (err) {
    console.error('Listing undo error:', err);
    res.status(500).json({ error: 'Could not undo the last change.' });
  }
});

listingRouter.get('/products/:id/listing-revisions', requireAuth, async (req: AuthRequest, res) => {
  try {
    const loaded = await ownedListing(req, res);
    if (!loaded) return;
    const rows = await db
      .select()
      .from(listingRevisions)
      .where(eq(listingRevisions.productId, loaded.product.id))
      .orderBy(desc(listingRevisions.createdAt), desc(listingRevisions.id))
      .limit(10);
    res.json({
      revisions: rows.map((r) => ({
        id: r.id,
        fields: Object.keys(r.after),
        source: r.source,
        scoreBefore: r.scoreBefore,
        scoreAfter: r.scoreAfter,
        createdAt: r.createdAt,
      })),
    });
  } catch (err) {
    console.error('Listing revisions error:', err);
    res.status(500).json({ error: 'Could not load the change history.' });
  }
});

// ---------------------------------------------------------------------------
// New product: upload, analyse, review, publish
// ---------------------------------------------------------------------------

async function brandForUser(req: AuthRequest, requested: unknown) {
  const user = req.dbUser!;
  const id = parseId(requested);
  if (id) {
    const [brand] = await db.select().from(brands).where(eq(brands.id, id)).limit(1);
    return brand && canManage(req, brand.ownerUserId) ? brand : null;
  }
  const [own] = await db.select().from(brands).where(eq(brands.ownerUserId, user.id)).limit(1);
  return own ?? null;
}

function draftInput(body: Record<string, unknown>, brandName: string, imageUrl: string): ListingInput {
  const list = (v: unknown) =>
    (Array.isArray(v) ? v : typeof v === 'string' ? v.split(',') : [])
      .map((x) => String(x).trim())
      .filter((x) => x && x.length <= 30)
      .slice(0, 15);
  const attributes = cleanAttributes(body.attributes);
  if (typeof body.fabric === 'string' && body.fabric.trim()) attributes.fabric = body.fabric.trim().slice(0, 60);
  if (typeof body.fit === 'string' && ['slim', 'regular', 'relaxed', 'oversized'].includes(body.fit)) attributes.fit = body.fit;
  return {
    name: typeof body.name === 'string' ? body.name.trim().slice(0, 120) : '',
    description: typeof body.description === 'string' ? body.description.trim().slice(0, 2000) : '',
    category: typeof body.category === 'string' ? body.category.trim().slice(0, 40) : '',
    priceInr: Number(body.priceInr) || 0,
    discountPct: Math.max(0, Math.min(80, Number(body.discountPct) || 0)),
    imageUrl,
    colors: list(body.colors),
    sizes: list(body.sizes),
    tags: cleanTags(body.tags),
    attributes,
    brandName,
  };
}

listingRouter.post('/listing-assistant/draft', requireAuth, suggestLimiter, async (req: AuthRequest, res) => {
  try {
    const body = (req.body ?? {}) as Record<string, unknown>;
    const brand = await brandForUser(req, body.brandId);
    if (!brand) {
      res.status(403).json({ error: 'Register a brand before adding products.' });
      return;
    }
    if (!(Number(body.priceInr) > 0)) {
      res.status(400).json({ error: 'Enter the price in rupees.' });
      return;
    }
    let imageUrl = typeof body.imageUrl === 'string' && isUploadUrl(body.imageUrl) ? body.imageUrl : '';
    if (body.imageData) imageUrl = await saveImageUpload(body.imageData);
    const listing = draftInput(body, brand.name, imageUrl);
    if (!listing.name && !listing.category && !imageUrl) {
      res.status(400).json({ error: 'Add a photo, a product name or a category to start.' });
      return;
    }
    if (!(listing.priceInr > 0)) {
      res.status(400).json({ error: 'Enter the price in rupees.' });
      return;
    }
    if (!listing.name) listing.name = listing.category || 'New product';
    const notes = typeof body.notes === 'string' ? body.notes : '';
    const result = await suggestListing({ listing, userId: req.dbUser!.id, notes, useModel: body.useModel !== false });
    res.json({ brandId: brand.id, imageUrl, current: currentFields(listing), hasSizeChart: false, ...result });
  } catch (err) {
    if (err instanceof UploadError) {
      res.status(400).json({ error: err.message });
      return;
    }
    console.error('Listing draft error:', err);
    res.status(500).json({ error: 'Could not analyse the new product.' });
  }
});

listingRouter.post('/listing-assistant/products', requireAuth, async (req: AuthRequest, res) => {
  try {
    const body = (req.body ?? {}) as Record<string, unknown>;
    const brand = await brandForUser(req, body.brandId);
    if (!brand) {
      res.status(403).json({ error: 'Register a brand before adding products.' });
      return;
    }
    const fields = validateChanges({
      name: body.name,
      description: body.description,
      category: body.category,
      colors: body.colors ?? [],
      sizes: body.sizes ?? [],
      tags: body.tags ?? [],
      attributes: body.attributes ?? {},
    });
    if (!fields.name || !fields.description || !fields.category) {
      res.status(400).json({ error: 'A title, a description and a category are required.' });
      return;
    }
    const priceInr = Math.round(Number(body.priceInr));
    if (!Number.isFinite(priceInr) || priceInr < 1 || priceInr > 10_000_000) {
      res.status(400).json({ error: 'Enter a price between ₹1 and ₹1,00,00,000.' });
      return;
    }
    const imageUrl = typeof body.imageUrl === 'string' && isUploadUrl(body.imageUrl) ? body.imageUrl : '';
    if (typeof body.merchantUrl === 'string' && body.merchantUrl.trim() && !/^https:\/\/[^\s]+$/.test(body.merchantUrl.trim())) {
      res.status(400).json({ error: 'The store link must start with https://' });
      return;
    }
    const merchantUrl = typeof body.merchantUrl === 'string' && body.merchantUrl.trim() ? body.merchantUrl.trim().slice(0, 500) : undefined;
    const [created] = await db
      .insert(products)
      .values({
        brandId: brand.id,
        name: fields.name!,
        description: fields.description!,
        category: fields.category!,
        priceInr,
        discountPct: Math.max(0, Math.min(80, Math.round(Number(body.discountPct) || 0))),
        imageUrl,
        colors: fields.colors ?? [],
        sizes: fields.sizes ?? [],
        tags: fields.tags ?? [],
        attributes: fields.attributes ?? {},
        ...(merchantUrl ? { merchantUrl } : {}),
      })
      .returning();
    await syncFitSpec(created.id, fields.attributes);
    const score = auditListing(toListing(created, { brandName: brand.name })).score;
    res.status(201).json({ product: created, score });
  } catch (err) {
    if (err instanceof ListingInputError) {
      res.status(400).json({ error: err.message });
      return;
    }
    console.error('Listing create error:', err);
    res.status(500).json({ error: 'Could not publish the product.' });
  }
});

function currentFields(l: ListingInput) {
  return {
    name: l.name,
    description: l.description,
    category: l.category,
    colors: l.colors,
    sizes: l.sizes,
    tags: l.tags ?? [],
    attributes: l.attributes ?? {},
    fitSpec: l.fitSpec ?? null,
    sizeChart: l.sizeChart ?? null,
    imageUrl: l.imageUrl ?? '',
    priceInr: l.priceInr,
    discountPct: l.discountPct ?? 0,
  };
}
