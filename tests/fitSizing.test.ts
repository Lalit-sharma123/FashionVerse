import test from 'node:test';
import assert from 'node:assert/strict';
import { measurementWarnings, rangeError } from '../src/lib/fitPlausibility.ts';
import { computeFit } from '../src/services/fitService.ts';

const reviews = { runsSmall: 0, trueToSize: 0, runsLarge: 0 };
const sizes = ['XS', 'S', 'M', 'L', 'XL'];
const profile = (chestCm: number | null, extra: Record<string, unknown> = {}) => ({
  chestCm,
  waistCm: null,
  hipCm: null,
  usualTopSize: '',
  usualBottomSize: '',
  fitPreference: 'regular',
  ...extra,
});

test('realistic chests get different sizes, not always the smallest', () => {
  const pick = (chest: number) =>
    computeFit({ garmentType: 'top', availableSizes: sizes, brandChart: null, profile: profile(chest), reviewCounts: reviews })
      .recommendedSize;
  assert.equal(pick(80), 'XS');
  assert.equal(pick(86), 'S');
  assert.equal(pick(92), 'M');
  assert.equal(pick(98), 'L');
  assert.equal(pick(104), 'XL');
});

test('a body below the smallest size is flagged as loose with low confidence', () => {
  const fit = computeFit({ garmentType: 'top', availableSizes: sizes, brandChart: null, profile: profile(56), reviewCounts: reviews });
  assert.equal(fit.recommendedSize, 'XS');
  assert.ok(fit.confidence <= 40, `confidence ${fit.confidence}`);
  assert.match(fit.advice, /smaller than the smallest size/);
  assert.doesNotMatch(fit.advice, /regular fit/);
});

test('impossible measurements are rejected, with an inches hint', () => {
  assert.match(rangeError('chestCm', 56)!, /between 65 and 170 cm/);
  assert.match(rangeError('chestCm', 38)!, /38 in is about 97 cm/);
  assert.equal(rangeError('chestCm', 94), null);
  assert.equal(rangeError('weightKg', 95), null);
});

test('unusual combinations produce warnings; normal bodies do not', () => {
  const odd = measurementWarnings({ heightCm: 170, weightKg: 95, chestCm: 70, waistCm: 70, hipCm: 70 });
  assert.ok(odd.some((w) => /chest is unusually small/.test(w)));
  assert.ok(odd.some((w) => /waist is unusually small/.test(w)));
  assert.deepEqual(measurementWarnings({ heightCm: 170, weightKg: 70, chestCm: 94, waistCm: 80, hipCm: 98 }), []);
  assert.deepEqual(measurementWarnings({ heightCm: 160, weightKg: 52, chestCm: 84, waistCm: 66, hipCm: 92 }), []);
  assert.ok(measurementWarnings({ chestCm: 56 }).some((w) => /smaller than any adult size/.test(w)));
});
