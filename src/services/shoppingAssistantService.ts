/**
 * AI Shopping Assistant.
 *
 * Turns a shopper's own words ("something breathable for a summer office, under 5k, size M") into a
 * structured need, filters the real catalogue with hard constraints (stock, category, budget, size,
 * colours to avoid), ranks what is left, explains every pick, and asks one narrowing question at a
 * time when the choice is still wide.
 *
 * Two paths, same output:
 *   - rules: a deterministic parser and scorer. Always available, used when no model is configured
 *     or the model fails.
 *   - ai: the self-hosted text model (gpt-oss) reads the conversation to extract the need and then
 *     re-ranks the pre-filtered shortlist and writes the reasons. The model only ever sees and picks
 *     products that already passed the hard filters, so it cannot invent items or break the budget.
 */
import { and, avg, count, eq, inArray } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { brands, fitProfiles, productReviews, products, users, wishlists } from '../db/schema.ts';
import { generateJson, type JsonSchema } from './llmClient.ts';

// ---------------------------------------------------------------- vocabulary

export const GROUPS = {
  ethnic: { label: 'Ethnic wear', words: ['ethnic', 'kurta', 'kurtas', 'kurti', 'anarkali', 'lehenga', 'saree', 'sarees', 'sari', 'sherwani', 'nehru', 'bandhgala', 'salwar', 'dupatta', 'traditional', 'indian wear'] },
  dresses: { label: 'Dresses', words: ['dress', 'dresses', 'gown', 'gowns', 'midi', 'maxi'] },
  tops: { label: 'Tops & tees', words: ['top', 'tops', 'tee', 'tees', 'tshirt', 'blouse', 'tank', 'knit'] },
  shirts: { label: 'Shirts', words: ['shirt', 'shirts'] },
  bottoms: { label: 'Trousers & jeans', words: ['trouser', 'trousers', 'pants', 'jeans', 'denim', 'skirt', 'skirts', 'shorts', 'bottoms', 'chinos'] },
  outerwear: { label: 'Jackets & coats', words: ['jacket', 'jackets', 'coat', 'coats', 'blazer', 'blazers', 'trench', 'puffer', 'outerwear', 'raincoat'] },
  footwear: { label: 'Footwear', words: ['shoe', 'shoes', 'sneaker', 'sneakers', 'heels', 'heel', 'sandal', 'sandals', 'flats', 'footwear', 'boots', 'kolhapuri', 'kolhapuris', 'juttis', 'mojari'] },
  bags: { label: 'Bags', words: ['bag', 'bags', 'tote', 'handbag', 'clutch', 'potli', 'crossbody', 'backpack', 'purse'] },
  jewellery: { label: 'Jewellery', words: ['jewellery', 'jewelry', 'earring', 'earrings', 'jhumka', 'jhumkas', 'necklace', 'choker', 'bangles', 'ring'] },
  accessories: { label: 'Accessories', words: ['scarf', 'scarves', 'stole', 'belt', 'sunglasses', 'accessory', 'accessories'] },
} as const;
export type GroupId = keyof typeof GROUPS;
const GROUP_IDS = Object.keys(GROUPS) as GroupId[];

export const OCCASIONS = {
  wedding: { label: 'Wedding', words: ['wedding', 'weddings', 'shaadi', 'reception', 'baraat', 'marriage', 'bridesmaid', 'bride'], match: ['wedding', 'reception', 'bridal'], groups: ['ethnic', 'jewellery'] as GroupId[] },
  sangeet: { label: 'Sangeet / cocktail', words: ['sangeet', 'cocktail'], match: ['sangeet', 'cocktail', 'dance'], groups: ['ethnic', 'dresses'] as GroupId[] },
  mehendi: { label: 'Mehendi / haldi', words: ['mehendi', 'mehndi', 'haldi'], match: ['mehendi', 'haldi', 'day functions'], groups: ['ethnic'] as GroupId[] },
  festive: { label: 'Festival', words: ['diwali', 'festival', 'festive', 'puja', 'pooja', 'eid', 'navratri', 'garba', 'rakhi', 'durga', 'pujo'], match: ['festive', 'diwali', 'puja'], groups: ['ethnic', 'jewellery'] as GroupId[] },
  office: { label: 'Office / work', words: ['office', 'work', 'workwear', 'meeting', 'meetings', 'interview', 'corporate', 'presentation', 'formal'], match: ['office', 'work', 'interview', 'professional', 'presentations', 'tailored', 'blazer'], groups: ['shirts', 'bottoms'] as GroupId[] },
  party: { label: 'Party / date night', words: ['party', 'parties', 'date', 'dinner', 'club', 'clubbing', 'birthday', 'night out'], match: ['party', 'date', 'cocktail', 'dinner'], groups: ['dresses'] as GroupId[] },
  casual: { label: 'Casual / everyday', words: ['casual', 'everyday', 'daily', 'college', 'weekend', 'weekends', 'brunch', 'hangout'], match: ['casual', 'everyday', 'college', 'weekend', 'brunch', 'basic', 'staple'], groups: ['tops', 'bottoms'] as GroupId[] },
  travel: { label: 'Travel / vacation', words: ['travel', 'vacation', 'holiday', 'trip', 'beach', 'goa', 'airport'], match: ['travel', 'vacation', 'beach', 'holiday', 'packable', 'trip'], groups: [] as GroupId[] },
  winter: { label: 'Winter', words: ['winter', 'cold', 'snow', 'hills', 'manali', 'shimla'], match: ['winter', 'warm', 'cold'], groups: [] as GroupId[] },
  monsoon: { label: 'Monsoon', words: ['monsoon', 'rain', 'rainy', 'rains'], match: ['monsoon', 'water-resistant', 'waterproof', 'rain'], groups: [] as GroupId[] },
  summer: { label: 'Summer', words: ['summer', 'hot', 'humid', 'heat'], match: ['breathable', 'linen', 'summer', 'humid', 'cotton', 'breezy'], groups: [] as GroupId[] },
  gift: { label: 'Gift', words: ['gift', 'gifting', 'present'], match: ['gift'], groups: ['jewellery', 'accessories', 'bags'] as GroupId[] },
} as const;
export type OccasionId = keyof typeof OCCASIONS;
const OCCASION_IDS = Object.keys(OCCASIONS) as OccasionId[];

export const COLORS = {
  black: { label: 'Black', words: ['black', 'obsidian', 'midnight', 'ink'] },
  white: { label: 'White', words: ['white', 'ivory', 'cream', 'off white', 'off-white'] },
  beige: { label: 'Beige / nude', words: ['beige', 'sand', 'nude', 'camel', 'champagne', 'travertine'] },
  brown: { label: 'Brown / tan', words: ['brown', 'tan', 'cognac', 'chocolate'] },
  grey: { label: 'Grey', words: ['grey', 'gray', 'slate', 'charcoal'] },
  blue: { label: 'Blue', words: ['blue', 'navy', 'indigo', 'denim', 'sky', 'cobalt'] },
  green: { label: 'Green', words: ['green', 'olive', 'sage', 'emerald', 'mint', 'teal'] },
  red: { label: 'Red / maroon', words: ['red', 'maroon', 'burgundy', 'wine', 'rust'] },
  pink: { label: 'Pink', words: ['pink', 'blush', 'rose', 'rosewater', 'fuchsia'] },
  yellow: { label: 'Yellow', words: ['yellow', 'mustard', 'marigold'] },
  gold: { label: 'Gold', words: ['gold', 'golden'] },
  silver: { label: 'Silver', words: ['silver'] },
} as const;
export type ColorId = keyof typeof COLORS;
const COLOR_IDS = Object.keys(COLORS) as ColorId[];

/** Product qualities a shopper asks for; each maps to words that show up in product copy. */
export const KEYWORDS = {
  breathable: { label: 'Breathable', words: ['breathable', 'breezy', 'airy', 'linen', 'mulmul', 'voile', 'chanderi', 'lightweight'], ask: ['breathable', 'breezy', 'airy', 'not hot'] },
  lightweight: { label: 'Lightweight', words: ['lightweight', 'light', 'packable'], ask: ['lightweight', 'light weight', 'not heavy'] },
  warm: { label: 'Warm', words: ['warm', 'winter', 'puffer'], ask: ['warm', 'cosy', 'cozy'] },
  waterproof: { label: 'Waterproof', words: ['waterproof', 'water-resistant', 'rain'], ask: ['waterproof', 'water resistant', 'water-resistant', 'rainproof'] },
  comfortable: { label: 'Comfortable', words: ['comfortable', 'comfort', 'cushioned', 'relaxed', 'soft', 'stretch', 'easy'], ask: ['comfortable', 'comfy', 'comfort'] },
  pockets: { label: 'Has pockets', words: ['pocket', 'pockets'], ask: ['pocket', 'pockets'] },
  laptop: { label: 'Fits a laptop', words: ['laptop'], ask: ['laptop'] },
  sustainable: { label: 'Sustainable', words: ['organic', 'recycled', 'handcrafted', 'artisans', 'vegetable-tanned', 'hand-woven', 'hand-loomed'], ask: ['sustainable', 'eco', 'eco-friendly', 'organic', 'recycled', 'ethical', 'handmade', 'handcrafted'] },
  minimal: { label: 'Minimal', words: ['minimal', 'basic', 'essential', 'clean', 'staple'], ask: ['minimal', 'minimalist', 'simple', 'basic', 'clean'] },
  statement: { label: 'Statement', words: ['statement', 'mirror', 'metallic', 'embroidered', 'zari', 'kundan', 'print'], ask: ['statement', 'bold', 'stand out', 'eye-catching', 'heavy'] },
  tailored: { label: 'Tailored', words: ['tailored', 'structured', 'pleats', 'sharp', 'polished'], ask: ['tailored', 'structured', 'sharp', 'polished', 'formal'] },
  relaxed: { label: 'Relaxed fit', words: ['relaxed', 'oversized', 'unstructured', 'wide-leg', 'loose'], ask: ['relaxed', 'oversized', 'loose', 'baggy', 'flowy'] },
  streetwear: { label: 'Streetwear', words: ['streetwear', 'oversized', 'graphic', 'print'], ask: ['streetwear', 'street', 'edgy', 'graphic'] },
  silk: { label: 'Silk', words: ['silk', 'satin'], ask: ['silk', 'satin'] },
  cotton: { label: 'Cotton / linen', words: ['cotton', 'linen', 'mulmul', 'voile', 'chanderi'], ask: ['cotton', 'linen'] },
  leather: { label: 'Leather', words: ['leather', 'calfskin'], ask: ['leather'] },
  handwork: { label: 'Handwork', words: ['hand-woven', 'hand-embroidered', 'hand-placed', 'hand-painted', 'handcrafted', 'embroidered', 'zari', 'gota'], ask: ['handwork', 'embroidery', 'embroidered', 'handwoven', 'hand woven'] },
} as const;
export type KeywordId = keyof typeof KEYWORDS;
const KEYWORD_IDS = Object.keys(KEYWORDS) as KeywordId[];

const LETTER_SIZES = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', 'XXXL'];
const ONE_SIZE = /^(one size|free size|onesize|freesize)$/i;
export type Field = 'gender' | 'category' | 'occasion' | 'budget' | 'size' | 'color';
const FIELDS: Field[] = ['gender', 'category', 'occasion', 'budget', 'size', 'color'];
export const MAX_MESSAGE_LENGTH = 500;
const MAX_BUDGET = 10_00_000;

// ---------------------------------------------------------------- need

export interface ShoppingNeed {
  categories: GroupId[];
  avoidCategories: GroupId[];
  occasion: OccasionId | null;
  budgetMin: number | null;
  budgetMax: number | null;
  colors: ColorId[];
  avoidColors: ColorId[];
  sizes: string[];
  sizeFromProfile: boolean;
  keywords: KeywordId[];
  terms: string[];
  priceLean: 'low' | 'high' | null;
  gender: Gender | null;
  genderFromProfile: boolean;
  asked: Field[];
  lastQuestion: Field | null;
  turns: number;
}

export function emptyNeed(): ShoppingNeed {
  return {
    categories: [], avoidCategories: [], occasion: null, budgetMin: null, budgetMax: null, colors: [], avoidColors: [],
    sizes: [], sizeFromProfile: false, keywords: [], terms: [], priceLean: null, gender: null, genderFromProfile: false, asked: [], lastQuestion: null, turns: 0,
  };
}

const uniq = <T,>(xs: T[]) => [...new Set(xs)];
const pickEnum = <T extends string>(v: unknown, allowed: readonly T[]): T[] =>
  Array.isArray(v) ? uniq(v.filter((x): x is T => typeof x === 'string' && (allowed as readonly string[]).includes(x))) : [];
const intOrNull = (v: unknown): number | null =>
  typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= MAX_BUDGET ? Math.round(v) : null;

/** Normalize a size the way the catalogue writes it: "m" -> "M", "uk7" -> "UK 7", "30" -> "30". */
export function normalizeSize(raw: string): string | null {
  const s = raw.trim().toUpperCase().replace(/\s+/g, ' ');
  if (LETTER_SIZES.includes(s)) return s;
  const uk = s.match(/^UK ?(\d{1,2})$/);
  if (uk && Number(uk[1]) >= 1 && Number(uk[1]) <= 13) return `UK ${Number(uk[1])}`;
  if (/^\d{2}$/.test(s) && Number(s) >= 22 && Number(s) <= 46) return s;
  return null;
}

/** Never trust a need sent back by the browser: keep only known values. */
export function sanitizeNeed(input: unknown): ShoppingNeed {
  const n = emptyNeed();
  if (!input || typeof input !== 'object') return n;
  const b = input as Record<string, unknown>;
  n.categories = pickEnum(b.categories, GROUP_IDS);
  n.avoidCategories = pickEnum(b.avoidCategories, GROUP_IDS).filter((g) => !n.categories.includes(g));
  n.occasion = typeof b.occasion === 'string' && (OCCASION_IDS as string[]).includes(b.occasion) ? (b.occasion as OccasionId) : null;
  n.budgetMin = intOrNull(b.budgetMin);
  n.budgetMax = intOrNull(b.budgetMax);
  if (n.budgetMax !== null && n.budgetMax < 100) n.budgetMax = null;
  if (n.budgetMin !== null && n.budgetMax !== null && n.budgetMin > n.budgetMax) [n.budgetMin, n.budgetMax] = [n.budgetMax, n.budgetMin];
  n.colors = pickEnum(b.colors, COLOR_IDS);
  n.avoidColors = pickEnum(b.avoidColors, COLOR_IDS).filter((c) => !n.colors.includes(c));
  n.sizes = Array.isArray(b.sizes)
    ? uniq(b.sizes.filter((s): s is string => typeof s === 'string').map(normalizeSize).filter((s): s is string => Boolean(s))).slice(0, 4)
    : [];
  n.sizeFromProfile = b.sizeFromProfile === true && n.sizes.length > 0;
  n.keywords = pickEnum(b.keywords, KEYWORD_IDS).slice(0, 6);
  n.terms = Array.isArray(b.terms)
    ? uniq(b.terms.filter((t): t is string => typeof t === 'string').map((t) => t.toLowerCase().replace(/[^a-z-]/g, '')).filter((t) => t.length >= 4 && t.length <= 20)).slice(-8)
    : [];
  n.priceLean = b.priceLean === 'low' || b.priceLean === 'high' ? b.priceLean : null;
  n.gender = b.gender === 'men' || b.gender === 'women' ? b.gender : null;
  n.genderFromProfile = b.genderFromProfile === true && n.gender !== null;
  n.asked = pickEnum(b.asked, FIELDS);
  n.lastQuestion = typeof b.lastQuestion === 'string' && (FIELDS as string[]).includes(b.lastQuestion) ? (b.lastQuestion as Field) : null;
  n.turns = typeof b.turns === 'number' && Number.isInteger(b.turns) && b.turns >= 0 ? Math.min(b.turns, 100) : 0;
  return n;
}

// ---------------------------------------------------------------- rule-based parser

const STOPWORDS = new Set(
  ('want need looking something some that this with from have under below above over around about less more than budget size show give find please also just like would could should really very much buy shop shopping wear wearing outfit outfits look looks rupees maybe thing things what which where when good best nice cute pretty beautiful options option item items price prices color colour colors colours style styles stuff kind type sort pair piece pieces want. going event within upto '
    + 'night evening morning day days time fits fit light loves love sister brother mother father wife husband friend girlfriend boyfriend daughter son mom dad '
    + 'only none anything everything other another make made them they your mine their there here for and the any but not dont don avoid without except hate').split(/\s+/),
);

const hasWord = (text: string, word: string) =>
  new RegExp(`(^|[^a-z])${word.replace(/[.*+?^${}()|[\]\\-]/g, '\\$&')}(?=$|[^a-z])`).test(text);

function parseAmount(num: string, unit: string | undefined): number {
  const n = Number(num);
  const u = (unit ?? '').toLowerCase();
  if (u === 'k' || u.startsWith('thousand')) return Math.round(n * 1000);
  if (u === 'l' || u.startsWith('lakh') || u.startsWith('lac')) return Math.round(n * 100000);
  return Math.round(n);
}

const NUM = String.raw`(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(k|thousand|lakhs?|lacs?|l)?\b`;

function parseBudget(t: string): { min: number | null; max: number | null; found: boolean } {
  const range = t.match(new RegExp(String.raw`(?:between|from)\s+${NUM}\s*(?:and|to|-|–)\s*${NUM}`)) ??
    t.match(new RegExp(String.raw`(?:₹|rs\.?|inr)\s*(\d+(?:\.\d+)?)\s*(k|thousand|lakhs?|lacs?|l)?\s*(?:-|–|to)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(k|thousand|lakhs?|lacs?|l)?\b`));
  if (range) {
    let a = parseAmount(range[1], range[2]);
    const b = parseAmount(range[3], range[4] ?? range[2]);
    if (!range[2] && range[4] && a < 1000) a = parseAmount(range[1], range[4]); // "2-5k"
    if (b >= 100) return { min: Math.min(a, b), max: Math.max(a, b), found: true };
  }
  const around = t.match(new RegExp(String.raw`(?:around|about|approx(?:imately)?|roughly|~)\s*${NUM}`));
  if (around) {
    const v = parseAmount(around[1], around[2]);
    if (v >= 200) return { min: Math.round(v * 0.6), max: Math.round(v * 1.15), found: true };
  }
  const max = t.match(new RegExp(String.raw`(?:under|below|less than|upto|up to|within|max(?:imum)?|not more than|no more than|budget(?:\s+is|\s+of)?|<=?)\s*${NUM}`));
  const min = t.match(new RegExp(String.raw`(?:above|over|more than|at least|minimum|starting at|starting from|>=?)\s*${NUM}`));
  const out = { min: null as number | null, max: null as number | null, found: false };
  if (max) {
    const v = parseAmount(max[1], max[2]);
    if (v >= 200) Object.assign(out, { max: v, found: true });
  }
  if (min) {
    const v = parseAmount(min[1], min[2]);
    if (v >= 200) Object.assign(out, { min: v, found: true });
  }
  if (!out.found) {
    const bare = t.match(/(?:₹|rs\.?\s*|inr\s*)(\d+(?:\.\d+)?)\s*(k|thousand|lakhs?|lacs?|l)?\b/) ?? t.match(/\b(\d+(?:\.\d+)?)\s*(k)\b/);
    if (bare) {
      const v = parseAmount(bare[1], bare[2]);
      if (v >= 200) Object.assign(out, { max: v, found: true });
    }
  }
  return out;
}

function parseSizes(t: string): string[] {
  const found: string[] = [];
  for (const m of t.matchAll(/\b(?:size|sz)\s*(?:is\s*)?(xxxl|xxl|xl|xs|xxs|s|m|l|\d{2})\b/g)) found.push(m[1]);
  for (const m of t.matchAll(/\buk\s*(\d{1,2})\b/g)) found.push(`UK ${m[1]}`);
  for (const m of t.matchAll(/\bshoe\s*size\s*(\d{1,2})\b/g)) found.push(`UK ${m[1]}`);
  for (const m of t.matchAll(/\bwaist\s*(?:size\s*)?(\d{2})\b/g)) found.push(m[1]);
  for (const m of t.matchAll(/\b(xxxl|xxl|xl|xs|xxs)\b/g)) found.push(m[1]);
  const words: Record<string, string> = { small: 'S', medium: 'M', large: 'L', 'extra large': 'XL', 'extra small': 'XS' };
  for (const [w, s] of Object.entries(words)) if (new RegExp(`\\b(?:size\\s+)?${w}\\s+size\\b|\\bsize\\s+${w}\\b|\\bi(?:'m| am)\\s+(?:a\\s+)?${w}\\b`).test(t)) found.push(s);
  return uniq(found.map(normalizeSize).filter((s): s is string => Boolean(s)));
}

/** Pull explicit avoidances: "no black", "not ethnic", "avoid heels", "without gold". */
function parseNegations(t: string): string[] {
  const out: string[] = [];
  for (const m of t.matchAll(/\b(?:no|not|without|avoid|except|hate|dislike|don'?t want|nothing)\s+(?:any\s+|too\s+much\s+)?([a-z-]+(?:\s+[a-z-]+)?)/g)) out.push(m[1]);
  return out;
}

export const RESET_RE = /^\s*(start over|reset|new search|clear( all)?|begin again)\b/i;
/** Category words that say nothing beyond the category itself, so they are not kept as search terms. */
const GENERIC_CATEGORY_WORDS = new Set([
  'ethnic', 'traditional', 'indian wear', 'dress', 'dresses', 'tops', 'shirt', 'shirts', 'bottoms', 'pants', 'jacket', 'jackets',
  'coat', 'coats', 'outerwear', 'shoe', 'shoes', 'footwear', 'bags', 'jewellery', 'jewelry', 'accessory', 'accessories',
]);

export type Gender = 'men' | 'women';

function parseGender(t: string): Gender | null {
  if (/\b(for (?:a )?(?:men|man|him|guys?)|men'?s|mens|menswear|male|husband|boyfriend|brother|father|dad|groom|son)\b/.test(t)) return 'men';
  if (/\b(for (?:a )?(?:women|woman|her|girls?|ladies)|women'?s|womens|womenswear|female|ladies|wife|girlfriend|sister|mother|mom|mum|bride|bridesmaid|daughter)\b/.test(t)) return 'women';
  return null;
}

/** Products have no gender field, so read it from the copy: explicit menswear, or clearly womenswear pieces. */
function productGender(text: string, group: GroupId | null): Gender | null {
  if (/\bmenswear\b|\bfor men\b/.test(text)) return 'men';
  if (/\bwomenswear\b|\bfor women\b/.test(text)) return 'women';
  if (group === 'dresses') return 'women';
  if (/\b(lehenga|saree|anarkali|blouse piece|cropped blouse|heels|jhumkas?|choker|potli|dupatta|slip dress|square neck)\b/.test(text)) return 'women';
  return null;
}

const SKIP_ANSWER = /^(either|both|any|anything|no preference|doesn'?t matter|not sure|skip|show (me )?everything|any budget|any size|any colou?r|any occasion|whatever)\b/;

/**
 * Apply one message to the current need. Explicit new values replace old ones for single-valued
 * fields (occasion, budget, sizes, colours); categories and keywords accumulate unless the shopper
 * clearly switches ("actually show me shoes").
 */
export function applyMessageRules(prev: ShoppingNeed, message: string): ShoppingNeed {
  const need: ShoppingNeed = structuredClone(prev);
  let t = ` ${message.toLowerCase().replace(/(\d),(?=\d)/g, '$1').replace(/t-shirts?|tshirts?/g, 'tee').replace(/[“”"]/g, ' ')} `;

  if (RESET_RE.test(t)) return emptyNeed();

  if (SKIP_ANSWER.test(t.trim())) {
    const named: Field | null = /\b(either|both)\b/.test(t) ? 'gender' : /budget|price/.test(t) ? 'budget' : /size/.test(t) ? 'size' : /colou?r/.test(t) ? 'color'
      : /occasion/.test(t) ? 'occasion' : /everything|kind|type/.test(t) ? 'category' : need.lastQuestion;
    if (named) need.asked = uniq([...need.asked, named]);
  }

  // Negations first, then strip them so "no black" does not also count as wanting black.
  const negated = parseNegations(t);
  for (const phrase of negated) {
    for (const c of COLOR_IDS) if (COLORS[c].words.some((w) => hasWord(phrase, w))) need.avoidColors = uniq([...need.avoidColors, c]);
    for (const g of GROUP_IDS) if (GROUPS[g].words.some((w) => hasWord(phrase, w))) need.avoidCategories = uniq([...need.avoidCategories, g]);
    t = t.replace(phrase, ' ');
  }

  const budget = parseBudget(t);
  if (budget.found) {
    need.budgetMin = budget.min;
    need.budgetMax = budget.max;
    // Don't let budget numbers be read as sizes ("under 30k").
    t = t.replace(/(?:₹|rs\.?|inr)?\s*\d+(?:\.\d+)?\s*(?:k|thousand|lakhs?|lacs?)\b/g, ' ');
  }
  if (/\b(cheap|affordable|budget-friendly|inexpensive|value for money|pocket-friendly)\b/.test(t)) need.priceLean = 'low';
  if (/\b(luxury|luxurious|premium|high-end|splurge|designer)\b/.test(t)) need.priceLean = 'high';

  const gender = parseGender(t) ?? (/\b(lehengas?|sarees?|saris?|anarkalis?|jhumkas?|heels)\b/.test(t) && !prev.gender ? 'women' : /\b(sherwanis?|bandhgala|nehru jacket)\b/.test(t) && !prev.gender ? 'men' : null);
  if (gender) {
    need.gender = gender;
    need.genderFromProfile = false;
  }

  const sizes = parseSizes(t);
  if (sizes.length) {
    need.sizes = sizes;
    need.sizeFromProfile = false;
  }

  const switching = /\b(actually|instead|rather|now show|switch to|change to)\b/.test(t);
  const cats = GROUP_IDS.filter((g) => GROUPS[g].words.some((w) => hasWord(t, w)));
  if (cats.length) {
    need.categories = switching ? cats : uniq([...need.categories, ...cats]).slice(-4);
    need.avoidCategories = need.avoidCategories.filter((g) => !cats.includes(g));
  }

  const occ = OCCASION_IDS.find((o) => OCCASIONS[o].words.some((w) => hasWord(t, w)));
  if (occ) need.occasion = occ;

  const colors = COLOR_IDS.filter((c) => COLORS[c].words.some((w) => hasWord(t, w)));
  // "Gold" in a budget sentence or "denim" as a category word should not force a colour.
  const realColors = colors.filter((c) => !(c === 'blue' && /\bdenim\b/.test(t) && !/\bblue\b/.test(t)));
  if (realColors.length) {
    need.colors = realColors;
    need.avoidColors = need.avoidColors.filter((c) => !realColors.includes(c));
  }

  const kws = KEYWORD_IDS.filter((k) => KEYWORDS[k].ask.some((w) => hasWord(t, w)));
  if (kws.length) need.keywords = uniq([...need.keywords, ...kws]).slice(-6);

  // Remaining meaningful words help free-text matching ("trench", "jhumka", "puffer").
  const known = new Set<string>([
    ...GROUP_IDS.flatMap((g) => GROUPS[g].words), ...OCCASION_IDS.flatMap((o) => OCCASIONS[o].words),
    ...COLOR_IDS.flatMap((c) => COLORS[c].words), ...KEYWORD_IDS.flatMap((k) => KEYWORDS[k].ask),
  ]);
  const catWords = GROUP_IDS.flatMap((g) => GROUPS[g].words).filter((w) => w.length >= 4 && !GENERIC_CATEGORY_WORDS.has(w) && hasWord(t, w));
  const terms = [...catWords, ...(t.match(/[a-z][a-z-]{3,19}/g) ?? []).filter((w) => !STOPWORDS.has(w) && !known.has(w))];
  if (terms.length) need.terms = uniq([...need.terms, ...terms]).slice(-8);

  return need;
}

/** Remove one constraint chip (key from `understood`). */
export function removeConstraint(prev: ShoppingNeed, key: string): ShoppingNeed {
  const need: ShoppingNeed = structuredClone(prev);
  const [kind, value] = key.split(':');
  const markAsked = (f: Field) => { need.asked = uniq([...need.asked, f]); };
  switch (kind) {
    case 'category': need.categories = need.categories.filter((c) => c !== value); markAsked('category'); break;
    case 'avoidCategory': need.avoidCategories = need.avoidCategories.filter((c) => c !== value); break;
    case 'occasion': need.occasion = null; markAsked('occasion'); break;
    case 'budget': need.budgetMin = null; need.budgetMax = null; markAsked('budget'); break;
    case 'size': need.sizes = need.sizes.filter((s) => s !== value); need.sizeFromProfile = need.sizeFromProfile && need.sizes.length > 0; markAsked('size'); break;
    case 'color': need.colors = need.colors.filter((c) => c !== value); markAsked('color'); break;
    case 'avoidColor': need.avoidColors = need.avoidColors.filter((c) => c !== value); break;
    case 'keyword': need.keywords = need.keywords.filter((k) => k !== value); break;
    case 'term': need.terms = need.terms.filter((k) => k !== value); break;
    case 'priceLean': need.priceLean = null; break;
    case 'gender': need.gender = null; need.genderFromProfile = false; break;
    default: break;
  }
  return need;
}

const inr = (n: number) => `₹${n.toLocaleString('en-IN')}`;

export function describeNeed(need: ShoppingNeed): Array<{ key: string; label: string }> {
  const chips: Array<{ key: string; label: string }> = [];
  for (const c of need.categories) chips.push({ key: `category:${c}`, label: GROUPS[c].label });
  if (need.occasion) chips.push({ key: `occasion:${need.occasion}`, label: OCCASIONS[need.occasion].label });
  if (need.budgetMin !== null && need.budgetMax !== null) chips.push({ key: 'budget', label: `${inr(need.budgetMin)}–${inr(need.budgetMax)}` });
  else if (need.budgetMax !== null) chips.push({ key: 'budget', label: `Under ${inr(need.budgetMax)}` });
  else if (need.budgetMin !== null) chips.push({ key: 'budget', label: `Above ${inr(need.budgetMin)}` });
  for (const s of need.sizes) chips.push({ key: `size:${s}`, label: `Size ${s}${need.sizeFromProfile ? ' (your fit profile)' : ''}` });
  for (const c of need.colors) chips.push({ key: `color:${c}`, label: COLORS[c].label });
  for (const k of need.keywords) chips.push({ key: `keyword:${k}`, label: KEYWORDS[k].label });
  for (const c of need.avoidColors) chips.push({ key: `avoidColor:${c}`, label: `No ${COLORS[c].label.toLowerCase()}` });
  for (const g of need.avoidCategories) chips.push({ key: `avoidCategory:${g}`, label: `No ${GROUPS[g].label.toLowerCase()}` });
  if (need.gender) chips.push({ key: 'gender', label: `${need.gender === 'men' ? 'Menswear' : 'Womenswear'}${need.genderFromProfile ? ' (your profile)' : ''}` });
  if (need.priceLean) chips.push({ key: 'priceLean', label: need.priceLean === 'low' ? 'Best value' : 'Premium' });
  for (const t of need.terms.slice(-3)) chips.push({ key: `term:${t}`, label: `“${t}”` });
  return chips;
}

const hasConstraints = (n: ShoppingNeed) =>
  n.categories.length + n.colors.length + n.keywords.length + n.sizes.length + n.terms.length + n.avoidColors.length + n.avoidCategories.length > 0 ||
  n.occasion !== null || n.budgetMax !== null || n.budgetMin !== null || n.priceLean !== null || n.gender !== null;

// ---------------------------------------------------------------- AI need extraction

const NEED_SCHEMA: JsonSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['categories', 'avoidCategories', 'occasion', 'budgetMin', 'budgetMax', 'colors', 'avoidColors', 'sizes', 'keywords', 'terms', 'priceLean', 'gender'],
  properties: {
    categories: { type: 'array', items: { type: 'string', enum: GROUP_IDS } },
    avoidCategories: { type: 'array', items: { type: 'string', enum: GROUP_IDS } },
    occasion: { type: ['string', 'null'], enum: [...OCCASION_IDS, null] },
    budgetMin: { type: ['integer', 'null'] },
    budgetMax: { type: ['integer', 'null'] },
    colors: { type: 'array', items: { type: 'string', enum: COLOR_IDS } },
    avoidColors: { type: 'array', items: { type: 'string', enum: COLOR_IDS } },
    sizes: { type: 'array', items: { type: 'string' } },
    keywords: { type: 'array', items: { type: 'string', enum: KEYWORD_IDS } },
    terms: { type: 'array', items: { type: 'string' } },
    priceLean: { type: ['string', 'null'], enum: ['low', 'high', null] },
    gender: { type: ['string', 'null'], enum: ['men', 'women', null] },
  },
};

async function extractNeedWithModel(prev: ShoppingNeed, ruleGuess: ShoppingNeed, message: string, history: string[]): Promise<ShoppingNeed> {
  const system = [
    'You turn a fashion shopper\'s words into search constraints for an Indian fashion catalogue (prices in INR).',
    'Update the previous constraints with the new message: keep what still applies, replace what the shopper changed, drop what they withdrew.',
    'Only set a constraint the shopper actually stated or clearly implied. Do not guess a budget, size or colour.',
    '"5k" means 5000 and "1.5 lakh" means 150000. "Under X" sets budgetMax only.',
    `Categories: ${GROUP_IDS.join(', ')}. Occasions: ${OCCASION_IDS.join(', ')}. Colours: ${COLOR_IDS.join(', ')}. Qualities (keywords): ${KEYWORD_IDS.join(', ')}.`,
    'Sizes use the catalogue format: XS, S, M, L, XL, XXL; waist numbers like 30; shoes like "UK 7".',
    'terms: up to 5 specific product words not covered above (e.g. "trench", "jhumka"), lowercase.',
    'priceLean is "low" when they want value or cheap, "high" when they want premium; otherwise null.',
    'gender is "men" or "women" only when the shopper says who it is for (e.g. "for my husband", "for her"); otherwise keep the previous value.',
  ].join('\n');
  const strip = ({ asked, lastQuestion, turns, sizeFromProfile, genderFromProfile, ...rest }: ShoppingNeed) => rest;
  const prompt = JSON.stringify({
    previousConstraints: strip(prev),
    recentConversation: history.slice(-6),
    newMessage: message,
    keywordParserGuess: strip(ruleGuess),
  });
  const raw = await generateJson({ system, prompt, schema: NEED_SCHEMA, schemaName: 'shopping_need', temperature: 0.1, maxTokens: 800 });
  const merged = sanitizeNeed({ ...raw, asked: ruleGuess.asked, lastQuestion: prev.lastQuestion, turns: prev.turns });
  // Sizes from the fit profile stay flagged unless the model changed them.
  merged.sizeFromProfile = prev.sizeFromProfile && JSON.stringify(merged.sizes) === JSON.stringify(prev.sizes);
  merged.genderFromProfile = prev.genderFromProfile && merged.gender === prev.gender;
  return merged;
}

// ---------------------------------------------------------------- catalogue + scoring

interface CatalogRow {
  id: number;
  name: string;
  description: string;
  category: string;
  priceInr: number;
  discountPct: number;
  imageUrl: string;
  merchantUrl: string;
  colors: string[];
  sizes: string[];
  inStock: boolean;
  clicksCount: number;
  brandName: string;
  brandVerified: boolean;
}

interface Enriched extends CatalogRow {
  group: GroupId | null;
  gender: Gender | null;
  colorIds: ColorId[];
  finalPriceInr: number;
  text: string;
  rating: number | null;
  reviewCount: number;
}

export function finalPrice(priceInr: number, discountPct: number): number {
  return Math.round((priceInr * (100 - Math.min(Math.max(discountPct, 0), 90))) / 100);
}

function groupOf(category: string, name: string): GroupId | null {
  const cat = category.toLowerCase();
  const byCat = GROUP_IDS.find((g) => GROUPS[g].words.some((w) => hasWord(cat, w)));
  const nm = name.toLowerCase().replace(/t-shirts?/g, 'tee');
  const byName = GROUP_IDS.find((g) => GROUPS[g].words.some((w) => hasWord(nm, w))) ?? null;
  // Broad standard categories ("Tops", "Bottoms") defer to a more specific product word in the name ("Linen Shirt").
  if (byCat && byName && byName !== byCat && /^(tops|bottoms|apparel|clothing)$/.test(cat.trim())) return byName;
  return byCat ?? byName;
}

function colorIdsOf(colors: string[]): ColorId[] {
  const text = colors.join(' | ').toLowerCase();
  return COLOR_IDS.filter((c) => COLORS[c].words.some((w) => hasWord(text, w)));
}

type SizeFit = 'fits' | 'missing' | 'not-applicable' | 'unknown';

function sizeFit(productSizes: string[], wanted: string[]): SizeFit {
  if (!wanted.length) return 'not-applicable';
  if (!productSizes.length || productSizes.some((s) => ONE_SIZE.test(s.trim()))) return 'not-applicable';
  const norm = productSizes.map((s) => normalizeSize(s) ?? s.toUpperCase());
  if (wanted.some((w) => norm.includes(w))) return 'fits';
  const system = (s: string) => (s.startsWith('UK') ? 'shoe' : /^\d+$/.test(s) ? 'waist' : 'letter');
  const productSystems = new Set(norm.map(system));
  // The shopper gave a size in a different system (e.g. "M" for shoes): we cannot judge.
  return wanted.some((w) => productSystems.has(system(w))) ? 'missing' : 'unknown';
}

interface Scored {
  p: Enriched;
  score: number;
  matched: string[];
  tradeoffs: string[];
}

function scoreProduct(p: Enriched, need: ShoppingNeed, maxPrice: number, stretchBudget: boolean, ignoreSize: boolean): Scored {
  let score = 45;
  const matched: string[] = [];
  const tradeoffs: string[] = [];

  if (need.categories.length && p.group && need.categories.includes(p.group)) matched.push(GROUPS[p.group].label);

  if (need.occasion) {
    const occ = OCCASIONS[need.occasion];
    const direct = occ.match.some((w) => p.text.includes(w));
    const byGroup = p.group !== null && occ.groups.includes(p.group);
    if (direct) { score += 18; matched.push(`Suits ${occ.label.toLowerCase()}`); }
    else if (byGroup) { score += 8; matched.push(`Works for ${occ.label.toLowerCase()}`); }
    else { score -= 10; tradeoffs.push(`Not made specifically for ${occ.label.toLowerCase()}`); }
  }

  if (need.budgetMax !== null || need.budgetMin !== null) {
    if (need.budgetMax !== null && p.finalPriceInr > need.budgetMax) {
      if (stretchBudget) { score -= 12; tradeoffs.push(`${inr(p.finalPriceInr - need.budgetMax)} over your budget`); }
    } else {
      matched.push(p.discountPct > 0 ? `In budget at ${inr(p.finalPriceInr)} (${p.discountPct}% off)` : `In budget at ${inr(p.finalPriceInr)}`);
    }
  } else if (p.discountPct > 0) {
    matched.push(`${p.discountPct}% off`);
  }
  if (need.priceLean === 'low') score += Math.round((1 - p.finalPriceInr / Math.max(maxPrice, 1)) * 12);
  if (need.priceLean === 'high') score += Math.round((p.finalPriceInr / Math.max(maxPrice, 1)) * 8);

  const sf = sizeFit(p.sizes, need.sizes);
  if (sf === 'fits') { score += 4; matched.push(`Available in ${need.sizes.filter((s) => p.sizes.map((x) => normalizeSize(x) ?? x.toUpperCase()).includes(s)).join(', ')}`); }
  else if (sf === 'missing' && ignoreSize) { score -= 14; tradeoffs.push(`Not in size ${need.sizes.join('/')}`); }
  else if (sf === 'unknown') { score -= 2; tradeoffs.push(`Check sizing: comes in ${p.sizes.slice(0, 4).join(', ')}`); }

  if (need.colors.length) {
    const hit = need.colors.filter((c) => p.colorIds.includes(c));
    if (hit.length) { score += 14; matched.push(`Comes in ${p.colors.filter((c) => colorIdsOf([c]).some((id) => hit.includes(id))).join(', ') || COLORS[hit[0]].label}`); }
    else { score -= 12; tradeoffs.push(`Colours: ${p.colors.join(', ')}`); }
  }

  let kwBonus = 0;
  for (const k of need.keywords) {
    if (KEYWORDS[k].words.some((w) => p.text.includes(w))) { kwBonus += 8; matched.push(KEYWORDS[k].label); }
    else { score -= 4; tradeoffs.push(`Not described as ${KEYWORDS[k].label.toLowerCase()}`); }
  }
  score += Math.min(kwBonus, 24);

  let termBonus = 0;
  for (const term of need.terms) if (p.text.includes(term)) termBonus += 6;
  score += Math.min(termBonus, 18);

  if (p.rating !== null && p.reviewCount > 0) {
    score += Math.round((p.rating - 3) * 3);
    if (p.rating >= 4) matched.push(`Rated ${p.rating.toFixed(1)}★ (${p.reviewCount})`);
  }
  score += Math.min(6, Math.round(p.clicksCount / 80));
  score += Math.min(3, Math.round(p.discountPct / 10));

  return { p, score: Math.max(1, Math.min(99, score)), matched, tradeoffs };
}

async function loadCatalog(): Promise<Enriched[]> {
  const rows = await db
    .select({
      id: products.id, name: products.name, description: products.description, category: products.category,
      priceInr: products.priceInr, discountPct: products.discountPct, imageUrl: products.imageUrl, merchantUrl: products.merchantUrl,
      colors: products.colors, sizes: products.sizes, inStock: products.inStock, clicksCount: products.clicksCount,
      brandName: brands.name, brandVerified: brands.isVerified, tags: products.tags, attributes: products.attributes,
    })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .limit(2000);
  const ids = rows.map((r) => r.id);
  const ratings = ids.length
    ? await db
        .select({ productId: productReviews.productId, avgRating: avg(productReviews.rating), n: count() })
        .from(productReviews)
        .where(inArray(productReviews.productId, ids))
        .groupBy(productReviews.productId)
    : [];
  const rMap = new Map(ratings.map((r) => [r.productId, { rating: Number(r.avgRating), n: Number(r.n) }]));
  return rows.map(({ tags, attributes, ...r }) => {
    // Tags and attributes from the Listing Assistant make products findable by fabric, occasion and style.
    const attrText = Object.values(attributes ?? {}).flat().join(' ');
    const extra = `${(tags ?? []).join(' ')} ${attrText}`;
    const attrGender = typeof attributes?.gender === 'string' ? attributes.gender.toLowerCase() : '';
    return {
    ...r,
    colors: Array.isArray(r.colors) ? r.colors : [],
    sizes: Array.isArray(r.sizes) ? r.sizes : [],
    group: groupOf(r.category, r.name),
    gender:
      attrGender === 'women' || attrGender === 'men'
        ? (attrGender as Gender)
        : attrGender === 'unisex'
          ? null
          : productGender(`${r.name} ${r.category} ${r.description}`.toLowerCase(), groupOf(r.category, r.name)),
    colorIds: colorIdsOf(Array.isArray(r.colors) ? r.colors : []),
    finalPriceInr: finalPrice(r.priceInr, r.discountPct),
    text: `${r.name} ${r.category} ${r.description} ${(r.colors ?? []).join(' ')} ${extra}`.toLowerCase(),
    rating: rMap.get(r.id)?.rating ?? null,
    reviewCount: rMap.get(r.id)?.n ?? 0,
    };
  });
}

interface FilterResult {
  candidates: Enriched[];
  steps: Array<{ label: string; remaining: number }>;
  relaxed: string[];
  stretchBudget: boolean;
  ignoreSize: boolean;
  lowestFirst: boolean;
}

/**
 * Occasion, qualities and colour narrow the list only when something still matches; otherwise the
 * closest items stay and the shopper is told.
 */
function applySoftFilters(list: Enriched[], need: ShoppingNeed, steps: Array<{ label: string; remaining: number }>, relaxed: string[]): Enriched[] {
  let cur = list;
  if (!cur.length) return cur;
  if (need.keywords.length) {
    const next = cur.filter((p) => need.keywords.some((k) => KEYWORDS[k].words.some((w) => p.text.includes(w))));
    const label = need.keywords.map((k) => KEYWORDS[k].label.toLowerCase()).join(' or ');
    if (next.length) {
      cur = next;
      steps.push({ label, remaining: cur.length });
    } else {
      relaxed.push(`None of these are described as ${label}.`);
    }
  }
  if (need.occasion) {
    const occ = OCCASIONS[need.occasion];
    const direct = cur.filter((p) => occ.match.some((w) => p.text.includes(w)));
    const loose = cur.filter((p) => direct.includes(p) || (p.group !== null && occ.groups.includes(p.group)));
    const next = direct.length >= 2 ? direct : loose.length ? loose : direct;
    if (next.length) {
      cur = next;
      steps.push({ label: `suits ${occ.label.toLowerCase()}`, remaining: cur.length });
    } else {
      relaxed.push(`Nothing here is made for ${occ.label.toLowerCase()}, so these are the closest matches.`);
    }
  }
  if (need.colors.length) {
    const next = cur.filter((p) => p.colorIds.some((c) => need.colors.includes(c)));
    const label = need.colors.map((c) => COLORS[c].label.toLowerCase()).join(' or ');
    if (next.length) {
      cur = next;
      steps.push({ label, remaining: cur.length });
    } else {
      relaxed.push(`Nothing matching comes in ${label}; showing other colours.`);
    }
  }
  return cur;
}

function applyFilters(all: Enriched[], need: ShoppingNeed): FilterResult {
  const run = (stretchBudget: boolean, ignoreSize: boolean, ignoreCategory: boolean, ignoreBudget = false) => {
    const steps: Array<{ label: string; remaining: number }> = [];
    let list = all.filter((p) => p.inStock);
    steps.push({ label: 'in stock', remaining: list.length });
    if (!ignoreCategory && (need.categories.length || need.avoidCategories.length)) {
      list = list.filter((p) => (!need.categories.length || (p.group !== null && need.categories.includes(p.group))) && !(p.group && need.avoidCategories.includes(p.group)));
      steps.push({ label: need.categories.length ? need.categories.map((c) => GROUPS[c].label.toLowerCase()).join(' or ') : 'category', remaining: list.length });
    }
    if (need.gender) {
      list = list.filter((p) => p.gender === null || p.gender === need.gender);
      steps.push({ label: need.gender === 'men' ? 'menswear' : 'womenswear', remaining: list.length });
    }
    if (!ignoreBudget && (need.budgetMax !== null || need.budgetMin !== null)) {
      const maxAllowed = need.budgetMax === null ? Infinity : stretchBudget ? Math.round(need.budgetMax * 1.2) : need.budgetMax;
      list = list.filter((p) => p.finalPriceInr <= maxAllowed && (need.budgetMin === null || p.finalPriceInr >= need.budgetMin));
      steps.push({ label: 'budget', remaining: list.length });
    }
    if (need.sizes.length && !ignoreSize) {
      list = list.filter((p) => sizeFit(p.sizes, need.sizes) !== 'missing');
      steps.push({ label: `size ${need.sizes.join('/')}`, remaining: list.length });
    }
    if (need.avoidColors.length) {
      list = list.filter((p) => !p.colorIds.length || !p.colorIds.every((c) => need.avoidColors.includes(c)));
      steps.push({ label: 'colours to avoid', remaining: list.length });
    }
    return { list, steps };
  };

  const relaxed: string[] = [];
  let stretchBudget = false;
  let ignoreSize = false;
  let r = run(false, false, false);
  if (!r.list.length && need.budgetMax !== null) {
    stretchBudget = true;
    r = run(true, false, false);
    if (r.list.length) relaxed.push(`Nothing fit under ${inr(need.budgetMax)}, so I allowed up to 20% over.`);
  }
  if (!r.list.length && need.sizes.length) {
    ignoreSize = true;
    r = run(stretchBudget, true, false);
    if (r.list.length) relaxed.push(`Nothing matching was in size ${need.sizes.join('/')}, so I'm showing the closest options in other sizes.`);
  }
  if (!r.list.length && need.budgetMax !== null) {
    // Still nothing: show the most affordable options in what they asked for, and say so.
    const noBudget = run(false, ignoreSize, false, true);
    if (noBudget.list.length) {
      const cheapest = Math.min(...noBudget.list.map((p) => p.finalPriceInr));
      relaxed.push(`Nothing matching is under ${inr(need.budgetMax)}. The most affordable match is ${inr(cheapest)}, so here are the lowest-priced options.`);
      return { candidates: noBudget.list, steps: noBudget.steps, relaxed, stretchBudget: true, ignoreSize, lowestFirst: true };
    }
  }
  return { candidates: r.list, steps: r.steps, relaxed, stretchBudget, ignoreSize, lowestFirst: false };
}

// ---------------------------------------------------------------- narrowing questions

const niceRound = (n: number) => (n >= 10000 ? Math.round(n / 5000) * 5000 : n >= 2000 ? Math.round(n / 1000) * 1000 : Math.round(n / 500) * 500) || 500;

export interface FollowUp {
  field: Field;
  question: string;
  options: string[];
}

function chooseFollowUp(need: ShoppingNeed, candidates: Enriched[]): FollowUp | null {
  if (candidates.length <= 3) return null;
  const open = (f: Field) => !need.asked.includes(f);

  if (open('gender') && !need.gender && candidates.some((p) => p.gender === 'men') && candidates.some((p) => p.gender === 'women')) {
    return { field: 'gender', question: 'Who is it for?', options: ['Womenswear', 'Menswear', 'Either'] };
  }

  const groups = new Map<GroupId, number>();
  for (const p of candidates) if (p.group) groups.set(p.group, (groups.get(p.group) ?? 0) + 1);
  if (open('category') && !need.categories.length && groups.size > 2) {
    const top = [...groups.entries()].filter(([g]) => !need.avoidCategories.includes(g)).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([g]) => GROUPS[g].label);
    return { field: 'category', question: 'What kind of piece are you after?', options: [...top, 'Show me everything'] };
  }

  if (open('occasion') && !need.occasion && candidates.length > 5) {
    const counts = OCCASION_IDS.map((o) => [o, candidates.filter((p) => OCCASIONS[o].match.some((w) => p.text.includes(w))).length] as const)
      .filter(([, n]) => n > 0 && n < candidates.length)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5);
    if (counts.length >= 2) return { field: 'occasion', question: 'Where will you wear it?', options: [...counts.map(([o]) => OCCASIONS[o].label), 'No particular occasion'] };
  }

  const prices = candidates.map((p) => p.finalPriceInr).sort((a, b) => a - b);
  if (open('budget') && need.budgetMax === null && need.budgetMin === null && prices[prices.length - 1] / Math.max(prices[0], 1) > 1.8) {
    const lo = niceRound(prices[Math.floor(prices.length / 3)]);
    const hi = niceRound(prices[Math.floor((prices.length * 2) / 3)]);
    const opts = lo < hi ? [`Under ${inr(lo)}`, `${inr(lo)}–${inr(hi)}`, `Above ${inr(hi)}`] : [`Under ${inr(lo)}`, `Above ${inr(lo)}`];
    return { field: 'budget', question: "What's your budget?", options: [...opts, 'Any budget'] };
  }

  const sized = candidates.filter((p) => p.sizes.length && !p.sizes.some((s) => ONE_SIZE.test(s)));
  if (open('size') && !need.sizes.length && sized.length >= 3) {
    const shoes = sized.every((p) => p.sizes.every((s) => /^uk/i.test(s)));
    const opts = shoes ? ['UK 5', 'UK 6', 'UK 7', 'UK 8', 'UK 9'] : ['Size XS', 'Size S', 'Size M', 'Size L', 'Size XL'];
    return { field: 'size', question: shoes ? 'What is your shoe size?' : 'What size do you usually wear?', options: [...opts, 'Any size'] };
  }

  if (open('color') && !need.colors.length && candidates.length > 4) {
    const counts = new Map<ColorId, number>();
    for (const p of candidates) for (const c of p.colorIds) if (!need.avoidColors.includes(c)) counts.set(c, (counts.get(c) ?? 0) + 1);
    if (counts.size > 3) {
      const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([c]) => COLORS[c].label.split(' /')[0]);
      return { field: 'color', question: 'Any colour you prefer?', options: [...top, 'Any colour'] };
    }
  }
  return null;
}

// ---------------------------------------------------------------- AI re-ranking

const RERANK_SCHEMA: JsonSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['reply', 'picks'],
  properties: {
    reply: { type: 'string' },
    picks: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['id', 'reason'],
        properties: { id: { type: 'integer' }, reason: { type: 'string' } },
      },
    },
  },
};

async function rerankWithModel(message: string, need: ShoppingNeed, shortlist: Scored[], followUp: FollowUp | null, relaxed: string[]) {
  const system = [
    'You are FashionVerse\'s shopping assistant. Your job is to save the shopper research time: pick the few products that truly fit their need, and say why in plain words.',
    'Choose 1 to 4 products ONLY from the shortlist, best first. Never mention a product that is not on the shortlist, never invent prices, sizes or features.',
    'Each reason: one or two short sentences, specific to the shopper\'s need (occasion, budget, size, colour, qualities). Mention an honest trade-off when there is one.',
    'reply: 1 to 3 friendly sentences summarising what you found. If constraints were relaxed, say so honestly. Do not ask a question in the reply; the app asks it separately.',
    'Prices are in Indian rupees; write them like ₹4,990.',
  ].join('\n');
  const prompt = JSON.stringify({
    shopperMessage: message,
    understoodNeed: describeNeed(need).map((c) => c.label),
    relaxedConstraints: relaxed,
    followUpTheAppWillAsk: followUp?.question ?? null,
    shortlist: shortlist.map((s) => ({
      id: s.p.id, name: s.p.name, brand: s.p.brandName, category: s.p.category, finalPriceInr: s.p.finalPriceInr,
      discountPct: s.p.discountPct, colors: s.p.colors, sizes: s.p.sizes, description: s.p.description.slice(0, 240),
      rating: s.p.rating, matched: s.matched, tradeoffs: s.tradeoffs,
    })),
  });
  const raw = await generateJson({ system, prompt, schema: RERANK_SCHEMA, schemaName: 'shopping_picks', temperature: 0.3, maxTokens: 1200 });
  const allowed = new Map(shortlist.map((s) => [s.p.id, s]));
  const seen = new Set<number>();
  const picks: Array<{ scored: Scored; reason: string }> = [];
  for (const item of Array.isArray(raw.picks) ? raw.picks : []) {
    const id = Number((item as { id?: unknown }).id);
    const reason = String((item as { reason?: unknown }).reason ?? '').trim().slice(0, 320);
    const s = allowed.get(id);
    if (!s || seen.has(id) || !reason) continue;
    seen.add(id);
    picks.push({ scored: s, reason });
    if (picks.length === 4) break;
  }
  const reply = typeof raw.reply === 'string' ? raw.reply.trim().slice(0, 600) : '';
  if (!picks.length || !reply) throw new Error('The model returned no usable picks.');
  return { reply, picks };
}

// ---------------------------------------------------------------- output

export interface AssistantPick {
  product: {
    id: number; name: string; brandName: string; brandVerified: boolean; category: string; description: string;
    priceInr: number; discountPct: number; finalPriceInr: number; imageUrl: string; merchantUrl: string;
    colors: string[]; sizes: string[]; rating: number | null; reviewCount: number; inWishlist: boolean;
  };
  matchScore: number;
  reason: string;
  matched: string[];
  tradeoffs: string[];
}

export interface AssistantResult {
  reply: string;
  need: ShoppingNeed;
  understood: Array<{ key: string; label: string }>;
  funnel: { total: number; steps: Array<{ label: string; remaining: number }>; shortlisted: number };
  picks: AssistantPick[];
  more: AssistantPick[];
  relaxed: string[];
  followUp: FollowUp | null;
  source: 'ai' | 'rules';
}

function ruleReason(s: Scored): string {
  // The card lists what matched as a checklist, so the reason is just what the piece is.
  return s.p.description.split(/(?<=\.)\s/).slice(0, 2).join(' ');
}

function toPick(s: Scored, reason: string, wish: Set<number>): AssistantPick {
  const p = s.p;
  return {
    product: {
      id: p.id, name: p.name, brandName: p.brandName, brandVerified: p.brandVerified, category: p.category, description: p.description,
      priceInr: p.priceInr, discountPct: p.discountPct, finalPriceInr: p.finalPriceInr, imageUrl: p.imageUrl, merchantUrl: p.merchantUrl,
      colors: p.colors, sizes: p.sizes, rating: p.rating === null ? null : Math.round(p.rating * 10) / 10, reviewCount: p.reviewCount,
      inWishlist: wish.has(p.id),
    },
    matchScore: s.score,
    reason,
    matched: s.matched,
    tradeoffs: s.tradeoffs,
  };
}

function summarize(need: ShoppingNeed, total: number, found: number, shown: number, relaxed: boolean): string {
  if (relaxed && found) return `I checked ${total} products. Nothing matched every part of your brief, so here ${shown === 1 ? 'is the closest option' : `are the ${shown} closest options`}.`;
  const brief = describeNeed(need)
    .filter((c) => !c.key.startsWith('term:'))
    .map((c) => (c.key.startsWith('size:') ? c.label.replace(/^Size/, 'size') : c.label.toLowerCase()));
  if (!found) return `I checked all ${total} products but nothing fits ${brief.length ? brief.join(', ') : 'that'} yet. Try removing one of the filters above.`;
  if (!hasConstraints(need)) return `Here are ${shown} popular picks to start. Tell me what you need (the occasion, your budget or your size) and I'll narrow it down.`;
  const what = brief.length ? ` for ${brief.join(', ')}` : '';
  if (found === 1) return `I checked ${total} products${what}. One matches. Here it is.`;
  return found <= shown
    ? `I checked ${total} products${what}. ${found} match, best first.`
    : `I checked ${total} products${what}. ${found} match, and these ${shown} are the best.`;
}

/** Signed-in shoppers who never gave a size get the one from their fit profile. */
async function applyProfileDefaults(need: ShoppingNeed, userId: number | null): Promise<ShoppingNeed> {
  if (!userId) return need;
  let out = need;
  if (!need.sizes.length && !need.asked.includes('size')) {
    const [fp] = await db.select({ top: fitProfiles.usualTopSize }).from(fitProfiles).where(eq(fitProfiles.userId, userId)).limit(1);
    const size = fp?.top ? normalizeSize(fp.top) : null;
    if (size) out = { ...out, sizes: [size], sizeFromProfile: true };
  }
  if (!need.gender && !need.turns) {
    // Only on the first turn, so removing the chip sticks.
    const [u] = await db.select({ g: users.genderPreference }).from(users).where(eq(users.id, userId)).limit(1);
    const g = (u?.g ?? '').toLowerCase();
    const gender: Gender | null = /women|female/.test(g) ? 'women' : /\bmen|male|menswear/.test(g) ? 'men' : null;
    if (gender) out = { ...out, gender, genderFromProfile: true };
  }
  return out;
}

export async function runShoppingAssistant(input: {
  message: string;
  need: unknown;
  remove?: string;
  history: string[];
  userId: number | null;
}): Promise<AssistantResult> {
  const prev = sanitizeNeed(input.need);
  const message = input.message.trim().slice(0, MAX_MESSAGE_LENGTH);

  let need = input.remove ? removeConstraint(prev, input.remove) : prev;
  let source: 'ai' | 'rules' = 'rules';
  if (message) {
    const ruleNeed = applyMessageRules(need, message);
    need = ruleNeed;
    if (!RESET_RE.test(message) && !SKIP_ANSWER.test(message.toLowerCase())) {
      try {
        need = await extractNeedWithModel(prev, ruleNeed, message, input.history);
        source = 'ai';
      } catch {
        need = ruleNeed;
      }
    }
  }
  need = await applyProfileDefaults(need, input.userId);

  const all = await loadCatalog();
  // Free-text words only count when some product actually mentions them.
  need.terms = need.terms.filter((t) => all.some((p) => p.text.includes(t)));
  const filtered = applyFilters(all, need);
  const steps = [...filtered.steps];
  const relaxed = [...filtered.relaxed];
  const narrowed = applySoftFilters(filtered.candidates, need, steps, relaxed);
  const maxPrice = Math.max(1, ...filtered.candidates.map((p) => p.finalPriceInr));
  const rank = (list: Enriched[]) =>
    list
      .map((p) => scoreProduct(p, need, maxPrice, filtered.stretchBudget, filtered.ignoreSize))
      .sort((a, b) => (filtered.lowestFirst ? a.p.finalPriceInr - b.p.finalPriceInr : 0) || b.score - a.score || a.p.finalPriceInr - b.p.finalPriceInr);
  const scored = rank(narrowed);
  const narrowedIds = new Set(narrowed.map((p) => p.id));
  const backups = rank(filtered.candidates.filter((p) => !narrowedIds.has(p.id)));

  const followUp = chooseFollowUp(need, narrowed);
  need.lastQuestion = followUp?.field ?? null;
  if (followUp) need.asked = uniq([...need.asked, followUp.field]);
  need.turns = Math.min(need.turns + (message || input.remove ? 1 : 0), 100);

  const shortlist = scored.slice(0, 12);
  let reply = summarize(need, all.length, scored.length, Math.min(3, scored.length), relaxed.length > 0);
  let ranked: Array<{ scored: Scored; reason: string }> = shortlist.slice(0, 3).map((s) => ({ scored: s, reason: ruleReason(s) }));

  if (source === 'ai' && shortlist.length && hasConstraints(need)) {
    try {
      const ai = await rerankWithModel(message, need, shortlist, followUp, relaxed);
      reply = ai.reply;
      ranked = ai.picks;
    } catch {
      source = 'rules';
    }
  } else {
    source = 'rules';
  }

  const pickedIds = new Set(ranked.map((r) => r.scored.p.id));
  const moreScored = [...scored, ...backups].filter((s) => !pickedIds.has(s.p.id)).slice(0, 6);

  let wish = new Set<number>();
  const allIds = [...pickedIds, ...moreScored.map((s) => s.p.id)];
  if (input.userId && allIds.length) {
    const rows = await db.select({ productId: wishlists.productId }).from(wishlists)
      .where(and(eq(wishlists.userId, input.userId), inArray(wishlists.productId, allIds)));
    wish = new Set(rows.map((r) => r.productId));
  }

  return {
    reply,
    need,
    understood: describeNeed(need),
    funnel: { total: all.length, steps, shortlisted: scored.length },
    picks: ranked.map((r) => toPick(r.scored, r.reason, wish)),
    more: moreScored.map((s) => toPick(s, ruleReason(s), wish)),
    relaxed,
    followUp,
    source,
  };
}
