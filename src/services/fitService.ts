/**
 * Fit Score: deterministic size recommendation from a shopper's fit profile, the product's
 * size chart (or a standard chart) and the fit feedback left in product reviews.
 *
 * Measurement model (all values in cm):
 * - A size chart lists the BODY measurements each size is cut for.
 * - A size fits when, for every relevant measurement, chart + TOLERANCE >= body + ease,
 *   where ease depends on the shopper's fit preference (slim adds less, relaxed adds more).
 * - The recommended size is the smallest available size that fits.
 */
import { and, eq, ne, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { fitProfiles, productReviews, productSizeCharts, products } from '../db/schema.ts';

export type FitPreference = 'slim' | 'regular' | 'relaxed';
export type FitFeedback = 'runs_small' | 'true_to_size' | 'runs_large';
export type Measure = 'chest' | 'waist' | 'hip';
export type GarmentType = 'top' | 'dress' | 'bottom' | 'none';
export type ChartRow = {
  chest?: number;
  waist?: number;
  hip?: number;
  length?: number;
  shoulder?: number;
  sleeve?: number;
  inseam?: number;
};
export type SizeChart = Record<string, ChartRow>;
export type FitProfile = typeof fitProfiles.$inferSelect;

export const FIT_PREFERENCES: FitPreference[] = ['slim', 'regular', 'relaxed'];
export const FIT_FEEDBACK_VALUES: FitFeedback[] = ['runs_small', 'true_to_size', 'runs_large'];
export const LETTER_SIZES = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', 'XXXL'];
/** Numeric waist sizes (inches), as used for jeans and trousers. */
export const NUMERIC_SIZES = Array.from({ length: 21 }, (_, i) => String(24 + i));
export const KNOWN_SIZES = [...LETTER_SIZES, ...NUMERIC_SIZES];

/** Extra room (cm) wanted on top of the body measurement, per fit preference. */
export const EASE_CM: Record<FitPreference, number> = { slim: 0, regular: 2, relaxed: 6 };
/** How much a body may exceed the chart value and still be cut for that size. */
export const TOLERANCE_CM = 2;
/** Room beyond tolerance at which even the smallest size counts as too big for the shopper. */
export const LOOSE_MARGIN_CM = 8;

/**
 * Standard body-measurement chart used when a brand has not uploaded one.
 * Gender-neutral blend of common Indian / international size charts (cm):
 *
 *   size   chest  waist  hip
 *   XXS     78     60    82
 *   XS      83     64    87
 *   S       88     70    92
 *   M       94     76    98
 *   L      100     82   104
 *   XL     106     88   110
 *   XXL    112     94   116
 *   XXXL   118    100   122
 *
 * Numeric waist sizes 24..44 (inches): waist = n x 2.54 cm, hip = waist + 20 cm.
 */
export const STANDARD_CHART: SizeChart = {
  XXS: { chest: 78, waist: 60, hip: 82 },
  XS: { chest: 83, waist: 64, hip: 87 },
  S: { chest: 88, waist: 70, hip: 92 },
  M: { chest: 94, waist: 76, hip: 98 },
  L: { chest: 100, waist: 82, hip: 104 },
  XL: { chest: 106, waist: 88, hip: 110 },
  XXL: { chest: 112, waist: 94, hip: 116 },
  XXXL: { chest: 118, waist: 100, hip: 122 },
  ...Object.fromEntries(
    NUMERIC_SIZES.map((n) => {
      const waist = Math.round(Number(n) * 2.54);
      return [n, { waist, hip: waist + 20 }];
    }),
  ),
};

const TOP_WORDS = ['top', 'shirt', 'tee', 't-shirt', 'jacket', 'coat', 'blazer', 'kurta', 'kurti', 'sweater', 'hoodie', 'cardigan', 'blouse', 'sherwani', 'ethnic', 'sportswear', 'knit', 'vest', 'outerwear', 'trench'];
const DRESS_WORDS = ['dress', 'gown', 'jumpsuit', 'anarkali', 'lehenga', 'saree', 'romper'];
const BOTTOM_WORDS = ['trouser', 'jean', 'skirt', 'short', 'pant', 'chino', 'legging', 'jogger', 'palazzo', 'denim'];
const NO_SIZE_WORDS = ['bag', 'shoe', 'sneaker', 'boot', 'accessor', 'watch', 'jewel', 'belt', 'scarf', 'sunglass', 'hat', 'cap', 'footwear', 'sandal', 'heel', 'flats', 'kolhapuri', 'jutti', 'mojari', 'loafer', 'slipper', 'earring', 'jhumka', 'potli', 'clutch', 'tote'];

function hasWord(text: string, words: string[]): boolean {
  return words.some((w) => text.includes(w));
}

/** Map a product category (and name as a hint) to the kind of garment for sizing. */
export function garmentTypeFor(category: string, name = ''): GarmentType {
  const cat = category.toLowerCase();
  if (hasWord(cat, NO_SIZE_WORDS)) return 'none';
  if (hasWord(cat, DRESS_WORDS)) return 'dress';
  if (hasWord(cat, BOTTOM_WORDS)) return 'bottom';
  if (hasWord(cat, TOP_WORDS.filter((w) => w !== 'ethnic' && w !== 'sportswear'))) return 'top';
  // Broad categories such as "Ethnic Wear" or "Apparel": look at the product name.
  const nm = name.toLowerCase();
  if (hasWord(nm, DRESS_WORDS)) return 'dress';
  if (hasWord(nm, BOTTOM_WORDS)) return 'bottom';
  if (hasWord(nm, NO_SIZE_WORDS)) return 'none';
  if (hasWord(cat, ['ethnic', 'sportswear', 'apparel', 'clothing', 'wear'])) return 'top';
  return hasWord(nm, TOP_WORDS) ? 'top' : 'none';
}

export const MEASURES_FOR: Record<GarmentType, Measure[]> = {
  top: ['chest'],
  dress: ['chest', 'waist', 'hip'],
  bottom: ['waist', 'hip'],
  none: [],
};

/** Sort key so that "smallest size" is well defined. Unknown sizes sort last. */
function sizeRank(size: string): number {
  const li = LETTER_SIZES.indexOf(size);
  if (li >= 0) return li;
  const n = Number(size);
  if (Number.isInteger(n) && n >= 24 && n <= 44) return 100 + n;
  return 1000;
}

export function sortSizes(sizes: string[]): string[] {
  return [...sizes].sort((a, b) => sizeRank(a) - sizeRank(b));
}

export interface ReviewSummary {
  total: number;
  runsSmall: number;
  trueToSize: number;
  runsLarge: number;
  verdict: FitFeedback | null;
  text: string;
}

export function summarizeReviews(counts: { runsSmall: number; trueToSize: number; runsLarge: number }): ReviewSummary & { strong: boolean } {
  const { runsSmall, trueToSize, runsLarge } = counts;
  const total = runsSmall + trueToSize + runsLarge;
  const entries: [FitFeedback, number][] = [
    ['runs_small', runsSmall],
    ['true_to_size', trueToSize],
    ['runs_large', runsLarge],
  ];
  const max = Math.max(runsSmall, trueToSize, runsLarge);
  const leaders = entries.filter(([, c]) => c === max);
  const verdict = total > 0 && leaders.length === 1 ? leaders[0][0] : null;
  const share = total > 0 ? max / total : 0;
  const strong = verdict !== null && total >= 3 && share >= 0.6;
  let text = 'No fit reviews yet.';
  if (total > 0 && verdict) {
    const of = `${max} of ${total} reviewer${total === 1 ? '' : 's'}`;
    const degree = share >= 0.75 ? '' : 'slightly ';
    text =
      verdict === 'true_to_size'
        ? `True to size according to ${of}.`
        : `Runs ${degree}${verdict === 'runs_small' ? 'small' : 'large'} according to ${of}.`;
  } else if (total > 0) {
    text = `Reviewers are split on the fit (${total} fit review${total === 1 ? '' : 's'}).`;
  }
  return { total, runsSmall, trueToSize, runsLarge, verdict, text, strong };
}

export interface FitResult {
  recommendedSize: string | null;
  confidence: number;
  basis: 'measurements' | 'usual_size' | 'reviews_only' | 'none';
  reviewSummary: ReviewSummary;
  advice: string;
  needsProfile: boolean;
  hasProfile: boolean;
  availableSizes: string[];
  garmentType: GarmentType;
  chartSource: 'brand' | 'standard' | null;
}

interface FitInput {
  garmentType: GarmentType;
  availableSizes: string[];
  brandChart: SizeChart | null;
  profile: Pick<FitProfile, 'chestCm' | 'waistCm' | 'hipCm' | 'usualTopSize' | 'usualBottomSize' | 'fitPreference'> | null;
  reviewCounts: { runsSmall: number; trueToSize: number; runsLarge: number };
}

/** Pure, deterministic recommendation (exported for testing). */
export function computeFit(input: FitInput): FitResult {
  const { garmentType, brandChart, profile } = input;
  const availableSizes = input.availableSizes;
  const { strong, ...reviewSummary } = summarizeReviews(input.reviewCounts);
  const base = {
    reviewSummary,
    availableSizes,
    garmentType,
    hasProfile: Boolean(profile),
  };

  const measures = MEASURES_FOR[garmentType];
  // Merge: brand chart wins per size, standard chart fills sizes the brand left out.
  const chartFor = (size: string): ChartRow | undefined => brandChart?.[size] ?? STANDARD_CHART[size];
  const sized = sortSizes(availableSizes).filter((s) => {
    const row = chartFor(s);
    return row && measures.some((m) => typeof row[m] === 'number');
  });

  if (garmentType === 'none' || sized.length === 0) {
    const oneSize = availableSizes.length === 1 ? availableSizes[0] : null;
    return {
      ...base,
      recommendedSize: oneSize,
      confidence: oneSize ? 90 : 0,
      basis: 'none',
      advice: oneSize ? `Comes in one size (${oneSize}).` : "Size advice isn't available for this item.",
      needsProfile: false,
      chartSource: null,
    };
  }
  const chartSource: 'brand' | 'standard' = brandChart && sized.some((s) => brandChart[s]) ? 'brand' : 'standard';

  // Shopper's body numbers: real measurements first, else derived from their usual size.
  const pref: FitPreference = FIT_PREFERENCES.includes(profile?.fitPreference as FitPreference)
    ? (profile!.fitPreference as FitPreference)
    : 'regular';
  const real: Partial<Record<Measure, number>> = {};
  if (profile) {
    if (profile.chestCm) real.chest = profile.chestCm;
    if (profile.waistCm) real.waist = profile.waistCm;
    if (profile.hipCm) real.hip = profile.hipCm;
  }
  // Tops and bottoms need their primary measurement (chest / waist); dresses need any one.
  const primary: Measure[] = garmentType === 'bottom' ? ['waist'] : ['chest'];
  const usableReal = measures.filter((m) => real[m] !== undefined);
  const hasMeasurements =
    garmentType === 'dress' ? usableReal.length > 0 : primary.every((m) => real[m] !== undefined);

  const usual =
    garmentType === 'bottom'
      ? profile?.usualBottomSize || ''
      : profile?.usualTopSize || (garmentType === 'dress' ? profile?.usualBottomSize || '' : '');
  const usualRow = usual ? STANDARD_CHART[usual] : undefined;

  let basis: FitResult['basis'];
  let body: Partial<Record<Measure, number>>;
  let ease: number;
  if (hasMeasurements) {
    basis = 'measurements';
    body = Object.fromEntries(usableReal.map((m) => [m, real[m]!]));
    ease = EASE_CM[pref];
  } else if (usualRow) {
    basis = 'usual_size';
    // Your usual size already reflects how you like clothes to fit, so no extra ease.
    body = Object.fromEntries(measures.filter((m) => usualRow[m] !== undefined).map((m) => [m, usualRow[m]!]));
    // (A numeric waist size says nothing about the chest of a top: body stays empty and we ask for more.)
    ease = 0;
  } else {
    basis = reviewSummary.total > 0 ? 'reviews_only' : 'none';
    body = {};
    ease = 0;
  }

  if (Object.keys(body).length === 0) {
    let advice = profile
      ? garmentType === 'bottom'
        ? 'Add your waist or usual bottom size to get your size.'
        : 'Add your chest or usual top size to get your size.'
      : 'Add your measurements to see your size.';
    if (strong && reviewSummary.verdict === 'runs_small') advice = 'Most reviewers say size up. ' + advice;
    if (strong && reviewSummary.verdict === 'runs_large') advice = 'Most reviewers say size down. ' + advice;
    return {
      ...base,
      recommendedSize: null,
      confidence: basis === 'reviews_only' ? Math.min(40, 10 + reviewSummary.total * 5) : 0,
      basis: reviewSummary.total > 0 ? 'reviews_only' : 'none',
      advice,
      needsProfile: true,
      chartSource,
    };
  }

  // Slack of each size = smallest (chart + tolerance - (body + ease)) over the measures both sides know.
  const slackOf = (size: string): number | null => {
    const row = chartFor(size)!;
    let min: number | null = null;
    for (const m of Object.keys(body) as Measure[]) {
      const v = row[m];
      if (typeof v !== 'number') continue;
      const s = v + TOLERANCE_CM - (body[m]! + ease);
      min = min === null ? s : Math.min(min, s);
    }
    return min;
  };
  const candidates = sized.filter((s) => slackOf(s) !== null);
  if (candidates.length === 0) {
    return {
      ...base,
      recommendedSize: null,
      confidence: 0,
      basis,
      advice: 'This size chart does not cover your measurements; check the brand chart.',
      needsProfile: false,
      chartSource,
    };
  }

  let idx = candidates.findIndex((s) => slackOf(s)! >= 0);
  const tooSmallEverywhere = idx === -1;
  // Smaller than the smallest size: even that one has far more room than the shopper's fit preference wants.
  const belowSmallest = idx === 0 && slackOf(candidates[0])! > TOLERANCE_CM + LOOSE_MARGIN_CM;
  if (tooSmallEverywhere) idx = candidates.length - 1;
  const fitSize = candidates[idx];
  const slack = slackOf(fitSize)!;
  // Between sizes: just squeezes into this size, or the size below only just misses.
  const prevSlack = idx > 0 ? slackOf(candidates[idx - 1])! : null;
  const betweenSizes = !tooSmallEverywhere && !belowSmallest && (slack < 1 || (prevSlack !== null && prevSlack >= -1));

  let finalIdx = idx;
  let shifted: 'up' | 'down' | null = null;
  if (strong && reviewSummary.verdict === 'runs_small' && idx < candidates.length - 1) {
    finalIdx = idx + 1;
    shifted = 'up';
  } else if (strong && reviewSummary.verdict === 'runs_large' && idx > 0 && !tooSmallEverywhere && !belowSmallest) {
    finalIdx = idx - 1;
    shifted = 'down';
  }
  const recommendedSize = candidates[finalIdx];

  // Confidence reflects how much information backed the answer.
  let confidence = basis === 'measurements' ? 70 : 50;
  if (chartSource === 'brand') confidence += 10;
  if (basis === 'measurements' && measures.every((m) => body[m] !== undefined)) confidence += 5;
  if (basis === 'usual_size' && !availableSizes.includes(usual)) confidence -= 5;
  if (strong) confidence += 10;
  else if (reviewSummary.total > 0) confidence += 3;
  if (betweenSizes) confidence -= 10;
  if (tooSmallEverywhere) confidence -= 30;
  if (belowSmallest) confidence -= 40;
  confidence = Math.max(5, Math.min(basis === 'measurements' ? 95 : 75, confidence));

  let advice: string;
  if (tooSmallEverywhere) {
    advice = `Even ${recommendedSize}, the largest size, may feel snug; check the brand chart.`;
  } else if (belowSmallest) {
    // Name the measurement with the most extra room.
    const row = chartFor(recommendedSize)!;
    let m: Measure | null = null;
    for (const key of Object.keys(body) as Measure[]) {
      if (typeof row[key] !== 'number') continue;
      if (m === null || row[key]! - body[key]! > row[m]! - body[m]!) m = key;
    }
    advice = m
      ? `Your ${m} (${body[m]} cm) is smaller than the smallest size here: ${recommendedSize} is made for about ` +
        `${row[m]} cm, so it will be loose. Check your measurements are in centimetres.`
      : `${recommendedSize} is the smallest size and will be loose on you. Check your measurements are in centimetres.`;
  } else if (shifted === 'up') {
    advice = `Sized up to ${recommendedSize} because most reviewers say it runs small.`;
  } else if (shifted === 'down') {
    advice = `Sized down to ${recommendedSize} because most reviewers say it runs large.`;
  } else if (betweenSizes && idx > 0 && prevSlack !== null && prevSlack >= -1) {
    advice = `You're between ${candidates[idx - 1]} and ${recommendedSize}: size up if you're unsure.`;
  } else if (betweenSizes && idx < candidates.length - 1) {
    advice = `${recommendedSize} will be close-fitting; size up if you're between sizes.`;
  } else if (basis === 'usual_size') {
    advice = `Based on your usual size. Add measurements for a sharper match.`;
  } else {
    advice = `${recommendedSize} should give you a ${pref} fit.`;
  }

  return { ...base, recommendedSize, confidence, basis, advice, needsProfile: false, chartSource };
}

/** Load everything for a product and compute the fit for the given user (or anonymous). */
export async function getProductFit(productId: number, userId: number | null): Promise<FitResult | null> {
  const [product] = await db
    .select({ id: products.id, name: products.name, category: products.category, sizes: products.sizes })
    .from(products)
    .where(eq(products.id, productId))
    .limit(1);
  if (!product) return null;

  const [chartRows, reviewRows, profileRows] = await Promise.all([
    db.select({ chart: productSizeCharts.chart }).from(productSizeCharts).where(eq(productSizeCharts.productId, productId)).limit(1),
    db
      .select({ fit: productReviews.fitFeedback, count: sql<number>`count(*)::int` })
      .from(productReviews)
      .where(and(eq(productReviews.productId, productId), ne(productReviews.fitFeedback, '')))
      .groupBy(productReviews.fitFeedback),
    userId ? db.select().from(fitProfiles).where(eq(fitProfiles.userId, userId)).limit(1) : Promise.resolve([]),
  ]);

  const countOf = (f: FitFeedback) => reviewRows.find((r) => r.fit === f)?.count ?? 0;
  return computeFit({
    garmentType: garmentTypeFor(product.category, product.name),
    availableSizes: Array.isArray(product.sizes) ? product.sizes : [],
    brandChart: chartRows[0]?.chart ?? null,
    profile: profileRows[0] ?? null,
    reviewCounts: { runsSmall: countOf('runs_small'), trueToSize: countOf('true_to_size'), runsLarge: countOf('runs_large') },
  });
}
