/**
 * Shop the Look: find the garments in an outfit post and match them to catalog products.
 *
 * Detection order (first that yields items wins):
 *   1. tags: the creator's tagged products
 *   2. ai:   the vision model looks at the cover image
 *   3. text: garment and colour keywords from the title, caption, hashtags and category
 * Results are cached in post_looks; product details are hydrated on every read so prices and
 * stock stay current.
 */
import { readFile, stat } from 'node:fs/promises';
import path from 'node:path';
import { eq, ilike, inArray, or, type SQL } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { brands, postLooks, posts, products, type LookItem } from '../db/schema.ts';
import { generateJson, hasVisionModel } from './llmClient.ts';
import { UPLOAD_DIR } from './uploadService.ts';

export type LookSource = 'ai' | 'tags' | 'text';
type PostRow = typeof posts.$inferSelect;

export interface ProductSummary {
  id: number;
  name: string;
  brandName: string;
  priceInr: number;
  discountPct: number;
  imageUrl: string;
  merchantUrl: string;
  inStock: boolean;
}

export interface LookResponse {
  postId: number;
  source: LookSource;
  items: Array<Omit<LookItem, 'productIds'> & { products: ProductSummary[] }>;
  lookForLess: ProductSummary[];
}

const MAX_ITEMS = 5;
const MATCHES_PER_ITEM = 3;
const LOOK_FOR_LESS = 4;

// ------------------------------------------------------------------
// Vocabulary
// ------------------------------------------------------------------

/** Canonical garment groups with the words that point to them. */
const GARMENT_GROUPS: Array<{ category: string; words: string[] }> = [
  { category: 'Coats', words: ['coat', 'coats', 'trench', 'overcoat', 'parka', 'puffer', 'cape'] },
  { category: 'Jackets', words: ['jacket', 'jackets', 'blazer', 'blazers', 'bomber', 'shacket', 'overshirt', 'gilet', 'bandhgala', 'nehru'] },
  { category: 'Ethnic Wear', words: ['saree', 'sari', 'lehenga', 'kurta', 'kurti', 'sherwani', 'anarkali', 'salwar', 'dupatta', 'ethnic', 'churidar'] },
  { category: 'Dresses', words: ['dress', 'dresses', 'gown', 'jumpsuit', 'playsuit'] },
  { category: 'Tops', words: ['top', 'tops', 'shirt', 'shirts', 'tee', 'tees', 'tshirt', 'blouse', 'tank', 'polo', 'sweater', 'knit', 'knitwear', 'hoodie', 'sweatshirt', 'cardigan', 'poplin', 'camisole', 'corset', 'vest'] },
  { category: 'Bottoms', words: ['trouser', 'trousers', 'pant', 'pants', 'jeans', 'jean', 'denim', 'selvedge', 'chinos', 'shorts', 'skirt', 'skirts', 'joggers', 'cargo', 'cargos', 'leggings', 'culottes'] },
  { category: 'Footwear', words: ['shoe', 'shoes', 'sneaker', 'sneakers', 'boot', 'boots', 'loafer', 'loafers', 'heel', 'heels', 'sandal', 'sandals', 'mule', 'mules', 'jutti', 'juttis', 'kolhapuri', 'footwear', 'trainers', 'brogues', 'oxfords'] },
  { category: 'Bags', words: ['bag', 'bags', 'tote', 'clutch', 'handbag', 'backpack', 'purse', 'crossbody', 'satchel', 'potli'] },
  { category: 'Accessories', words: ['belt', 'scarf', 'hat', 'cap', 'beanie', 'sunglasses', 'shades', 'watch', 'jewellery', 'jewelry', 'necklace', 'earrings', 'bangle', 'bangles', 'ring', 'bracelet', 'tie', 'accessories'] },
];
export const LOOK_CATEGORIES = GARMENT_GROUPS.map((g) => g.category);

const WORD_TO_CATEGORY = new Map<string, string>();
for (const g of GARMENT_GROUPS) for (const w of g.words) WORD_TO_CATEGORY.set(w, g.category);

const COLOR_FAMILIES: Record<string, string[]> = {
  black: ['black', 'midnight', 'obsidian', 'jet', 'onyx', 'ebony', 'noir'],
  white: ['white', 'ivory', 'cream', 'ecru', 'offwhite', 'pearl', 'chalk'],
  beige: ['beige', 'sand', 'camel', 'tan', 'khaki', 'stone', 'nude', 'oatmeal', 'travertine', 'taupe', 'sandstone'],
  brown: ['brown', 'chocolate', 'coffee', 'mocha', 'cognac', 'chestnut', 'walnut'],
  grey: ['grey', 'gray', 'slate', 'charcoal', 'ash', 'graphite', 'silver'],
  blue: ['blue', 'navy', 'indigo', 'cobalt', 'sky', 'teal', 'denim'],
  green: ['green', 'olive', 'sage', 'emerald', 'mint', 'forest', 'bottle'],
  red: ['red', 'maroon', 'burgundy', 'wine', 'crimson', 'oxblood', 'scarlet'],
  pink: ['pink', 'blush', 'rose', 'fuchsia', 'magenta', 'coral'],
  purple: ['purple', 'lilac', 'lavender', 'violet', 'plum', 'mauve'],
  yellow: ['yellow', 'mustard', 'lemon', 'saffron'],
  orange: ['orange', 'rust', 'terracotta', 'peach', 'amber'],
  gold: ['gold', 'golden', 'zari', 'brass'],
};
const WORD_TO_COLOR = new Map<string, string>();
for (const [family, words] of Object.entries(COLOR_FAMILIES)) for (const w of words) WORD_TO_COLOR.set(w, family);

const MATERIALS = new Set([
  'linen', 'silk', 'denim', 'selvedge', 'wool', 'cotton', 'leather', 'suede', 'satin', 'velvet', 'banarasi', 'cashmere',
  'knit', 'gabardine', 'organza', 'chiffon', 'khadi', 'tweed', 'corduroy', 'poplin', 'raw', 'tailored', 'pleated', 'oversized',
  'cropped', 'wide', 'leg', 'draped', 'relaxed', 'structured', 'unstructured', 'brocade', 'chikankari', 'ikat',
]);

const STOPWORDS = new Set([
  'the', 'and', 'with', 'for', 'over', 'into', 'from', 'this', 'that', 'your', 'our', 'look', 'edit', 'style', 'outfit',
  'wear', 'new', 'made', 'built', 'featuring', 'custom', 'when', 'does', 'work', 'its', 'are', 'was', 'all',
]);

/** "#MumbaiStreetStyle" -> "Mumbai Street Style" */
function splitHashtag(tag: string): string {
  return tag.replace(/^#/, '').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ');
}

function tokens(text: string): string[] {
  return text
    .toLowerCase()
    .replace(/off[\s-]white/g, 'offwhite')
    .replace(/t[\s-]shirt/g, 'tshirt')
    .split(/[^a-z]+/)
    .filter((t) => t.length >= 2);
}

function stem(word: string): string {
  if (word.length > 4 && word.endsWith('es') && /(sh|ch|ss|x)es$/.test(word)) return word.slice(0, -2);
  if (word.length > 3 && word.endsWith('s') && !word.endsWith('ss')) return word.slice(0, -1);
  return word;
}

/** Canonical category for free text such as a product category, a model's answer or a label. */
export function canonicalCategory(text: string): string | null {
  const lower = text.toLowerCase().trim();
  const direct = GARMENT_GROUPS.find((g) => g.category.toLowerCase() === lower);
  if (direct) return direct.category;
  // The last garment word usually names the piece ("denim jacket" is a jacket).
  const found = tokens(text)
    .map((t) => WORD_TO_CATEGORY.get(t) ?? WORD_TO_CATEGORY.get(stem(t)))
    .filter((c): c is string => Boolean(c));
  return found.length ? found[found.length - 1] : null;
}

function colorFamilies(text: string): Set<string> {
  const set = new Set<string>();
  for (const t of tokens(text)) {
    const f = WORD_TO_COLOR.get(t);
    if (f) set.add(f);
  }
  return set;
}

function capitalise(s: string): string {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

const clamp01 = (n: number) => Math.min(0.92, Math.max(0.08, n));

// ------------------------------------------------------------------
// Hotspot placement for items without a position from the model
// ------------------------------------------------------------------

const REGION: Record<string, { x: number; y: number }> = {
  Accessories: { x: 0.5, y: 0.18 },
  Tops: { x: 0.5, y: 0.36 },
  Jackets: { x: 0.42, y: 0.38 },
  Coats: { x: 0.42, y: 0.42 },
  Dresses: { x: 0.5, y: 0.48 },
  'Ethnic Wear': { x: 0.5, y: 0.42 },
  Bags: { x: 0.74, y: 0.6 },
  Bottoms: { x: 0.5, y: 0.68 },
  Footwear: { x: 0.5, y: 0.9 },
};

function placeHotspots(categories: string[]): Array<{ x: number; y: number }> {
  const placed: Array<{ x: number; y: number }> = [];
  for (const cat of categories) {
    let { x, y } = REGION[canonicalCategory(cat) ?? ''] ?? { x: 0.5, y: 0.5 };
    // Nudge sideways (then down) until it is clear of the dots already placed.
    for (let attempt = 0; attempt < 6; attempt++) {
      const clash = placed.some((p) => Math.abs(p.x - x) < 0.16 && Math.abs(p.y - y) < 0.1);
      if (!clash) break;
      const offsets = [-0.2, 0.2, -0.3, 0.3, 0, 0];
      x = 0.5 + offsets[attempt];
      if (attempt >= 4) y += 0.1;
    }
    placed.push({ x: clamp01(x), y: clamp01(y) });
  }
  return placed;
}

// ------------------------------------------------------------------
// Catalog matching
// ------------------------------------------------------------------

type CatalogRow = {
  id: number;
  name: string;
  description: string;
  category: string;
  priceInr: number;
  discountPct: number;
  imageUrl: string;
  merchantUrl: string;
  inStock: boolean;
  colors: string[];
  brandName: string;
};

const catalogColumns = {
  id: products.id,
  name: products.name,
  description: products.description,
  category: products.category,
  priceInr: products.priceInr,
  discountPct: products.discountPct,
  imageUrl: products.imageUrl,
  merchantUrl: products.merchantUrl,
  inStock: products.inStock,
  colors: products.colors,
  brandName: brands.name,
};

function safeMerchantUrl(url: string): string {
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.toString() : '';
  } catch {
    return '';
  }
}

function summary(p: CatalogRow): ProductSummary {
  return {
    id: p.id,
    name: p.name,
    brandName: p.brandName,
    priceInr: p.priceInr,
    discountPct: p.discountPct,
    imageUrl: p.imageUrl,
    merchantUrl: safeMerchantUrl(p.merchantUrl),
    inStock: p.inStock,
  };
}

function escapeLike(s: string): string {
  return s.replace(/[\\%_]/g, (c) => `\\${c}`);
}

/** Candidate products for a set of detected items: one bounded query, no full-table scan into memory. */
async function loadCandidates(items: Array<{ label: string; category: string; color: string }>): Promise<CatalogRow[]> {
  const terms = new Set<string>();
  for (const it of items) {
    const cat = canonicalCategory(it.category) ?? canonicalCategory(it.label);
    if (cat) {
      terms.add(cat.toLowerCase().replace(/s$/, ''));
      for (const w of GARMENT_GROUPS.find((g) => g.category === cat)!.words) terms.add(stem(w));
    }
    for (const t of tokens(it.label)) if (t.length >= 4 && !STOPWORDS.has(t)) terms.add(stem(t));
  }
  if (!terms.size) return [];
  const conds: SQL[] = [];
  for (const t of [...terms].slice(0, 60)) {
    const pattern = `%${escapeLike(t)}%`;
    conds.push(ilike(products.category, pattern), ilike(products.name, pattern));
  }
  return db
    .select(catalogColumns)
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .where(or(...conds))
    .limit(400);
}

function scoreProduct(item: { label: string; category: string; color: string }, p: CatalogRow): number {
  const itemCat = canonicalCategory(item.category) ?? canonicalCategory(item.label);
  const prodCat = canonicalCategory(p.category) ?? canonicalCategory(p.name);
  const catMatch = itemCat !== null && itemCat === prodCat;

  const itemWords = new Set(tokens(item.label).filter((t) => t.length >= 3 && !STOPWORDS.has(t)).map(stem));
  const prodWords = new Set(tokens(`${p.name} ${p.description} ${p.category}`).map(stem));
  let overlap = 0;
  for (const w of itemWords) if (prodWords.has(w)) overlap++;

  const itemColors = colorFamilies(`${item.color} ${item.label}`);
  const prodColors = colorFamilies(p.colors.join(' '));
  const colorMatch = [...itemColors].some((c) => prodColors.has(c));

  if (!catMatch && overlap < 2) return 0; // not a reasonable match
  return (catMatch ? 5 : 0) + Math.min(overlap, 4) + (colorMatch ? 2 : 0);
}

function rankMatches(item: { label: string; category: string; color: string }, catalog: CatalogRow[]): number[] {
  return catalog
    .map((p) => ({ p, score: scoreProduct(item, p) }))
    .filter((m) => m.score >= 5)
    .sort((a, b) => Number(b.p.inStock) - Number(a.p.inStock) || b.score - a.score || a.p.priceInr - b.p.priceInr)
    .slice(0, MATCHES_PER_ITEM)
    .map((m) => m.p.id);
}

// ------------------------------------------------------------------
// Detection strategies
// ------------------------------------------------------------------

async function fromTags(post: PostRow): Promise<LookItem[]> {
  const ids = [...new Set((post.taggedProductIds ?? []).filter((n) => Number.isInteger(n) && n > 0))].slice(0, MAX_ITEMS);
  if (!ids.length) return [];
  const rows = await db.select(catalogColumns).from(products).innerJoin(brands, eq(products.brandId, brands.id)).where(inArray(products.id, ids));
  const ordered = ids.map((id) => rows.find((r) => r.id === id)).filter((r): r is CatalogRow => Boolean(r));
  const spots = placeHotspots(ordered.map((r) => canonicalCategory(r.category) ?? canonicalCategory(r.name) ?? r.category));
  return ordered.map((r, i) => ({
    label: r.name,
    category: canonicalCategory(r.category) ?? r.category,
    color: r.colors[0] ?? '',
    x: spots[i].x,
    y: spots[i].y,
    productIds: [r.id],
  }));
}

const PROJECT_ASSETS = path.resolve('src/assets/images');
const IMAGE_TYPES: Record<string, string> = { '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp', '.gif': 'image/gif' };

/** Read a cover image from local storage only (uploads or seed assets). Never fetches URLs. */
export async function readCoverImage(url: string): Promise<{ base64: string; mimeType: string } | null> {
  let base: string;
  let rel: string;
  if (url.startsWith('/uploads/')) {
    base = UPLOAD_DIR;
    rel = url.slice('/uploads/'.length);
  } else if (url.startsWith('/src/assets/images/')) {
    base = PROJECT_ASSETS;
    rel = url.slice('/src/assets/images/'.length);
  } else {
    return null;
  }
  rel = rel.split(/[?#]/)[0];
  if (!rel || rel.includes('..') || rel.includes('\\') || rel.includes('\0')) return null;
  const mimeType = IMAGE_TYPES[path.extname(rel).toLowerCase()];
  if (!mimeType) return null;
  const full = path.resolve(base, rel);
  if (!full.startsWith(base + path.sep)) return null;
  try {
    const info = await stat(full);
    if (!info.isFile() || info.size > 12 * 1024 * 1024) return null;
    return { base64: (await readFile(full)).toString('base64'), mimeType };
  } catch {
    return null;
  }
}

const VISION_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['garments'],
  properties: {
    garments: {
      type: 'array',
      maxItems: MAX_ITEMS,
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['label', 'category', 'color', 'x', 'y'],
        properties: {
          label: { type: 'string' },
          category: { type: 'string', enum: LOOK_CATEGORIES },
          color: { type: 'string' },
          x: { type: 'number' },
          y: { type: 'number' },
        },
      },
    },
  },
};

async function fromVision(post: PostRow): Promise<LookItem[] | null> {
  const cover = post.imageUrl || post.mediaUrls?.[0] || '';
  const image = await readCoverImage(cover);
  if (!image) return null;
  try {
    const out = await generateJson({
      system:
        'You are a fashion stylist who identifies clothing in outfit photos. List the distinct, clearly visible garments and accessories worn (at most 5), most prominent first.',
      prompt:
        `List the garments in this outfit photo. For each give: label (short shopping description such as "Beige double-breasted trench coat"), category (one of: ${LOOK_CATEGORIES.join(', ')}), ` +
        'color (main colour, one or two words), and x, y: the centre of the garment in the image as fractions from 0 to 1 (x from the left edge, y from the top edge).',
      schema: VISION_SCHEMA,
      schemaName: 'outfit_garments',
      image,
      temperature: 0.2,
      maxTokens: 800,
    });
    const raw = Array.isArray(out.garments) ? out.garments : [];
    const garments: LookItem[] = [];
    for (const g of raw.slice(0, MAX_ITEMS)) {
      if (!g || typeof g !== 'object') continue;
      const r = g as Record<string, unknown>;
      const label = typeof r.label === 'string' ? r.label.trim().slice(0, 80) : '';
      if (!label) continue;
      const category = canonicalCategory(String(r.category ?? '')) ?? canonicalCategory(label) ?? 'Accessories';
      const color = typeof r.color === 'string' ? r.color.trim().slice(0, 30) : '';
      const x = Number(r.x);
      const y = Number(r.y);
      const fallback = REGION[category] ?? { x: 0.5, y: 0.5 };
      garments.push({
        label: capitalise(label),
        category,
        color,
        x: Number.isFinite(x) ? clamp01(x) : fallback.x,
        y: Number.isFinite(y) ? clamp01(y) : fallback.y,
        productIds: [],
      });
    }
    if (!garments.length) return null;
    const catalog = await loadCandidates(garments);
    for (const g of garments) g.productIds = rankMatches(g, catalog);
    return garments;
  } catch (err) {
    console.error('Shop the look: vision detection failed, using text fallback:', err);
    return null;
  }
}

/** Words from the post's own text, with their colour and material modifiers. */
export function garmentsFromText(text: string): Array<{ label: string; category: string; color: string }> {
  const words = tokens(text);
  const found: Array<{ label: string; category: string; color: string }> = [];
  const seen = new Set<string>();
  for (let i = 0; i < words.length; i++) {
    const w = words[i];
    const cat = WORD_TO_CATEGORY.get(w) ?? WORD_TO_CATEGORY.get(stem(w));
    if (!cat) continue;
    // "denim jacket": the next word is the garment, this one is a modifier.
    const next = words[i + 1];
    if (next && (WORD_TO_CATEGORY.get(next) ?? WORD_TO_CATEGORY.get(stem(next)))) continue;
    if (cat === 'Accessories' && ['tie', 'ring', 'cap', 'watch', 'vest'].includes(w) && !found.length) {
      // Ambiguous short words: only accept them once a clearer garment has been seen.
      continue;
    }
    if (seen.has(cat)) continue;
    seen.add(cat);
    const mods: string[] = [];
    let color = '';
    for (let j = i - 1; j >= Math.max(0, i - 4); j--) {
      const m = words[j];
      if (WORD_TO_COLOR.has(m)) {
        if (!color) color = m;
        mods.unshift(m);
      } else if (MATERIALS.has(m) || WORD_TO_CATEGORY.has(m)) {
        mods.unshift(m);
      } else {
        break;
      }
    }
    found.push({ label: capitalise([...mods, w].join(' ')), category: cat, color: capitalise(color) });
    if (found.length >= MAX_ITEMS) break;
  }
  return found;
}

const POST_CATEGORY_HINTS: Record<string, { label: string; category: string }> = {
  'ethnic couture': { label: 'Ethnic wear', category: 'Ethnic Wear' },
  tailoring: { label: 'Tailored blazer', category: 'Jackets' },
};

async function fromText(post: PostRow): Promise<LookItem[]> {
  const text = [post.title, post.caption, ...(post.hashtags ?? []).map(splitHashtag)].join('. ');
  const garments = garmentsFromText(text);
  const hint = POST_CATEGORY_HINTS[post.category.toLowerCase()];
  if (hint && !garments.some((g) => g.category === hint.category) && garments.length < MAX_ITEMS) {
    garments.push({ ...hint, color: '' });
  }
  if (!garments.length) return [];
  const catalog = await loadCandidates(garments);
  const spots = placeHotspots(garments.map((g) => g.category));
  return garments
    .map((g, i) => ({ ...g, x: spots[i].x, y: spots[i].y, productIds: rankMatches(g, catalog) }))
    .filter((g) => g.productIds.length > 0); // a text guess with no product is not worth showing
}

export async function computeLook(post: PostRow): Promise<{ source: LookSource; items: LookItem[] }> {
  const tagged = await fromTags(post);
  if (tagged.length) return { source: 'tags', items: tagged };
  if (hasVisionModel()) {
    const seen = await fromVision(post);
    if (seen) return { source: 'ai', items: seen };
  }
  return { source: 'text', items: await fromText(post) };
}

// ------------------------------------------------------------------
// Cache + response
// ------------------------------------------------------------------

export async function loadPost(postId: number): Promise<PostRow | null> {
  const [post] = await db.select().from(posts).where(eq(posts.id, postId)).limit(1);
  return post ?? null;
}

export function canViewPost(post: PostRow, viewerId: number | undefined): boolean {
  if (viewerId !== undefined && post.authorId === viewerId) return true;
  return post.status === 'published' && post.visibility === 'public';
}

const inFlight = new Map<number, Promise<{ source: LookSource; items: LookItem[] }>>();

export async function getOrCreateLook(post: PostRow): Promise<{ source: LookSource; items: LookItem[] }> {
  const [cached] = await db.select().from(postLooks).where(eq(postLooks.postId, post.id)).limit(1);
  if (cached) return { source: cached.source as LookSource, items: cached.items };
  // Share one computation between simultaneous first viewers in this process (one model call, not N).
  let pending = inFlight.get(post.id);
  if (!pending) {
    pending = computeLook(post).finally(() => inFlight.delete(post.id));
    inFlight.set(post.id, pending);
  }
  const computed = await pending;
  await db.insert(postLooks).values({ postId: post.id, ...computed }).onConflictDoNothing({ target: postLooks.postId });
  // Another request may have won the race; return whatever is stored now.
  const [stored] = await db.select().from(postLooks).where(eq(postLooks.postId, post.id)).limit(1);
  return stored ? { source: stored.source as LookSource, items: stored.items } : computed;
}

export async function refreshLook(post: PostRow): Promise<{ source: LookSource; items: LookItem[] }> {
  const computed = await computeLook(post);
  await db
    .insert(postLooks)
    .values({ postId: post.id, ...computed })
    .onConflictDoUpdate({ target: postLooks.postId, set: { items: computed.items, source: computed.source, createdAt: new Date() } });
  return computed;
}

export async function buildLookResponse(postId: number, look: { source: LookSource; items: LookItem[] }): Promise<LookResponse> {
  const ids = [...new Set(look.items.flatMap((i) => i.productIds))];
  const rows = ids.length
    ? await db.select(catalogColumns).from(products).innerJoin(brands, eq(products.brandId, brands.id)).where(inArray(products.id, ids))
    : [];
  const byId = new Map(rows.map((r) => [r.id, r]));

  const items = look.items.map((it) => {
    const matched = it.productIds.map((id) => byId.get(id)).filter((r): r is CatalogRow => Boolean(r));
    matched.sort((a, b) => Number(b.inStock) - Number(a.inStock));
    return { label: it.label, category: it.category, color: it.color, x: it.x, y: it.y, matched };
  });

  // Get the look for less: cheaper in-stock products in the same categories.
  const lookForLess: CatalogRow[] = [];
  const priced = items.filter((it) => it.matched.length > 0);
  if (priced.length) {
    const candidates = await loadCandidates(priced);
    // Skip each piece's headline product; its cheaper runner-up matches are fair game here.
    const shown = new Set(priced.map((it) => it.matched[0].id));
    const perItem = priced.map((it) => {
      const cat = canonicalCategory(it.category) ?? canonicalCategory(it.label);
      const ref = it.matched[0].priceInr;
      const itemColors = colorFamilies(`${it.color} ${it.label}`);
      return candidates
        .filter((p) => p.inStock && !shown.has(p.id) && p.priceInr < ref && cat !== null && (canonicalCategory(p.category) ?? canonicalCategory(p.name)) === cat)
        .sort((a, b) => {
          const ca = [...colorFamilies(a.colors.join(' '))].some((c) => itemColors.has(c));
          const cb = [...colorFamilies(b.colors.join(' '))].some((c) => itemColors.has(c));
          return Number(cb) - Number(ca) || a.priceInr - b.priceInr;
        });
    });
    // Round-robin so the row covers several pieces of the outfit.
    for (let round = 0; lookForLess.length < LOOK_FOR_LESS && perItem.some((l) => l.length > round); round++) {
      for (const list of perItem) {
        const p = list[round];
        if (p && !lookForLess.some((x) => x.id === p.id) && lookForLess.length < LOOK_FOR_LESS) lookForLess.push(p);
      }
    }
  }

  return {
    postId,
    source: look.source,
    items: items.map(({ matched, ...rest }) => ({ ...rest, products: matched.map(summary) })),
    lookForLess: lookForLess.map(summary),
  };
}
