import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac, timingSafeEqual } from 'node:crypto';
import { hasPermission, ROLE_PERMISSIONS, type Permission, type UserRole } from '../src/lib/rbac.ts';

function computeCouponDiscount(
  baseAmountInr: number,
  discountType: 'percent' | 'flat',
  discountValue: number,
): { discountInr: number; finalAmountInr: number } {
  if (baseAmountInr <= 0 || discountValue <= 0) {
    return { discountInr: 0, finalAmountInr: Math.max(0, baseAmountInr) };
  }
  const raw =
    discountType === 'percent'
      ? Math.round((baseAmountInr * discountValue) / 100)
      : discountValue;
  const discountInr = Math.min(baseAmountInr, Math.max(0, raw));
  return {
    discountInr,
    finalAmountInr: Math.max(0, baseAmountInr - discountInr),
  };
}

function splitAffiliateCommission(orderAmountInr: number, ratePct: number): {
  totalCommissionInr: number;
  creatorShareInr: number;
  platformShareInr: number;
} {
  const totalCommissionInr = Math.round((orderAmountInr * ratePct) / 100);
  const creatorShareInr = Math.round(totalCommissionInr * 0.7);
  const platformShareInr = totalCommissionInr - creatorShareInr;
  return { totalCommissionInr, creatorShareInr, platformShareInr };
}

function verifyWebhookSignature(payload: unknown, signature: string, secret: string): boolean {
  const rawBody = JSON.stringify(payload ?? {});
  const expected = createHmac('sha256', secret).update(rawBody).digest('hex');
  if (!signature || signature.length !== expected.length) {
    return false;
  }
  return timingSafeEqual(Buffer.from(signature), Buffer.from(expected));
}

test('RBAC: hasPermission enforces privileges across all 7 roles', () => {
  const allRoles: UserRole[] = [
    'user',
    'creator',
    'brand',
    'stylist',
    'agency',
    'moderator',
    'admin',
  ];
  assert.equal(Object.keys(ROLE_PERMISSIONS).length, allRoles.length);

  assert.equal(hasPermission('user', 'posts:write'), true);
  assert.equal(hasPermission('user', 'creator:monetize'), false);
  assert.equal(hasPermission('user', 'brand:manage'), false);

  assert.equal(hasPermission('creator', 'creator:monetize'), true);
  assert.equal(hasPermission('creator', 'campaigns:create'), false);

  assert.equal(hasPermission('brand', 'brand:manage'), true);
  assert.equal(hasPermission('brand', 'campaigns:create'), true);
  assert.equal(hasPermission('brand', 'moderation:act'), false);

  assert.equal(hasPermission('stylist', 'stylist:manage'), true);
  assert.equal(hasPermission('stylist', 'creator:monetize'), true);
  assert.equal(hasPermission('stylist', 'brand:manage'), false);

  assert.equal(hasPermission('agency', 'brand:manage'), true);
  assert.equal(hasPermission('agency', 'campaigns:create'), true);
  assert.equal(hasPermission('agency', 'wardrobe:use'), false);

  assert.equal(hasPermission('moderator', 'moderation:act'), true);
  assert.equal(hasPermission('moderator', 'admin:full'), false);

  const allPerms: Permission[] = [
    'posts:write',
    'wardrobe:use',
    'ai:use',
    'creator:apply',
    'creator:monetize',
    'brand:manage',
    'campaigns:create',
    'stylist:manage',
    'moderation:act',
    'admin:full',
  ];
  for (const perm of allPerms) {
    assert.equal(hasPermission('admin', perm), true);
  }

  // Unknown role safely falls back to user privileges
  assert.equal(hasPermission('unknown_role', 'posts:write'), true);
  assert.equal(hasPermission('unknown_role', 'admin:full'), false);
});

test('Coupons: percent and flat discounts stay non-negative and bounded', () => {
  const pct = computeCouponDiscount(2499, 'percent', 20);
  assert.equal(pct.discountInr, 500);
  assert.equal(pct.finalAmountInr, 1999);

  const flat = computeCouponDiscount(1499, 'flat', 500);
  assert.equal(flat.discountInr, 500);
  assert.equal(flat.finalAmountInr, 999);

  const cappedFlat = computeCouponDiscount(300, 'flat', 500);
  assert.equal(cappedFlat.discountInr, 300);
  assert.equal(cappedFlat.finalAmountInr, 0);

  const freePlan = computeCouponDiscount(0, 'percent', 20);
  assert.equal(freePlan.discountInr, 0);
  assert.equal(freePlan.finalAmountInr, 0);
});

test('Affiliate Ledger: 70/30 commission split preserves exact sum invariant', () => {
  const sampleOrders = [
    { amount: 4500, rate: 10 },
    { amount: 7999, rate: 12 },
    { amount: 1250, rate: 7 },
    { amount: 99999, rate: 15 },
  ];

  for (const order of sampleOrders) {
    const split = splitAffiliateCommission(order.amount, order.rate);
    assert.equal(split.creatorShareInr + split.platformShareInr, split.totalCommissionInr);
    assert.ok(split.creatorShareInr >= split.platformShareInr);
    assert.ok(split.platformShareInr >= 0);
  }
});

test('Payments Webhook: HMAC-SHA256 verification accepts valid signatures and rejects tampered payloads', () => {
  const secret = 'whsec_test_fashionverse';
  const payload = { event: 'payment.captured', amountInr: 1999, referenceId: 'sub_42' };
  const validSig = createHmac('sha256', secret).update(JSON.stringify(payload)).digest('hex');

  assert.equal(verifyWebhookSignature(payload, validSig, secret), true);
  assert.equal(verifyWebhookSignature({ ...payload, amountInr: 1 }, validSig, secret), false);
  assert.equal(verifyWebhookSignature(payload, '0'.repeat(validSig.length), secret), false);
  assert.equal(verifyWebhookSignature(payload, '', secret), false);
});
