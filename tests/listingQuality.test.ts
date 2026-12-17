import test from 'node:test';
import assert from 'node:assert/strict';
import { applySuggestions, auditListing, cleanAttributes, suggestWithRules, type ListingInput } from '../src/lib/listingQuality.ts';

const base: ListingInput = {
  name: 'Champagne Satin Slip Dress',
  description: 'Bias-cut satin midi slip dress. Dress it up for cocktail parties and date nights, or layer a blazer for dinner.',
  category: 'Dresses',
  priceInr: 5900,
  imageUrl: '/uploads/x.jpg',
  colors: ['Champagne', 'Black'],
  sizes: ['XS', 'S', 'M', 'L'],
  fitSpec: { fabric: 'satin', fitType: 'regular' },
};

test('a weak listing scores low and lists blocking problems', () => {
  const a = auditListing({ name: 'KURTA!!', description: 'Editorial garment from verified brand catalog.', category: 'Apparel', priceInr: 1499, colors: [], sizes: ['S', 'M'] });
  assert.ok(a.score < 40, `score ${a.score}`);
  for (const code of ['description_missing', 'colors_missing', 'image_missing', 'fabric_missing']) {
    assert.ok(a.issues.some((i) => i.code === code), code);
  }
  assert.equal(a.issues[0].severity, 'critical');
});

test('size chart errors are caught', () => {
  const a = auditListing({ ...base, sizeChart: { XS: { chest: 82 }, S: { chest: 86 }, M: { chest: 84 } } });
  const chart = a.issues.find((i) => i.code === 'chart_inconsistent');
  assert.ok(chart && /M \(84 cm\) is smaller than S \(86 cm\)/.test(chart.message));
  assert.ok(a.issues.some((i) => i.code === 'chart_incomplete' && i.message.includes('L')));
  assert.ok(!auditListing({ ...base, sizeChart: { XS: { chest: 82 }, S: { chest: 86 }, M: { chest: 90 }, L: { chest: 96 } } }).issues.some((i) => i.field === 'sizeChart'));
});

test('title and category conflicts are flagged and fixed', () => {
  const l = { ...base, name: 'olive linen relaxed shirt', category: 'Bottoms', colors: ['Ivory', 'Charcoal'], description: '', fitSpec: null };
  assert.ok(
    auditListing({ ...l, fitSpec: { fabric: 'satin' } }).issues.some((i) => i.code === 'fabric_mismatch' && i.message.includes('title says linen')),
    'title fabric vs saved fabric',
  );
  assert.ok(auditListing(l).issues.some((i) => i.code === 'category_conflict'));
  const s = suggestWithRules(l);
  assert.equal(s.category, 'Tops');
  assert.equal(s.name, 'Olive Linen Relaxed Shirt');
  assert.equal(s.colors[0], 'Olive', 'the colour in the title is added to the list');
  assert.ok(/olive linen/.test(s.description) && !/ivory linen/.test(s.description));
  assert.ok(!s.tags.includes('bottoms'));
});

test('suggestions improve the score and keep the seller text', () => {
  const s = suggestWithRules(base);
  assert.ok(s.description.startsWith('Bias-cut satin midi slip dress.'), 'keeps the seller description');
  assert.ok(s.description.includes('Care: Dry clean only'));
  assert.ok(s.inferred.includes('care'), 'care is marked as a guess');
  assert.ok(!s.inferred.includes('fabric'), 'fabric came from the fit spec');
  assert.ok(s.tags.length >= 6);
  assert.ok(auditListing(applySuggestions(base, s)).score > auditListing(base).score + 15);
});

test('sizes are de-duplicated and ordered; untrusted attributes are cleaned', () => {
  assert.deepEqual(suggestWithRules({ ...base, sizes: ['m', 'S', 'XL', 'M', 'xs'] }).sizes, ['XS', 'S', 'M', 'XL']);
  assert.deepEqual(cleanAttributes({ fabric: ' linen ', fit: 'Loose', length: 'unknown', occasion: 'Work, festive, unknown', hacker: 'x' }), {
    fabric: 'linen',
    fit: 'relaxed',
    occasion: ['work', 'festive'],
  });
});
