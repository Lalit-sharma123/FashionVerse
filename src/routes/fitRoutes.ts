import { Router } from 'express';
import { eq } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { brands, fitProfiles, productSizeCharts, products } from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import {
  FIT_PREFERENCES,
  KNOWN_SIZES,
  STANDARD_CHART,
  garmentTypeFor,
  getProductFit,
  type ChartRow,
  type SizeChart,
} from '../services/fitService.ts';

export const fitRouter = Router();

const RANGES = {
  heightCm: [120, 220, 'Height'],
  weightKg: [30, 200, 'Weight'],
  chestCm: [50, 170, 'Chest'],
  waistCm: [50, 170, 'Waist'],
  hipCm: [50, 170, 'Hip'],
} as const;
type RangeKey = keyof typeof RANGES;

function emptyProfile() {
  return {
    heightCm: null,
    weightKg: null,
    chestCm: null,
    waistCm: null,
    hipCm: null,
    usualTopSize: '',
    usualBottomSize: '',
    fitPreference: 'regular',
    updatedAt: null,
  };
}

function publicProfile(p: typeof fitProfiles.$inferSelect) {
  const { id: _id, userId: _userId, ...rest } = p;
  return rest;
}

function parseId(raw: unknown): number | null {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 && n < 2 ** 31 ? n : null;
}

// --- Fit profile ---

fitRouter.get('/me/fit-profile', requireAuth, async (req: AuthRequest, res) => {
  try {
    const [row] = await db.select().from(fitProfiles).where(eq(fitProfiles.userId, req.dbUser!.id)).limit(1);
    res.json({ profile: row ? publicProfile(row) : null, defaults: emptyProfile(), sizes: KNOWN_SIZES });
  } catch (err) {
    console.error('Get fit profile error:', err);
    res.status(500).json({ error: 'Could not load your fit profile.' });
  }
});

fitRouter.put('/me/fit-profile', requireAuth, async (req: AuthRequest, res) => {
  try {
    const body = req.body ?? {};
    if (typeof body !== 'object' || Array.isArray(body)) {
      res.status(400).json({ error: 'Send your fit profile as a JSON object.' });
      return;
    }
    const values: Record<string, number | string | null> = {};
    for (const key of Object.keys(RANGES) as RangeKey[]) {
      const raw = body[key];
      if (raw === undefined || raw === null || raw === '') {
        values[key] = null;
        continue;
      }
      const n = typeof raw === 'number' ? raw : typeof raw === 'string' ? Number(raw.trim()) : NaN;
      const [min, max, label] = RANGES[key];
      const unit = key === 'weightKg' ? 'kg' : 'cm';
      if (!Number.isFinite(n) || n < min || n > max) {
        res.status(400).json({ error: `${label} must be a number between ${min} and ${max} ${unit}.` });
        return;
      }
      values[key] = Math.round(n);
    }
    for (const [key, label] of [
      ['usualTopSize', 'Usual top size'],
      ['usualBottomSize', 'Usual bottom size'],
    ] as const) {
      const raw = body[key] ?? '';
      if (typeof raw !== 'string' || (raw.trim() !== '' && !KNOWN_SIZES.includes(raw.trim().toUpperCase()))) {
        res.status(400).json({ error: `${label} must be one of XXS to XXXL or a waist size from 24 to 44.` });
        return;
      }
      values[key] = raw.trim().toUpperCase();
    }
    const pref = body.fitPreference ?? 'regular';
    if (typeof pref !== 'string' || !FIT_PREFERENCES.includes(pref as never)) {
      res.status(400).json({ error: 'Fit preference must be slim, regular or relaxed.' });
      return;
    }
    values.fitPreference = pref;

    const set = { ...(values as Partial<typeof fitProfiles.$inferInsert>), updatedAt: new Date() };
    const [saved] = await db
      .insert(fitProfiles)
      .values({ userId: req.dbUser!.id, ...set })
      .onConflictDoUpdate({ target: fitProfiles.userId, set })
      .returning();
    res.json({ profile: publicProfile(saved) });
  } catch (err) {
    console.error('Save fit profile error:', err);
    res.status(500).json({ error: 'Could not save your fit profile.' });
  }
});

// --- Product fit ---

fitRouter.get('/products/:id/fit', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const productId = parseId(req.params.id);
    if (!productId) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    const fit = await getProductFit(productId, req.dbUser?.id ?? null);
    if (!fit) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    res.json(fit);
  } catch (err) {
    console.error('Product fit error:', err);
    res.status(500).json({ error: 'Could not work out your size for this product.' });
  }
});

/** Loads the product and checks the caller may manage its size chart. Sends the error itself. */
async function productForChartEdit(req: AuthRequest, res: import('express').Response) {
  const productId = parseId(req.params.id);
  if (!productId) {
    res.status(404).json({ error: 'Product not found.' });
    return null;
  }
  const [product] = await db
    .select({ id: products.id, sizes: products.sizes, category: products.category, name: products.name, ownerUserId: brands.ownerUserId })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .where(eq(products.id, productId))
    .limit(1);
  if (!product) {
    res.status(404).json({ error: 'Product not found.' });
    return null;
  }
  const user = req.dbUser!;
  if (product.ownerUserId !== user.id && user.role !== 'admin') {
    res.status(403).json({ error: "Only the brand that sells this product can edit its size chart." });
    return null;
  }
  return product;
}

fitRouter.get('/products/:id/size-chart', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const productId = parseId(req.params.id);
    if (!productId) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    const [product] = await db
      .select({ sizes: products.sizes, category: products.category, name: products.name })
      .from(products)
      .where(eq(products.id, productId))
      .limit(1);
    if (!product) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    const [row] = await db
      .select({ chart: productSizeCharts.chart, updatedAt: productSizeCharts.updatedAt })
      .from(productSizeCharts)
      .where(eq(productSizeCharts.productId, productId))
      .limit(1);
    const standard: SizeChart = Object.fromEntries(
      (product.sizes || []).filter((s) => STANDARD_CHART[s]).map((s) => [s, STANDARD_CHART[s]]),
    );
    res.json({
      chart: row?.chart ?? null,
      updatedAt: row?.updatedAt ?? null,
      standardChart: standard,
      garmentType: garmentTypeFor(product.category, product.name),
    });
  } catch (err) {
    console.error('Get size chart error:', err);
    res.status(500).json({ error: 'Could not load the size chart.' });
  }
});

fitRouter.put('/products/:id/size-chart', requireAuth, async (req: AuthRequest, res) => {
  try {
    const product = await productForChartEdit(req, res);
    if (!product) return;
    const chart = req.body?.chart;
    if (!chart || typeof chart !== 'object' || Array.isArray(chart)) {
      res.status(400).json({ error: 'Send the size chart as { chart: { "<size>": { chest, waist, hip, length } } }.' });
      return;
    }
    const sizes = Object.keys(chart);
    if (sizes.length === 0) {
      res.status(400).json({ error: 'Add measurements for at least one size.' });
      return;
    }
    const productSizes = product.sizes || [];
    const clean: SizeChart = {};
    for (const size of sizes) {
      if (!productSizes.includes(size)) {
        res.status(400).json({ error: `Size "${size.slice(0, 20)}" is not one of this product's sizes (${productSizes.join(', ')}).` });
        return;
      }
      const row = chart[size];
      if (!row || typeof row !== 'object' || Array.isArray(row)) {
        res.status(400).json({ error: `Measurements for ${size} must be an object such as { "chest": 96 }.` });
        return;
      }
      const out: ChartRow = {};
      for (const [key, value] of Object.entries(row)) {
        if (!['chest', 'waist', 'hip', 'length'].includes(key)) {
          res.status(400).json({ error: `Unknown measurement "${key.slice(0, 20)}" for ${size}. Use chest, waist, hip or length.` });
          return;
        }
        if (typeof value !== 'number' || !Number.isFinite(value) || value < 30 || value > 200) {
          res.status(400).json({ error: `${size} ${key} must be a number of cm between 30 and 200.` });
          return;
        }
        out[key as keyof ChartRow] = Math.round(value * 10) / 10;
      }
      if (Object.keys(out).length === 0) {
        res.status(400).json({ error: `Add at least one measurement for ${size}.` });
        return;
      }
      clean[size] = out;
    }

    const [saved] = await db
      .insert(productSizeCharts)
      .values({ productId: product.id, chart: clean })
      .onConflictDoUpdate({ target: productSizeCharts.productId, set: { chart: clean, updatedAt: new Date() } })
      .returning();
    res.json({ chart: saved.chart, updatedAt: saved.updatedAt });
  } catch (err) {
    console.error('Save size chart error:', err);
    res.status(500).json({ error: 'Could not save the size chart.' });
  }
});

fitRouter.delete('/products/:id/size-chart', requireAuth, async (req: AuthRequest, res) => {
  try {
    const product = await productForChartEdit(req, res);
    if (!product) return;
    const deleted = await db
      .delete(productSizeCharts)
      .where(eq(productSizeCharts.productId, product.id))
      .returning({ id: productSizeCharts.id });
    res.json({ deleted: deleted.length });
  } catch (err) {
    console.error('Delete size chart error:', err);
    res.status(500).json({ error: 'Could not remove the size chart.' });
  }
});
