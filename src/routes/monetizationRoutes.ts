import { Router } from 'express';
import { and, desc, eq, inArray, ne, or, sql } from 'drizzle-orm';
import { createHmac, timingSafeEqual } from 'crypto';
import { db } from '../db/index.ts';
import {
  aiCredits,
  blockedUsers,
  bookings,
  conversationMembers,
  conversations,
  coupons,
  follows,
  ledgerEntries,
  messages,
  notifications,
  payoutRequests,
  platformSettings,
  posts,
  products,
  stylingServices,
  stylists,
  subscriptionPlans,
  subscriptions,
  users,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { ensureSeeded } from '../services/seedService.ts';
import {
  getLedgerBalance,
  getOrCreateLedgerAccount,
  recordBalancedLedgerTransfer,
} from '../services/ledgerService.ts';

export const monetizationRouter = Router();

// --- SUBSCRIPTIONS & PLANS ---

monetizationRouter.get('/subscriptions/plans', async (_req, res) => {
  try {
    await ensureSeeded();
    const plans = await db
      .select()
      .from(subscriptionPlans)
      .where(eq(subscriptionPlans.isActive, true))
      .orderBy(subscriptionPlans.monthlyPriceInr);
    res.json({ plans });
  } catch (err) {
    console.error('Plans fetch error:', err);
    res.status(500).json({ error: 'Failed to load subscription plans.' });
  }
});

monetizationRouter.get('/coupons/validate', async (req, res) => {
  try {
    await ensureSeeded();
    const code = String(req.query.code || '').trim().toUpperCase();
    if (!code) {
      res.status(400).json({ error: 'Enter a promo coupon code.' });
      return;
    }
    const [coupon] = await db.select().from(coupons).where(eq(coupons.code, code)).limit(1);
    if (!coupon || !coupon.isActive || coupon.usedCount >= coupon.maxUses) {
      res.status(404).json({ error: 'Coupon code is invalid or expired.' });
      return;
    }
    if (coupon.expiresAt && new Date(coupon.expiresAt) < new Date()) {
      res.status(400).json({ error: 'This coupon has expired.' });
      return;
    }
    res.json({ coupon });
  } catch (err) {
    console.error('Coupon validate error:', err);
    res.status(500).json({ error: 'Failed to validate coupon.' });
  }
});

monetizationRouter.post('/subscriptions/checkout', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { planSlug, billingCycle, couponCode } = req.body ?? {};
    const cycle = billingCycle === 'yearly' ? 'yearly' : 'monthly';

    const [plan] = await db
      .select()
      .from(subscriptionPlans)
      .where(eq(subscriptionPlans.slug, String(planSlug)))
      .limit(1);

    if (!plan) {
      res.status(404).json({ error: 'Subscription plan not found.' });
      return;
    }

    const baseAmountInr = cycle === 'yearly' ? plan.yearlyPriceInr : plan.monthlyPriceInr;
    let appliedCode = '';
    let discountInr = 0;

    if (typeof couponCode === 'string' && couponCode.trim() && baseAmountInr > 0) {
      const cleanCode = couponCode.trim().toUpperCase();
      const [coupon] = await db.select().from(coupons).where(eq(coupons.code, cleanCode)).limit(1);
      if (coupon && coupon.isActive && coupon.usedCount < coupon.maxUses) {
        appliedCode = coupon.code;
        discountInr =
          coupon.discountType === 'percent'
            ? Math.round((baseAmountInr * coupon.discountValue) / 100)
            : coupon.discountValue;
        discountInr = Math.min(baseAmountInr, Math.max(0, discountInr));
        await db
          .update(coupons)
          .set({ usedCount: sql`${coupons.usedCount} + 1` })
          .where(eq(coupons.id, coupon.id));
      }
    }

    const amountInr = Math.max(0, baseAmountInr - discountInr);
    const periodDays = cycle === 'yearly' ? 365 : 30;
    const periodEnd = new Date(Date.now() + periodDays * 24 * 60 * 60 * 1000);

    const [sub] = await db
      .insert(subscriptions)
      .values({
        userId: user.id,
        planId: plan.id,
        billingCycle: cycle,
        couponCode: appliedCode,
        discountInr,
        status: 'active',
        currentPeriodEnd: periodEnd,
      })
      .returning();

    // Update monthly AI credits allocation
    await db
      .insert(aiCredits)
      .values({ userId: user.id, balance: plan.aiCreditsMonthly, monthlyUsed: 0 })
      .onConflictDoUpdate({
        target: aiCredits.userId,
        set: { balance: plan.aiCreditsMonthly, updatedAt: new Date() },
      });

    if (amountInr > 0) {
      const userBilling = await getOrCreateLedgerAccount(user.id, 'brand_billing');
      const platformRev = await getOrCreateLedgerAccount(null, 'platform_revenue');
      await recordBalancedLedgerTransfer({
        debitAccountId: userBilling.id,
        creditAccountId: platformRev.id,
        amountInr,
        referenceType: 'subscription',
        referenceId: String(sub.id),
        description: `${plan.name} (${cycle}) Subscription${appliedCode ? ` [${appliedCode}]` : ''}`,
        idempotencyKey: `sub_${sub.id}`,
      });
    }

    res.status(201).json({ subscription: sub, plan, discountInr, finalAmountInr: amountInr });
  } catch (err) {
    console.error('Subscription checkout error:', err);
    res.status(500).json({ error: 'Failed to process subscription checkout.' });
  }
});

monetizationRouter.get('/subscriptions/history', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const subRows = await db
      .select({
        id: subscriptions.id,
        status: subscriptions.status,
        billingCycle: subscriptions.billingCycle,
        currentPeriodEnd: subscriptions.currentPeriodEnd,
        createdAt: subscriptions.createdAt,
        planName: subscriptionPlans.name,
        planSlug: subscriptionPlans.slug,
        monthlyPriceInr: subscriptionPlans.monthlyPriceInr,
        yearlyPriceInr: subscriptionPlans.yearlyPriceInr,
      })
      .from(subscriptions)
      .innerJoin(subscriptionPlans, eq(subscriptions.planId, subscriptionPlans.id))
      .where(eq(subscriptions.userId, user.id))
      .orderBy(desc(subscriptions.createdAt))
      .limit(12);

    const billingAcc = await getOrCreateLedgerAccount(user.id, 'brand_billing');
    const invoices = await db
      .select()
      .from(ledgerEntries)
      .where(eq(ledgerEntries.accountId, billingAcc.id))
      .orderBy(desc(ledgerEntries.createdAt))
      .limit(20);

    res.json({ subscriptions: subRows, invoices });
  } catch (err) {
    console.error('Subscription history error:', err);
    res.status(500).json({ error: 'Failed to load billing history.' });
  }
});

monetizationRouter.post('/subscriptions/cancel', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const [latest] = await db
      .select()
      .from(subscriptions)
      .where(and(eq(subscriptions.userId, user.id), eq(subscriptions.status, 'active')))
      .orderBy(desc(subscriptions.createdAt))
      .limit(1);

    if (!latest) {
      res.status(404).json({ error: 'No active paid subscription found.' });
      return;
    }

    const [cancelled] = await db
      .update(subscriptions)
      .set({ status: 'cancelled' })
      .where(eq(subscriptions.id, latest.id))
      .returning();

    res.json({ subscription: cancelled });
  } catch (err) {
    console.error('Subscription cancel error:', err);
    res.status(500).json({ error: 'Failed to cancel subscription.' });
  }
});

// Signed Payment Webhook Verification (Razorpay-compatible HMAC-SHA256)
monetizationRouter.post('/payments/webhook', async (req, res) => {
  try {
    const signature = String(req.headers['x-razorpay-signature'] || '');
    const secret = process.env.PAYMENT_WEBHOOK_SECRET || 'whsec_fashionverse_dev_secret';
    const rawBody = JSON.stringify(req.body ?? {});
    const expected = createHmac('sha256', secret).update(rawBody).digest('hex');

    if (
      !signature ||
      signature.length !== expected.length ||
      !timingSafeEqual(Buffer.from(signature), Buffer.from(expected))
    ) {
      res.status(401).json({ error: 'Invalid payment webhook signature.' });
      return;
    }

    res.json({ verified: true, event: req.body?.event ?? 'payment.captured' });
  } catch (err) {
    console.error('Webhook verification error:', err);
    res.status(500).json({ error: 'Webhook processing failed.' });
  }
});

// --- CREATOR & STYLIST EARNINGS + PAYOUTS (LEDGER-BACKED) ---

monetizationRouter.get('/earnings', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const creatorAcc = await getOrCreateLedgerAccount(user.id, 'creator_payable');
    const stylistAcc = await getOrCreateLedgerAccount(user.id, 'stylist_payable');

    const creatorBalance = await getLedgerBalance(creatorAcc.id);
    const stylistBalance = await getLedgerBalance(stylistAcc.id);
    const availableBalanceInr = creatorBalance + stylistBalance;

    const entries = await db
      .select()
      .from(ledgerEntries)
      .where(
        or(eq(ledgerEntries.accountId, creatorAcc.id), eq(ledgerEntries.accountId, stylistAcc.id)),
      )
      .orderBy(desc(ledgerEntries.createdAt))
      .limit(40);

    const payouts = await db
      .select()
      .from(payoutRequests)
      .where(eq(payoutRequests.userId, user.id))
      .orderBy(desc(payoutRequests.createdAt));

    const pendingPayoutTotal = payouts
      .filter((p) => p.status === 'pending' || p.status === 'approved')
      .reduce((acc, p) => acc + p.amountInr, 0);

    res.json({
      availableBalanceInr,
      withdrawableInr: Math.max(0, availableBalanceInr - pendingPayoutTotal),
      pendingPayoutInr: pendingPayoutTotal,
      ledgerEntries: entries,
      payoutRequests: payouts,
    });
  } catch (err) {
    console.error('Earnings fetch error:', err);
    res.status(500).json({ error: 'Failed to load earnings ledger.' });
  }
});

monetizationRouter.post('/payouts/request', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const amountInr = Number(req.body?.amountInr);
    const payoutMethod = String(req.body?.payoutMethod || '').trim();

    if (!Number.isFinite(amountInr) || amountInr < 100 || !payoutMethod) {
      res.status(400).json({ error: 'Minimum payout is ₹100 with a valid UPI or bank reference.' });
      return;
    }

    const creatorAcc = await getOrCreateLedgerAccount(user.id, 'creator_payable');
    const stylistAcc = await getOrCreateLedgerAccount(user.id, 'stylist_payable');
    const totalBalance = (await getLedgerBalance(creatorAcc.id)) + (await getLedgerBalance(stylistAcc.id));

    const existingPending = await db
      .select()
      .from(payoutRequests)
      .where(and(eq(payoutRequests.userId, user.id), eq(payoutRequests.status, 'pending')));
    const reserved = existingPending.reduce((s, p) => s + p.amountInr, 0);

    if (amountInr > totalBalance - reserved) {
      res.status(400).json({ error: 'Requested payout exceeds your available withdrawable ledger balance.' });
      return;
    }

    const [created] = await db
      .insert(payoutRequests)
      .values({
        userId: user.id,
        amountInr,
        payoutMethod: payoutMethod.slice(0, 120),
        status: 'pending',
      })
      .returning();

    res.status(201).json({ payoutRequest: created });
  } catch (err) {
    console.error('Payout request error:', err);
    res.status(500).json({ error: 'Failed to submit payout request.' });
  }
});

// --- STYLIST MARKETPLACE & BOOKINGS ---

monetizationRouter.get('/stylists', async (_req, res) => {
  try {
    await ensureSeeded();
    const stylistRows = await db
      .select({
        id: stylists.id,
        userId: stylists.userId,
        displayName: users.displayName,
        username: users.username,
        avatarUrl: users.avatarUrl,
        location: users.location,
        specialty: stylists.specialty,
        experienceYears: stylists.experienceYears,
        bio: stylists.bio,
        hourlyRateInr: stylists.hourlyRateInr,
        ratingAvg: stylists.ratingAvg,
        reviewsCount: stylists.reviewsCount,
        availabilitySlots: stylists.availabilitySlots,
        isVerified: stylists.isVerified,
      })
      .from(stylists)
      .innerJoin(users, eq(stylists.userId, users.id));

    const services = await db.select().from(stylingServices);

    res.json({
      stylists: stylistRows.map((s) => ({
        ...s,
        services: services.filter((srv) => srv.stylistId === s.id),
      })),
    });
  } catch (err) {
    console.error('Stylists fetch error:', err);
    res.status(500).json({ error: 'Failed to load stylists.' });
  }
});

monetizationRouter.put('/stylists/me/availability', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const slots = Array.isArray(req.body?.availabilitySlots)
      ? req.body.availabilitySlots.map(String).filter(Boolean).slice(0, 12)
      : [];
    if (slots.length === 0) {
      res.status(400).json({ error: 'Provide at least one availability slot.' });
      return;
    }

    const [updated] = await db
      .insert(stylists)
      .values({
        userId: user.id,
        specialty: 'Personal Editorial Styling',
        bio: user.bio || 'Independent fashion stylist on FashionVerse.',
        hourlyRateInr: 2500,
        availabilitySlots: slots,
      })
      .onConflictDoUpdate({
        target: stylists.userId,
        set: { availabilitySlots: slots },
      })
      .returning();

    res.json({ stylist: updated });
  } catch (err) {
    console.error('Update stylist availability error:', err);
    res.status(500).json({ error: 'Failed to update availability slots.' });
  }
});

monetizationRouter.post('/stylists/services', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { title, description, durationMinutes, priceInr, deliveryMode } = req.body ?? {};
    let [stylist] = await db.select().from(stylists).where(eq(stylists.userId, user.id)).limit(1);

    if (!stylist) {
      [stylist] = await db
        .insert(stylists)
        .values({
          userId: user.id,
          specialty: 'Personal Editorial Styling',
          bio: user.bio || 'Independent fashion stylist on FashionVerse.',
          hourlyRateInr: Number(priceInr || 2500),
        })
        .returning();
    }

    const [service] = await db
      .insert(stylingServices)
      .values({
        stylistId: stylist.id,
        title: String(title).slice(0, 120),
        description: String(description || '').slice(0, 500),
        durationMinutes: Number(durationMinutes || 60),
        priceInr: Number(priceInr || 2500),
        deliveryMode: deliveryMode === 'in_person' ? 'in_person' : 'online',
      })
      .returning();

    res.status(201).json({ service });
  } catch (err) {
    console.error('Create styling service error:', err);
    res.status(500).json({ error: 'Failed to create styling service.' });
  }
});

monetizationRouter.get('/bookings', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const [myStylist] = await db.select().from(stylists).where(eq(stylists.userId, user.id)).limit(1);

    const rows = await db
      .select({
        id: bookings.id,
        serviceId: bookings.serviceId,
        serviceTitle: stylingServices.title,
        stylistId: bookings.stylistId,
        clientUserId: bookings.clientUserId,
        clientName: users.displayName,
        scheduledSlot: bookings.scheduledSlot,
        notes: bookings.notes,
        amountInr: bookings.amountInr,
        platformFeePct: bookings.platformFeePct,
        status: bookings.status,
        reviewRating: bookings.reviewRating,
        reviewText: bookings.reviewText,
        createdAt: bookings.createdAt,
      })
      .from(bookings)
      .innerJoin(stylingServices, eq(bookings.serviceId, stylingServices.id))
      .innerJoin(users, eq(bookings.clientUserId, users.id))
      .orderBy(desc(bookings.createdAt));

    const mine = rows.filter(
      (b) => b.clientUserId === user.id || (myStylist && b.stylistId === myStylist.id),
    );
    res.json({ bookings: mine });
  } catch (err) {
    console.error('Bookings fetch error:', err);
    res.status(500).json({ error: 'Failed to load bookings.' });
  }
});

monetizationRouter.post('/bookings', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { serviceId, scheduledSlot, notes } = req.body ?? {};
    const [service] = await db
      .select()
      .from(stylingServices)
      .where(eq(stylingServices.id, Number(serviceId)))
      .limit(1);

    if (!service) {
      res.status(404).json({ error: 'Styling service not found.' });
      return;
    }

    const [stylist] = await db.select().from(stylists).where(eq(stylists.id, service.stylistId)).limit(1);
    const [feeSetting] = await db
      .select()
      .from(platformSettings)
      .where(eq(platformSettings.key, 'stylist_platform_fee_pct'))
      .limit(1);
    const feePct = feeSetting ? Number(feeSetting.value) : 15;

    const [created] = await db
      .insert(bookings)
      .values({
        serviceId: service.id,
        stylistId: service.stylistId,
        clientUserId: user.id,
        scheduledSlot: String(scheduledSlot || 'Tomorrow, 4:00 PM IST'),
        notes: String(notes || '').slice(0, 400),
        amountInr: service.priceInr,
        platformFeePct: feePct,
        status: 'confirmed',
      })
      .returning();

    // Escrow client payment
    const clientBilling = await getOrCreateLedgerAccount(user.id, 'brand_billing');
    const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow');
    await recordBalancedLedgerTransfer({
      debitAccountId: clientBilling.id,
      creditAccountId: escrowAcc.id,
      amountInr: service.priceInr,
      referenceType: 'booking',
      referenceId: String(created.id),
      description: `Stylist Consultation Escrow: ${service.title}`,
      idempotencyKey: `booking_escrow_${created.id}`,
    });

    if (stylist) {
      await db.insert(notifications).values({
        userId: stylist.userId,
        type: 'booking',
        title: 'New Styling Consultation Booked',
        body: `${user.displayName} booked "${service.title}" for ${created.scheduledSlot}.`,
      });
    }

    res.status(201).json({ booking: created });
  } catch (err) {
    console.error('Create booking error:', err);
    res.status(500).json({ error: 'Failed to create booking.' });
  }
});

monetizationRouter.post('/bookings/:id/complete', requireAuth, async (req: AuthRequest, res) => {
  try {
    const bookingId = Number(req.params.id);
    const { reviewRating, reviewText } = req.body ?? {};
    const [booking] = await db.select().from(bookings).where(eq(bookings.id, bookingId)).limit(1);
    if (!booking) {
      res.status(404).json({ error: 'Booking not found.' });
      return;
    }

    const [stylist] = await db.select().from(stylists).where(eq(stylists.id, booking.stylistId)).limit(1);
    if (!stylist) {
      res.status(404).json({ error: 'Stylist not found.' });
      return;
    }

    if (booking.status !== 'completed') {
      const platformFeeInr = Math.round((booking.amountInr * booking.platformFeePct) / 100);
      const stylistShareInr = booking.amountInr - platformFeeInr;

      const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow');
      const stylistAcc = await getOrCreateLedgerAccount(stylist.userId, 'stylist_payable');
      const platformAcc = await getOrCreateLedgerAccount(null, 'platform_revenue');

      await recordBalancedLedgerTransfer({
        debitAccountId: escrowAcc.id,
        creditAccountId: stylistAcc.id,
        amountInr: stylistShareInr,
        referenceType: 'booking',
        referenceId: String(booking.id),
        description: `Stylist Session Payout (Booking #${booking.id})`,
        idempotencyKey: `booking_stylist_${booking.id}`,
      });

      if (platformFeeInr > 0) {
        await recordBalancedLedgerTransfer({
          debitAccountId: escrowAcc.id,
          creditAccountId: platformAcc.id,
          amountInr: platformFeeInr,
          referenceType: 'booking',
          referenceId: String(booking.id),
          description: `Platform Stylist Commission (${booking.platformFeePct}%)`,
          idempotencyKey: `booking_fee_${booking.id}`,
        });
      }
    }

    const [updated] = await db
      .update(bookings)
      .set({
        status: 'completed',
        reviewRating: reviewRating ? Number(reviewRating) : booking.reviewRating,
        reviewText: reviewText ? String(reviewText).slice(0, 400) : booking.reviewText,
      })
      .where(eq(bookings.id, bookingId))
      .returning();

    if (reviewRating) {
      await db
        .update(stylists)
        .set({ reviewsCount: sql`${stylists.reviewsCount} + 1` })
        .where(eq(stylists.id, stylist.id));
    }

    res.json({ booking: updated });
  } catch (err) {
    console.error('Complete booking error:', err);
    res.status(500).json({ error: 'Failed to complete booking.' });
  }
});

monetizationRouter.post('/bookings/:id/cancel', requireAuth, async (req: AuthRequest, res) => {
  try {
    const bookingId = Number(req.params.id);
    const user = req.dbUser!;
    const [booking] = await db.select().from(bookings).where(eq(bookings.id, bookingId)).limit(1);
    if (!booking) {
      res.status(404).json({ error: 'Booking not found.' });
      return;
    }
    const [stylist] = await db.select().from(stylists).where(eq(stylists.id, booking.stylistId)).limit(1);
    const canCancel =
      booking.clientUserId === user.id || (stylist && stylist.userId === user.id) || user.role === 'admin';
    if (!canCancel) {
      res.status(403).json({ error: 'Unauthorized to cancel this booking.' });
      return;
    }
    if (!['pending', 'confirmed'].includes(booking.status)) {
      res.status(400).json({ error: 'Only upcoming or pending bookings can be cancelled.' });
      return;
    }

    const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow');
    const clientBilling = await getOrCreateLedgerAccount(booking.clientUserId, 'brand_billing');
    await recordBalancedLedgerTransfer({
      debitAccountId: escrowAcc.id,
      creditAccountId: clientBilling.id,
      amountInr: booking.amountInr,
      referenceType: 'booking',
      referenceId: String(booking.id),
      description: `Booking Cancelled Refund (#${booking.id})`,
      idempotencyKey: `booking_cancel_refund_${booking.id}`,
    });

    const [updated] = await db
      .update(bookings)
      .set({ status: 'cancelled' })
      .where(eq(bookings.id, booking.id))
      .returning();

    res.json({ booking: updated });
  } catch (err) {
    console.error('Cancel booking error:', err);
    res.status(500).json({ error: 'Failed to cancel booking.' });
  }
});

// --- REAL-TIME / DIRECT MESSAGING ---

/** True if either user has blocked the other. */
async function isBlockedBetween(a: number, b: number): Promise<boolean> {
  const [row] = await db
    .select({ id: blockedUsers.id })
    .from(blockedUsers)
    .where(
      or(
        and(eq(blockedUsers.blockerId, a), eq(blockedUsers.blockedId, b)),
        and(eq(blockedUsers.blockerId, b), eq(blockedUsers.blockedId, a)),
      ),
    )
    .limit(1);
  return Boolean(row);
}

monetizationRouter.get('/messages/conversations', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const memberships = await db
      .select({ conversationId: conversationMembers.conversationId })
      .from(conversationMembers)
      .where(eq(conversationMembers.userId, user.id));
    const convIds = memberships.map((m) => m.conversationId);

    // People you can start a chat with: accounts you follow first, then other active members.
    const followedRows = await db
      .select({ id: follows.followingId })
      .from(follows)
      .where(eq(follows.followerId, user.id));
    const followedIds = new Set(followedRows.map((f) => f.id));
    const directoryRows = await db
      .select({
        id: users.id,
        username: users.username,
        displayName: users.displayName,
        avatarUrl: users.avatarUrl,
        role: users.role,
      })
      .from(users)
      .where(and(ne(users.id, user.id), eq(users.isSuspended, false)))
      .orderBy(desc(users.createdAt))
      .limit(60);
    const directory = [...directoryRows].sort(
      (a, b) => Number(followedIds.has(b.id)) - Number(followedIds.has(a.id)),
    );

    if (convIds.length === 0) {
      res.json({ conversations: [], directory });
      return;
    }

    const [convRows, memberRows, lastRows, unreadRows] = await Promise.all([
      db.select().from(conversations).where(inArray(conversations.id, convIds)),
      db
        .select({
          conversationId: conversationMembers.conversationId,
          id: users.id,
          username: users.username,
          displayName: users.displayName,
          avatarUrl: users.avatarUrl,
          isVerified: users.isVerified,
        })
        .from(conversationMembers)
        .innerJoin(users, eq(conversationMembers.userId, users.id))
        .where(and(inArray(conversationMembers.conversationId, convIds), ne(conversationMembers.userId, user.id))),
      db
        .selectDistinctOn([messages.conversationId], {
          conversationId: messages.conversationId,
          content: messages.content,
          senderId: messages.senderId,
          createdAt: messages.createdAt,
        })
        .from(messages)
        .where(inArray(messages.conversationId, convIds))
        .orderBy(messages.conversationId, desc(messages.createdAt)),
      db
        .select({ conversationId: messages.conversationId, count: sql<number>`count(*)::int` })
        .from(messages)
        .where(
          and(
            inArray(messages.conversationId, convIds),
            ne(messages.senderId, user.id),
            eq(messages.isRead, false),
          ),
        )
        .groupBy(messages.conversationId),
    ]);

    const lastByConv = new Map(lastRows.map((m) => [m.conversationId, m]));
    const unreadByConv = new Map(unreadRows.map((u) => [u.conversationId, u.count]));
    const list = convRows
      .map((c) => {
        const members = memberRows.filter((m) => m.conversationId === c.id).map(({ conversationId: _c, ...m }) => m);
        const last = lastByConv.get(c.id) ?? null;
        return {
          ...c,
          members,
          lastMessage: last
            ? { content: last.content, senderId: last.senderId, createdAt: last.createdAt }
            : null,
          unreadCount: unreadByConv.get(c.id) ?? 0,
          updatedAt: last?.createdAt ?? c.createdAt,
        };
      })
      .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());

    res.json({ conversations: list, directory });
  } catch (err) {
    console.error('Conversations fetch error:', err);
    res.status(500).json({ error: 'Failed to load conversations.' });
  }
});

monetizationRouter.post('/messages/conversations', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const recipientUserId = Number(req.body?.recipientUserId);
    const title = String(req.body?.title || '');
    if (!recipientUserId) {
      res.status(400).json({ error: 'Recipient user ID is required.' });
      return;
    }
    if (recipientUserId === user.id) {
      res.status(400).json({ error: 'You cannot message yourself.' });
      return;
    }

    const [recipient] = await db.select().from(users).where(eq(users.id, recipientUserId)).limit(1);
    if (!recipient || recipient.isSuspended) {
      res.status(404).json({ error: 'Recipient not found.' });
      return;
    }
    if (await isBlockedBetween(user.id, recipient.id)) {
      res.status(403).json({ error: 'You cannot message this account.' });
      return;
    }

    // Reuse the existing one-to-one chat with this person instead of opening a duplicate.
    const shared = await db
      .select({ id: conversations.id })
      .from(conversations)
      .innerJoin(conversationMembers, eq(conversationMembers.conversationId, conversations.id))
      .where(and(eq(conversations.isGroup, false), inArray(conversationMembers.userId, [user.id, recipient.id])))
      .groupBy(conversations.id)
      .having(sql`count(distinct ${conversationMembers.userId}) = 2`);
    if (shared.length) {
      const [existing] = await db.select().from(conversations).where(eq(conversations.id, shared[0].id));
      res.json({ conversation: existing });
      return;
    }

    const conv = await db.transaction(async (tx) => {
      const [created] = await tx
        .insert(conversations)
        .values({
          title: title || `${user.displayName} & ${recipient.displayName}`,
          isGroup: false,
        })
        .returning();
      await tx.insert(conversationMembers).values([
        { conversationId: created.id, userId: user.id },
        { conversationId: created.id, userId: recipient.id },
      ]);
      return created;
    });

    res.status(201).json({ conversation: conv });
  } catch (err) {
    console.error('Create conversation error:', err);
    res.status(500).json({ error: 'Failed to start conversation.' });
  }
});

monetizationRouter.get('/messages/:conversationId', requireAuth, async (req: AuthRequest, res) => {
  try {
    const conversationId = Number(req.params.conversationId);
    const q = String(req.query.q || '').trim().toLowerCase();
    const [member] = await db
      .select()
      .from(conversationMembers)
      .where(
        and(
          eq(conversationMembers.conversationId, conversationId),
          eq(conversationMembers.userId, req.dbUser!.id),
        ),
      )
      .limit(1);

    if (!member) {
      res.status(403).json({ error: 'Access denied to this conversation.' });
      return;
    }

    // Mark incoming messages read for this viewer
    await db
      .update(messages)
      .set({ isRead: true })
      .where(
        and(
          eq(messages.conversationId, conversationId),
          eq(messages.isRead, false),
          ne(messages.senderId, req.dbUser!.id),
        ),
      );

    const msgs = await db
      .select({
        id: messages.id,
        senderId: messages.senderId,
        senderName: users.displayName,
        senderAvatarUrl: users.avatarUrl,
        content: messages.content,
        sharedPostId: messages.sharedPostId,
        sharedProductId: messages.sharedProductId,
        isRead: messages.isRead,
        createdAt: messages.createdAt,
      })
      .from(messages)
      .innerJoin(users, eq(messages.senderId, users.id))
      .where(eq(messages.conversationId, conversationId))
      .orderBy(messages.createdAt);

    const postIds = [...new Set(msgs.map((m) => m.sharedPostId).filter((v): v is number => v !== null))];
    const productIds = [...new Set(msgs.map((m) => m.sharedProductId).filter((v): v is number => v !== null))];
    const [allPosts, allProducts] = await Promise.all([
      postIds.length
        ? db.select({ id: posts.id, title: posts.title, imageUrl: posts.imageUrl }).from(posts).where(inArray(posts.id, postIds))
        : Promise.resolve([]),
      productIds.length
        ? db
            .select({ id: products.id, name: products.name, priceInr: products.priceInr, imageUrl: products.imageUrl })
            .from(products)
            .where(inArray(products.id, productIds))
        : Promise.resolve([]),
    ]);
    const postMap = new Map(allPosts.map((p) => [p.id, p]));
    const productMap = new Map(allProducts.map((p) => [p.id, p]));

    const enriched = msgs
      .filter((m) => !q || m.content.toLowerCase().includes(q) || m.senderName.toLowerCase().includes(q))
      .map((m) => ({
        ...m,
        sharedPost: m.sharedPostId ? postMap.get(m.sharedPostId) ?? null : null,
        sharedProduct: m.sharedProductId ? productMap.get(m.sharedProductId) ?? null : null,
      }));

    res.json({ messages: enriched });
  } catch (err) {
    console.error('Messages fetch error:', err);
    res.status(500).json({ error: 'Failed to load messages.' });
  }
});

monetizationRouter.post('/messages/:conversationId', requireAuth, async (req: AuthRequest, res) => {
  try {
    const conversationId = Number(req.params.conversationId);
    const content = String(req.body?.content || '').trim();
    const sharedPostId = req.body?.sharedPostId ? Number(req.body.sharedPostId) : null;
    const sharedProductId = req.body?.sharedProductId ? Number(req.body.sharedProductId) : null;

    if (!content && !sharedPostId && !sharedProductId) {
      res.status(400).json({ error: 'Message content or shared item is required.' });
      return;
    }

    const [member] = await db
      .select()
      .from(conversationMembers)
      .where(
        and(
          eq(conversationMembers.conversationId, conversationId),
          eq(conversationMembers.userId, req.dbUser!.id),
        ),
      )
      .limit(1);

    if (!member) {
      res.status(403).json({ error: 'Access denied to this conversation.' });
      return;
    }

    const others = await db
      .select({ userId: conversationMembers.userId })
      .from(conversationMembers)
      .where(and(eq(conversationMembers.conversationId, conversationId), ne(conversationMembers.userId, req.dbUser!.id)));
    for (const o of others) {
      if (await isBlockedBetween(req.dbUser!.id, o.userId)) {
        res.status(403).json({ error: 'You cannot message this account.' });
        return;
      }
    }

    const [created] = await db
      .insert(messages)
      .values({
        conversationId,
        senderId: req.dbUser!.id,
        content: (content || (sharedPostId ? 'Shared a Lookbook post' : 'Shared a catalog piece')).slice(0, 1000),
        sharedPostId,
        sharedProductId,
      })
      .returning();

    res.status(201).json({
      message: {
        ...created,
        senderName: req.dbUser!.displayName,
      },
    });
  } catch (err) {
    console.error('Send message error:', err);
    res.status(500).json({ error: 'Failed to send message.' });
  }
});

// Public alias for optional browsing
export { optionalAuth };
