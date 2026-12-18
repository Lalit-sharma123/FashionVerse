/**
 * AI Listing Assistant: audits product listings and suggests better titles, descriptions, tags and
 * attributes. The seller reviews every suggestion; nothing is published without their approval.
 *
 * The self-hosted model writes the copy when one is configured (and reads the product photo when a
 * vision model is available). Its answer is validated against the seller's own facts; anything
 * missing or unsafe is filled from the rule-based suggestions in src/lib/listingQuality.ts.
 */
import { eq } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { aiCredits, brands, productFitSpecs, products, productSizeCharts } from '../db/schema.ts';
import {
  ATTRIBUTE_KEYS,
  STANDARD_CATEGORIES,
  applySuggestions,
  auditListing,
  cleanAttributes,
  cleanTags,
  effectiveAttributes,
  garmentKind,
  suggestWithRules,
  type AttributeKey,
  type Attributes,
  type ListingAudit,
  type ListingInput,
  type ListingIssue,
  type ListingSuggestions,
} from '../lib/listingQuality.ts';
import { consumeAiCredit, logAiRequest } from './aiService.ts';
import { generateJson, hasTextModel, hasVisionModel } from './llmClient.ts';
import { readCoverImage } from './shopLookService.ts';

export type ProductRow = typeof products.$inferSelect;

export interface LoadedListing {
  product: ProductRow;
  brand: { id: number; name: string; ownerUserId: number | null };
  listing: ListingInput;
}

export function toListing(
  p: Pick<ProductRow, 'name' | 'description' | 'category' | 'priceInr' | 'discountPct' | 'imageUrl' | 'colors' | 'sizes' | 'tags' | 'attributes'>,
  extra: { brandName?: string; fitSpec?: ListingInput['fitSpec']; sizeChart?: ListingInput['sizeChart'] } = {},
): ListingInput {
  return {
    name: p.name,
    description: p.description,
    category: p.category,
    priceInr: p.priceInr,
    discountPct: p.discountPct,
    imageUrl: p.imageUrl,
    colors: p.colors ?? [],
    sizes: p.sizes ?? [],
    tags: p.tags ?? [],
    attributes: (p.attributes ?? {}) as Attributes,
    brandName: extra.brandName,
    fitSpec: extra.fitSpec ?? null,
    sizeChart: extra.sizeChart ?? null,
  };
}

export async function loadListing(productId: number): Promise<LoadedListing | null> {
  const [row] = await db
    .select({ product: products, brandId: brands.id, brandName: brands.name, ownerUserId: brands.ownerUserId })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .where(eq(products.id, productId))
    .limit(1);
  if (!row) return null;
  const [chart] = await db.select().from(productSizeCharts).where(eq(productSizeCharts.productId, productId)).limit(1);
  const [spec] = await db.select().from(productFitSpecs).where(eq(productFitSpecs.productId, productId)).limit(1);
  return {
    product: row.product,
    brand: { id: row.brandId, name: row.brandName, ownerUserId: row.ownerUserId },
    listing: toListing(row.product, {
      brandName: row.brandName,
      fitSpec: spec ? { fabric: spec.fabric, fitType: spec.fitType, fabricStretch: spec.fabricStretch } : null,
      sizeChart: chart?.chart ?? null,
    }),
  };
}

/** Audit every product of a brand (rules only: fast and free). */
export async function brandListingHealth(brandId: number) {
  const rows = await db
    .select({
      product: products,
      chart: productSizeCharts.chart,
      fabric: productFitSpecs.fabric,
      fitType: productFitSpecs.fitType,
      fabricStretch: productFitSpecs.fabricStretch,
      brandName: brands.name,
    })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .leftJoin(productSizeCharts, eq(productSizeCharts.productId, products.id))
    .leftJoin(productFitSpecs, eq(productFitSpecs.productId, products.id))
    .where(eq(products.brandId, brandId));

  const items = rows.map((r) => {
    const listing = toListing(r.product, {
      brandName: r.brandName,
      fitSpec: r.fabric !== null ? { fabric: r.fabric ?? '', fitType: r.fitType ?? undefined, fabricStretch: r.fabricStretch ?? undefined } : null,
      sizeChart: r.chart ?? null,
    });
    const audit = auditListing(listing);
    return {
      id: r.product.id,
      name: r.product.name,
      category: r.product.category,
      imageUrl: r.product.imageUrl,
      priceInr: r.product.priceInr,
      inStock: r.product.inStock,
      score: audit.score,
      grade: audit.grade,
      breakdown: audit.breakdown,
      issues: audit.issues,
    };
  });
  items.sort((a, b) => a.score - b.score);
  const count = (code: string) => items.filter((i) => i.issues.some((x) => x.code === code)).length;
  return {
    summary: {
      products: items.length,
      averageScore: items.length ? Math.round(items.reduce((s, i) => s + i.score, 0) / items.length) : 0,
      needsWork: items.filter((i) => i.score < 70).length,
      critical: items.filter((i) => i.issues.some((x) => x.severity === 'critical')).length,
      missingSizeCharts: count('chart_missing'),
      inconsistentSizeCharts: count('chart_inconsistent'),
      missingFabric: count('fabric_missing'),
      missingTags: count('tags_missing'),
      weakDescriptions: items.filter((i) => i.issues.some((x) => x.code === 'description_missing' || x.code === 'description_short')).length,
    },
    products: items,
  };
}

// ---------------------------------------------------------------------------
// Suggestions
// ---------------------------------------------------------------------------

const MODEL_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    title: { type: 'string' },
    description: { type: 'string' },
    category: { type: 'string', enum: [...STANDARD_CATEGORIES] },
    colors: { type: 'array', items: { type: 'string' } },
    tags: { type: 'array', items: { type: 'string' } },
    attributes: {
      type: 'object',
      additionalProperties: false,
      properties: {
        fabric: { type: 'string' },
        fit: { type: 'string' },
        pattern: { type: 'string' },
        occasion: { type: 'array', items: { type: 'string' } },
        gender: { type: 'string' },
        neckline: { type: 'string' },
        sleeve: { type: 'string' },
        length: { type: 'string' },
        care: { type: 'string' },
      },
      required: ['fabric', 'fit', 'pattern', 'occasion', 'gender', 'neckline', 'sleeve', 'length', 'care'],
    },
    photo: {
      type: 'object',
      additionalProperties: false,
      properties: {
        garmentType: { type: 'string' },
        colors: { type: 'array', items: { type: 'string' } },
        note: { type: 'string' },
      },
      required: ['garmentType', 'colors', 'note'],
    },
  },
  required: ['title', 'description', 'category', 'colors', 'tags', 'attributes', 'photo'],
} as const;

const SYSTEM = `You write product listings for an Indian fashion marketplace. Write clear, honest, search-friendly copy.
Rules:
- Never invent facts. Only state the fabric, measurements, care, origin or features that the seller gave or that are plainly visible in the photo. Use "unknown" for any attribute you cannot tell.
- Title: 35-80 characters, format "[Colour] [Fabric] [Style detail] [Product type]", normal capitalisation, no sales words, no emojis, no brand name.
- Description: 70-130 words of plain prose in British English, no markdown, no bullet symbols, no superlatives such as "best". Open with what it is, then fabric and fit, details, how and when to wear it.
- Tags: 6-12 lowercase phrases shoppers in India would type, such as "linen shirt", "office wear", "festive kurta".
- fit must be one of slim, regular, relaxed, oversized or unknown. occasion is a list such as work, party, festive, wedding, casual, vacation, date night.
- photo: describe only what the photo shows (garment type and colours). If there is no photo, use "unknown", an empty list and an empty note.`;

export interface SuggestionResult {
  source: 'model' | 'rules';
  suggestions: ListingSuggestions;
  before: ListingAudit;
  after: ListingAudit;
  photoIssues: ListingIssue[];
  notes: string[];
}

async function creditsLeft(userId: number): Promise<number> {
  const [row] = await db.select({ balance: aiCredits.balance }).from(aiCredits).where(eq(aiCredits.userId, userId)).limit(1);
  return row ? row.balance : 25; // a first AI use creates the default free balance
}

export async function suggestListing(params: {
  listing: ListingInput;
  userId: number;
  notes?: string;
  useModel?: boolean;
}): Promise<SuggestionResult> {
  const { listing, userId } = params;
  const sellerNotes = (params.notes ?? '').trim().slice(0, 600);
  const rules = suggestWithRules(listing, sellerNotes);
  const before = auditListing(listing);
  const notes: string[] = [];
  let source: 'model' | 'rules' = 'rules';
  let suggestions = rules;
  const photoIssues: ListingIssue[] = [];

  const wantModel = params.useModel !== false && hasTextModel();
  if (wantModel && (await creditsLeft(userId)) < 1) {
    notes.push('You are out of AI credits, so these suggestions come from the built-in rules. Top up credits for AI-written copy.');
  } else if (wantModel) {
    try {
      const image = listing.imageUrl && hasVisionModel() ? await readCoverImage(listing.imageUrl) : null;
      const known = effectiveAttributes(listing);
      const facts = {
        title: listing.name,
        description: listing.description,
        category: listing.category,
        priceInr: listing.priceInr,
        colours: listing.colors,
        sizes: listing.sizes,
        knownAttributes: known,
        sellerNotes,
        problemsFound: before.issues.map((i) => i.message).slice(0, 12),
      };
      const ask = (withImage: boolean) =>
        generateJson({
          schemaName: 'listing_suggestions',
          system: SYSTEM,
          prompt: `Improve this listing. Keep every fact the seller gave. Seller's listing:\n${JSON.stringify(facts, null, 2)}`,
          schema: MODEL_SCHEMA as unknown as Record<string, unknown>,
          image: withImage && image ? image : undefined,
          temperature: 0.4,
          maxTokens: 1400,
        });
      let usedImage = Boolean(image);
      let raw: Record<string, unknown>;
      try {
        raw = await ask(usedImage);
      } catch (err) {
        if (!usedImage) throw err;
        // The vision model is down: write the copy with the text model, without the photo check.
        console.warn('Listing assistant vision model unavailable, retrying with text only:', err instanceof Error ? err.message : err);
        usedImage = false;
        raw = await ask(false);
        notes.push('The photo could not be checked because the vision model is unavailable.');
      }
      const merged = mergeModel(listing, rules, raw);
      if (!merged) {
        notes.push('The AI suggestion described a different kind of product, so it was discarded and these suggestions come from the built-in rules.');
        throw new DiscardedAnswer();
      }
      suggestions = merged;
      source = 'model';
      if (usedImage) photoIssues.push(...photoChecks(listing, suggestions.category, raw.photo));
      try {
        await consumeAiCredit(userId, 1);
      } catch {
        // Ran out of credits while the model was answering (parallel requests): don't hand out the AI copy for free.
        notes.push('You are out of AI credits, so these suggestions come from the built-in rules. Top up credits for AI-written copy.');
        throw new DiscardedAnswer();
      }
      await logAiRequest(userId, 'listing_assistant', 1, `Listing: ${listing.name}`, { source, title: suggestions.name }).catch(() => undefined);
    } catch (err) {
      if (!(err instanceof DiscardedAnswer)) {
        console.warn('Listing assistant model unavailable, using rules:', err instanceof Error ? err.message : err);
        notes.push('The AI model did not respond, so these suggestions come from the built-in rules.');
      }
      suggestions = rules;
      source = 'rules';
      photoIssues.length = 0;
    }
  }

  if (suggestions.inferred.includes('care')) notes.push('Care instructions are suggested from the fabric. Check them against the garment label.');
  if (suggestions.inferred.length) notes.push('Attributes marked "Check" were guessed from the text or photo. Confirm or change them before publishing.');
  const after = auditListing(applySuggestions(listing, suggestions));
  if (after.issues.some((i) => i.field === 'sizeChart')) {
    notes.push('The assistant never invents measurements. Add or fix the size chart yourself in Fit & sizing.');
  }
  return { source, suggestions, before, after, photoIssues, notes };
}

class DiscardedAnswer extends Error {}

/**
 * Combine the model's answer with the rules: the seller's facts always win, unsafe copy falls back to rules.
 * Returns null when the model described a different kind of product (a wrong photo or a hallucination).
 */
function mergeModel(listing: ListingInput, rules: ListingSuggestions, raw: Record<string, unknown>): ListingSuggestions | null {
  const sellerKind = garmentKind(listing.category, listing.name);
  const modelKind = garmentKind(typeof raw.title === 'string' ? raw.title : '');
  if (sellerKind !== 'Other' && modelKind !== 'Other' && sellerKind !== modelKind) return null;
  const str = (v: unknown) => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim() : '');
  const known = effectiveAttributes(listing);

  let name = str(raw.title).replace(/^["']|["']$/g, '');
  if (name.length < 10 || name.length > 100 || /[#*_`]/.test(name)) name = rules.name;
  name = name.slice(0, 90);

  let description = str(raw.description).replace(/^[-*•]\s*/gm, '');
  if (description.length < 80 || description.length > 1400) description = rules.description;

  const category = typeof raw.category === 'string' && (STANDARD_CATEGORIES as readonly string[]).includes(raw.category) ? raw.category : rules.category;
  const modelColors = Array.isArray(raw.colors) ? raw.colors.map((c) => str(c)).filter((c) => c && c.length <= 30).slice(0, 5) : [];
  const colors = listing.colors.length ? listing.colors : modelColors.length ? modelColors : rules.colors;

  const modelAttrs = cleanAttributes(raw.attributes);
  const attributes: Attributes = {};
  const inferred: AttributeKey[] = [];
  for (const key of ATTRIBUTE_KEYS) {
    const seller = known[key];
    if (seller !== undefined && (Array.isArray(seller) ? seller.length : String(seller).trim())) {
      attributes[key] = seller;
      continue;
    }
    const value = modelAttrs[key] ?? rules.attributes[key];
    if (value === undefined) continue;
    attributes[key] = value;
    inferred.push(key);
  }

  const tags = cleanTags([...cleanTags(raw.tags), ...rules.tags]).slice(0, 12);
  const merged: ListingSuggestions = { name, description, category, colors, sizes: rules.sizes, tags, attributes, inferred };

  // Safety: if the model's copy contradicts the seller's facts, use the rule-based copy instead.
  const check = auditListing(applySuggestions(listing, merged));
  if (check.issues.some((i) => i.code === 'fabric_mismatch')) {
    // The copy names a different fabric from the seller's: don't publish an invented fabric.
    const titleCheck = auditListing(applySuggestions(listing, { ...merged, description: rules.description }));
    if (titleCheck.issues.some((i) => i.code === 'fabric_mismatch')) merged.name = rules.name;
    merged.description = rules.description;
  }
  // A colour in the title that the seller didn't list is a guess: keep the seller's title colours.
  if (listing.colors.length) {
    const titleColors = auditListing({ ...listing, name: merged.name, description: '' }).issues.some((i) => i.code === 'color_mismatch');
    if (titleColors) merged.name = rules.name;
  }
  return merged;
}

function photoChecks(listing: ListingInput, category: string, photo: unknown): ListingIssue[] {
  if (!photo || typeof photo !== 'object') return [];
  const p = photo as { garmentType?: unknown; colors?: unknown };
  const issues: ListingIssue[] = [];
  const seen = typeof p.garmentType === 'string' ? p.garmentType : '';
  const seenKind = seen && seen.toLowerCase() !== 'unknown' ? garmentKind(seen) : 'Other';
  const listedKind = garmentKind(category, listing.name);
  if (seenKind !== 'Other' && listedKind !== 'Other' && seenKind !== listedKind) {
    issues.push({
      code: 'photo_type_mismatch',
      severity: 'critical',
      field: 'image',
      message: `The photo looks like ${seen.toLowerCase()}, but the listing is ${listedKind.toLowerCase()}. Check the right photo is attached.`,
    });
  }
  const seenColors = Array.isArray(p.colors) ? p.colors.map((c) => String(c).toLowerCase()).filter(Boolean) : [];
  const listed = listing.colors.map((c) => c.toLowerCase());
  if (seenColors.length && listed.length && !seenColors.some((c) => listed.some((l) => l.includes(c) || c.includes(l)))) {
    issues.push({
      code: 'photo_color_mismatch',
      severity: 'warning',
      field: 'colors',
      message: `The photo shows ${seenColors.slice(0, 3).join(', ')}, which is not in the colour list (${listing.colors.join(', ')}).`,
    });
  }
  return issues;
}

// ---------------------------------------------------------------------------
// Validation of seller-approved changes
// ---------------------------------------------------------------------------

export class ListingInputError extends Error {}

export interface ListingChanges {
  name?: string;
  description?: string;
  category?: string;
  colors?: string[];
  sizes?: string[];
  tags?: string[];
  attributes?: Attributes;
}

export function validateChanges(body: unknown): ListingChanges {
  if (!body || typeof body !== 'object' || Array.isArray(body)) throw new ListingInputError('Send the changes as a JSON object.');
  const b = body as Record<string, unknown>;
  const out: ListingChanges = {};
  if (b.name !== undefined) {
    const v = typeof b.name === 'string' ? b.name.replace(/\s+/g, ' ').trim() : '';
    if (v.length < 3 || v.length > 120) throw new ListingInputError('The title must be 3 to 120 characters.');
    out.name = v;
  }
  if (b.description !== undefined) {
    const v = typeof b.description === 'string' ? b.description.trim() : '';
    if (v.length < 20 || v.length > 2000) throw new ListingInputError('The description must be 20 to 2,000 characters.');
    out.description = v;
  }
  if (b.category !== undefined) {
    const v = typeof b.category === 'string' ? b.category.trim() : '';
    if (!v || v.length > 40) throw new ListingInputError('The category must be 1 to 40 characters.');
    out.category = v;
  }
  for (const key of ['colors', 'sizes'] as const) {
    if (b[key] === undefined) continue;
    const list = Array.isArray(b[key]) ? (b[key] as unknown[]).map((x) => String(x).trim()).filter(Boolean) : null;
    if (!list || list.length > 15 || list.some((x) => x.length > 30)) throw new ListingInputError(`${key === 'colors' ? 'Colours' : 'Sizes'} must be a list of up to 15 short names.`);
    out[key] = [...new Set(list)];
  }
  if (b.tags !== undefined) {
    if (!Array.isArray(b.tags)) throw new ListingInputError('Tags must be a list.');
    out.tags = cleanTags(b.tags);
  }
  if (b.attributes !== undefined) out.attributes = cleanAttributes(b.attributes);
  return out;
}

const SNAPSHOT_KEYS = ['name', 'description', 'category', 'colors', 'sizes', 'tags', 'attributes'] as const;

/** Restore a stored "before" snapshot. It was the live listing, so it skips the
 *  minimum-length rules that new edits must meet, but keeps the type checks. */
export function restoreSnapshot(before: unknown): ListingChanges {
  const out: ListingChanges = {};
  if (!before || typeof before !== 'object' || Array.isArray(before)) return out;
  const b = before as Record<string, unknown>;
  if (typeof b.name === 'string') out.name = b.name.slice(0, 200);
  if (typeof b.description === 'string') out.description = b.description.slice(0, 5000);
  if (typeof b.category === 'string') out.category = b.category.slice(0, 60);
  for (const key of ['colors', 'sizes', 'tags'] as const) {
    if (Array.isArray(b[key])) out[key] = (b[key] as unknown[]).map((x) => String(x)).slice(0, 50);
  }
  if (b.attributes && typeof b.attributes === 'object' && !Array.isArray(b.attributes)) {
    try { out.attributes = cleanAttributes(b.attributes); } catch { /* keep the rest */ }
  }
  return out;
}

export function snapshot(p: ProductRow, keys: readonly string[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const k of SNAPSHOT_KEYS) if (keys.includes(k)) out[k] = p[k];
  return out;
}

/** Keep the fit engine's fabric and fit in step with the listing's attributes. */
export async function syncFitSpec(productId: number, attributes: Attributes | undefined) {
  if (!attributes) return;
  const fabric = typeof attributes.fabric === 'string' ? attributes.fabric.slice(0, 120) : undefined;
  const fit = typeof attributes.fit === 'string' && ['slim', 'regular', 'relaxed', 'oversized'].includes(attributes.fit) ? attributes.fit : undefined;
  if (!fabric && !fit) return;
  const set: Record<string, unknown> = { updatedAt: new Date() };
  if (fabric) set.fabric = fabric;
  if (fit) set.fitType = fit;
  await db
    .insert(productFitSpecs)
    .values({ productId, fabric: fabric ?? '', fitType: fit ?? 'regular' })
    .onConflictDoUpdate({ target: productFitSpecs.productId, set });
}

