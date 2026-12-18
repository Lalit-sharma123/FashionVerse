/**
 * Fashion-first social rules shared by the API and the UI.
 * Every social surface (posts, reactions, comments, stories, messages, profiles)
 * reads its vocabulary from here so the whole network stays about style.
 */

export const LOOK_TYPES = [
  { id: 'ootd', label: 'OOTD', emoji: '📸', hint: 'What you wore today' },
  { id: 'fit_check', label: 'Fit check', emoji: '🪞', hint: 'Ask for honest feedback' },
  { id: 'style_tip', label: 'Style tip', emoji: '💡', hint: 'Teach a trick or styling rule' },
  { id: 'haul', label: 'Haul', emoji: '🛍️', hint: 'New pieces you picked up' },
  { id: 'grwm', label: 'Get ready with me', emoji: '✨', hint: 'Build the look step by step' },
  { id: 'thrift_find', label: 'Thrift find', emoji: '♻️', hint: 'Pre-loved, vintage or upcycled' },
] as const;
export type LookType = (typeof LOOK_TYPES)[number]['id'];

export const STYLE_CATEGORIES = [
  'Streetwear',
  'Minimalist',
  'Ethnic Couture',
  'Tailoring',
  'Sustainable',
  'Vintage',
  'Athleisure',
  'Y2K',
  'Workwear',
  'Indo-Western',
  'Bridal',
] as const;

export const OCCASIONS = [
  'Everyday',
  'Work',
  'Date night',
  'Wedding',
  'Festive',
  'Party',
  'Travel',
  'Brunch',
  'Gym',
  'College',
] as const;

/** Reactions are fashion verdicts, not generic emoji. */
export const FASHION_REACTIONS = [
  { emoji: '🔥', label: 'Fire fit' },
  { emoji: '👗', label: 'Would wear' },
  { emoji: '🛍️', label: 'Need this' },
  { emoji: '💡', label: 'Inspo' },
] as const;
export type FashionReaction = (typeof FASHION_REACTIONS)[number]['emoji'];

/** Older reactions stored before the fashion set, mapped to their closest meaning. */
const LEGACY_REACTIONS: Record<string, FashionReaction> = { '✨': '💡', '💜': '👗', '👏': '🔥' };

export function normalizeReaction(emoji: string): FashionReaction | null {
  const known = FASHION_REACTIONS.find((r) => r.emoji === emoji);
  if (known) return known.emoji;
  return LEGACY_REACTIONS[emoji] ?? null;
}

export function summarizeReactions(emojis: string[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const e of emojis) {
    const r = normalizeReaction(e);
    if (r) out[r] = (out[r] || 0) + 1;
  }
  return out;
}

export const STORY_KINDS = [
  { id: 'ootd', label: 'OOTD' },
  { id: 'fit_check', label: 'Fit check' },
  { id: 'new_in', label: 'New in' },
  { id: 'style_tip', label: 'Style tip' },
  { id: 'behind_seams', label: 'Behind the seams' },
] as const;
export type StoryKind = (typeof STORY_KINDS)[number]['id'];

export const COMMENT_PROMPTS = [
  "Where's this from?",
  'What size are you wearing?',
  'Fit check passed 🔥',
  'How would you style it for work?',
] as const;

export const MESSAGE_QUICK_REPLIES = [
  'Where did you get this?',
  'What size do you wear?',
  'Would this work for a wedding?',
  'Love this fit 🔥',
] as const;

export interface WornPiece {
  name: string;
  brand: string;
  category: string;
  color: string;
  productId?: number;
}

const text = (v: unknown, max: number) => (typeof v === 'string' ? v.trim().slice(0, max) : '');

export function isLookType(v: unknown): v is LookType {
  return LOOK_TYPES.some((t) => t.id === v);
}

export function isStoryKind(v: unknown): v is StoryKind {
  return STORY_KINDS.some((k) => k.id === v);
}

/** Accept a known style category (case-insensitive), returning its canonical spelling. */
export function canonicalCategory(v: unknown): string | null {
  if (typeof v !== 'string') return null;
  const hit = STYLE_CATEGORIES.find((c) => c.toLowerCase() === v.trim().toLowerCase());
  return hit ?? null;
}

export function sanitizeOccasion(v: unknown): string {
  const s = text(v, 40);
  const known = OCCASIONS.find((o) => o.toLowerCase() === s.toLowerCase());
  return known ?? s;
}

export function sanitizeWornPieces(v: unknown): WornPiece[] {
  if (!Array.isArray(v)) return [];
  const out: WornPiece[] = [];
  for (const raw of v.slice(0, 8)) {
    if (!raw || typeof raw !== 'object') continue;
    const r = raw as Record<string, unknown>;
    const name = text(r.name, 80);
    if (!name) continue;
    const piece: WornPiece = {
      name,
      brand: text(r.brand, 60),
      category: text(r.category, 40),
      color: text(r.color, 30),
    };
    const pid = Number(r.productId);
    if (Number.isInteger(pid) && pid > 0) piece.productId = pid;
    out.push(piece);
  }
  return out;
}

const FASHION_WORDS = [
  'outfit', 'ootd', 'fit', 'look', 'style', 'styled', 'styling', 'wear', 'wearing', 'wore', 'worn',
  'dress', 'saree', 'sari', 'lehenga', 'kurta', 'kurti', 'sherwani', 'dupatta', 'anarkali', 'salwar',
  'shirt', 'tee', 't-shirt', 'top', 'blouse', 'jeans', 'denim', 'trousers', 'pants', 'skirt', 'shorts',
  'jacket', 'blazer', 'coat', 'suit', 'hoodie', 'sweater', 'cardigan', 'knit', 'sneakers', 'shoes',
  'heels', 'boots', 'loafers', 'sandals', 'bag', 'tote', 'clutch', 'jewellery', 'jewelry', 'earrings',
  'necklace', 'watch', 'scarf', 'belt', 'hat', 'cap', 'sunglasses', 'fabric', 'linen', 'silk', 'cotton',
  'wool', 'leather', 'tailored', 'tailoring', 'drape', 'silhouette', 'colour', 'color', 'palette',
  'thrift', 'vintage', 'pre-loved', 'preloved', 'haul', 'grwm', 'capsule', 'wardrobe', 'closet',
  'streetwear', 'minimal', 'minimalist', 'couture', 'ethnic', 'fashion', 'trend', 'aesthetic', 'size',
  'layering', 'layered', 'accessories', 'accessorize', 'monochrome', 'oversized', 'co-ord', 'coord',
];

/**
 * True when a post is clearly about fashion: it names pieces worn, tags a shop product,
 * or its words/hashtags use fashion vocabulary. Used to keep the feed on-topic.
 */
export function isFashionRelated(input: {
  title?: string;
  caption?: string;
  hashtags?: string[];
  wornPieces?: WornPiece[];
  taggedProductIds?: number[];
  taggedBrandNames?: string[];
}): boolean {
  if ((input.wornPieces?.length ?? 0) > 0) return true;
  if ((input.taggedProductIds?.length ?? 0) > 0) return true;
  if ((input.taggedBrandNames?.length ?? 0) > 0) return true;
  const blob = [input.title, input.caption, ...(input.hashtags ?? [])].join(' ').toLowerCase();
  const words = new Set(blob.split(/[^a-z0-9-]+/).filter(Boolean));
  return FASHION_WORDS.some((w) => words.has(w) || words.has(w + 's'));
}

/** Hashtags suggested for a look, from its type, category, occasion and pieces. */
export function suggestHashtags(input: {
  lookType?: string;
  category?: string;
  occasion?: string;
  wornPieces?: WornPiece[];
}): string[] {
  const tags = new Set<string>();
  const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '');
  if (input.lookType) tags.add(input.lookType === 'grwm' ? 'grwm' : slug(input.lookType));
  if (input.category) tags.add(slug(input.category));
  if (input.occasion) tags.add(slug(input.occasion) + 'style');
  for (const p of input.wornPieces ?? []) {
    if (p.brand) tags.add(slug(p.brand));
    if (tags.size >= 6) break;
  }
  tags.add('fashionverse');
  return [...tags].filter(Boolean).slice(0, 6);
}

/** Overlap (0–100) between two people's style signals: styles, colours and brands. */
export function styleMatch(
  a: { styles?: string[]; colors?: string[]; brands?: string[] },
  b: { styles?: string[]; colors?: string[]; brands?: string[] },
): number | null {
  const norm = (xs?: string[]) => new Set((xs ?? []).map((x) => x.trim().toLowerCase()).filter(Boolean));
  const parts: Array<[Set<string>, Set<string>, number]> = [
    [norm(a.styles), norm(b.styles), 0.5],
    [norm(a.colors), norm(b.colors), 0.25],
    [norm(a.brands), norm(b.brands), 0.25],
  ];
  let weight = 0;
  let score = 0;
  for (const [x, y, w] of parts) {
    if (!x.size || !y.size) continue;
    const inter = [...x].filter((v) => y.has(v)).length;
    const union = new Set([...x, ...y]).size;
    score += w * (inter / union);
    weight += w;
  }
  if (!weight) return null;
  // Jaccard is harsh on small sets; a gentle curve keeps a shared style or two meaningful.
  return Math.round(Math.sqrt(score / weight) * 100);
}

const NAMED_SWATCHES: Record<string, string> = {
  black: '#111', white: '#fafafa', ivory: '#f6f1e4', cream: '#f3ead6', beige: '#e3d3b5', sand: '#d8c3a0',
  camel: '#c19a6b', tan: '#c8a27a', brown: '#6f4e37', grey: '#9a9a9a', gray: '#9a9a9a', charcoal: '#36454f',
  navy: '#1f2a52', blue: '#2f5fd0', denim: '#3d5a80', sky: '#87ceeb', green: '#2e7d4f', olive: '#708238',
  sage: '#a3b18a', emerald: '#1f7a5a', red: '#c0392b', maroon: '#7b1e2b', wine: '#722f37', pink: '#e89bb5',
  blush: '#f1c6c4', rose: '#d4708a', purple: '#6b3fa0', lilac: '#c8a2c8', lavender: '#b9a7d8', yellow: '#e8c547',
  mustard: '#d1a32c', orange: '#e07b39', rust: '#b7472a', gold: '#c9a227', silver: '#c0c0c0', teal: '#2a8c8c',
};

/** Best-effort colour swatch for a piece's colour name ("Ivory", "navy blue", "#aabbcc"). */
export function colorSwatch(color: string): string {
  const c = color.trim().toLowerCase();
  if (/^#[0-9a-f]{3,8}$/.test(c)) return c;
  const word = c.split(/\s+/).find((w) => NAMED_SWATCHES[w]);
  return word ? NAMED_SWATCHES[word] : '#d6d3d1';
}
