import test from 'node:test';
import assert from 'node:assert/strict';
import { postVisibleTo } from '../src/lib/visibility.ts';
import { restoreSnapshot } from '../src/services/listingAssistantService.ts';

const author = { id: 1, isSuspended: false, isActive: true, privacyPrivate: false };
const post = { authorId: 1, status: 'published', visibility: 'public', scheduledAt: null };
const viewer = { id: 2, role: 'user' };

test('public published post is visible to anyone', () => {
  assert.equal(postVisibleTo(null, post, author, false), true);
  assert.equal(postVisibleTo(viewer, post, author, false), true);
});

test('drafts and removed posts are author-only', () => {
  assert.equal(postVisibleTo(viewer, { ...post, status: 'draft' }, author, true), false);
  assert.equal(postVisibleTo(viewer, { ...post, status: 'removed' }, author, true), false);
  assert.equal(postVisibleTo({ id: 1, role: 'user' }, { ...post, status: 'draft' }, author, false), true);
});

test('followers-only posts and private accounts need a follow', () => {
  assert.equal(postVisibleTo(viewer, { ...post, visibility: 'private' }, author, false), false);
  assert.equal(postVisibleTo(viewer, { ...post, visibility: 'private' }, author, true), true);
  assert.equal(postVisibleTo(viewer, post, { ...author, privacyPrivate: true }, false), false);
  assert.equal(postVisibleTo(null, post, { ...author, privacyPrivate: true }, false), false);
});

test('suspended or deactivated authors are hidden except from staff', () => {
  assert.equal(postVisibleTo(viewer, post, { ...author, isSuspended: true }, true), false);
  assert.equal(postVisibleTo(viewer, post, { ...author, isActive: false }, true), false);
  assert.equal(postVisibleTo({ id: 9, role: 'moderator' }, post, { ...author, isSuspended: true }, false), true);
});

test('scheduled posts appear only once due', () => {
  const now = new Date('2026-06-01T12:00:00Z');
  const future = { ...post, status: 'scheduled', scheduledAt: '2026-06-02T00:00:00Z' };
  const past = { ...post, status: 'scheduled', scheduledAt: '2026-05-31T00:00:00Z' };
  assert.equal(postVisibleTo(viewer, future, author, false, now), false);
  assert.equal(postVisibleTo(viewer, past, author, false, now), true);
});

test('undo restores short original values that new edits would reject', () => {
  const restored = restoreSnapshot({ name: 'Tee', description: 'Short', colors: ['Red'], bogus: 1 });
  assert.deepEqual(restored, { name: 'Tee', description: 'Short', colors: ['Red'] });
  assert.deepEqual(restoreSnapshot(null), {});
  assert.deepEqual(restoreSnapshot(['x']), {});
});
