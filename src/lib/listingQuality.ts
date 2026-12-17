/**
 * Listing quality: audit a product listing and suggest improvements with rules.
 *
 * Pure functions (no database, no Node APIs) so the server scores listings and the brand's browser
 * re-scores a draft live while the seller edits the suggestions.
 */

export type AttributeKey = 'fabric' | 'fit' | 'pattern' | 'occasion' | 'gender' | 'neckline' | 'sleeve' | 'length' | 'care';
export type Attributes = Partial<Record<AttributeKey, string | string[]>>;

export interface ChartRow {
  chest?: number;
  waist?: number;
  hip?: number;
  shoulder?: number;
  sleeve?: number;
  inseam?: number;
  length?: number;
}

export interface ListingInput {
  name: string;
  description: string;
  category: string;
  priceInr: number;
  discountPct?: number;
  imageUrl?: string;
  colors: string[];
  sizes: string[];
  tags?: string[];
  attributes?: Attributes;
  brandName?: string;
  /** From the product's fit spec, when the brand saved one. */
  fitSpec?: { fabric?: string; fitType?: string; fabricStretch?: string } | null;
  sizeChart?: Record<string, ChartRow> | null;
}

export type Severity = 'critical' | 'warning' | 'tip';
export type IssueField = 'name' | 'description' | 'category' | 'colors' | 'sizes' | 'tags' | 'attributes' | 'image' | 'sizeChart' | 'price';

export interface ListingIssue {
  code: string;
  severity: Severity;
  field: IssueField;
  message: string;
}

export interface AreaScore {
  score: number;
  max: number;
}

export interface ListingAudit {
  score: number;
  grade: 'Excellent' | 'Good' | 'Needs work' | 'Poor';
  breakdown: { content: AreaScore; attributes: AreaScore; sizing: AreaScore; discovery: AreaScore };
  issues: ListingIssue[];
  garmentType: GarmentKind;
}

export interface ListingSuggestions {
  name: string;
  description: string;
  category: string;
  colors: string[];
  sizes: string[];
  tags: string[];
  attributes: Attributes;
  /** Attribute keys the assistant guessed rather than read from the seller's data: the seller should check them. */
  inferred: AttributeKey[];
}

export const ATTRIBUTE_KEYS: AttributeKey[] = ['fabric', 'fit', 'pattern', 'occasion', 'gender', 'neckline', 'sleeve', 'length', 'care'];
export const ATTRIBUTE_LABELS: Record<AttributeKey, string> = {
  fabric: 'Fabric',
  fit: 'Fit',
  pattern: 'Pattern',
  occasion: 'Occasion',
  gender: 'For',
  neckline: 'Neckline',
  sleeve: 'Sleeve',
  length: 'Length',
  care: 'Care',
};

// ---------------------------------------------------------------------------
// Vocabulary
// ---------------------------------------------------------------------------

export const STANDARD_CATEGORIES = ['Tops', 'Bottoms', 'Dresses', 'Jackets', 'Coats', 'Ethnic Wear', 'Footwear', 'Bags', 'Accessories'] as const;
type GarmentKind = (typeof STANDARD_CATEGORIES)[number] | 'Other';

const CATEGORY_WORDS: Array<[GarmentKind, string[]]> = [
  ['Coats', ['coat', 'trench', 'overcoat', 'parka', 'puffer', 'cape']],
  ['Jackets', ['jacket', 'blazer', 'bomber', 'shacket', 'overshirt', 'gilet', 'bandhgala', 'nehru', 'waistcoat']],
  ['Ethnic Wear', ['saree', 'sari', 'lehenga', 'kurta', 'kurti', 'sherwani', 'anarkali', 'salwar', 'dupatta', 'churidar', 'ethnic', 'kaftan']],
  ['Dresses', ['dress', 'gown', 'jumpsuit', 'playsuit']],
  ['Tops', ['top', 'shirt', 'tee', 'tshirt', 'blouse', 'tank', 'polo', 'sweater', 'knitwear', 'hoodie', 'sweatshirt', 'cardigan', 'camisole', 'corset', 'tunic']],
  ['Bottoms', ['trouser', 'pant', 'jeans', 'jean', 'chinos', 'shorts', 'skirt', 'joggers', 'cargo', 'leggings', 'culottes', 'palazzo']],
  ['Footwear', ['shoe', 'sneaker', 'boot', 'loafer', 'heel', 'sandal', 'mule', 'jutti', 'kolhapuri', 'footwear', 'trainer', 'brogue', 'oxford', 'slipper', 'mojari', 'flats']],
  ['Bags', ['bag', 'tote', 'clutch', 'handbag', 'backpack', 'purse', 'crossbody', 'satchel', 'potli']],
  ['Accessories', ['belt', 'scarf', 'hat', 'cap', 'beanie', 'sunglasses', 'watch', 'jewellery', 'jewelry', 'necklace', 'earring', 'jhumka', 'bangle', 'ring', 'bracelet', 'tie', 'stole', 'accessories', 'accessory']],
];
const CATEGORY_ALIASES: Record<string, GarmentKind> = {
  apparel: 'Other', clothing: 'Other', shirts: 'Tops', 'tshirts': 'Tops', 't-shirts': 'Tops', knitwear: 'Tops', jeans: 'Bottoms',
  trousers: 'Bottoms', skirts: 'Bottoms', shoes: 'Footwear', watches: 'Accessories', sportswear: 'Other', outerwear: 'Jackets',
};
const APPAREL: GarmentKind[] = ['Tops', 'Bottoms', 'Dresses', 'Jackets', 'Coats', 'Ethnic Wear'];

const FABRICS = [
  'cotton', 'linen', 'silk', 'satin', 'wool', 'cashmere', 'denim', 'leather', 'suede', 'velvet', 'chiffon', 'georgette', 'organza',
  'crepe', 'rayon', 'viscose', 'polyester', 'modal', 'khadi', 'chanderi', 'banarasi', 'brocade', 'tweed', 'corduroy', 'gabardine',
  'jersey', 'poplin', 'twill', 'nylon', 'lycra', 'elastane', 'muslin', 'tussar', 'mulmul', 'chambray', 'fleece', 'tulle', 'lace', 'net',
];
const FIT_WORDS: Record<string, string> = {
  slim: 'slim', tailored: 'slim', fitted: 'slim', skinny: 'slim', regular: 'regular', classic: 'regular', straight: 'regular',
  relaxed: 'relaxed', loose: 'relaxed', 'wide-leg': 'relaxed', flowy: 'relaxed', oversized: 'oversized', boxy: 'oversized',
};
const PATTERNS: Record<string, string> = {
  solid: 'solid', plain: 'solid', striped: 'striped', stripe: 'striped', pinstripe: 'striped', checked: 'checked', check: 'checked',
  plaid: 'checked', floral: 'floral', printed: 'printed', print: 'printed', embroidered: 'embroidered', embroidery: 'embroidered',
  sequin: 'sequinned', sequinned: 'sequinned', ikat: 'ikat', bandhani: 'bandhani', paisley: 'paisley', polka: 'polka dot',
  chikankari: 'chikankari', zari: 'zari work', 'block-print': 'block print', 'block print': 'block print', abstract: 'abstract',
};
const OCCASIONS: Record<string, string> = {
  casual: 'casual', everyday: 'casual', weekend: 'casual', office: 'work', work: 'work', workwear: 'work', formal: 'formal',
  party: 'party', cocktail: 'party', evening: 'evening', 'date night': 'date night', date: 'date night', wedding: 'wedding',
  sangeet: 'wedding', mehendi: 'wedding', haldi: 'wedding', reception: 'wedding', festive: 'festive', festival: 'festive',
  diwali: 'festive', eid: 'festive', navratri: 'festive', vacation: 'vacation', resort: 'vacation', beach: 'vacation', travel: 'travel',
  gym: 'sport', sport: 'sport', athleisure: 'sport', lounge: 'lounge',
};
const NECKLINES: Record<string, string> = {
  'v-neck': 'V-neck', 'v neck': 'V-neck', 'round neck': 'round neck', crew: 'round neck', collar: 'collared', collared: 'collared',
  mandarin: 'mandarin collar', 'boat neck': 'boat neck', halter: 'halter', 'square neck': 'square neck', sweetheart: 'sweetheart',
  cowl: 'cowl neck', turtleneck: 'turtleneck', 'off-shoulder': 'off-shoulder',
};
const SLEEVES: Record<string, string> = {
  sleeveless: 'sleeveless', strappy: 'sleeveless', 'spaghetti': 'sleeveless', 'short sleeve': 'short sleeves', 'half sleeve': 'short sleeves',
  'three-quarter': 'three-quarter sleeves', '3/4': 'three-quarter sleeves', 'full sleeve': 'full sleeves', 'long sleeve': 'full sleeves',
  puff: 'puff sleeves', bell: 'bell sleeves',
};
const LENGTHS: Record<string, string> = { cropped: 'cropped', crop: 'cropped', mini: 'mini', midi: 'midi', maxi: 'maxi', 'knee-length': 'knee length', ankle: 'ankle length', 'floor-length': 'floor length' };
const COLOR_WORDS = [
  'black', 'white', 'ivory', 'cream', 'ecru', 'beige', 'sand', 'camel', 'tan', 'khaki', 'stone', 'nude', 'taupe', 'brown', 'chocolate',
  'cognac', 'grey', 'gray', 'slate', 'charcoal', 'silver', 'blue', 'navy', 'indigo', 'cobalt', 'teal', 'turquoise', 'green', 'olive',
  'sage', 'emerald', 'mint', 'red', 'maroon', 'burgundy', 'wine', 'crimson', 'pink', 'blush', 'rose', 'fuchsia', 'magenta', 'coral',
  'purple', 'lilac', 'lavender', 'plum', 'mauve', 'yellow', 'mustard', 'saffron', 'orange', 'rust', 'terracotta', 'peach', 'gold',
  'champagne', 'obsidian', 'travertine', 'ochre', 'copper', 'bronze',
];
const PLACEHOLDER_DESCRIPTIONS = ['editorial garment from verified brand catalog.'];

const PAIRING: Partial<Record<GarmentKind, string>> = {
  Dresses: 'Pair it with block heels or strappy sandals and a small clutch.',
  Tops: 'Tuck it into tailored trousers or wear it loose over jeans.',
  Bottoms: 'Style it with a crisp shirt or a fitted tee and clean sneakers.',
  Jackets: 'Layer it over a plain tee or a knit with straight trousers.',
  Coats: 'Wear it over knitwear and trousers, belted or open.',
  'Ethnic Wear': 'Complete the look with juttis or kolhapuris and statement jhumkas.',
  Footwear: 'Works with straight trousers, denim and dresses alike.',
  Bags: 'Sized for daily essentials: phone, wallet, keys and more.',
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const norm = (s: string) => s.toLowerCase().replace(/\bt[\s-]shirt/g, 'tshirt').replace(/\s+/g, ' ').trim();
const words = (s: string) => norm(s).split(/[^a-z0-9/-]+/).filter(Boolean);
const singular = (w: string) => (w.length > 3 && w.endsWith('es') && /(sh|ch|ss|x)es$/.test(w) ? w.slice(0, -2) : w.length > 3 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w);
const titleCase = (s: string) =>
  s
    .split(' ')
    .map((w, i) => (i > 0 && ['and', 'with', 'in', 'of', 'for', 'the', 'a'].includes(w.toLowerCase()) ? w.toLowerCase() : w.charAt(0).toUpperCase() + w.slice(1)))
    .join(' ');
const asList = (v: string | string[] | undefined): string[] => (Array.isArray(v) ? v : v ? [v] : []).map((x) => String(x).trim()).filter(Boolean);
const first = (v: string | string[] | undefined) => asList(v)[0] ?? '';
const unique = <T,>(xs: T[]) => [...new Set(xs)];

function findPhrases(text: string, dict: Record<string, string>): string[] {
  const t = ` ${norm(text)} `;
  const hits: string[] = [];
  for (const [word, value] of Object.entries(dict)) {
    const re = new RegExp(`[^a-z]${word.replace(/[-/]/g, '[-/ ]?')}s?[^a-z]`);
    if (re.test(t)) hits.push(value);
  }
  return unique(hits);
}

export function garmentKind(category: string, name = ''): GarmentKind {
  const cat = norm(category);
  const direct = STANDARD_CATEGORIES.find((c) => c.toLowerCase() === cat);
  if (direct) return direct;
  if (CATEGORY_ALIASES[cat] && CATEGORY_ALIASES[cat] !== 'Other') return CATEGORY_ALIASES[cat];
  for (const text of [category, name]) {
    const ws = words(text).map(singular);
    for (const [kind, list] of CATEGORY_WORDS) if (ws.some((w) => list.includes(w))) return kind;
  }
  return 'Other';
}

/** The garment kind named in a text, or null (used to spot "category says Bottoms, title says dress"). */
function kindInText(text: string): GarmentKind | null {
  const ws = words(text).map(singular);
  for (const [kind, list] of CATEGORY_WORDS) if (ws.some((w) => list.includes(w))) return kind;
  return null;
}

/** The most specific product word in the name, e.g. "slip dress", "kurta", "trench coat". */
function productNoun(name: string, kind: GarmentKind): string {
  const ws = words(name);
  for (let i = ws.length - 1; i >= 0; i--) {
    const w = singular(ws[i]);
    for (const [, list] of CATEGORY_WORDS) {
      if (list.includes(w)) {
        const prev = ws[i - 1];
        const keepPrev = prev && ['slip', 'shirt', 'trench', 'maxi', 'midi', 'wrap', 'shift', 'cargo', 'denim', 'bomber', 'puffer', 'crossbody', 'tote'].includes(prev);
        return keepPrev ? `${prev} ${ws[i]}` : ws[i];
      }
    }
  }
  if (kind === 'Other') return 'piece';
  return kind === 'Ethnic Wear' ? 'ethnic set' : kind.toLowerCase().replace(/s$/, '');
}

function detectFabric(text: string): string {
  const ws = words(text);
  return FABRICS.find((f) => ws.includes(f)) ?? '';
}

function detectColors(text: string): string[] {
  const ws = words(text);
  return unique(COLOR_WORDS.filter((c) => ws.includes(c)));
}

function sizeRank(size: string): number {
  const order = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', '2XL', 'XXXL', '3XL', '4XL', 'FREE'];
  const i = order.indexOf(size.toUpperCase().replace(/\s+/g, ''));
  if (i >= 0) return i;
  const n = Number.parseFloat(size);
  return Number.isFinite(n) ? 100 + n : 1000;
}

function careFor(fabric: string): string {
  const f = fabric.toLowerCase();
  if (['leather', 'suede'].includes(f)) return 'Specialist leather clean only';
  if (['silk', 'satin', 'velvet', 'brocade', 'banarasi', 'organza', 'chiffon', 'georgette', 'wool', 'cashmere', 'tussar', 'tweed', 'gabardine', 'lace', 'tulle'].includes(f)) return 'Dry clean only';
  if (['cotton', 'linen', 'denim', 'khadi', 'jersey', 'poplin', 'chambray', 'twill', 'mulmul', 'muslin', 'modal', 'fleece'].includes(f)) return 'Machine wash cold, dry in shade';
  return f ? 'Gentle hand wash, dry in shade' : '';
}

function detectGender(text: string): string {
  const t = ` ${norm(text)} `;
  if (/[^a-z](unisex|gender-neutral)[^a-z]/.test(t)) return 'unisex';
  if (/[^a-z](women|womens|woman|ladies|her)[^a-z]|saree|lehenga|kurti|anarkali|blouse|gown|dress|skirt|bralette|camisole/.test(t)) return 'women';
  if (/[^a-z](men|mens|man|his)[^a-z]|sherwani|bandhgala/.test(t)) return 'men';
  return '';
}

const fmtSizes = (sizes: string[]) => {
  const s = [...sizes].sort((a, b) => sizeRank(a) - sizeRank(b));
  return s.length > 2 ? `${s[0]}–${s[s.length - 1]}` : s.join(', ');
};

// ---------------------------------------------------------------------------
// Audit
// ---------------------------------------------------------------------------

export function effectiveAttributes(l: ListingInput): Attributes {
  const a: Attributes = { ...(l.attributes ?? {}) };
  if (!first(a.fabric) && l.fitSpec?.fabric) a.fabric = l.fitSpec.fabric;
  if (!first(a.fit) && l.fitSpec?.fitType) a.fit = l.fitSpec.fitType;
  return a;
}

export function auditListing(l: ListingInput): ListingAudit {
  const issues: ListingIssue[] = [];
  const add = (severity: Severity, field: IssueField, code: string, message: string) => issues.push({ severity, field, code, message });
  const kind = garmentKind(l.category, l.name);
  const apparel = APPAREL.includes(kind);
  const name = (l.name ?? '').trim();
  const desc = (l.description ?? '').trim();
  const attrs = effectiveAttributes(l);
  const tags = (l.tags ?? []).filter(Boolean);
  const text = `${name} ${desc}`;

  // Content (35)
  let content = 0;
  if (name.length >= 20 && name.length <= 90) content += 8;
  else if (name.length >= 10) {
    content += 4;
    add('warning', 'name', 'title_length', name.length < 20 ? 'The title is short. Add the colour, fabric or style so shoppers know what it is at a glance.' : 'The title is long. Keep it under 90 characters so it is not cut off.');
  } else add('critical', 'name', 'title_missing', 'The title is too short to describe the product.');
  const nameKind = kindInText(name);
  if (nameKind || words(name).some((w) => words(l.category).includes(w))) content += 5;
  else add('warning', 'name', 'title_type', `The title doesn't say what the product is (for example "${productNoun('', kind)}").`);
  const nameColors = detectColors(name);
  if (nameColors.length || detectFabric(name)) content += 4;
  else add('tip', 'name', 'title_detail', 'Add the colour or fabric to the title. Shoppers often search for them.');
  const letters = name.replace(/[^A-Za-z]/g, '');
  const repeated = words(name).some((w, i, arr) => w.length > 2 && arr.indexOf(w) !== i);
  if (letters.length > 6 && letters === letters.toUpperCase()) add('warning', 'name', 'title_caps', 'The title is in capitals. Use normal capitalisation.');
  else if (/[!?*]{2,}|\b(best|cheapest|sale|offer)\b/i.test(name)) add('warning', 'name', 'title_spam', 'Remove sales words and repeated punctuation from the title.');
  else if (repeated) add('tip', 'name', 'title_repeat', 'The title repeats a word.');
  else content += 3;

  const placeholder = PLACEHOLDER_DESCRIPTIONS.includes(desc.toLowerCase());
  if (placeholder || desc.length < 40) {
    add('critical', 'description', 'description_missing', placeholder ? 'The description is the default placeholder text.' : 'The description is missing or very short.');
  } else if (desc.length < 100) {
    content += 3;
    add('warning', 'description', 'description_short', 'The description is short. Describe the fabric, fit, details and when to wear it.');
  } else if (desc.length < 200) {
    content += 6;
    add('tip', 'description', 'description_more', 'A longer description (about 60–120 words) helps shoppers and search.');
  } else content += 10;
  if (!placeholder) {
    const d = norm(desc);
    const covered = [
      Boolean(detectFabric(desc)),
      Object.keys(FIT_WORDS).some((w) => d.includes(w)) || d.includes('fit'),
      Object.keys(OCCASIONS).some((w) => d.includes(w)) || /\b(pair|style|wear it|layer)\b/.test(d),
      /\b(wash|dry clean|care)\b/.test(d),
    ].filter(Boolean).length;
    content += Math.round((5 * covered) / 4);
    if (covered < 3 && desc.length >= 40) add('tip', 'description', 'description_coverage', 'Mention the fabric, the fit, how to style it and how to care for it.');
  }

  // Attributes (30)
  let attributes = 0;
  const fabric = first(attrs.fabric);
  if (fabric) attributes += 8;
  else add(apparel ? 'critical' : 'warning', 'attributes', 'fabric_missing', 'Fabric is missing. It is one of the most searched details and it affects fit predictions.');
  if (!apparel || first(attrs.fit)) attributes += 5;
  else add('warning', 'attributes', 'fit_missing', 'Fit (slim, regular, relaxed or oversized) is missing.');
  if (l.colors.length) attributes += 5;
  else add('critical', 'colors', 'colors_missing', 'No colours are listed.');
  if (asList(attrs.occasion).length) attributes += 4;
  else add('tip', 'attributes', 'occasion_missing', 'Add occasions (for example office, party, festive) so the product appears in occasion searches.');
  if (first(attrs.pattern)) attributes += 3;
  else add('tip', 'attributes', 'pattern_missing', 'Add the pattern (solid, printed, embroidered…).');
  if (first(attrs.care) || !apparel) attributes += 3;
  else add('tip', 'attributes', 'care_missing', 'Add care instructions.');
  if (first(attrs.gender) || !apparel) attributes += 2;
  else add('tip', 'attributes', 'gender_missing', 'Say who it is for (women, men or unisex).');

  // Sizing (20)
  let sizing = 0;
  if (apparel || kind === 'Footwear') {
    if (l.sizes.length) sizing += 5;
    else add('critical', 'sizes', 'sizes_missing', 'No sizes are listed.');
    const dupes = l.sizes.length !== new Set(l.sizes.map((s) => s.toUpperCase())).size;
    const mixed = l.sizes.some((s) => /^\d/.test(s)) && l.sizes.some((s) => /^[a-z]/i.test(s)) && !l.sizes.some((s) => /free/i.test(s));
    if (dupes) add('warning', 'sizes', 'sizes_duplicate', 'The size list has duplicates.');
    else if (mixed) add('tip', 'sizes', 'sizes_mixed', 'Sizes mix letters and numbers. Use one system, or explain both in the size chart.');
    else sizing += 2;
    if (kind === 'Footwear') sizing += 13;
    else {
      const chart = l.sizeChart ?? null;
      const chartSizes = chart ? Object.keys(chart) : [];
      if (chartSizes.length) sizing += 8;
      else add('warning', 'sizeChart', 'chart_missing', 'No size chart. Shoppers get size advice from a standard chart, which may not match your sizing and leads to returns.');
      if (chartSizes.length) {
        const missing = l.sizes.filter((s) => !chartSizes.includes(s));
        if (missing.length) add('warning', 'sizeChart', 'chart_incomplete', `The size chart has no measurements for ${missing.join(', ')}.`);
        else sizing += 2;
        const ordered = [...chartSizes].sort((a, b) => sizeRank(a) - sizeRank(b));
        const problems: string[] = [];
        for (const key of ['chest', 'waist', 'hip', 'shoulder', 'length', 'sleeve', 'inseam'] as const) {
          const vals = ordered.map((s) => ({ s, v: chart![s]?.[key] })).filter((x): x is { s: string; v: number } => typeof x.v === 'number');
          for (let i = 1; i < vals.length; i++) {
            const step = vals[i].v - vals[i - 1].v;
            if (step < 0) problems.push(`${key} for ${vals[i].s} (${vals[i].v} cm) is smaller than ${vals[i - 1].s} (${vals[i - 1].v} cm)`);
            else if (['chest', 'waist', 'hip'].includes(key) && step > 14) problems.push(`${key} jumps ${Math.round(step)} cm from ${vals[i - 1].s} to ${vals[i].s}`);
          }
        }
        if (problems.length) add('critical', 'sizeChart', 'chart_inconsistent', `The size chart is inconsistent: ${problems.slice(0, 3).join('; ')}.`);
        else sizing += 3;
      }
    }
  } else sizing = 20;

  // Discovery (15)
  let discovery = 0;
  if (tags.length >= 6) discovery += 7;
  else if (tags.length >= 3) {
    discovery += 4;
    add('tip', 'tags', 'tags_few', 'Add a few more search tags (6–12 works best).');
  } else add('warning', 'tags', 'tags_missing', 'No search tags. Tags help the product appear in search and the Shopping Assistant.');
  if (l.imageUrl && l.imageUrl.trim()) discovery += 4;
  else add('critical', 'image', 'image_missing', 'The product has no photo.');
  const catKind = garmentKind(l.category);
  const standard = STANDARD_CATEGORIES.some((c) => c.toLowerCase() === norm(l.category));
  if (nameKind && catKind !== 'Other' && nameKind !== catKind && !(nameKind === 'Ethnic Wear' || catKind === 'Ethnic Wear')) {
    add('critical', 'category', 'category_conflict', `The title describes ${nameKind.toLowerCase()} but the category is "${l.category}".`);
  } else if (standard) discovery += 4;
  else {
    discovery += 2;
    add('tip', 'category', 'category_standard', `Use a standard category${kind !== 'Other' ? ` such as "${kind}"` : ''} so filters find the product.`);
  }

  // Cross-checks
  const listed = l.colors.map((c) => norm(c));
  const mentioned = detectColors(text).filter((c) => !listed.some((x) => x.includes(c)) && !['gold', 'silver'].includes(c));
  if (l.colors.length && mentioned.length) add('warning', 'colors', 'color_mismatch', `The text mentions ${mentioned.slice(0, 3).join(', ')}, which is not in the colour list.`);
  for (const [where, source] of [['title', name], ['description', desc]] as const) {
    const textFabric = detectFabric(source);
    if (fabric && textFabric && !norm(fabric).includes(textFabric) && !textFabric.includes(norm(fabric))) {
      add('warning', 'attributes', 'fabric_mismatch', `The ${where} says ${textFabric} but the fabric is set to ${fabric}. Correct whichever is wrong.`);
      break;
    }
  }
  if ((l.discountPct ?? 0) > 70) add('warning', 'price', 'discount_high', 'A discount above 70% can look untrustworthy. Check it is correct.');
  if (l.priceInr > 0 && l.priceInr < 199) add('warning', 'price', 'price_low', 'The price is unusually low. Check it is in rupees.');

  const score = Math.max(0, Math.min(100, Math.round(content + attributes + sizing + discovery)));
  const order: Record<Severity, number> = { critical: 0, warning: 1, tip: 2 };
  issues.sort((a, b) => order[a.severity] - order[b.severity]);
  return {
    score,
    grade: score >= 85 ? 'Excellent' : score >= 70 ? 'Good' : score >= 50 ? 'Needs work' : 'Poor',
    breakdown: {
      content: { score: content, max: 35 },
      attributes: { score: attributes, max: 30 },
      sizing: { score: sizing, max: 20 },
      discovery: { score: discovery, max: 15 },
    },
    issues,
    garmentType: kind,
  };
}

// ---------------------------------------------------------------------------
// Rule-based suggestions (used when no AI model is available, and to fill gaps in a model's answer)
// ---------------------------------------------------------------------------

export function suggestWithRules(l: ListingInput, notes = ''): ListingSuggestions {
  // Category first: when the title and category disagree, the title usually describes the product.
  const nameKind = kindInText(l.name);
  const catKind = garmentKind(l.category);
  let category = l.category;
  if (nameKind && catKind !== 'Other' && nameKind !== catKind && nameKind !== 'Ethnic Wear' && catKind !== 'Ethnic Wear') category = nameKind;
  else if (!STANDARD_CATEGORIES.some((c) => c.toLowerCase() === norm(l.category))) {
    const k = garmentKind(l.category, l.name);
    if (k !== 'Other') category = k;
  }
  const kind = garmentKind(category, l.name);
  const apparel = APPAREL.includes(kind);
  const desc = PLACEHOLDER_DESCRIPTIONS.includes(l.description.trim().toLowerCase()) ? '' : l.description.trim();
  const text = `${l.name} ${desc} ${notes}`;
  const known = effectiveAttributes(l);
  const inferred: AttributeKey[] = [];
  const pick = (key: AttributeKey, guess: string | string[]) => {
    const have = asList(known[key]);
    if (have.length) return Array.isArray(guess) ? have : have[0];
    const g = asList(guess);
    if (!g.length) return undefined;
    inferred.push(key);
    return Array.isArray(guess) ? g : g[0];
  };

  const fabric = (pick('fabric', detectFabric(text)) as string | undefined) ?? '';
  const fit = apparel ? ((pick('fit', findPhrases(text, FIT_WORDS)[0] ?? '') as string | undefined) ?? '') : '';
  const pattern = (pick('pattern', findPhrases(text, PATTERNS)[0] ?? (apparel ? 'solid' : '')) as string | undefined) ?? '';
  const occasion = (pick('occasion', findPhrases(text, OCCASIONS).slice(0, 4)) as string[] | undefined) ?? [];
  const gender = (pick('gender', detectGender(`${text} ${l.category}`)) as string | undefined) ?? '';
  const neckline = (pick('neckline', findPhrases(text, NECKLINES)[0] ?? '') as string | undefined) ?? '';
  const sleeve = (pick('sleeve', findPhrases(text, SLEEVES)[0] ?? '') as string | undefined) ?? '';
  const length = (pick('length', findPhrases(text, LENGTHS)[0] ?? '') as string | undefined) ?? '';
  const care = apparel ? ((pick('care', careFor(fabric)) as string | undefined) ?? '') : '';
  // The care line is always a guess unless the seller wrote it.
  // Colours named in the title are the product's colours; add them when the list misses them.
  const titleColors = detectColors(l.name).map(titleCase);
  const missingFromList = titleColors.filter((c) => !l.colors.some((x) => norm(x).includes(c.toLowerCase())));
  const colors = l.colors.length
    ? unique([...missingFromList, ...l.colors]).slice(0, 8)
    : unique([...titleColors, ...detectColors(text).map(titleCase)]).slice(0, 3);
  // Name a colour in the title only when it is certain: the title says it, or the product comes in one colour.
  const color = titleColors[0] ?? (colors.length === 1 ? colors[0] : '');
  const noun = productNoun(l.name, kind);

  // Title: keep the seller's words, add the missing colour, fabric and product type.
  let title = l.name.trim().replace(/\s+/g, ' ');
  if ((title === title.toUpperCase() && /[A-Z]{3}/.test(title)) || title.split(' ').filter((w) => /^[a-z]/.test(w)).length > title.split(' ').length / 2) {
    title = titleCase(title.toLowerCase());
  }
  title = title.replace(/[!?*]{2,}/g, '').replace(/\b(best|cheapest|sale|offer)\b/gi, '').replace(/\s+/g, ' ').trim();
  const tw = words(title);
  if (!kindInText(title) && noun !== 'piece') title = `${title} ${titleCase(noun)}`;
  if (fabric && !tw.includes(fabric.toLowerCase()) && !tw.some((w) => FABRICS.includes(w))) {
    const nounIdx = title.toLowerCase().lastIndexOf(noun.split(' ')[0]);
    title = nounIdx > 0 ? `${title.slice(0, nounIdx)}${titleCase(fabric)} ${title.slice(nounIdx)}` : `${titleCase(fabric)} ${title}`;
  }
  if (color && !detectColors(title).length) title = `${titleCase(color)} ${title}`;
  if (fit && ['slim', 'relaxed', 'oversized'].includes(fit) && !words(title).some((w) => FIT_WORDS[w])) {
    const nounIdx = title.toLowerCase().lastIndexOf(noun.split(' ')[0]);
    const label = fit === 'slim' ? 'Slim-Fit' : titleCase(fit);
    title = nounIdx > 0 ? `${title.slice(0, nounIdx)}${label} ${title.slice(nounIdx)}` : title;
  }
  title = title.replace(/\s+/g, ' ').trim().slice(0, 90);

  // Description: keep the seller's text, then add the facts that are missing.
  const sentences: string[] = [];
  if (desc.length >= 40) sentences.push(desc.replace(/\s+/g, ' ').replace(/([^.!?])$/, '$1.'));
  else {
    const lead = [fit && fit !== 'regular' ? `${fit}-fit` : '', pattern && pattern !== 'solid' ? pattern : '', noun].filter(Boolean).join(' ');
    const article = /^[aeiou]/i.test(lead) ? 'An' : 'A';
    const made = [color.toLowerCase(), fabric].filter(Boolean).join(' ');
    sentences.push(`${article} ${lead}${made ? ` in ${made}` : ''}${l.brandName ? ` from ${l.brandName}` : ''}.`);
    if (desc) sentences.push(desc.replace(/([^.!?])$/, '$1.'));
  }
  if (colors.length > 1 && !colors.some((c) => norm(sentences.join(' ')).includes(c.toLowerCase()))) {
    sentences.push(`Available in ${colors.slice(0, -1).join(', ')} and ${colors[colors.length - 1]}.`);
  }
  const d = norm(sentences.join(' '));
  if (occasion.length && !occasion.some((o) => d.includes(o))) {
    const list = occasion.length > 1 ? `${occasion.slice(0, -1).join(', ')} and ${occasion[occasion.length - 1]}` : occasion[0];
    sentences.push(`Made for ${list} wear.`.replace('date night wear', 'date nights').replace('vacation wear', 'holidays'));
  }
  const pairing = PAIRING[kind];
  if (pairing && !/\b(pair|style|layer|complete the look)\b/.test(d)) sentences.push(pairing);
  const details = [
    fabric ? `Fabric: ${titleCase(fabric)}` : '',
    fit ? `Fit: ${titleCase(fit)}` : '',
    pattern && pattern !== 'solid' ? `Pattern: ${titleCase(pattern)}` : '',
    care ? `Care: ${care}` : '',
    l.sizes.length && (apparel || kind === 'Footwear') ? `Sizes: ${fmtSizes(l.sizes)}` : '',
  ].filter(Boolean);
  if (details.length && !/\bfabric:/i.test(d)) sentences.push(`${details.join(' · ')}.`);
  const description = sentences.join(' ').replace(/\s+/g, ' ').trim().slice(0, 1200);

  const sizes = unique(l.sizes.map((x) => x.trim()).filter(Boolean).map((x) => (/^[a-z]+$/i.test(x) ? x.toUpperCase() : x))).sort(
    (a, b) => sizeRank(a) - sizeRank(b),
  );

  // Tags: what shoppers type.
  const tags = unique(
    [
      noun,
      singular(noun) !== noun ? singular(noun) : '',
      kind !== 'Other' ? kind.toLowerCase() : '',
      color ? `${color.toLowerCase()} ${singular(noun)}` : '',
      fabric ? `${fabric} ${singular(noun)}` : '',
      fit && fit !== 'regular' ? `${fit} fit` : '',
      pattern && pattern !== 'solid' ? `${pattern} ${singular(noun)}` : '',
      ...occasion.map((o) => (o === 'work' ? 'office wear' : o === 'wedding' ? 'wedding guest' : `${o} wear`)),
      gender && gender !== 'unisex' ? `${gender === 'women' ? "women's" : "men's"} ${kind === 'Other' ? singular(noun) : kind.toLowerCase()}` : gender,
      kind === 'Ethnic Wear' ? 'indian wear' : '',
      ...(l.tags ?? []),
    ]
      .map((t) => t.toLowerCase().replace(/\s+/g, ' ').trim())
      .filter((t) => t && t.length <= 40),
  ).slice(0, 12);

  const attributes: Attributes = {};
  if (fabric) attributes.fabric = fabric;
  if (fit) attributes.fit = fit;
  if (pattern) attributes.pattern = pattern;
  if (occasion.length) attributes.occasion = occasion;
  if (gender) attributes.gender = gender;
  if (neckline) attributes.neckline = neckline;
  if (sleeve) attributes.sleeve = sleeve;
  if (length) attributes.length = length;
  if (care) attributes.care = care;

  return { name: title, description, category, colors, sizes, tags, attributes, inferred: unique(inferred).filter((k) => attributes[k] !== undefined) };
}

/** The listing as it would look with the suggestions applied (to score "after"). */
export function applySuggestions(l: ListingInput, s: Partial<ListingSuggestions>): ListingInput {
  return {
    ...l,
    name: s.name ?? l.name,
    description: s.description ?? l.description,
    category: s.category ?? l.category,
    colors: s.colors ?? l.colors,
    sizes: s.sizes ?? l.sizes,
    tags: s.tags ?? l.tags,
    attributes: s.attributes ? { ...(l.attributes ?? {}), ...s.attributes } : l.attributes,
  };
}

/** Normalise attributes from untrusted input: known keys only, short strings, occasion as a list. */
export function cleanAttributes(input: unknown): Attributes {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return {};
  const out: Attributes = {};
  for (const key of ATTRIBUTE_KEYS) {
    const v = (input as Record<string, unknown>)[key];
    if (key === 'occasion') {
      const list = (Array.isArray(v) ? v : typeof v === 'string' ? v.split(',') : [])
        .map((x) => String(x).trim().toLowerCase().slice(0, 30))
        .filter((x) => x && x !== 'unknown');
      if (list.length) out.occasion = unique(list).slice(0, 6);
    } else if (typeof v === 'string') {
      const t = v.trim().replace(/\s+/g, ' ').slice(0, 60);
      if (t && !['unknown', 'n/a', 'none', 'not specified'].includes(t.toLowerCase())) out[key] = key === 'fit' ? t.toLowerCase() : t;
    }
  }
  if (typeof out.fit === 'string' && !['slim', 'regular', 'relaxed', 'oversized'].includes(out.fit)) out.fit = FIT_WORDS[out.fit] ?? undefined;
  if (!out.fit) delete out.fit;
  return out;
}

export function cleanTags(input: unknown): string[] {
  if (!Array.isArray(input)) return [];
  return unique(
    input
      .map((t) => String(t).toLowerCase().replace(/^#/, '').replace(/\s+/g, ' ').trim())
      .filter((t) => t.length >= 2 && t.length <= 40),
  ).slice(0, 15);
}
