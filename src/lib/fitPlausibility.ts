/**
 * Sanity checks for body measurements, shared by the server (fit-profile API) and the profile editor.
 *
 * Hard limits reject numbers no adult can have (usually a typo or inches typed as centimetres).
 * Warnings flag combinations that are possible but very unusual, e.g. a 56 cm chest at 95 kg, so the
 * shopper can fix them before every size recommendation is thrown off. They can still save anyway.
 */

export interface MeasurementLimits {
  min: number;
  max: number;
  label: string;
  unit: 'cm' | 'kg';
}

export const MEASUREMENT_LIMITS = {
  heightCm: { min: 120, max: 220, label: 'Height', unit: 'cm' },
  weightKg: { min: 30, max: 200, label: 'Weight', unit: 'kg' },
  chestCm: { min: 65, max: 170, label: 'Chest', unit: 'cm' },
  waistCm: { min: 50, max: 170, label: 'Waist', unit: 'cm' },
  hipCm: { min: 65, max: 180, label: 'Hips', unit: 'cm' },
  shoulderCm: { min: 30, max: 70, label: 'Shoulder width', unit: 'cm' },
  inseamCm: { min: 50, max: 110, label: 'Inseam', unit: 'cm' },
  sleeveCm: { min: 40, max: 100, label: 'Sleeve length', unit: 'cm' },
} as const satisfies Record<string, MeasurementLimits>;

export type MeasurementKey = keyof typeof MEASUREMENT_LIMITS;

/** Error text for an out-of-range value, with an inches hint when the number looks like inches. */
export function rangeError(key: MeasurementKey, value: number): string | null {
  const { min, max, label, unit } = MEASUREMENT_LIMITS[key];
  if (Number.isFinite(value) && value >= min && value <= max) return null;
  let msg = `${label} must be between ${min} and ${max} ${unit}.`;
  if (unit === 'cm' && Number.isFinite(value) && value < min) {
    const cm = Math.round(value * 2.54);
    if (cm >= min && cm <= max) msg += ` If you measured in inches, ${value} in is about ${cm} cm.`;
  }
  return msg;
}

type Profile = Partial<Record<MeasurementKey, number | null>>;

/** Plain-language warnings for unusual combinations (empty when everything looks plausible). */
export function measurementWarnings(p: Profile): string[] {
  const out: string[] = [];
  const v = (k: MeasurementKey) => (typeof p[k] === 'number' && Number.isFinite(p[k]) ? (p[k] as number) : null);
  const h = v('heightCm');
  const w = v('weightKg');
  const chest = v('chestCm');
  const waist = v('waistCm');
  const hip = v('hipCm');

  // Values saved before the limits were tightened.
  for (const key of ['chestCm', 'waistCm', 'hipCm'] as const) {
    const x = v(key);
    if (x !== null && x < MEASUREMENT_LIMITS[key].min) {
      out.push(`${MEASUREMENT_LIMITS[key].label} of ${x} cm is smaller than any adult size. Please re-measure in centimetres.`);
    }
  }

  if (h !== null && w !== null) {
    const bmi = w / (h / 100) ** 2;
    const body = `${h} cm and ${w} kg`;
    if (bmi >= 27) {
      if (chest !== null && chest >= 65 && chest < 85) out.push(`A ${chest} cm chest is unusually small for ${body}.`);
      if (hip !== null && hip >= 65 && hip < 85) out.push(`${hip} cm hips are unusually small for ${body}.`);
      if (waist !== null && waist < 75) out.push(`A ${waist} cm waist is unusually small for ${body}.`);
    }
    if (bmi <= 18.5) {
      if (chest !== null && chest > 115) out.push(`A ${chest} cm chest is unusually large for ${body}.`);
      if (waist !== null && waist > 100) out.push(`A ${waist} cm waist is unusually large for ${body}.`);
      if (hip !== null && hip > 120) out.push(`${hip} cm hips are unusually large for ${body}.`);
    }
  }
  if (chest !== null && waist !== null) {
    if (waist > chest + 30) out.push(`Your waist (${waist} cm) is much larger than your chest (${chest} cm).`);
    if (chest > waist + 60) out.push(`Your chest (${chest} cm) is much larger than your waist (${waist} cm).`);
  }
  if (waist !== null && hip !== null) {
    if (waist > hip + 25) out.push(`Your waist (${waist} cm) is much larger than your hips (${hip} cm).`);
    if (hip > waist + 60) out.push(`Your hips (${hip} cm) are much larger than your waist (${waist} cm).`);
  }
  return out;
}
