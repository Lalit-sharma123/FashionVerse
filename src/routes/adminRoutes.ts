import { Router } from 'express';
import { and, count, desc, eq, sql } from 'drizzle-orm';
import { ROLE_PERMISSIONS } from '../lib/rbac.ts';
import { db } from '../db/index.ts';
import {
  adCampaigns,
  aiRequests,
  auditLogs,
  bookings,
  brands,
  campaigns,
  collaborations,
  coupons,
  disputes,
  ledgerAccounts,
  ledgerEntries,
  notifications,
  payoutRequests,
  platformSettings,
  posts,
  reports,
  subscriptions,
  supportTickets,
  users,
  verificationRequests,
} from '../db/schema.ts';
import { requireAuth, requirePermission, type AuthRequest } from '../middleware/auth.ts';
import {
  getLedgerBalance,
  getOrCreateLedgerAccount,
  lockLedgerAccount,
  recordBalancedLedgerTransfer,
} from '../services/ledgerService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const adminRouter = validateIdParams(Router());

adminRouter.use(requireAuth);

adminRouter.get('/overview', requirePermission('moderation:act'), async (_req, res) => {
  try {
    const [
      [{ value: totalUsers }],
      [{ value: totalPosts }],
      [{ value: activeCampaigns }],
      [{ value: verifiedBrands }],
      [{ value: activeSubs }],
      [{ value: openReports }],
      [{ value: openDisputesCount }],
      [{ value: pendingPayoutsCount }],
      [{ value: totalAiCalls }],
      [{ value: openTickets }],
      [{ value: activeAds }],
      [{ value: totalBookings }],
    ] = await Promise.all([
      db.select({ value: count() }).from(users),
      db.select({ value: count() }).from(posts),
      db.select({ value: count() }).from(campaigns),
      db.select({ value: count() }).from(brands).where(eq(brands.isVerified, true)),
      db.select({ value: count() }).from(subscriptions).where(eq(subscriptions.status, 'active')),
      db.select({ value: count() }).from(reports).where(eq(reports.status, 'open')),
      db.select({ value: count() }).from(disputes).where(eq(disputes.status, 'open')),
      db.select({ value: count() }).from(payoutRequests).where(eq(payoutRequests.status, 'pending')),
      db.select({ value: count() }).from(aiRequests),
      db.select({ value: count() }).from(supportTickets).where(eq(supportTickets.status, 'open')),
      db.select({ value: count() }).from(adCampaigns).where(eq(adCampaigns.status, 'active')),
      db.select({ value: count() }).from(bookings),
    ]);

    const platformRevAcc = await getOrCreateLedgerAccount(null, 'platform_revenue');
    // Sum the whole account in SQL (not just the latest entries) so the total is always right.
    const bySource = await db
      .select({
        referenceType: ledgerEntries.referenceType,
        credits: sql<number>`coalesce(sum(case when ${ledgerEntries.direction} = 'credit' then ${ledgerEntries.amountInr} else 0 end), 0)::bigint`,
        debits: sql<number>`coalesce(sum(case when ${ledgerEntries.direction} = 'debit' then ${ledgerEntries.amountInr} else 0 end), 0)::bigint`,
      })
      .from(ledgerEntries)
      .where(eq(ledgerEntries.accountId, platformRevAcc.id))
      .groupBy(ledgerEntries.referenceType);

    const recentRevenue = await db
      .select()
      .from(ledgerEntries)
      .where(eq(ledgerEntries.accountId, platformRevAcc.id))
      .orderBy(desc(ledgerEntries.createdAt))
      .limit(12);

    const totalRevenueInr = bySource.reduce((sum, r) => sum + Number(r.credits) - Number(r.debits), 0);
    const revenueBySource = Object.fromEntries(bySource.map((r) => [r.referenceType, Number(r.credits)]));

    res.json({
      metrics: {
        totalUsers: Number(totalUsers),
        totalPosts: Number(totalPosts),
        activeCampaigns: Number(activeCampaigns),
        verifiedBrands: Number(verifiedBrands),
        activeSubscriptions: Number(activeSubs),
        openReports: Number(openReports),
        openDisputes: Number(openDisputesCount),
        pendingPayouts: Number(pendingPayoutsCount),
        totalAiCalls: Number(totalAiCalls),
        openTickets: Number(openTickets),
        activeAds: Number(activeAds),
        totalBookings: Number(totalBookings),
        estimatedMrrInr: Number(activeSubs) * 799,
        totalPlatformRevenueInr: totalRevenueInr,
      },
      revenueBySource,
      recentRevenueEntries: recentRevenue,
    });
  } catch (err) {
    console.error('Admin overview error:', err);
    res.status(500).json({ error: 'Failed to load admin overview.' });
  }
});

adminRouter.get('/users', requirePermission('admin:full'), async (_req, res) => {
  try {
    const rows = await db.select().from(users).orderBy(desc(users.createdAt)).limit(100);
    res.json({ users: rows });
  } catch (err) {
    console.error('Admin users fetch error:', err);
    res.status(500).json({ error: 'Failed to load users.' });
  }
});

adminRouter.patch('/users/:id', requirePermission('admin:full'), async (req: AuthRequest, res) => {
  try {
    const targetId = Number(req.params.id);
    const { role, isVerified, isSuspended } = req.body ?? {};
    if (role !== undefined && !(typeof role === 'string' && role in ROLE_PERMISSIONS)) {
      res.status(400).json({ error: `Role must be one of: ${Object.keys(ROLE_PERMISSIONS).join(', ')}.` });
      return;
    }
    if (targetId === req.dbUser!.id && ((role !== undefined && role !== 'admin') || isSuspended === true)) {
      res.status(400).json({ error: "You can't demote or suspend your own admin account." });
      return;
    }

    const [existing] = await db.select().from(users).where(eq(users.id, targetId)).limit(1);
    if (!existing) {
      res.status(404).json({ error: 'User not found.' });
      return;
    }

    const [updated] = await db
      .update(users)
      .set({
        role: typeof role === 'string' ? role : existing.role,
        isVerified: typeof isVerified === 'boolean' ? isVerified : existing.isVerified,
        isSuspended: typeof isSuspended === 'boolean' ? isSuspended : existing.isSuspended,
        updatedAt: new Date(),
      })
      .where(eq(users.id, targetId))
      .returning();

    await db.insert(auditLogs).values({
      actorUserId: req.dbUser!.id,
      action: 'user.update_rbac',
      entityType: 'user',
      entityId: String(targetId),
      details: { role: updated.role, isVerified: updated.isVerified, isSuspended: updated.isSuspended },
    });

    res.json({ user: updated });
  } catch (err) {
    console.error('Admin user update error:', err);
    res.status(500).json({ error: 'Failed to update user.' });
  }
});

adminRouter.get('/verifications', requirePermission('moderation:act'), async (_req, res) => {
  try {
    const rows = await db
      .select({
        id: verificationRequests.id,
        userId: verificationRequests.userId,
        userName: users.displayName,
        username: users.username,
        targetRole: verificationRequests.targetRole,
        businessName: verificationRequests.businessName,
        portfolioUrl: verificationRequests.portfolioUrl,
        notes: verificationRequests.notes,
        status: verificationRequests.status,
        createdAt: verificationRequests.createdAt,
      })
      .from(verificationRequests)
      .innerJoin(users, eq(verificationRequests.userId, users.id))
      .orderBy(desc(verificationRequests.createdAt));

    res.json({ verifications: rows });
  } catch (err) {
    console.error('Verifications fetch error:', err);
    res.status(500).json({ error: 'Failed to load verification requests.' });
  }
});

adminRouter.post(
  '/verifications/:id/decide',
  requirePermission('admin:full'),
  async (req: AuthRequest, res) => {
    try {
      const id = Number(req.params.id);
      const decision = req.body?.decision === 'approved' ? 'approved' : 'rejected';

      const [verif] = await db
        .select()
        .from(verificationRequests)
        .where(eq(verificationRequests.id, id))
        .limit(1);

      if (!verif) {
        res.status(404).json({ error: 'Verification request not found.' });
        return;
      }

      const [updated] = await db
        .update(verificationRequests)
        .set({ status: decision, reviewedByUserId: req.dbUser!.id })
        .where(and(eq(verificationRequests.id, id), eq(verificationRequests.status, 'pending')))
        .returning();
      if (!updated) {
        res.status(409).json({ error: `This request was already ${verif.status}.` });
        return;
      }

      if (decision === 'approved') {
        const [target] = await db.select({ role: users.role }).from(users).where(eq(users.id, verif.userId)).limit(1);
        // Never lower a staff account's role through an old verification request.
        const keepRole = target && ['admin', 'moderator'].includes(target.role);
        await db
          .update(users)
          .set({ role: keepRole ? target.role : verif.targetRole, isVerified: true, updatedAt: new Date() })
          .where(eq(users.id, verif.userId));

        if (verif.targetRole === 'brand') {
          await db
            .update(brands)
            .set({ isVerified: true })
            .where(eq(brands.ownerUserId, verif.userId));
        }

        await db.insert(notifications).values({
          userId: verif.userId,
          type: 'verification',
          title: 'Verification Approved',
          body: `Your ${verif.targetRole} verification has been approved.`,
        });
      }

      await db.insert(auditLogs).values({
        actorUserId: req.dbUser!.id,
        action: `verification.${decision}`,
        entityType: 'verification_request',
        entityId: String(id),
        details: { targetRole: verif.targetRole, userId: verif.userId },
      });

      res.json({ verification: updated });
    } catch (err) {
      console.error('Decide verification error:', err);
      res.status(500).json({ error: 'Failed to process verification decision.' });
    }
  },
);

adminRouter.get('/reports', requirePermission('moderation:act'), async (_req, res) => {
  try {
    const rows = await db.select().from(reports).orderBy(desc(reports.createdAt)).limit(50);
    res.json({ reports: rows });
  } catch (err) {
    console.error('Reports fetch error:', err);
    res.status(500).json({ error: 'Failed to load moderation reports.' });
  }
});

adminRouter.post(
  '/reports/:id/resolve',
  requirePermission('moderation:act'),
  async (req: AuthRequest, res) => {
    try {
      const id = Number(req.params.id);
      const { status, resolutionNotes, removeTargetPost } = req.body ?? {};
      const [report] = await db.select().from(reports).where(eq(reports.id, id)).limit(1);
      if (!report) {
        res.status(404).json({ error: 'Report not found.' });
        return;
      }

      const [updated] = await db
        .update(reports)
        .set({
          status: status === 'dismissed' ? 'dismissed' : 'resolved',
          resolutionNotes: String(resolutionNotes || 'Reviewed by moderation team.'),
          resolvedByUserId: req.dbUser!.id,
        })
        .where(eq(reports.id, id))
        .returning();

      if (removeTargetPost && report.targetType === 'post') {
        await db.update(posts).set({ status: 'removed' }).where(eq(posts.id, report.targetId));
      }

      await db.insert(auditLogs).values({
        actorUserId: req.dbUser!.id,
        action: 'moderation.resolve_report',
        entityType: 'report',
        entityId: String(id),
        details: { status: updated.status, removeTargetPost: Boolean(removeTargetPost) },
      });

      res.json({ report: updated });
    } catch (err) {
      console.error('Resolve report error:', err);
      res.status(500).json({ error: 'Failed to resolve report.' });
    }
  },
);

adminRouter.get('/disputes', requirePermission('moderation:act'), async (_req, res) => {
  try {
    const rows = await db
      .select({
        id: disputes.id,
        collaborationId: disputes.collaborationId,
        reason: disputes.reason,
        status: disputes.status,
        outcome: disputes.outcome,
        resolutionNotes: disputes.resolutionNotes,
        createdAt: disputes.createdAt,
        campaignTitle: campaigns.title,
        brandName: brands.name,
        agreedAmountInr: collaborations.agreedAmountInr,
        raisedByName: users.displayName,
      })
      .from(disputes)
      .innerJoin(collaborations, eq(disputes.collaborationId, collaborations.id))
      .innerJoin(campaigns, eq(collaborations.campaignId, campaigns.id))
      .innerJoin(brands, eq(collaborations.brandId, brands.id))
      .innerJoin(users, eq(disputes.raisedByUserId, users.id))
      .orderBy(desc(disputes.createdAt));

    res.json({ disputes: rows });
  } catch (err) {
    console.error('Admin disputes fetch error:', err);
    res.status(500).json({ error: 'Failed to load disputes.' });
  }
});

adminRouter.post(
  '/disputes/:id/resolve',
  requirePermission('admin:full'),
  async (req: AuthRequest, res) => {
    try {
      const id = Number(req.params.id);
      const outcome = req.body?.outcome === 'refund_brand' ? 'refund_brand' : 'release_creator';
      const resolutionNotes = String(req.body?.resolutionNotes || 'Resolved by FashionVerse Administration.');

      const [dispute] = await db.select().from(disputes).where(eq(disputes.id, id)).limit(1);
      if (!dispute || dispute.status !== 'open') {
        res.status(404).json({ error: 'Open dispute not found.' });
        return;
      }

      const [collab] = await db
        .select()
        .from(collaborations)
        .where(eq(collaborations.id, dispute.collaborationId))
        .limit(1);
      if (!collab) {
        res.status(404).json({ error: 'Associated collaboration not found.' });
        return;
      }
      const [brand] = await db.select().from(brands).where(eq(brands.id, collab.brandId)).limit(1);
      if (!brand) {
        res.status(404).json({ error: 'Brand for this collaboration no longer exists.' });
        return;
      }

      // Claim the dispute first, then move escrow, all in one transaction: two admins choosing
      // different outcomes at once can no longer both pay out.
      const updated = await db.transaction(async (tx) => {
        const [claimed] = await tx
          .update(disputes)
          .set({
            status: 'resolved',
            outcome,
            resolutionNotes: resolutionNotes.slice(0, 500),
            resolvedByUserId: req.dbUser!.id,
          })
          .where(and(eq(disputes.id, id), eq(disputes.status, 'open')))
          .returning();
        if (!claimed) return null;

        const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow', tx);
        if (outcome === 'release_creator') {
          const feeInr = Math.round((collab.agreedAmountInr * collab.platformFeePct) / 100);
          const creatorInr = collab.agreedAmountInr - feeInr;
          const creatorAcc = await getOrCreateLedgerAccount(collab.creatorId, 'creator_payable', tx);
          const platformAcc = await getOrCreateLedgerAccount(null, 'platform_revenue', tx);
          if (creatorInr > 0) {
            await recordBalancedLedgerTransfer(
              {
                debitAccountId: escrowAcc.id,
                creditAccountId: creatorAcc.id,
                amountInr: creatorInr,
                referenceType: 'campaign',
                referenceId: String(collab.id),
                description: `Dispute Released to Creator (Collab #${collab.id})`,
                idempotencyKey: `dispute_creator_${dispute.id}`,
              },
              tx,
            );
          }
          if (feeInr > 0) {
            await recordBalancedLedgerTransfer(
              {
                debitAccountId: escrowAcc.id,
                creditAccountId: platformAcc.id,
                amountInr: feeInr,
                referenceType: 'campaign',
                referenceId: String(collab.id),
                description: `Dispute Platform Fee (Collab #${collab.id})`,
                idempotencyKey: `dispute_fee_${dispute.id}`,
              },
              tx,
            );
          }
          await tx.update(collaborations).set({ status: 'completed', updatedAt: new Date() }).where(eq(collaborations.id, collab.id));
        } else {
          const brandBilling = await getOrCreateLedgerAccount(brand.ownerUserId, 'brand_billing', tx);
          await recordBalancedLedgerTransfer(
            {
              debitAccountId: escrowAcc.id,
              creditAccountId: brandBilling.id,
              amountInr: collab.agreedAmountInr,
              referenceType: 'campaign',
              referenceId: String(collab.id),
              description: `Dispute Refunded to Brand (Collab #${collab.id})`,
              idempotencyKey: `dispute_refund_${dispute.id}`,
            },
            tx,
          );
          await tx
            .update(campaigns)
            .set({ spentInr: sql`GREATEST(0, ${campaigns.spentInr} - ${collab.agreedAmountInr})` })
            .where(eq(campaigns.id, collab.campaignId));
          await tx.update(collaborations).set({ status: 'cancelled', updatedAt: new Date() }).where(eq(collaborations.id, collab.id));
        }
        return claimed;
      });
      if (!updated) {
        res.status(409).json({ error: 'This dispute was already resolved.' });
        return;
      }

      await db.insert(auditLogs).values({
        actorUserId: req.dbUser!.id,
        action: `dispute.${outcome}`,
        entityType: 'dispute',
        entityId: String(id),
        details: { collaborationId: collab.id, resolutionNotes },
      });

      res.json({ dispute: updated });
    } catch (err) {
      console.error('Resolve dispute error:', err);
      res.status(500).json({ error: 'Failed to resolve dispute.' });
    }
  },
);

adminRouter.get('/payouts', requirePermission('admin:full'), async (_req, res) => {
  try {
    const rows = await db
      .select({
        id: payoutRequests.id,
        userId: payoutRequests.userId,
        displayName: users.displayName,
        username: users.username,
        amountInr: payoutRequests.amountInr,
        payoutMethod: payoutRequests.payoutMethod,
        status: payoutRequests.status,
        createdAt: payoutRequests.createdAt,
      })
      .from(payoutRequests)
      .innerJoin(users, eq(payoutRequests.userId, users.id))
      .orderBy(desc(payoutRequests.createdAt));

    res.json({ payouts: rows });
  } catch (err) {
    console.error('Admin payouts error:', err);
    res.status(500).json({ error: 'Failed to load payout queue.' });
  }
});

class PayoutError extends Error {}

adminRouter.post('/payouts/:id/process', requirePermission('admin:full'), async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    const action = req.body?.action === 'rejected' ? 'rejected' : 'paid';

    const [payout] = await db.select().from(payoutRequests).where(eq(payoutRequests.id, id)).limit(1);
    if (!payout || payout.status !== 'pending') {
      res.status(400).json({ error: 'Pending payout request not found.' });
      return;
    }

    // Claim pending -> paid/rejected first, so two admins can't both act on the same request.
    const updated = await db.transaction(async (tx) => {
      const [claimed] = await tx
        .update(payoutRequests)
        .set({ status: action, processedByUserId: req.dbUser!.id })
        .where(and(eq(payoutRequests.id, id), eq(payoutRequests.status, 'pending')))
        .returning();
      if (!claimed || action !== 'paid') return claimed ?? null;

      // Requests are checked against creator + stylist earnings combined, so pay out of both accounts.
      const creatorAcc = await getOrCreateLedgerAccount(payout.userId, 'creator_payable', tx);
      const stylistAcc = await getOrCreateLedgerAccount(payout.userId, 'stylist_payable', tx);
      const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow', tx);
      await lockLedgerAccount(tx, creatorAcc.id);
      const creatorBal = Math.max(0, await getLedgerBalance(creatorAcc.id, tx));
      const stylistBal = Math.max(0, await getLedgerBalance(stylistAcc.id, tx));
      if (creatorBal + stylistBal < payout.amountInr) throw new PayoutError('This user no longer has enough earnings for this payout.');
      const fromCreator = Math.min(creatorBal, payout.amountInr);
      const fromStylist = payout.amountInr - fromCreator;
      const legs: Array<[number, number, string]> = [
        [creatorAcc.id, fromCreator, `payout_disburse_${payout.id}`],
        [stylistAcc.id, fromStylist, `payout_disburse_stylist_${payout.id}`],
      ];
      for (const [accountId, amount, key] of legs) {
        if (amount <= 0) continue;
        await recordBalancedLedgerTransfer(
          {
            debitAccountId: accountId,
            creditAccountId: escrowAcc.id,
            amountInr: amount,
            referenceType: 'payout',
            referenceId: String(payout.id),
            description: `Payout Disbursed (${payout.payoutMethod})`,
            idempotencyKey: key,
          },
          tx,
        );
      }
      return claimed;
    });
    if (!updated) {
      res.status(409).json({ error: 'This payout request was already processed.' });
      return;
    }

    await db.insert(auditLogs).values({
      actorUserId: req.dbUser!.id,
      action: `payout.${action}`,
      entityType: 'payout_request',
      entityId: String(id),
      details: { amountInr: payout.amountInr, userId: payout.userId },
    });

    res.json({ payout: updated });
  } catch (err) {
    if (err instanceof PayoutError) {
      res.status(400).json({ error: err.message });
      return;
    }
    console.error('Process payout error:', err);
    res.status(500).json({ error: 'Failed to process payout.' });
  }
});

adminRouter.get('/settings', requirePermission('admin:full'), async (_req, res) => {
  try {
    const settings = await db.select().from(platformSettings).orderBy(platformSettings.key);
    const logs = await db.select().from(auditLogs).orderBy(desc(auditLogs.createdAt)).limit(30);
    res.json({ settings, auditLogs: logs });
  } catch (err) {
    console.error('Admin settings error:', err);
    res.status(500).json({ error: 'Failed to load settings.' });
  }
});

adminRouter.put('/settings', requirePermission('admin:full'), async (req: AuthRequest, res) => {
  try {
    const { key, value, description } = req.body ?? {};
    if (!key || value === undefined) {
      res.status(400).json({ error: 'Key and value are required.' });
      return;
    }

    const [updated] = await db
      .insert(platformSettings)
      .values({
        key: String(key),
        value: String(value),
        description: String(description || 'Configured via Admin Console'),
        updatedByUserId: req.dbUser!.id,
      })
      .onConflictDoUpdate({
        target: platformSettings.key,
        set: { value: String(value), updatedByUserId: req.dbUser!.id, updatedAt: new Date() },
      })
      .returning();

    await db.insert(auditLogs).values({
      actorUserId: req.dbUser!.id,
      action: 'platform_setting.update',
      entityType: 'platform_settings',
      entityId: String(key),
      details: { newValue: String(value) },
    });

    res.json({ setting: updated });
  } catch (err) {
    console.error('Update setting error:', err);
    res.status(500).json({ error: 'Failed to update platform setting.' });
  }
});

// Support Tickets Moderation Queue
adminRouter.get('/tickets', requirePermission('moderation:act'), async (_req, res) => {
  try {
    const rows = await db
      .select({
        id: supportTickets.id,
        userId: supportTickets.userId,
        userName: users.displayName,
        userEmail: users.email,
        subject: supportTickets.subject,
        category: supportTickets.category,
        priority: supportTickets.priority,
        message: supportTickets.message,
        status: supportTickets.status,
        adminReply: supportTickets.adminReply,
        createdAt: supportTickets.createdAt,
        updatedAt: supportTickets.updatedAt,
      })
      .from(supportTickets)
      .innerJoin(users, eq(supportTickets.userId, users.id))
      .orderBy(desc(supportTickets.createdAt));

    res.json({ tickets: rows });
  } catch (err) {
    console.error('Admin tickets fetch error:', err);
    res.status(500).json({ error: 'Failed to load support tickets.' });
  }
});

adminRouter.post('/tickets/:id/resolve', requirePermission('moderation:act'), async (req: AuthRequest, res) => {
  try {
    const ticketId = Number(req.params.id);
    const { status, adminReply } = req.body ?? {};
    const nextStatus = ['in_progress', 'resolved'].includes(String(status)) ? String(status) : 'resolved';

    const [updated] = await db
      .update(supportTickets)
      .set({
        status: nextStatus,
        adminReply: String(adminReply || 'Resolved by FashionVerse Support Team.').slice(0, 800),
        resolvedByUserId: req.dbUser!.id,
        updatedAt: new Date(),
      })
      .where(eq(supportTickets.id, ticketId))
      .returning();

    if (!updated) {
      res.status(404).json({ error: 'Ticket not found.' });
      return;
    }

    await db.insert(notifications).values({
      userId: updated.userId,
      type: 'support',
      title: `Support Ticket #${updated.id} Updated`,
      body: updated.adminReply.slice(0, 120),
    });

    res.json({ ticket: updated });
  } catch (err) {
    console.error('Resolve ticket error:', err);
    res.status(500).json({ error: 'Failed to update support ticket.' });
  }
});

// Promo Coupons Management
adminRouter.get('/coupons', requirePermission('admin:full'), async (_req, res) => {
  try {
    const rows = await db.select().from(coupons).orderBy(desc(coupons.createdAt));
    res.json({ coupons: rows });
  } catch (err) {
    console.error('Admin coupons fetch error:', err);
    res.status(500).json({ error: 'Failed to load coupons.' });
  }
});

adminRouter.post('/coupons', requirePermission('admin:full'), async (req: AuthRequest, res) => {
  try {
    const { code, description, discountType, discountValue, maxUses } = req.body ?? {};
    const cleanCode = typeof code === 'string' ? code.trim().toUpperCase().slice(0, 30) : '';
    const type = discountType === 'flat' ? 'flat' : 'percent';
    const value = Number(discountValue);
    const uses = maxUses === undefined || maxUses === '' ? 500 : Number(maxUses);
    if (!/^[A-Z0-9_-]{3,30}$/.test(cleanCode)) {
      res.status(400).json({ error: 'Coupon code must be 3–30 letters, numbers, - or _.' });
      return;
    }
    if (!Number.isInteger(value) || value < 1 || (type === 'percent' ? value > 100 : value > 1_000_000)) {
      res.status(400).json({ error: type === 'percent' ? 'Percent discount must be 1–100.' : 'Flat discount must be a whole amount up to ₹10,00,000.' });
      return;
    }
    if (!Number.isInteger(uses) || uses < 1 || uses > 1_000_000) {
      res.status(400).json({ error: 'Max uses must be between 1 and 1,000,000.' });
      return;
    }
    const [created] = await db
      .insert(coupons)
      .values({
        code: cleanCode,
        description: String(description || 'Seasonal FashionVerse Promo').slice(0, 140),
        discountType: type,
        discountValue: value,
        maxUses: uses,
        isActive: true,
      })
      .onConflictDoNothing()
      .returning();
    if (!created) {
      res.status(409).json({ error: 'A coupon with this code already exists.' });
      return;
    }
    res.status(201).json({ coupon: created });
  } catch (err) {
    console.error('Create coupon error:', err);
    res.status(500).json({ error: 'Failed to create promo coupon.' });
  }
});

adminRouter.get('/ads', requirePermission('moderation:act'), async (_req, res) => {
  try {
    const rows = await db.select().from(adCampaigns).orderBy(desc(adCampaigns.createdAt));
    res.json({ ads: rows });
  } catch (err) {
    console.error('Admin ads fetch error:', err);
    res.status(500).json({ error: 'Failed to load ad campaigns.' });
  }
});

export { ledgerAccounts, sql };
