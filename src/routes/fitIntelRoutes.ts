/**
 * Advanced Fit & Size Intelligence: Express side.
 *
 * - Per-size fit predictions, brand insights and the model registry come from the Python fit-engine
 *   (fit_engine/API.md); Express authenticates, checks ownership, validates and forwards.
 * - Purchase intents (fv_ref click-outs), verified fit feedback, brand order reports and product
 *   fit specs are written here, straight to PostgreSQL.
 */
import { createHmac } from 'crypto';
import { Router, type Response } from 'express';
import { and, desc, eq, inArray, isNotNull, or, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import {
  auditLogs,
  brands,
  fitFeedback,
  fitProfiles,
  fitPurchases,
  productFitSpecs,
  products,
  type FitArea,
  type FitLabel,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, requirePermission, type AuthRequest, type DbUser } from '../middleware/auth.ts';
import { createRateLimiter } from '../middleware/rateLimit.ts';
import { garmentTypeFor, type GarmentType } from '../services/fitService.ts';
import { callFitEngine, FitEngineError, PREDICT_TIMEOUT_MS } from '../services/fitEngineClient.ts';
import { validateIdParams } from '../middleware/params.ts';

export const fitIntelRouter = validateIdParams(Router());

// ---------------------------------------------------------------------------
// Vocabulary (fit_engine/API.md)
// ---------------------------------------------------------------------------

export const AREAS_FOR: Record<GarmentType, FitArea[]> = {
  top: ['chest', 'shoulder', 'sleeve', 'length'],
  dress: ['chest', 'waist', 'hip', 'shoulder', 'length'],
  bottom: ['waist', 'hip', 'inseam'],
  none: [],
};
const FIT_LABELS: FitLabel[] = ['tight', 'perfect', 'loose'];
const RETURN_REASONS = ['too_small', 'too_large', 'fit_issue', 'quality', 'not_as_described', 'changed_mind', 'other'];
const ORDER_STATUSES = ['purchased', 'returned', 'exchanged', 'cancelled'] as const;
const VERIFYING_STATUSES = ['purchased', 'returned', 'exchanged'];
const ALL_PURCHASE_STATUSES = ['clicked', ...ORDER_STATUSES];
const CHART_TYPES = ['body', 'garment'];
const FABRIC_STRETCH = ['none', 'low', 'medium', 'high'];
const FIT_TYPES = ['slim', 'regular', 'relaxed', 'oversized'];
/** fv_ref codes are generated in the browser: 12 to 40 lowercase letters and digits. */
const REF_RE = /^[a-z0-9]{12,40}$/;
const MODEL_VERSION_RE = /^[A-Za-z0-9._-]{1,64}$/;

const purchaseIntentLimiter = createRateLimiter({ name: 'fit purchase tracking', windowMs: 60_000, maxRequests: 30 });
const feedbackLimiter = createRateLimiter({ name: 'fit feedback', windowMs: 60_000, maxRequests: 20 });

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function parseId(raw: unknown): number | null {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 && n < 2 ** 31 ? n : null;
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return Boolean(v) && typeof v === 'object' && !Array.isArray(v);
}

function sendEngineError(res: Response, err: unknown, fallback: string) {
  if (err instanceof FitEngineError) {
    res.status(err.status).json({ error: err.message });
    return;
  }
  console.error(fallback, err);
  res.status(500).json({ error: fallback });
}

async function loadProduct(productId: number) {
  const [row] = await db
    .select({
      id: products.id,
      brandId: products.brandId,
      name: products.name,
      category: products.category,
      sizes: products.sizes,
      ownerUserId: brands.ownerUserId,
    })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .where(eq(products.id, productId))
    .limit(1);
  if (!row) return null;
  return { ...row, sizes: Array.isArray(row.sizes) ? row.sizes : [] };
}

/** Loads the product from :id, or answers 404 and returns null. */
async function productFromParams(req: AuthRequest, res: Response) {
  const productId = parseId(req.params.id);
  const product = productId ? await loadProduct(productId) : null;
  if (!product) {
    res.status(404).json({ error: 'Product not found.' });
    return null;
  }
  return product;
}

/** Loads the brand from :brandId and checks the caller owns it (or is an admin). Sends the error itself. */
async function ownedBrandFromParams(req: AuthRequest, res: Response) {
  const brandId = parseId(req.params.brandId);
  const [brand] = brandId
    ? await db.select({ id: brands.id, name: brands.name, ownerUserId: brands.ownerUserId }).from(brands).where(eq(brands.id, brandId)).limit(1)
    : [];
  if (!brand) {
    res.status(404).json({ error: 'Brand not found.' });
    return null;
  }
  const user = req.dbUser!;
  if (brand.ownerUserId !== user.id && user.role !== 'admin') {
    res.status(403).json({ error: 'Only the owner of this brand can see its fit and sizing data.' });
    return null;
  }
  return brand;
}

const SNAPSHOT_KEYS = [
  'heightCm',
  'weightKg',
  'chestCm',
  'waistCm',
  'hipCm',
  'shoulderCm',
  'inseamCm',
  'sleeveCm',
  'fitPreference',
  'usualTopSize',
  'usualBottomSize',
] as const;
const MEASUREMENT_KEYS = ['chestCm', 'waistCm', 'hipCm', 'shoulderCm', 'inseamCm', 'sleeveCm'] as const;

/** The user's fit profile as a body_snapshot (camelCase keys from API.md), or null without a profile. */
async function bodySnapshotFor(userId: number): Promise<{ snapshot: Record<string, unknown>; hasMeasurement: boolean } | null> {
  const [profile] = await db.select().from(fitProfiles).where(eq(fitProfiles.userId, userId)).limit(1);
  if (!profile) return null;
  const snapshot: Record<string, unknown> = {};
  for (const key of SNAPSHOT_KEYS) snapshot[key] = profile[key] ?? null;
  const hasMeasurement = MEASUREMENT_KEYS.some((k) => typeof profile[k] === 'number' && profile[k]! > 0);
  return { snapshot, hasMeasurement };
}

/** Latest brand-confirmed purchase that verifies feedback for this user, product and size. */
async function verifyingPurchase(userId: number, productId: number, size: string) {
  const [row] = await db
    .select({ id: fitPurchases.id })
    .from(fitPurchases)
    .where(
      and(
        eq(fitPurchases.userId, userId),
        eq(fitPurchases.productId, productId),
        isNotNull(fitPurchases.confirmedAt),
        inArray(fitPurchases.status, VERIFYING_STATUSES),
        or(eq(fitPurchases.size, size), eq(fitPurchases.size, '')),
      ),
    )
    .orderBy(desc(fitPurchases.confirmedAt), desc(fitPurchases.id))
    .limit(1);
  return row ?? null;
}

/** Recomputes verified/purchaseId for every fit_feedback row of these (user, product) pairs. */
async function reverifyFeedback(pairs: { userId: number; productId: number }[]) {
  const seen = new Set<string>();
  let changed = 0;
  for (const { userId, productId } of pairs) {
    const key = `${userId}:${productId}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const rows = await db
      .select({ id: fitFeedback.id, sizeWorn: fitFeedback.sizeWorn, verified: fitFeedback.verified, purchaseId: fitFeedback.purchaseId })
      .from(fitFeedback)
      .where(and(eq(fitFeedback.userId, userId), eq(fitFeedback.productId, productId)));
    for (const row of rows) {
      const purchase = await verifyingPurchase(userId, productId, row.sizeWorn);
      const verified = Boolean(purchase);
      const purchaseId = purchase?.id ?? null;
      if (verified !== row.verified || purchaseId !== row.purchaseId) {
        await db.update(fitFeedback).set({ verified, purchaseId }).where(eq(fitFeedback.id, row.id));
        changed += 1;
      }
    }
  }
  return changed;
}

/** Stable, anonymous shopper id for a brand: brands never learn who the shopper is. */
function anonymousShopperId(brandId: number, userId: number): string {
  const secret = process.env.AUTH_SECRET || 'fashionverse';
  const digest = createHmac('sha256', secret).update(`fit-shopper:${brandId}:${userId}`).digest('hex');
  return `S-${digest.slice(0, 8).toUpperCase()}`;
}

function publicFeedback(row: typeof fitFeedback.$inferSelect) {
  return {
    id: row.id,
    productId: row.productId,
    sizeWorn: row.sizeWorn,
    overall: row.overall,
    areas: row.areas,
    returned: row.returned,
    returnReason: row.returnReason,
    comment: row.comment,
    verified: row.verified,
    createdAt: row.createdAt,
    updatedAt: row.updatedAt,
  };
}

// ---------------------------------------------------------------------------
// Predictions
// ---------------------------------------------------------------------------

fitIntelRouter.get('/products/:id/fit-prediction', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const productId = parseId(req.params.id);
    if (!productId) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    const payload: Record<string, unknown> = { productId, log: true };
    if (req.dbUser) payload.userId = req.dbUser.id;
    const { data } = await callFitEngine('/v1/predict', { method: 'POST', body: payload, timeoutMs: PREDICT_TIMEOUT_MS });
    res.json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not predict the fit for this product.');
  }
});

// ---------------------------------------------------------------------------
// Product fit spec (fabric stretch, fit type, chart type)
// ---------------------------------------------------------------------------

fitIntelRouter.get('/products/:id/fit-spec', async (req, res) => {
  try {
    const product = await productFromParams(req, res);
    if (!product) return;
    const [spec] = await db.select().from(productFitSpecs).where(eq(productFitSpecs.productId, product.id)).limit(1);
    res.json({
      spec: spec
        ? { chartType: spec.chartType, fabricStretch: spec.fabricStretch, fitType: spec.fitType, fabric: spec.fabric, updatedAt: spec.updatedAt }
        : null,
      garmentType: garmentTypeFor(product.category, product.name),
      areas: AREAS_FOR[garmentTypeFor(product.category, product.name)],
    });
  } catch (err) {
    console.error('Get fit spec error:', err);
    res.status(500).json({ error: 'Could not load the fit details.' });
  }
});

fitIntelRouter.put('/products/:id/fit-spec', requireAuth, async (req: AuthRequest, res) => {
  try {
    const product = await productFromParams(req, res);
    if (!product) return;
    const user = req.dbUser!;
    if (product.ownerUserId !== user.id && user.role !== 'admin') {
      res.status(403).json({ error: 'Only the brand that sells this product can edit its fit details.' });
      return;
    }
    const body = req.body;
    if (!isPlainObject(body)) {
      res.status(400).json({ error: 'Send the fit details as a JSON object.' });
      return;
    }
    const chartType = body.chartType ?? 'body';
    const fabricStretch = body.fabricStretch ?? 'low';
    const fitType = body.fitType ?? 'regular';
    const fabric = body.fabric ?? '';
    if (typeof chartType !== 'string' || !CHART_TYPES.includes(chartType)) {
      res.status(400).json({ error: 'Chart type must be body or garment.' });
      return;
    }
    if (typeof fabricStretch !== 'string' || !FABRIC_STRETCH.includes(fabricStretch)) {
      res.status(400).json({ error: 'Fabric stretch must be none, low, medium or high.' });
      return;
    }
    if (typeof fitType !== 'string' || !FIT_TYPES.includes(fitType)) {
      res.status(400).json({ error: 'Fit type must be slim, regular, relaxed or oversized.' });
      return;
    }
    if (typeof fabric !== 'string' || fabric.trim().length > 120) {
      res.status(400).json({ error: 'Fabric must be text of at most 120 characters.' });
      return;
    }
    const set = { chartType, fabricStretch, fitType, fabric: fabric.trim().replace(/\s+/g, ' '), updatedAt: new Date() };
    const [saved] = await db
      .insert(productFitSpecs)
      .values({ productId: product.id, ...set })
      .onConflictDoUpdate({ target: productFitSpecs.productId, set })
      .returning();
    res.json({
      spec: { chartType: saved.chartType, fabricStretch: saved.fabricStretch, fitType: saved.fitType, fabric: saved.fabric, updatedAt: saved.updatedAt },
    });
  } catch (err) {
    console.error('Save fit spec error:', err);
    res.status(500).json({ error: 'Could not save the fit details.' });
  }
});

// ---------------------------------------------------------------------------
// Purchase intent: a signed-in shopper clicked through to the brand store with an fv_ref
// ---------------------------------------------------------------------------

fitIntelRouter.post('/products/:id/purchase-intent', requireAuth, purchaseIntentLimiter, async (req: AuthRequest, res) => {
  try {
    const product = await productFromParams(req, res);
    if (!product) return;
    const ref = req.body?.ref;
    if (typeof ref !== 'string' || !REF_RE.test(ref)) {
      res.status(400).json({ error: 'Invalid purchase reference.' });
      return;
    }
    const sizeRaw = req.body?.size;
    let size = '';
    if (sizeRaw !== undefined && sizeRaw !== null && sizeRaw !== '') {
      if (typeof sizeRaw !== 'string' || !product.sizes.includes(sizeRaw)) {
        res.status(400).json({ error: "Size must be one of this product's sizes." });
        return;
      }
      size = sizeRaw;
    }
    const body = await bodySnapshotFor(req.dbUser!.id);
    const inserted = await db
      .insert(fitPurchases)
      .values({
        ref,
        userId: req.dbUser!.id,
        productId: product.id,
        brandId: product.brandId,
        size,
        status: 'clicked',
        bodySnapshot: body?.snapshot ?? null,
      })
      .onConflictDoNothing({ target: fitPurchases.ref })
      .returning({ id: fitPurchases.id });
    res.status(inserted.length ? 201 : 200).json({ recorded: inserted.length > 0 });
  } catch (err) {
    console.error('Purchase intent error:', err);
    res.status(500).json({ error: 'Could not record the store visit.' });
  }
});

// ---------------------------------------------------------------------------
// Fit feedback ("How did it fit?")
// ---------------------------------------------------------------------------

fitIntelRouter.post('/products/:id/fit-feedback', requireAuth, feedbackLimiter, async (req: AuthRequest, res) => {
  try {
    const product = await productFromParams(req, res);
    if (!product) return;
    const garmentType = garmentTypeFor(product.category, product.name);
    if (garmentType === 'none' || product.sizes.length === 0) {
      res.status(400).json({ error: "This product isn't sized, so there is no fit to report." });
      return;
    }
    const body = req.body;
    if (!isPlainObject(body)) {
      res.status(400).json({ error: 'Send your fit feedback as a JSON object.' });
      return;
    }
    const { sizeWorn, overall, areas, returned, returnReason, comment } = body;
    if (typeof sizeWorn !== 'string' || !product.sizes.includes(sizeWorn)) {
      res.status(400).json({ error: `Size worn must be one of ${product.sizes.join(', ')}.` });
      return;
    }
    if (typeof overall !== 'string' || !FIT_LABELS.includes(overall as FitLabel)) {
      res.status(400).json({ error: 'Overall fit must be tight, perfect or loose.' });
      return;
    }
    const validAreas = AREAS_FOR[garmentType];
    const cleanAreas: Partial<Record<FitArea, FitLabel>> = {};
    if (areas !== undefined && areas !== null) {
      if (!isPlainObject(areas)) {
        res.status(400).json({ error: 'Areas must be an object such as { "chest": "tight" }.' });
        return;
      }
      for (const [area, label] of Object.entries(areas)) {
        if (!validAreas.includes(area as FitArea)) {
          res.status(400).json({ error: `"${area.slice(0, 20)}" is not a fit area for this product. Use ${validAreas.join(', ')}.` });
          return;
        }
        if (typeof label !== 'string' || !FIT_LABELS.includes(label as FitLabel)) {
          res.status(400).json({ error: `The ${area} fit must be tight, perfect or loose.` });
          return;
        }
        cleanAreas[area as FitArea] = label as FitLabel;
      }
    }
    if (returned !== undefined && typeof returned !== 'boolean') {
      res.status(400).json({ error: 'Returned must be true or false.' });
      return;
    }
    const isReturned = returned === true;
    let reason = '';
    if (isReturned) {
      if (typeof returnReason !== 'string' || !RETURN_REASONS.includes(returnReason)) {
        res.status(400).json({ error: `Pick why you returned it: ${RETURN_REASONS.join(', ')}.` });
        return;
      }
      reason = returnReason;
    } else if (returnReason !== undefined && returnReason !== null && returnReason !== '') {
      res.status(400).json({ error: 'Only add a return reason if you returned the item.' });
      return;
    }
    if (comment !== undefined && comment !== null && typeof comment !== 'string') {
      res.status(400).json({ error: 'Comment must be text.' });
      return;
    }
    const cleanComment = typeof comment === 'string' ? comment.trim() : '';
    if (cleanComment.length > 500) {
      res.status(400).json({ error: 'Keep your comment under 500 characters.' });
      return;
    }

    const userId = req.dbUser!.id;
    const body_ = await bodySnapshotFor(userId);
    if (!body_ || !body_.hasMeasurement) {
      res.status(400).json({
        error: 'Add at least one body measurement to your fit profile first, so your feedback can help shoppers with a similar build.',
        code: 'needs_measurements',
      });
      return;
    }
    const purchase = await verifyingPurchase(userId, product.id, sizeWorn);
    const set = {
      overall,
      areas: cleanAreas,
      returned: isReturned,
      returnReason: reason,
      comment: cleanComment,
      verified: Boolean(purchase),
      purchaseId: purchase?.id ?? null,
      bodySnapshot: body_.snapshot,
      updatedAt: new Date(),
    };
    const [saved] = await db
      .insert(fitFeedback)
      .values({ userId, productId: product.id, sizeWorn, ...set })
      .onConflictDoUpdate({ target: [fitFeedback.userId, fitFeedback.productId, fitFeedback.sizeWorn], set })
      .returning();
    res.json({ feedback: publicFeedback(saved) });
  } catch (err) {
    console.error('Fit feedback error:', err);
    res.status(500).json({ error: 'Could not save your fit feedback.' });
  }
});

fitIntelRouter.get('/products/:id/fit-feedback/mine', requireAuth, async (req: AuthRequest, res) => {
  try {
    const product = await productFromParams(req, res);
    if (!product) return;
    const rows = await db
      .select()
      .from(fitFeedback)
      .where(and(eq(fitFeedback.userId, req.dbUser!.id), eq(fitFeedback.productId, product.id)))
      .orderBy(desc(fitFeedback.updatedAt));
    const [confirmed] = await db
      .select({ value: sql<number>`count(*)::int` })
      .from(fitPurchases)
      .where(
        and(
          eq(fitPurchases.userId, req.dbUser!.id),
          eq(fitPurchases.productId, product.id),
          isNotNull(fitPurchases.confirmedAt),
          inArray(fitPurchases.status, VERIFYING_STATUSES),
        ),
      );
    const garmentType = garmentTypeFor(product.category, product.name);
    res.json({
      feedback: rows.map(publicFeedback),
      areas: AREAS_FOR[garmentType],
      sizes: product.sizes,
      hasConfirmedPurchase: (confirmed?.value ?? 0) > 0,
    });
  } catch (err) {
    console.error('Get my fit feedback error:', err);
    res.status(500).json({ error: 'Could not load your fit feedback.' });
  }
});

fitIntelRouter.delete('/products/:id/fit-feedback/mine', requireAuth, async (req: AuthRequest, res) => {
  try {
    const product = await productFromParams(req, res);
    if (!product) return;
    const size = req.query.size;
    const conditions = [eq(fitFeedback.userId, req.dbUser!.id), eq(fitFeedback.productId, product.id)];
    if (size !== undefined) {
      if (typeof size !== 'string' || !product.sizes.includes(size)) {
        res.status(400).json({ error: "Size must be one of this product's sizes." });
        return;
      }
      conditions.push(eq(fitFeedback.sizeWorn, size));
    }
    const deleted = await db.delete(fitFeedback).where(and(...conditions)).returning({ id: fitFeedback.id });
    res.json({ deleted: deleted.length });
  } catch (err) {
    console.error('Delete fit feedback error:', err);
    res.status(500).json({ error: 'Could not delete your fit feedback.' });
  }
});

// ---------------------------------------------------------------------------
// Brand: orders & returns reported against fv_ref codes, and sizing insights
// ---------------------------------------------------------------------------

type OrderInput = { ref: string; size: string; status: (typeof ORDER_STATUSES)[number]; returnReason: string };

fitIntelRouter.post('/brands/:brandId/fit-orders', requireAuth, async (req: AuthRequest, res) => {
  try {
    const brand = await ownedBrandFromParams(req, res);
    if (!brand) return;
    const orders = req.body?.orders;
    if (!Array.isArray(orders) || orders.length === 0) {
      res.status(400).json({ error: 'Send { orders: [{ ref, size, status, returnReason }] } with at least one order.' });
      return;
    }
    if (orders.length > 500) {
      res.status(400).json({ error: 'Send at most 500 orders at a time.' });
      return;
    }

    const invalid: { ref: string; error: string }[] = [];
    const valid = new Map<string, OrderInput>();
    for (const raw of orders) {
      const ref = isPlainObject(raw) && typeof raw.ref === 'string' ? raw.ref.trim().toLowerCase() : '';
      const shownRef = isPlainObject(raw) && typeof raw.ref === 'string' ? raw.ref.slice(0, 40) : '';
      if (!REF_RE.test(ref)) {
        invalid.push({ ref: shownRef, error: 'Reference must be the 12 to 40 letter/digit fv_ref code.' });
        continue;
      }
      const o = raw as Record<string, unknown>;
      const status = typeof o.status === 'string' ? o.status.trim().toLowerCase() : '';
      if (!ORDER_STATUSES.includes(status as OrderInput['status'])) {
        invalid.push({ ref, error: 'Status must be purchased, returned, exchanged or cancelled.' });
        continue;
      }
      const size = o.size === undefined || o.size === null ? '' : typeof o.size === 'string' ? o.size.trim().toUpperCase() : null;
      if (size === null || size.length > 20) {
        invalid.push({ ref, error: 'Size must be text such as M or 32.' });
        continue;
      }
      const reasonRaw = o.returnReason === undefined || o.returnReason === null ? '' : o.returnReason;
      const reason = typeof reasonRaw === 'string' ? reasonRaw.trim().toLowerCase() : null;
      if (reason === null || (reason !== '' && !RETURN_REASONS.includes(reason))) {
        invalid.push({ ref, error: `Return reason must be one of ${RETURN_REASONS.join(', ')}.` });
        continue;
      }
      if (status === 'returned' && !reason) {
        invalid.push({ ref, error: 'Returned orders need a return reason.' });
        continue;
      }
      if (reason && status !== 'returned' && status !== 'exchanged') {
        invalid.push({ ref, error: 'Only returned or exchanged orders can have a return reason.' });
        continue;
      }
      if (valid.has(ref)) {
        invalid.push({ ref, error: 'This reference appears more than once; only the first line was used.' });
        continue;
      }
      valid.set(ref, { ref, size, status: status as OrderInput['status'], returnReason: reason });
    }

    const refs = [...valid.keys()];
    const rows = refs.length
      ? await db
          .select({
            id: fitPurchases.id,
            ref: fitPurchases.ref,
            userId: fitPurchases.userId,
            productId: fitPurchases.productId,
            sizes: products.sizes,
          })
          .from(fitPurchases)
          .innerJoin(products, eq(fitPurchases.productId, products.id))
          .where(and(inArray(fitPurchases.ref, refs), eq(products.brandId, brand.id)))
      : [];
    const found = new Map(rows.map((r) => [r.ref, r]));
    const notFound = refs.filter((r) => !found.has(r));

    let updated = 0;
    const touched: { userId: number; productId: number }[] = [];
    const now = new Date();
    for (const [ref, order] of valid) {
      const row = found.get(ref);
      if (!row) continue;
      const sizes = Array.isArray(row.sizes) ? row.sizes : [];
      if (order.size && !sizes.includes(order.size)) {
        invalid.push({ ref, error: `Size ${order.size} is not one of this product's sizes (${sizes.join(', ')}).` });
        continue;
      }
      await db
        .update(fitPurchases)
        .set({
          status: order.status,
          returnReason: order.returnReason,
          ...(order.size ? { size: order.size } : {}),
          confirmedAt: now,
          updatedAt: now,
        })
        .where(eq(fitPurchases.id, row.id));
      updated += 1;
      touched.push({ userId: row.userId, productId: row.productId });
    }
    const reverified = await reverifyFeedback(touched);
    res.json({ updated, notFound, invalid, feedbackReverified: reverified });
  } catch (err) {
    console.error('Report fit orders error:', err);
    res.status(500).json({ error: 'Could not save the orders.' });
  }
});

fitIntelRouter.get('/brands/:brandId/fit-orders', requireAuth, async (req: AuthRequest, res) => {
  try {
    const brand = await ownedBrandFromParams(req, res);
    if (!brand) return;
    const status = typeof req.query.status === 'string' ? req.query.status : '';
    if (status && status !== 'all' && !ALL_PURCHASE_STATUSES.includes(status)) {
      res.status(400).json({ error: `Status must be one of ${ALL_PURCHASE_STATUSES.join(', ')} or all.` });
      return;
    }
    const limitRaw = Number(req.query.limit ?? 50);
    const limit = Number.isInteger(limitRaw) ? Math.max(1, Math.min(200, limitRaw)) : 50;
    const conditions = [eq(products.brandId, brand.id)];
    if (status && status !== 'all') conditions.push(eq(fitPurchases.status, status));
    const rows = await db
      .select({
        ref: fitPurchases.ref,
        userId: fitPurchases.userId,
        productId: fitPurchases.productId,
        productName: products.name,
        size: fitPurchases.size,
        status: fitPurchases.status,
        returnReason: fitPurchases.returnReason,
        createdAt: fitPurchases.createdAt,
        confirmedAt: fitPurchases.confirmedAt,
      })
      .from(fitPurchases)
      .innerJoin(products, eq(fitPurchases.productId, products.id))
      .where(and(...conditions))
      .orderBy(desc(fitPurchases.createdAt), desc(fitPurchases.id))
      .limit(limit);
    const [counts] = await db
      .select({
        total: sql<number>`count(*)::int`,
        clicked: sql<number>`count(*) filter (where ${fitPurchases.status} = 'clicked')::int`,
        confirmed: sql<number>`count(*) filter (where ${fitPurchases.confirmedAt} is not null)::int`,
      })
      .from(fitPurchases)
      .innerJoin(products, eq(fitPurchases.productId, products.id))
      .where(eq(products.brandId, brand.id));
    res.json({
      orders: rows.map(({ userId, ...r }) => ({ ...r, shopper: anonymousShopperId(brand.id, userId) })),
      counts: counts ?? { total: 0, clicked: 0, confirmed: 0 },
    });
  } catch (err) {
    console.error('List fit orders error:', err);
    res.status(500).json({ error: 'Could not load the orders.' });
  }
});

fitIntelRouter.get('/brands/:brandId/fit-insights', requireAuth, async (req: AuthRequest, res) => {
  try {
    const brand = await ownedBrandFromParams(req, res);
    if (!brand) return;
    const daysRaw = Number(req.query.days ?? 90);
    const days = Number.isInteger(daysRaw) ? Math.max(1, Math.min(365, daysRaw)) : 90;
    const { data } = await callFitEngine(`/v1/brands/${brand.id}/insights?days=${days}`);
    res.json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not load the sizing insights.');
  }
});

// ---------------------------------------------------------------------------
// Admin: model registry, training and monitoring
// ---------------------------------------------------------------------------

const adminOnly = [requireAuth, requirePermission('admin:full')];

async function audit(user: DbUser, action: string, entityId: string, details: Record<string, unknown>) {
  try {
    await db.insert(auditLogs).values({ actorUserId: user.id, action, entityType: 'fit_model', entityId, details });
  } catch (err) {
    console.warn('Audit log write failed:', err);
  }
}

fitIntelRouter.get('/admin/fit-models', ...adminOnly, async (_req: AuthRequest, res) => {
  try {
    const { data } = await callFitEngine('/v1/models');
    res.json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not load the fit models.');
  }
});

fitIntelRouter.post('/admin/fit-models/train', ...adminOnly, async (req: AuthRequest, res) => {
  try {
    const source = req.body?.source ?? 'production';
    const force = req.body?.force ?? false;
    if (source !== 'production' && source !== 'synthetic') {
      res.status(400).json({ error: 'Source must be production or synthetic.' });
      return;
    }
    if (typeof force !== 'boolean') {
      res.status(400).json({ error: 'Force must be true or false.' });
      return;
    }
    const { status, data } = await callFitEngine('/v1/models/train', { method: 'POST', body: { source, force } });
    await audit(req.dbUser!, 'fit_model.train', source, { force, started: data.started ?? null });
    res.status(status).json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not start training.');
  }
});

fitIntelRouter.post('/admin/fit-models/deactivate', ...adminOnly, async (req: AuthRequest, res) => {
  try {
    const { data } = await callFitEngine('/v1/models/deactivate', { method: 'POST', body: {} });
    await audit(req.dbUser!, 'fit_model.deactivate', '-', {});
    res.json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not deactivate the model.');
  }
});

fitIntelRouter.post('/admin/fit-models/:version/activate', ...adminOnly, async (req: AuthRequest, res) => {
  try {
    const version = String(req.params.version);
    if (!MODEL_VERSION_RE.test(version)) {
      res.status(400).json({ error: 'Invalid model version.' });
      return;
    }
    const { data } = await callFitEngine(`/v1/models/${encodeURIComponent(version)}/activate`, { method: 'POST', body: {} });
    await audit(req.dbUser!, 'fit_model.activate', version, {});
    res.json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not activate the model.');
  }
});

fitIntelRouter.get('/admin/fit-monitoring', ...adminOnly, async (req: AuthRequest, res) => {
  try {
    const daysRaw = Number(req.query.days ?? 30);
    const days = Number.isInteger(daysRaw) ? Math.max(1, Math.min(365, daysRaw)) : 30;
    const { data } = await callFitEngine(`/v1/monitoring?days=${days}`);
    res.json(data);
  } catch (err) {
    sendEngineError(res, err, 'Could not load fit monitoring.');
  }
});
