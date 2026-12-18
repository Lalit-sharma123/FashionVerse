import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  canonicalCategory,
  colorSwatch,
  isFashionRelated,
  isLookType,
  normalizeReaction,
  sanitizeWornPieces,
  styleMatch,
  suggestHashtags,
  summarizeReactions,
} from '../src/lib/fashionSocial.ts';

test('legacy reactions map onto the fashion set', () => {
  assert.equal(normalizeReaction('🔥'), '🔥');
  assert.equal(normalizeReaction('✨'), '💡');
  assert.equal(normalizeReaction('💜'), '👗');
  assert.equal(normalizeReaction('😂'), null);
  assert.deepEqual(summarizeReactions(['🔥', '👏', '💜', '😂']), { '🔥': 2, '👗': 1 });
});

test('categories and look types are validated', () => {
  assert.equal(canonicalCategory('streetwear'), 'Streetwear');
  assert.equal(canonicalCategory('Crypto'), null);
  assert.ok(isLookType('fit_check'));
  assert.ok(!isLookType('meme'));
});

test('off-topic posts are detected, fashion posts pass', () => {
  assert.ok(!isFashionRelated({ title: 'My lunch', caption: 'Great pasta today' }));
  assert.ok(isFashionRelated({ title: 'Monday', caption: 'Wore my linen shirt with loafers' }));
  assert.ok(isFashionRelated({ title: 'x', caption: 'y', wornPieces: [{ name: 'Tee', brand: '', category: '', color: '' }] }));
  assert.ok(isFashionRelated({ title: 'x', caption: 'y', taggedProductIds: [3] }));
  assert.ok(isFashionRelated({ title: 'x', caption: 'y', hashtags: ['ootd'] }));
});

test('worn pieces are cleaned and capped', () => {
  const pieces = sanitizeWornPieces([{ name: ' Shirt ', brand: 'B', productId: '4' }, { name: '' }, 'junk', null]);
  assert.deepEqual(pieces, [{ name: 'Shirt', brand: 'B', category: '', color: '', productId: 4 }]);
  assert.equal(sanitizeWornPieces(Array.from({ length: 20 }, () => ({ name: 'a' }))).length, 8);
});

test('hashtag suggestions and style match', () => {
  const tags = suggestHashtags({ lookType: 'ootd', category: 'Ethnic Couture', occasion: 'Wedding' });
  assert.deepEqual(tags, ['ootd', 'ethniccouture', 'weddingstyle', 'fashionverse']);
  assert.equal(styleMatch({ styles: ['Minimalist'] }, { styles: ['minimalist'] }), 100);
  assert.equal(styleMatch({}, { styles: ['x'] }), null);
  const partial = styleMatch({ styles: ['A', 'B'], colors: ['black'] }, { styles: ['A', 'C'], colors: ['white'] })!;
  assert.ok(partial > 0 && partial < 100);
  assert.equal(colorSwatch('Navy Blue'), '#1f2a52');
  assert.equal(colorSwatch('light pink'), '#e89bb5');
  assert.equal(colorSwatch('#abc'), '#abc');
});
