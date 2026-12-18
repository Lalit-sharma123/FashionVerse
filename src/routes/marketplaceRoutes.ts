import { Router } from 'express';
import { and, desc, eq, inArray, sql } from 'drizzle-orm';
import { randomBytes, timingSafeEqual } from 'crypto';
import { db } from '../db/index.ts';
import {
  adCampaigns,
  affiliateEvents,
  affiliateLinks,
  agencyClients,
  brandFollows,
  brands,
  campaignApplications,
  campaignInvitations,
  campaigns,
  collaborations,
  creatorProfiles,
  disputes,
  follows,
  notifications,
  platformSettings,
  posts,
  productReviews,
  products,
  users,
  wishlists,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { ensureSeeded } from '../services/seedService.ts';
import { getLedgerBalance, getOrCreateLedgerAccount, recordBalancedLedgerTransfer } from '../services/ledgerService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const marketplaceRouter = validateIdParams(Router());

async function getSettingNumber(key: string, fallback: number): Promise<number> {
  const [row] = await db
    .select()
    .from(platformSettings)
    .where(eq(platformSettings.key, key))
    .limit(1);
  const parsed = row ? Number(row.value) : fallback;
  return Number.isFinite(parsed) ? parsed : fallback;
}

async function getManagedBrandIds(userId: number): Promise<number[]> {
  const [owned, agencyRows] = await Promise.all([
    db.select({ id: brands.id }).from(brands).where(eq(brands.ownerUserId, userId)),
    db
      .select({ brandId: agencyClients.brandId })
      .from(agencyClients)
      .where(and(eq(agencyClients.agencyUserId, userId), eq(agencyClients.status, 'active'))),
  ]);
  return Array.from(new Set([...owned.map((b) => b.id), ...agencyRows.map((a) => a.brandId)]));
}

/** Brand owner, an agency the owner approved, or an admin. */
async function canManageBrand(user: { id: number; role: string }, brandId: number): Promise<boolean> {
  if (user.role === 'admin') return true;
  return (await getManagedBrandIds(user.id)).includes(brandId);
}

/** Thrown inside a transaction to roll it back and answer with a client error. */
class HttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// --- CREATORS DIRECTORY ---

marketplaceRouter.get('/creators', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const minFollowers = Number(req.query.minFollowers || 0);
    const niche = String(req.query.niche || '').toLowerCase();

    const [rows, allFollows] = await Promise.all([
      db
        .select({
          userId: users.id,
          username: users.username,
          displayName: users.displayName,
          bio: users.bio,
          avatarUrl: users.avatarUrl,
          location: users.location,
          isVerified: users.isVerified,
          niche: creatorProfiles.niche,
          audienceSize: creatorProfiles.audienceSize,
          engagementRatePct: creatorProfiles.engagementRatePct,
          ratePerPostInr: creatorProfiles.ratePerPostInr,
          availabilityStatus: creatorProfiles.availabilityStatus,
          mediaKitSummary: creatorProfiles.mediaKitSummary,
        })
        .from(creatorProfiles)
        .innerJoin(users, eq(creatorProfiles.userId, users.id))
        .orderBy(desc(creatorProfiles.audienceSize)),
      db.select().from(follows),
    ]);

    const followerCountMap = new Map<number, number>();
    const followingCountMap = new Map<number, number>();
    const myFollowingSet = new Set<number>();

    for (const f of allFollows) {
      followerCountMap.set(f.followingId, (followerCountMap.get(f.followingId) || 0) + 1);
      followingCountMap.set(f.followerId, (followingCountMap.get(f.followerId) || 0) + 1);
      if (req.dbUser && f.followerId === req.dbUser.id) myFollowingSet.add(f.followingId);
    }

    const filtered = rows
      .filter((c) => {
        if (minFollowers > 0 && c.audienceSize < minFollowers) return false;
        if (niche && !c.niche.toLowerCase().includes(niche)) return false;
        return true;
      })
      .map((c) => ({
        ...c,
        followersCount: followerCountMap.get(c.userId) || 0,
        followingCount: followingCountMap.get(c.userId) || 0,
        isFollowing: myFollowingSet.has(c.userId),
      }));

    res.json({ creators: filtered });
  } catch (err) {
    console.error('Creators fetch error:', err);
    res.status(500).json({ error: 'Failed to load creator directory.' });
  }
});

// --- BRANDS DIRECTORY & MANAGEMENT ---

marketplaceRouter.get('/brands', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const list = await db.select().from(brands).orderBy(desc(brands.followersCount));
    let followedBrandIds = new Set<number>();
    if (req.dbUser) {
      const bf = await db
        .select({ brandId: brandFollows.brandId })
        .from(brandFollows)
        .where(eq(brandFollows.userId, req.dbUser.id));
      followedBrandIds = new Set(bf.map((b) => b.brandId));
    }
    res.json({
      brands: list.map((b) => ({ ...b, isFollowing: followedBrandIds.has(b.id) })),
    });
  } catch (err) {
    console.error('Brands fetch error:', err);
    res.status(500).json({ error: 'Failed to load brands.' });
  }
});

marketplaceRouter.post('/brands/:id/follow', requireAuth, async (req: AuthRequest, res) => {
  try {
    const brandId = Number(req.params.id);
    const userId = req.dbUser!.id;
    const existing = await db
      .select()
      .from(brandFollows)
      .where(and(eq(brandFollows.userId, userId), eq(brandFollows.brandId, brandId)))
      .limit(1);

    if (existing.length > 0) {
      await db
        .delete(brandFollows)
        .where(and(eq(brandFollows.userId, userId), eq(brandFollows.brandId, brandId)));
      const [updated] = await db
        .update(brands)
        .set({ followersCount: sql`GREATEST(0, ${brands.followersCount} - 1)` })
        .where(eq(brands.id, brandId))
        .returning();
      res.json({ following: false, followersCount: updated?.followersCount ?? 0 });
      return;
    }

    await db.insert(brandFollows).values({ userId, brandId });
    const [updated] = await db
      .update(brands)
      .set({ followersCount: sql`${brands.followersCount} + 1` })
      .where(eq(brands.id, brandId))
      .returning();
    res.json({ following: true, followersCount: updated?.followersCount ?? 1 });
  } catch (err) {
    console.error('Brand follow error:', err);
    res.status(500).json({ error: 'Failed to update brand follow.' });
  }
});

marketplaceRouter.post('/brands', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { name, description, website, category } = req.body ?? {};
    if (!name || !description) {
      res.status(400).json({ error: 'Brand name and description are required.' });
      return;
    }

    const slug = `${String(name).toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${user.id}`;
    const [created] = await db
      .insert(brands)
      .values({
        ownerUserId: user.id,
        name: String(name).slice(0, 80),
        slug,
        description: String(description).slice(0, 500),
        website: String(website || '').slice(0, 160),
        category: String(category || 'Contemporary'),
        isVerified: user.role === 'admin',
      })
      .returning();

    if (user.role === 'user') {
      await db.update(users).set({ role: 'brand' }).where(eq(users.id, user.id));
    }

    res.status(201).json({ brand: created });
  } catch (err) {
    console.error('Create brand error:', err);
    res.status(500).json({ error: 'Failed to register brand.' });
  }
});

// --- CAMPAIGNS & COLLABORATIONS ---

marketplaceRouter.get('/campaigns', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const list = await db
      .select({
        id: campaigns.id,
        brandId: campaigns.brandId,
        brandName: brands.name,
        brandVerified: brands.isVerified,
        brandOwnerUserId: brands.ownerUserId,
        title: campaigns.title,
        description: campaigns.description,
        objective: campaigns.objective,
        category: campaigns.category,
        budgetInr: campaigns.budgetInr,
        spentInr: campaigns.spentInr,
        minFollowers: campaigns.minFollowers,
        deliverables: campaigns.deliverables,
        platformFeePct: campaigns.platformFeePct,
        status: campaigns.status,
        startDate: campaigns.startDate,
        endDate: campaigns.endDate,
      })
      .from(campaigns)
      .innerJoin(brands, eq(campaigns.brandId, brands.id))
      .orderBy(desc(campaigns.createdAt));

    const apps = req.dbUser
      ? await db.select().from(campaignApplications)
      : [];

    res.json({
      campaigns: list,
      myApplications: req.dbUser
        ? apps.filter((a) => a.creatorId === req.dbUser!.id)
        : [],
    });
  } catch (err) {
    console.error('Campaigns fetch error:', err);
    res.status(500).json({ error: 'Failed to load campaigns.' });
  }
});

marketplaceRouter.post('/campaigns', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const {
      brandId,
      title,
      description,
      objective,
      category,
      budgetInr,
      minFollowers,
      deliverables,
      startDate,
      endDate,
    } = req.body ?? {};

    // Ensure caller owns or manages the brand (as owner, agency manager, or admin)
    let targetBrandId = Number(brandId);
    const managedIds = await getManagedBrandIds(user.id);

    if (!targetBrandId && managedIds.length > 0) {
      targetBrandId = managedIds[0];
    }

    if (!targetBrandId) {
      res.status(403).json({ error: 'Register a brand profile or link an agency client before launching a campaign.' });
      return;
    }

    const [brand] = await db.select().from(brands).where(eq(brands.id, targetBrandId)).limit(1);
    if (!brand || (!managedIds.includes(brand.id) && user.role !== 'admin')) {
      res.status(403).json({ error: 'You are not authorized to create campaigns for this brand.' });
      return;
    }

    const budget = Number(budgetInr);
    if (!title || !description || !Number.isFinite(budget) || budget <= 0) {
      res.status(400).json({ error: 'Campaign title, description, and positive budget are required.' });
      return;
    }

    const feePct = await getSettingNumber('campaign_platform_fee_pct', 15);

    const [created] = await db
      .insert(campaigns)
      .values({
        brandId: brand.id,
        title: String(title).slice(0, 140),
        description: String(description).slice(0, 1000),
        objective: String(objective || 'Brand Awareness & Conversions'),
        category: String(category || brand.category),
        budgetInr: budget,
        minFollowers: Number(minFollowers || 1000),
        deliverables: String(deliverables || '1 Editorial Lookbook + 2 Tagged Stories'),
        platformFeePct: feePct,
        status: 'open',
        startDate: String(startDate || new Date().toISOString().slice(0, 10)),
        endDate: String(endDate || '2027-03-31'),
      })
      .returning();

    res.status(201).json({ campaign: created });
  } catch (err) {
    console.error('Create campaign error:', err);
    res.status(500).json({ error: 'Failed to launch campaign.' });
  }
});

marketplaceRouter.post('/campaigns/:id/apply', requireAuth, async (req: AuthRequest, res) => {
  try {
    const campaignId = Number(req.params.id);
    const user = req.dbUser!;
    const { pitch, proposedRateInr } = req.body ?? {};
    const rate = proposedRateInr === undefined || proposedRateInr === '' ? 15000 : Number(proposedRateInr);
    if (!Number.isInteger(rate) || rate < 1) {
      res.status(400).json({ error: 'Proposed rate must be a whole number of rupees.' });
      return;
    }

    const [campaign] = await db.select().from(campaigns).where(eq(campaigns.id, campaignId)).limit(1);
    if (!campaign || campaign.status !== 'open') {
      res.status(404).json({ error: 'Campaign is not open for applications.' });
      return;
    }
    if ((await getManagedBrandIds(user.id)).includes(campaign.brandId)) {
      res.status(403).json({ error: "You can't apply to your own brand's campaign." });
      return;
    }

    if (campaign.spentInr + rate > campaign.budgetInr) {
      res.status(400).json({ error: 'Proposed rate exceeds remaining campaign budget.' });
      return;
    }

    const [created] = await db
      .insert(campaignApplications)
      .values({
        campaignId,
        creatorId: user.id,
        pitch: String(pitch || 'Excited to style and feature your collection.').slice(0, 600),
        proposedRateInr: rate,
        status: 'pending',
      })
      .onConflictDoUpdate({
        target: [campaignApplications.campaignId, campaignApplications.creatorId],
        set: {
          pitch: String(pitch || 'Excited to style and feature your collection.').slice(0, 600),
          proposedRateInr: rate,
          status: 'pending',
        },
      })
      .returning();

    res.status(201).json({ application: created });
  } catch (err) {
    console.error('Apply campaign error:', err);
    res.status(500).json({ error: 'Failed to submit campaign application.' });
  }
});

marketplaceRouter.get('/collaborations', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const managedBrandIds = new Set(await getManagedBrandIds(user.id));

    const allCollabs = await db
      .select({
        id: collaborations.id,
        campaignId: collaborations.campaignId,
        campaignTitle: campaigns.title,
        brandId: collaborations.brandId,
        brandName: brands.name,
        creatorId: collaborations.creatorId,
        creatorName: users.displayName,
        creatorUsername: users.username,
        agreedAmountInr: collaborations.agreedAmountInr,
        platformFeePct: collaborations.platformFeePct,
        deliverableUrl: collaborations.deliverableUrl,
        deliverableNotes: collaborations.deliverableNotes,
        contractTerms: collaborations.contractTerms,
        status: collaborations.status,
        createdAt: collaborations.createdAt,
      })
      .from(collaborations)
      .innerJoin(campaigns, eq(collaborations.campaignId, campaigns.id))
      .innerJoin(brands, eq(collaborations.brandId, brands.id))
      .innerJoin(users, eq(collaborations.creatorId, users.id))
      .orderBy(desc(collaborations.createdAt));

    const visibleCollabs =
      user.role === 'admin'
        ? allCollabs
        : allCollabs.filter((c) => c.creatorId === user.id || managedBrandIds.has(c.brandId));

    const allApps = await db
      .select({
        id: campaignApplications.id,
        campaignId: campaignApplications.campaignId,
        campaignTitle: campaigns.title,
        brandId: campaigns.brandId,
        creatorId: campaignApplications.creatorId,
        creatorName: users.displayName,
        creatorUsername: users.username,
        pitch: campaignApplications.pitch,
        proposedRateInr: campaignApplications.proposedRateInr,
        counterOfferInr: campaignApplications.counterOfferInr,
        negotiationNotes: campaignApplications.negotiationNotes,
        status: campaignApplications.status,
      })
      .from(campaignApplications)
      .innerJoin(campaigns, eq(campaignApplications.campaignId, campaigns.id))
      .innerJoin(users, eq(campaignApplications.creatorId, users.id))
      .orderBy(desc(campaignApplications.createdAt));

    const visibleApps =
      user.role === 'admin'
        ? allApps
        : allApps.filter((a) => a.creatorId === user.id || managedBrandIds.has(a.brandId));

    res.json({ collaborations: visibleCollabs, applications: visibleApps });
  } catch (err) {
    console.error('Collaborations fetch error:', err);
    res.status(500).json({ error: 'Failed to load collaborations.' });
  }
});

marketplaceRouter.post('/applications/:id/counter', requireAuth, async (req: AuthRequest, res) => {
  try {
    const appId = Number(req.params.id);
    const user = req.dbUser!;
    const counterOfferInr = Number(req.body?.counterOfferInr);
    const negotiationNotes = String(req.body?.negotiationNotes || '').trim();

    if (!Number.isFinite(counterOfferInr) || counterOfferInr <= 0) {
      res.status(400).json({ error: 'Enter a valid positive counter-offer amount in INR.' });
      return;
    }

    const [application] = await db
      .select()
      .from(campaignApplications)
      .where(eq(campaignApplications.id, appId))
      .limit(1);
    if (!application) {
      res.status(404).json({ error: 'Application not found.' });
      return;
    }

    const [campaign] = await db.select().from(campaigns).where(eq(campaigns.id, application.campaignId)).limit(1);
    const managedIds = await getManagedBrandIds(user.id);
    if (!campaign || (!managedIds.includes(campaign.brandId) && user.role !== 'admin')) {
      res.status(403).json({ error: 'Only the brand owner or managing agency can send a counter-offer.' });
      return;
    }

    const [updated] = await db
      .update(campaignApplications)
      .set({
        counterOfferInr,
        negotiationNotes: negotiationNotes.slice(0, 400),
        status: 'countered',
      })
      .where(eq(campaignApplications.id, appId))
      .returning();

    await db.insert(notifications).values({
      userId: application.creatorId,
      type: 'campaign',
      title: 'Campaign Counter-Offer Received',
      body: `Counter-offer of ₹${counterOfferInr.toLocaleString('en-IN')} proposed on "${campaign.title}".`,
    });

    res.json({ application: updated });
  } catch (err) {
    console.error('Counter offer error:', err);
    res.status(500).json({ error: 'Failed to send counter-offer.' });
  }
});

marketplaceRouter.post('/applications/:id/accept', requireAuth, async (req: AuthRequest, res) => {
  try {
    const appId = Number(req.params.id);
    const user = req.dbUser!;

    const [application] = await db
      .select()
      .from(campaignApplications)
      .where(eq(campaignApplications.id, appId))
      .limit(1);

    if (!application) {
      res.status(404).json({ error: 'Application not found.' });
      return;
    }

    const [campaign] = await db
      .select()
      .from(campaigns)
      .where(eq(campaigns.id, application.campaignId))
      .limit(1);
    const [brand] = campaign ? await db.select().from(brands).where(eq(brands.id, campaign.brandId)).limit(1) : [];
    if (!campaign || !brand) {
      res.status(404).json({ error: 'Campaign not found.' });
      return;
    }
    if (!(await canManageBrand(user, brand.id))) {
      res.status(403).json({ error: 'Only the campaign brand owner or agency manager can accept applications.' });
      return;
    }
    if (application.creatorId === brand.ownerUserId) {
      res.status(403).json({ error: "A brand can't hire its own owner." });
      return;
    }
    if (!['pending', 'countered'].includes(application.status)) {
      res.status(409).json({ error: `This application is already ${application.status}.` });
      return;
    }

    const agreedRate = application.counterOfferInr ?? application.proposedRateInr;
    if (!Number.isInteger(agreedRate) || agreedRate < 1) {
      res.status(400).json({ error: 'This application has no valid rate.' });
      return;
    }

    // Claim the application, reserve budget and fund escrow atomically: a double click
    // or two managers accepting at once cannot create two collaborations.
    const collab = await db.transaction(async (tx) => {
      const [claimed] = await tx
        .update(campaignApplications)
        .set({ status: 'accepted' })
        .where(and(eq(campaignApplications.id, appId), inArray(campaignApplications.status, ['pending', 'countered'])))
        .returning();
      if (!claimed) throw new HttpError(409, 'This application was already handled.');

      const [reserved] = await tx
        .update(campaigns)
        .set({ spentInr: sql`${campaigns.spentInr} + ${agreedRate}` })
        .where(and(eq(campaigns.id, campaign.id), sql`${campaigns.spentInr} + ${agreedRate} <= ${campaigns.budgetInr}`))
        .returning();
      if (!reserved) throw new HttpError(400, 'Insufficient remaining campaign budget.');

      const [created] = await tx
        .insert(collaborations)
        .values({
          campaignId: campaign.id,
          brandId: brand.id,
          creatorId: application.creatorId,
          agreedAmountInr: agreedRate,
          platformFeePct: campaign.platformFeePct,
          contractTerms: `Standard Usage Rights (${campaign.deliverables}). #Sponsored disclosure required.`,
          status: 'active',
        })
        .returning();

      const brandBilling = await getOrCreateLedgerAccount(brand.ownerUserId, 'brand_billing', tx);
      const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow', tx);
      await recordBalancedLedgerTransfer(
        {
          debitAccountId: brandBilling.id,
          creditAccountId: escrowAcc.id,
          amountInr: agreedRate,
          referenceType: 'campaign',
          referenceId: String(created.id),
          description: `Campaign Escrow Funded: ${campaign.title}`,
          idempotencyKey: `collab_fund_${created.id}`,
        },
        tx,
      );
      return created;
    });

    await db.insert(notifications).values({
      userId: application.creatorId,
      type: 'campaign',
      title: 'Campaign Application Accepted',
      body: `${brand.name} selected you for "${campaign.title}" (₹${agreedRate.toLocaleString('en-IN')}).`,
    });

    res.json({ collaboration: collab });
  } catch (err) {
    if (err instanceof HttpError) {
      res.status(err.status).json({ error: err.message });
      return;
    }
    console.error('Accept application error:', err);
    res.status(500).json({ error: 'Failed to accept creator application.' });
  }
});

marketplaceRouter.put('/collaborations/:id/contract', requireAuth, async (req: AuthRequest, res) => {
  try {
    const collabId = Number(req.params.id);
    const user = req.dbUser!;
    const contractTerms = String(req.body?.contractTerms || '').trim();
    if (!contractTerms) {
      res.status(400).json({ error: 'Contract terms cannot be empty.' });
      return;
    }

    const [collab] = await db.select().from(collaborations).where(eq(collaborations.id, collabId)).limit(1);
    if (!collab) {
      res.status(404).json({ error: 'Collaboration not found.' });
      return;
    }

    const managedIds = await getManagedBrandIds(user.id);
    const isAllowed =
      collab.creatorId === user.id || managedIds.includes(collab.brandId) || user.role === 'admin';
    if (!isAllowed) {
      res.status(403).json({ error: 'Unauthorized to update contract terms.' });
      return;
    }

    const [updated] = await db
      .update(collaborations)
      .set({ contractTerms: contractTerms.slice(0, 800), updatedAt: new Date() })
      .where(eq(collaborations.id, collabId))
      .returning();

    res.json({ collaboration: updated });
  } catch (err) {
    console.error('Update contract terms error:', err);
    res.status(500).json({ error: 'Failed to update contract terms.' });
  }
});

marketplaceRouter.post('/collaborations/:id/submit', requireAuth, async (req: AuthRequest, res) => {
  try {
    const collabId = Number(req.params.id);
    const user = req.dbUser!;
    const { deliverableUrl, deliverableNotes } = req.body ?? {};

    const [collab] = await db
      .select()
      .from(collaborations)
      .where(eq(collaborations.id, collabId))
      .limit(1);

    if (!collab || (collab.creatorId !== user.id && user.role !== 'admin')) {
      res.status(403).json({ error: 'Only the assigned creator can submit deliverables.' });
      return;
    }

    const [updated] = await db
      .update(collaborations)
      .set({
        deliverableUrl: String(deliverableUrl || 'https://fashionverse.app/look/published'),
        deliverableNotes: String(deliverableNotes || 'Deliverables published with #Sponsored disclosure.'),
        status: 'submitted',
        updatedAt: new Date(),
      })
      .where(eq(collaborations.id, collabId))
      .returning();

    res.json({ collaboration: updated });
  } catch (err) {
    console.error('Submit deliverable error:', err);
    res.status(500).json({ error: 'Failed to submit deliverables.' });
  }
});

marketplaceRouter.post('/collaborations/:id/approve', requireAuth, async (req: AuthRequest, res) => {
  try {
    const collabId = Number(req.params.id);
    const user = req.dbUser!;

    const [collab] = await db
      .select()
      .from(collaborations)
      .where(eq(collaborations.id, collabId))
      .limit(1);

    if (!collab) {
      res.status(404).json({ error: 'Collaboration not found.' });
      return;
    }

    // Business rule: Creators cannot approve their own deliverables
    if (collab.creatorId === user.id && user.role !== 'admin') {
      res.status(403).json({ error: 'Creators cannot approve their own campaign deliverables.' });
      return;
    }

    if (!(await canManageBrand(user, collab.brandId))) {
      res.status(403).json({ error: 'Only the brand team or an admin can approve deliverables.' });
      return;
    }

    if (collab.status !== 'submitted') {
      res.status(409).json({
        error:
          collab.status === 'completed'
            ? 'This collaboration is already approved and paid.'
            : 'Only submitted deliverables can be approved.',
      });
      return;
    }

    const platformFeeInr = Math.round((collab.agreedAmountInr * collab.platformFeePct) / 100);
    const creatorPayoutInr = collab.agreedAmountInr - platformFeeInr;

    // Claim the collaboration (submitted -> completed) and release escrow in one transaction,
    // so a double click, a parallel cancel or a dispute cannot pay out twice.
    const updated = await db.transaction(async (tx) => {
      const [claimed] = await tx
        .update(collaborations)
        .set({ status: 'completed', updatedAt: new Date() })
        .where(and(eq(collaborations.id, collabId), eq(collaborations.status, 'submitted')))
        .returning();
      if (!claimed) throw new HttpError(409, 'This collaboration changed while you were approving it. Refresh and try again.');

      const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow', tx);
      const creatorAcc = await getOrCreateLedgerAccount(collab.creatorId, 'creator_payable', tx);
      const platformAcc = await getOrCreateLedgerAccount(null, 'platform_revenue', tx);

      if (creatorPayoutInr > 0) {
        await recordBalancedLedgerTransfer(
          {
            debitAccountId: escrowAcc.id,
            creditAccountId: creatorAcc.id,
            amountInr: creatorPayoutInr,
            referenceType: 'campaign',
            referenceId: String(collab.id),
            description: `Creator Collaboration Payout (#${collab.id})`,
            idempotencyKey: `collab_creator_${collab.id}`,
          },
          tx,
        );
      }
      if (platformFeeInr > 0) {
        await recordBalancedLedgerTransfer(
          {
            debitAccountId: escrowAcc.id,
            creditAccountId: platformAcc.id,
            amountInr: platformFeeInr,
            referenceType: 'campaign',
            referenceId: String(collab.id),
            description: `Platform Service Fee (${collab.platformFeePct}%) on Collaboration #${collab.id}`,
            idempotencyKey: `collab_fee_${collab.id}`,
          },
          tx,
        );
      }
      return claimed;
    });

    await db.insert(notifications).values({
      userId: collab.creatorId,
      type: 'payment',
      title: 'Collaboration Approved & Credited',
      body: `₹${creatorPayoutInr.toLocaleString('en-IN')} has been credited to your Creator Earnings ledger.`,
    });

    res.json({ collaboration: updated, creatorPayoutInr, platformFeeInr });
  } catch (err) {
    if (err instanceof HttpError) {
      res.status(err.status).json({ error: err.message });
      return;
    }
    console.error('Approve deliverable error:', err);
    res.status(500).json({ error: 'Failed to approve deliverable.' });
  }
});

// --- CAMPAIGN INVITATIONS, DISPUTES & CANCELLATIONS ---

marketplaceRouter.get('/invitations', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const ownedBrands = await db.select().from(brands).where(eq(brands.ownerUserId, user.id));
    const ownedBrandIds = new Set(ownedBrands.map((b) => b.id));

    const rows = await db
      .select({
        id: campaignInvitations.id,
        campaignId: campaignInvitations.campaignId,
        campaignTitle: campaigns.title,
        brandId: campaignInvitations.brandId,
        brandName: brands.name,
        creatorId: campaignInvitations.creatorId,
        creatorName: users.displayName,
        creatorUsername: users.username,
        message: campaignInvitations.message,
        offeredRateInr: campaignInvitations.offeredRateInr,
        status: campaignInvitations.status,
        createdAt: campaignInvitations.createdAt,
      })
      .from(campaignInvitations)
      .innerJoin(campaigns, eq(campaignInvitations.campaignId, campaigns.id))
      .innerJoin(brands, eq(campaignInvitations.brandId, brands.id))
      .innerJoin(users, eq(campaignInvitations.creatorId, users.id))
      .orderBy(desc(campaignInvitations.createdAt));

    const visible =
      user.role === 'admin'
        ? rows
        : rows.filter((r) => r.creatorId === user.id || ownedBrandIds.has(r.brandId));

    res.json({ invitations: visible });
  } catch (err) {
    console.error('Invitations fetch error:', err);
    res.status(500).json({ error: 'Failed to load campaign invitations.' });
  }
});

marketplaceRouter.post('/campaigns/:id/invite', requireAuth, async (req: AuthRequest, res) => {
  try {
    const campaignId = Number(req.params.id);
    const user = req.dbUser!;
    const { creatorId, message, offeredRateInr } = req.body ?? {};

    const [campaign] = await db.select().from(campaigns).where(eq(campaigns.id, campaignId)).limit(1);
    if (!campaign) {
      res.status(404).json({ error: 'Campaign not found.' });
      return;
    }

    const [brand] = await db.select().from(brands).where(eq(brands.id, campaign.brandId)).limit(1);
    if (!brand || !(await canManageBrand(user, brand.id))) {
      res.status(403).json({ error: 'Only the campaign brand team can invite creators.' });
      return;
    }

    const targetCreatorId = Number(creatorId);
    const rate = offeredRateInr === undefined || offeredRateInr === '' ? 15000 : Number(offeredRateInr);
    if (!Number.isInteger(targetCreatorId) || targetCreatorId < 1 || !Number.isInteger(rate) || rate <= 0) {
      res.status(400).json({ error: 'Select a valid creator and a positive whole-rupee rate.' });
      return;
    }
    if (targetCreatorId === brand.ownerUserId || targetCreatorId === user.id) {
      res.status(400).json({ error: "You can't invite your own account to your campaign." });
      return;
    }
    const [target] = await db.select({ id: users.id }).from(users).where(eq(users.id, targetCreatorId)).limit(1);
    if (!target) {
      res.status(404).json({ error: 'Creator not found.' });
      return;
    }

    if (campaign.spentInr + rate > campaign.budgetInr) {
      res.status(400).json({ error: 'Offered rate exceeds remaining campaign budget.' });
      return;
    }

    const [created] = await db
      .insert(campaignInvitations)
      .values({
        campaignId: campaign.id,
        brandId: brand.id,
        creatorId: targetCreatorId,
        message: String(message || `We would love to collaborate with you on ${campaign.title}.`).slice(0, 500),
        offeredRateInr: rate,
        status: 'pending',
      })
      .returning();

    await db.insert(notifications).values({
      userId: targetCreatorId,
      type: 'campaign',
      title: 'Campaign Invitation Received',
      body: `${brand.name} invited you to "${campaign.title}" for ₹${rate.toLocaleString('en-IN')}.`,
    });

    res.status(201).json({ invitation: created });
  } catch (err) {
    console.error('Campaign invite error:', err);
    res.status(500).json({ error: 'Failed to send creator invitation.' });
  }
});

marketplaceRouter.post('/invitations/:id/respond', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = Number(req.params.id);
    const user = req.dbUser!;
    const action = req.body?.action === 'accepted' ? 'accepted' : 'declined';

    const [inv] = await db.select().from(campaignInvitations).where(eq(campaignInvitations.id, id)).limit(1);
    if (!inv || (inv.creatorId !== user.id && user.role !== 'admin')) {
      res.status(403).json({ error: 'Only the invited creator can respond to this invitation.' });
      return;
    }
    if (inv.status !== 'pending') {
      res.status(400).json({ error: 'Invitation has already been responded to.' });
      return;
    }

    if (action === 'declined') {
      const [updated] = await db
        .update(campaignInvitations)
        .set({ status: 'declined' })
        .where(and(eq(campaignInvitations.id, id), eq(campaignInvitations.status, 'pending')))
        .returning();
      if (!updated) {
        res.status(409).json({ error: 'Invitation has already been responded to.' });
        return;
      }
      res.json({ invitation: updated });
      return;
    }

    const [campaign] = await db.select().from(campaigns).where(eq(campaigns.id, inv.campaignId)).limit(1);
    const [brand] = await db.select().from(brands).where(eq(brands.id, inv.brandId)).limit(1);
    if (!campaign || !brand) {
      res.status(404).json({ error: 'This campaign no longer exists.' });
      return;
    }

    const { updatedInv, collab } = await db.transaction(async (tx) => {
      const [claimed] = await tx
        .update(campaignInvitations)
        .set({ status: 'accepted' })
        .where(and(eq(campaignInvitations.id, id), eq(campaignInvitations.status, 'pending')))
        .returning();
      if (!claimed) throw new HttpError(409, 'Invitation has already been responded to.');

      const [reserved] = await tx
        .update(campaigns)
        .set({ spentInr: sql`${campaigns.spentInr} + ${inv.offeredRateInr}` })
        .where(and(eq(campaigns.id, campaign.id), sql`${campaigns.spentInr} + ${inv.offeredRateInr} <= ${campaigns.budgetInr}`))
        .returning();
      if (!reserved) throw new HttpError(400, 'Campaign budget is no longer sufficient to accept this invitation.');

      const [created] = await tx
        .insert(collaborations)
        .values({
          campaignId: campaign.id,
          brandId: brand.id,
          creatorId: inv.creatorId,
          agreedAmountInr: inv.offeredRateInr,
          platformFeePct: campaign.platformFeePct,
          status: 'active',
        })
        .returning();

      const brandBilling = await getOrCreateLedgerAccount(brand.ownerUserId, 'brand_billing', tx);
      const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow', tx);
      await recordBalancedLedgerTransfer(
        {
          debitAccountId: brandBilling.id,
          creditAccountId: escrowAcc.id,
          amountInr: inv.offeredRateInr,
          referenceType: 'campaign',
          referenceId: String(created.id),
          description: `Invitation Accepted Escrow: ${campaign.title}`,
          idempotencyKey: `collab_inv_fund_${created.id}`,
        },
        tx,
      );
      return { updatedInv: claimed, collab: created };
    });

    await db.insert(notifications).values({
      userId: brand.ownerUserId,
      type: 'campaign',
      title: 'Creator Accepted Invitation',
      body: `${user.displayName} accepted your invitation to "${campaign.title}".`,
    });

    res.json({ invitation: updatedInv, collaboration: collab });
  } catch (err) {
    if (err instanceof HttpError) {
      res.status(err.status).json({ error: err.message });
      return;
    }
    console.error('Respond invitation error:', err);
    res.status(500).json({ error: 'Failed to respond to invitation.' });
  }
});

marketplaceRouter.post('/collaborations/:id/dispute', requireAuth, async (req: AuthRequest, res) => {
  try {
    const collabId = Number(req.params.id);
    const user = req.dbUser!;
    const reason = String(req.body?.reason || '').trim();
    if (!reason) {
      res.status(400).json({ error: 'Please explain the reason for opening a dispute.' });
      return;
    }

    const [collab] = await db.select().from(collaborations).where(eq(collaborations.id, collabId)).limit(1);
    if (!collab) {
      res.status(404).json({ error: 'Collaboration not found.' });
      return;
    }
    const [brand] = await db.select().from(brands).where(eq(brands.id, collab.brandId)).limit(1);
    const isParty = collab.creatorId === user.id || brand?.ownerUserId === user.id || user.role === 'admin';
    if (!isParty) {
      res.status(403).json({ error: 'Only collaboration participants can raise a dispute.' });
      return;
    }
    if (collab.status === 'completed' || collab.status === 'cancelled') {
      res.status(400).json({ error: 'Completed or cancelled collaborations cannot be disputed.' });
      return;
    }

    const [createdDispute] = await db
      .insert(disputes)
      .values({
        collaborationId: collab.id,
        raisedByUserId: user.id,
        reason: reason.slice(0, 600),
        status: 'open',
      })
      .returning();

    const [updatedCollab] = await db
      .update(collaborations)
      .set({ status: 'disputed', updatedAt: new Date() })
      .where(eq(collaborations.id, collab.id))
      .returning();

    res.status(201).json({ dispute: createdDispute, collaboration: updatedCollab });
  } catch (err) {
    console.error('Collaboration dispute error:', err);
    res.status(500).json({ error: 'Failed to raise collaboration dispute.' });
  }
});

marketplaceRouter.post('/collaborations/:id/cancel', requireAuth, async (req: AuthRequest, res) => {
  try {
    const collabId = Number(req.params.id);
    const user = req.dbUser!;
    const [collab] = await db.select().from(collaborations).where(eq(collaborations.id, collabId)).limit(1);
    if (!collab) {
      res.status(404).json({ error: 'Collaboration not found.' });
      return;
    }
    const [brand] = await db.select().from(brands).where(eq(brands.id, collab.brandId)).limit(1);
    if (!brand) {
      res.status(404).json({ error: 'Brand not found.' });
      return;
    }
    const canCancel = collab.creatorId === user.id || (await canManageBrand(user, brand.id));
    if (!canCancel) {
      res.status(403).json({ error: 'Unauthorized to cancel this collaboration.' });
      return;
    }
    if (!['active', 'submitted'].includes(collab.status)) {
      res.status(400).json({ error: 'Only active or submitted collaborations can be cancelled directly.' });
      return;
    }

    // Claim first so a parallel cancel/approve cannot refund or release the same escrow twice.
    const updated = await db.transaction(async (tx) => {
      const [claimed] = await tx
        .update(collaborations)
        .set({ status: 'cancelled', updatedAt: new Date() })
        .where(and(eq(collaborations.id, collab.id), inArray(collaborations.status, ['active', 'submitted'])))
        .returning();
      if (!claimed) throw new HttpError(409, 'This collaboration was already closed.');

      const escrowAcc = await getOrCreateLedgerAccount(null, 'escrow', tx);
      const brandBilling = await getOrCreateLedgerAccount(brand.ownerUserId, 'brand_billing', tx);
      await recordBalancedLedgerTransfer(
        {
          debitAccountId: escrowAcc.id,
          creditAccountId: brandBilling.id,
          amountInr: collab.agreedAmountInr,
          referenceType: 'campaign',
          referenceId: String(collab.id),
          description: `Collaboration Cancelled Escrow Refund (#${collab.id})`,
          idempotencyKey: `collab_cancel_refund_${collab.id}`,
        },
        tx,
      );
      await tx
        .update(campaigns)
        .set({ spentInr: sql`GREATEST(0, ${campaigns.spentInr} - ${collab.agreedAmountInr})` })
        .where(eq(campaigns.id, collab.campaignId));
      return claimed;
    });

    res.json({ collaboration: updated });
  } catch (err) {
    if (err instanceof HttpError) {
      res.status(err.status).json({ error: err.message });
      return;
    }
    console.error('Cancel collaboration error:', err);
    res.status(500).json({ error: 'Failed to cancel collaboration.' });
  }
});

// --- PRODUCTS, WISHLISTS & AFFILIATE COMMERCE ---

marketplaceRouter.get('/products', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const category = String(req.query.category || 'All');
    const color = String(req.query.color || 'All');
    const brandIdFilter = Number(req.query.brandId || 0);
    const rows = await db
      .select({
        id: products.id,
        brandId: products.brandId,
        brandName: brands.name,
        brandVerified: brands.isVerified,
        name: products.name,
        description: products.description,
        category: products.category,
        priceInr: products.priceInr,
        discountPct: products.discountPct,
        imageUrl: products.imageUrl,
        colors: products.colors,
        sizes: products.sizes,
        merchantUrl: products.merchantUrl,
        inStock: products.inStock,
        clicksCount: products.clicksCount,
        tags: products.tags,
        attributes: products.attributes,
      })
      .from(products)
      .innerJoin(brands, eq(products.brandId, brands.id))
      .orderBy(desc(products.clicksCount));

    const filtered = rows.filter((p) => {
      if (category !== 'All' && p.category.toLowerCase() !== category.toLowerCase()) return false;
      if (brandIdFilter > 0 && p.brandId !== brandIdFilter) return false;
      if (color !== 'All' && !(p.colors || []).some((c) => c.toLowerCase().includes(color.toLowerCase()))) return false;
      return true;
    });

    let wishlistSet = new Set<number>();
    if (req.dbUser) {
      const wl = await db
        .select({ productId: wishlists.productId })
        .from(wishlists)
        .where(eq(wishlists.userId, req.dbUser.id));
      wishlistSet = new Set(wl.map((w) => w.productId));
    }

    res.json({
      products: filtered.map((p) => ({ ...p, inWishlist: wishlistSet.has(p.id) })),
    });
  } catch (err) {
    console.error('Products fetch error:', err);
    res.status(500).json({ error: 'Failed to load products.' });
  }
});

marketplaceRouter.post('/products', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { name, description, category, priceInr, discountPct, imageUrl, colors, sizes, merchantUrl } =
      req.body ?? {};
    const [brand] = await db.select().from(brands).where(eq(brands.ownerUserId, user.id)).limit(1);
    if (!brand && user.role !== 'admin') {
      res.status(403).json({ error: 'Register a Brand profile before adding products.' });
      return;
    }

    const fallbackBrand =
      brand ?? (await db.select().from(brands).limit(1))[0];
    if (!fallbackBrand) {
      res.status(400).json({ error: 'No brand found.' });
      return;
    }

    const [created] = await db
      .insert(products)
      .values({
        brandId: fallbackBrand.id,
        name: String(name).slice(0, 120),
        description: String(description || 'Editorial garment from verified brand catalog.').slice(0, 500),
        category: String(category || 'Apparel'),
        priceInr: Number(priceInr || 4999),
        discountPct: Number(discountPct || 0),
        imageUrl: String(imageUrl || '/src/assets/images/product_silk_trench_1797397571676.jpg'),
        colors: Array.isArray(colors) ? colors : ['Ivory', 'Charcoal'],
        sizes: Array.isArray(sizes) ? sizes : ['S', 'M', 'L'],
        merchantUrl: String(merchantUrl || 'https://fashionverse.shop'),
      })
      .returning();

    res.status(201).json({ product: created });
  } catch (err) {
    console.error('Create product error:', err);
    res.status(500).json({ error: 'Failed to create product.' });
  }
});

marketplaceRouter.patch('/products/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const productId = Number(req.params.id);
    const user = req.dbUser!;
    const [existing] = await db.select().from(products).where(eq(products.id, productId)).limit(1);
    if (!existing) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    const [brand] = await db.select().from(brands).where(eq(brands.id, existing.brandId)).limit(1);
    if ((!brand || brand.ownerUserId !== user.id) && user.role !== 'admin') {
      res.status(403).json({ error: 'Only the product brand owner can edit inventory.' });
      return;
    }

    const { inStock, priceInr, discountPct } = req.body ?? {};
    const [updated] = await db
      .update(products)
      .set({
        inStock: typeof inStock === 'boolean' ? inStock : existing.inStock,
        priceInr: typeof priceInr === 'number' && priceInr > 0 ? priceInr : existing.priceInr,
        discountPct: typeof discountPct === 'number' ? Math.max(0, Math.min(80, discountPct)) : existing.discountPct,
      })
      .where(eq(products.id, productId))
      .returning();

    res.json({ product: updated });
  } catch (err) {
    console.error('Update product error:', err);
    res.status(500).json({ error: 'Failed to update product.' });
  }
});

marketplaceRouter.post('/products/:id/wishlist', requireAuth, async (req: AuthRequest, res) => {
  try {
    const productId = Number(req.params.id);
    const existing = await db
      .select()
      .from(wishlists)
      .where(and(eq(wishlists.userId, req.dbUser!.id), eq(wishlists.productId, productId)))
      .limit(1);

    if (existing.length > 0) {
      await db
        .delete(wishlists)
        .where(and(eq(wishlists.userId, req.dbUser!.id), eq(wishlists.productId, productId)));
      res.json({ inWishlist: false });
      return;
    }

    await db.insert(wishlists).values({ userId: req.dbUser!.id, productId });
    res.json({ inWishlist: true });
  } catch (err) {
    console.error('Wishlist error:', err);
    res.status(500).json({ error: 'Failed to update wishlist.' });
  }
});

marketplaceRouter.post('/products/:id/click', async (req, res) => {
  try {
    const productId = Number(req.params.id);
    const trackingCode = req.body?.trackingCode ? String(req.body.trackingCode) : null;

    await db
      .update(products)
      .set({ clicksCount: sql`${products.clicksCount} + 1` })
      .where(eq(products.id, productId));

    if (trackingCode) {
      const [link] = await db
        .select()
        .from(affiliateLinks)
        .where(eq(affiliateLinks.trackingCode, trackingCode))
        .limit(1);
      if (link) {
        await db
          .update(affiliateLinks)
          .set({ clicksCount: sql`${affiliateLinks.clicksCount} + 1` })
          .where(eq(affiliateLinks.id, link.id));
        await db.insert(affiliateEvents).values({
          linkId: link.id,
          eventType: 'click',
          status: 'recorded',
        });
      }
    }

    res.json({ tracked: true });
  } catch (err) {
    console.error('Click track error:', err);
    res.status(500).json({ error: 'Failed to track product click.' });
  }
});

marketplaceRouter.get('/affiliates', requireAuth, async (req: AuthRequest, res) => {
  try {
    const links = await db
      .select({
        id: affiliateLinks.id,
        productId: affiliateLinks.productId,
        productName: products.name,
        productPriceInr: products.priceInr,
        trackingCode: affiliateLinks.trackingCode,
        clicksCount: affiliateLinks.clicksCount,
        conversionsCount: affiliateLinks.conversionsCount,
        commissionRatePct: affiliateLinks.commissionRatePct,
        creatorSharePct: affiliateLinks.creatorSharePct,
        createdAt: affiliateLinks.createdAt,
      })
      .from(affiliateLinks)
      .innerJoin(products, eq(affiliateLinks.productId, products.id))
      .where(eq(affiliateLinks.creatorId, req.dbUser!.id))
      .orderBy(desc(affiliateLinks.createdAt));

    const linkIds = links.map((l) => l.id);
    const events =
      linkIds.length > 0
        ? await db.select().from(affiliateEvents).orderBy(desc(affiliateEvents.createdAt)).limit(50)
        : [];

    res.json({
      links,
      events: events.filter((e) => linkIds.includes(e.linkId)),
    });
  } catch (err) {
    console.error('Affiliates fetch error:', err);
    res.status(500).json({ error: 'Failed to load affiliate links.' });
  }
});

marketplaceRouter.post('/affiliates/links', requireAuth, async (req: AuthRequest, res) => {
  try {
    const productId = Number(req.body?.productId);
    if (!Number.isInteger(productId) || productId < 1) {
      res.status(400).json({ error: 'Product ID is required.' });
      return;
    }
    const [product] = await db.select({ id: products.id }).from(products).where(eq(products.id, productId)).limit(1);
    if (!product) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }

    const creatorSharePct = await getSettingNumber('affiliate_creator_share_pct', 70);
    const trackingCode = `FV-${req.dbUser!.id}-${productId}-${randomBytes(3).toString('hex').toUpperCase()}`;

    const [created] = await db
      .insert(affiliateLinks)
      .values({
        creatorId: req.dbUser!.id,
        productId,
        trackingCode,
        commissionRatePct: 10,
        creatorSharePct,
      })
      .returning();

    res.status(201).json({ link: created });
  } catch (err) {
    console.error('Create affiliate link error:', err);
    res.status(500).json({ error: 'Failed to generate affiliate link.' });
  }
});

/**
 * A sale made through an affiliate link. Only the merchant can report it: the brand that sells the product,
 * an admin, or the merchant's server using AFFILIATE_WEBHOOK_SECRET. The creator who owns the link never can,
 * otherwise anyone could mint their own commission.
 */
marketplaceRouter.post('/affiliates/conversions', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const { trackingCode, orderAmountInr } = req.body ?? {};
    if (typeof trackingCode !== 'string' || !trackingCode.trim()) {
      res.status(400).json({ error: 'Tracking code is required.' });
      return;
    }
    const [link] = await db
      .select({
        id: affiliateLinks.id,
        creatorId: affiliateLinks.creatorId,
        commissionRatePct: affiliateLinks.commissionRatePct,
        creatorSharePct: affiliateLinks.creatorSharePct,
        brandId: products.brandId,
      })
      .from(affiliateLinks)
      .innerJoin(products, eq(affiliateLinks.productId, products.id))
      .where(eq(affiliateLinks.trackingCode, trackingCode.trim()))
      .limit(1);

    if (!link) {
      res.status(404).json({ error: 'Affiliate tracking code not found.' });
      return;
    }

    const secret = process.env.AFFILIATE_WEBHOOK_SECRET;
    const headerSecret = req.header('x-affiliate-secret');
    const serverCall =
      Boolean(secret && headerSecret) &&
      secret!.length === headerSecret!.length &&
      timingSafeEqual(Buffer.from(secret!), Buffer.from(headerSecret!));
    const user = req.dbUser;
    const isMerchant = user ? (await getManagedBrandIds(user.id)).includes(link.brandId) : false;
    if (!serverCall && !(user && (user.role === 'admin' || isMerchant))) {
      res.status(user ? 403 : 401).json({ error: 'Only the selling brand can confirm an affiliate order.' });
      return;
    }
    if (!serverCall && user && user.id === link.creatorId && user.role !== 'admin') {
      res.status(403).json({ error: 'You cannot confirm orders on your own affiliate link.' });
      return;
    }

    const amount = Number(orderAmountInr);
    if (!Number.isInteger(amount) || amount <= 0 || amount > 1_000_000) {
      res.status(400).json({ error: 'Order amount must be a whole number of rupees up to ₹10,00,000.' });
      return;
    }

    const totalCommissionInr = Math.max(1, Math.round((amount * link.commissionRatePct) / 100));
    const creatorShareInr = Math.round((totalCommissionInr * link.creatorSharePct) / 100);
    const platformShareInr = totalCommissionInr - creatorShareInr;
    const [brand] = await db.select({ ownerUserId: brands.ownerUserId }).from(brands).where(eq(brands.id, link.brandId)).limit(1);

    // The commission is billed to the selling brand. It must not come out of the shared escrow,
    // which holds other collaborations' money.
    const event = await db.transaction(async (tx) => {
      const [created] = await tx
        .insert(affiliateEvents)
        .values({
          linkId: link.id,
          eventType: 'conversion',
          orderAmountInr: amount,
          totalCommissionInr,
          creatorShareInr,
          platformShareInr,
          status: 'approved',
        })
        .returning();

      await tx
        .update(affiliateLinks)
        .set({ conversionsCount: sql`${affiliateLinks.conversionsCount} + 1` })
        .where(eq(affiliateLinks.id, link.id));

      const brandBilling = await getOrCreateLedgerAccount(brand?.ownerUserId ?? null, 'brand_billing', tx);
      const creatorAcc = await getOrCreateLedgerAccount(link.creatorId, 'creator_payable', tx);
      const platformAcc = await getOrCreateLedgerAccount(null, 'platform_revenue', tx);

      if (creatorShareInr > 0) {
        await recordBalancedLedgerTransfer(
          {
            debitAccountId: brandBilling.id,
            creditAccountId: creatorAcc.id,
            amountInr: creatorShareInr,
            referenceType: 'affiliate',
            referenceId: String(created.id),
            description: `Affiliate Creator Commission (${link.creatorSharePct}% of ₹${totalCommissionInr})`,
            idempotencyKey: `aff_creator_${created.id}`,
          },
          tx,
        );
      }
      if (platformShareInr > 0) {
        await recordBalancedLedgerTransfer(
          {
            debitAccountId: brandBilling.id,
            creditAccountId: platformAcc.id,
            amountInr: platformShareInr,
            referenceType: 'affiliate',
            referenceId: String(created.id),
            description: `Affiliate Platform Share on Order #${created.id}`,
            idempotencyKey: `aff_platform_${created.id}`,
          },
          tx,
        );
      }
      return created;
    });

    res.status(201).json({ event });
  } catch (err) {
    console.error('Affiliate conversion error:', err);
    res.status(500).json({ error: 'Failed to record affiliate conversion.' });
  }
});

// --- PRODUCT DETAILS & REVIEWS ---

marketplaceRouter.get('/products/:id', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const productId = Number(req.params.id);
    const [product] = await db
      .select({
        id: products.id,
        brandId: products.brandId,
        brandName: brands.name,
        brandVerified: brands.isVerified,
        name: products.name,
        description: products.description,
        category: products.category,
        priceInr: products.priceInr,
        discountPct: products.discountPct,
        imageUrl: products.imageUrl,
        colors: products.colors,
        sizes: products.sizes,
        merchantUrl: products.merchantUrl,
        inStock: products.inStock,
        clicksCount: products.clicksCount,
        tags: products.tags,
        attributes: products.attributes,
      })
      .from(products)
      .innerJoin(brands, eq(products.brandId, brands.id))
      .where(eq(products.id, productId))
      .limit(1);

    if (!product) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }

    const reviews = await db
      .select({
        id: productReviews.id,
        rating: productReviews.rating,
        comment: productReviews.comment,
        fitFeedback: productReviews.fitFeedback,
        sizePurchased: productReviews.sizePurchased,
        createdAt: productReviews.createdAt,
        userId: productReviews.userId,
        authorName: users.displayName,
        authorUsername: users.username,
        authorAvatarUrl: users.avatarUrl,
      })
      .from(productReviews)
      .innerJoin(users, eq(productReviews.userId, users.id))
      .where(eq(productReviews.productId, productId))
      .orderBy(desc(productReviews.createdAt));

    res.json({ product, reviews });
  } catch (err) {
    console.error('Product detail error:', err);
    res.status(500).json({ error: 'Failed to load product details.' });
  }
});

marketplaceRouter.post('/products/:id/reviews', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const productId = Number(req.params.id);
    const rating = Math.round(Number(req.body?.rating));
    const comment = String(req.body?.comment || '').trim();
    if (!Number.isInteger(rating) || rating < 1 || rating > 5) {
      res.status(400).json({ error: 'Choose a rating from 1 to 5 stars.' });
      return;
    }
    if (comment.length < 3) {
      res.status(400).json({ error: 'Write a few words about the fit or quality.' });
      return;
    }
    const rawFit = req.body?.fitFeedback ?? '';
    if (typeof rawFit !== 'string' || !['', 'runs_small', 'true_to_size', 'runs_large'].includes(rawFit)) {
      res.status(400).json({ error: 'Fit feedback must be "runs small", "true to size" or "runs large".' });
      return;
    }
    const rawSize = req.body?.sizePurchased ?? '';
    if (typeof rawSize !== 'string' || rawSize.length > 20) {
      res.status(400).json({ error: 'Choose the size you bought from the list.' });
      return;
    }
    const fitFeedback = rawFit;
    const sizePurchased = rawSize.trim();
    const [product] = await db
      .select({ id: products.id, sizes: products.sizes })
      .from(products)
      .where(eq(products.id, productId))
      .limit(1);
    if (!product) {
      res.status(404).json({ error: 'Product not found.' });
      return;
    }
    if (sizePurchased && !(product.sizes || []).includes(sizePurchased)) {
      res.status(400).json({ error: `Size "${sizePurchased}" is not offered for this product.` });
      return;
    }

    // One review per person per product: posting again updates it.
    const [existing] = await db
      .select({ id: productReviews.id })
      .from(productReviews)
      .where(and(eq(productReviews.productId, productId), eq(productReviews.userId, user.id)))
      .orderBy(desc(productReviews.createdAt))
      .limit(1);
    const values = { rating, comment: comment.slice(0, 600), fitFeedback, sizePurchased };
    const [saved] = existing
      ? await db
          .update(productReviews)
          .set({ ...values, createdAt: new Date() })
          .where(eq(productReviews.id, existing.id))
          .returning()
      : await db
          .insert(productReviews)
          .values({ productId, userId: user.id, ...values })
          .returning();

    res.status(existing ? 200 : 201).json({
      updated: Boolean(existing),
      review: { ...saved, authorName: user.displayName, authorUsername: user.username },
    });
  } catch (err) {
    console.error('Create product review error:', err);
    res.status(500).json({ error: 'Failed to submit review.' });
  }
});

marketplaceRouter.delete('/products/:id/reviews/mine', requireAuth, async (req: AuthRequest, res) => {
  try {
    const deleted = await db
      .delete(productReviews)
      .where(and(eq(productReviews.productId, Number(req.params.id)), eq(productReviews.userId, req.dbUser!.id)))
      .returning({ id: productReviews.id });
    res.json({ deleted: deleted.length });
  } catch (err) {
    console.error('Delete product review error:', err);
    res.status(500).json({ error: 'Failed to delete review.' });
  }
});

// --- CREATOR & BRAND ANALYTICS ---

marketplaceRouter.get('/analytics/creator', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const [userPosts, followerRows, followingRows, links, collabs, creatorAcc] = await Promise.all([
      db.select().from(posts).where(eq(posts.authorId, user.id)),
      db.select().from(follows).where(eq(follows.followingId, user.id)),
      db.select().from(follows).where(eq(follows.followerId, user.id)),
      db.select().from(affiliateLinks).where(eq(affiliateLinks.creatorId, user.id)),
      db.select().from(collaborations).where(eq(collaborations.creatorId, user.id)),
      getOrCreateLedgerAccount(user.id, 'creator_payable'),
    ]);

    const balance = await getLedgerBalance(creatorAcc.id);
    const totalImpressions = userPosts.reduce((s, p) => s + p.impressionsCount, 0);
    const totalLikes = userPosts.reduce((s, p) => s + p.likesCount, 0);
    const totalComments = userPosts.reduce((s, p) => s + p.commentsCount, 0);
    const totalSaves = userPosts.reduce((s, p) => s + p.savesCount, 0);
    const affiliateClicks = links.reduce((s, l) => s + l.clicksCount, 0);
    const affiliateOrders = links.reduce((s, l) => s + l.conversionsCount, 0);

    res.json({
      followersCount: followerRows.length,
      followingCount: followingRows.length,
      postsCount: userPosts.length,
      totalImpressions,
      totalLikes,
      totalComments,
      totalSaves,
      engagementRatePct:
        totalImpressions > 0
          ? Number((((totalLikes + totalComments + totalSaves) / totalImpressions) * 100).toFixed(2))
          : 0,
      affiliateClicks,
      affiliateOrders,
      completedCollaborations: collabs.filter((c) => c.status === 'completed').length,
      ledgerEarningsInr: balance,
      topPosts: [...userPosts].sort((a, b) => b.likesCount - a.likesCount).slice(0, 3),
    });
  } catch (err) {
    console.error('Creator analytics error:', err);
    res.status(500).json({ error: 'Failed to load creator analytics.' });
  }
});

marketplaceRouter.get('/analytics/brand', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const managedIds = await getManagedBrandIds(user.id);
    if (managedIds.length === 0) {
      res.json({ hasBrand: false, metrics: null, campaigns: [] });
      return;
    }
    const requestedBrandId = Number(req.query.brandId || 0);
    const activeBrandId = requestedBrandId && managedIds.includes(requestedBrandId) ? requestedBrandId : managedIds[0];

    const [brand] = await db.select().from(brands).where(eq(brands.id, activeBrandId)).limit(1);
    const [brandProds, brandCampaigns, brandCollabs, managedBrands] = await Promise.all([
      db.select().from(products).where(eq(products.brandId, brand.id)),
      db.select().from(campaigns).where(eq(campaigns.brandId, brand.id)),
      db.select().from(collaborations).where(eq(collaborations.brandId, brand.id)),
      db.select().from(brands).where(inArray(brands.id, managedIds)),
    ]);

    const totalClicks = brandProds.reduce((s, p) => s + p.clicksCount, 0);
    const totalBudgetInr = brandCampaigns.reduce((s, c) => s + c.budgetInr, 0);
    const totalSpentInr = brandCampaigns.reduce((s, c) => s + c.spentInr, 0);

    res.json({
      hasBrand: true,
      brand,
      managedBrands,
      campaigns: brandCampaigns,
      metrics: {
        followersCount: brand.followersCount,
        productsCount: brandProds.length,
        productClicks: totalClicks,
        campaignsCount: brandCampaigns.length,
        activeCampaignsCount: brandCampaigns.filter((c) => c.status === 'open' || c.status === 'active').length,
        collaborationsCount: brandCollabs.length,
        totalBudgetInr,
        totalSpentInr,
      },
    });
  } catch (err) {
    console.error('Brand analytics error:', err);
    res.status(500).json({ error: 'Failed to load brand analytics.' });
  }
});

marketplaceRouter.get('/analytics/brand/export', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const managedIds = await getManagedBrandIds(user.id);
    const brandCampaigns =
      user.role === 'admin'
        ? await db.select().from(campaigns)
        : managedIds.length > 0
          ? await db.select().from(campaigns).where(inArray(campaigns.brandId, managedIds))
          : [];

    if (String(req.query.format) === 'json') {
      res.json({ exportedAt: new Date().toISOString(), campaigns: brandCampaigns });
      return;
    }

    const header = 'Campaign ID,Title,Category,Status,Budget INR,Spent INR,Utilization %,Start Date,End Date';
    const rows = brandCampaigns.map((c) => {
      const util = c.budgetInr > 0 ? Math.round((c.spentInr / c.budgetInr) * 100) : 0;
      const safeTitle = `"${c.title.replace(/"/g, '""')}"`;
      return `${c.id},${safeTitle},${c.category},${c.status},${c.budgetInr},${c.spentInr},${util}%,${c.startDate},${c.endDate}`;
    });
    const csv = [header, ...rows].join('\n');
    res.setHeader('Content-Type', 'text/csv; charset=utf-8');
    res.setHeader('Content-Disposition', 'attachment; filename="fashionverse-campaign-analytics.csv"');
    res.send(csv);
  } catch (err) {
    console.error('Export brand analytics error:', err);
    res.status(500).json({ error: 'Failed to export analytics report.' });
  }
});

// --- MARKETING AGENCY MULTI-CLIENT MANAGEMENT ---

marketplaceRouter.get('/agency/clients', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const rows = await db
      .select({
        id: agencyClients.id,
        agencyUserId: agencyClients.agencyUserId,
        brandId: agencyClients.brandId,
        brandName: brands.name,
        brandCategory: brands.category,
        brandVerified: brands.isVerified,
        retainerInr: agencyClients.retainerInr,
        status: agencyClients.status,
        notes: agencyClients.notes,
        createdAt: agencyClients.createdAt,
      })
      .from(agencyClients)
      .innerJoin(brands, eq(agencyClients.brandId, brands.id))
      .where(eq(agencyClients.agencyUserId, user.id))
      .orderBy(desc(agencyClients.createdAt));

    res.json({ clients: rows });
  } catch (err) {
    console.error('Agency clients fetch error:', err);
    res.status(500).json({ error: 'Failed to load agency clients.' });
  }
});

marketplaceRouter.post('/agency/clients', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { brandId, newBrandName, newBrandCategory, newBrandDescription, retainerInr, notes } = req.body ?? {};

    let targetBrandId = brandId === undefined || brandId === null || brandId === '' ? 0 : Number(brandId);
    if (!Number.isInteger(targetBrandId) || targetBrandId < 0) {
      res.status(400).json({ error: 'Invalid brand.' });
      return;
    }
    let ownsBrand = false;
    if (!targetBrandId && typeof newBrandName === 'string' && newBrandName.trim()) {
      const slug = `${newBrandName.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-ag-${user.id}-${randomBytes(3).toString('hex')}`;
      const [createdBrand] = await db
        .insert(brands)
        .values({
          ownerUserId: user.id,
          name: newBrandName.trim().slice(0, 80),
          slug,
          description: String(newBrandDescription || 'Managed client fashion house.').slice(0, 300),
          category: String(newBrandCategory || 'Luxury').slice(0, 40),
        })
        .returning();
      targetBrandId = createdBrand.id;
      ownsBrand = true;
    }

    if (!targetBrandId) {
      res.status(400).json({ error: 'Select an existing brand or provide a new client brand name.' });
      return;
    }

    const [brand] = await db.select().from(brands).where(eq(brands.id, targetBrandId)).limit(1);
    if (!brand) {
      res.status(404).json({ error: 'Brand not found.' });
      return;
    }
    ownsBrand = ownsBrand || brand.ownerUserId === user.id || user.role === 'admin';
    const retainer = retainerInr === undefined || retainerInr === '' ? 35000 : Number(retainerInr);
    if (!Number.isInteger(retainer) || retainer < 5000 || retainer > 10_000_000) {
      res.status(400).json({ error: 'Retainer must be a whole amount from ₹5,000 to ₹1,00,00,000.' });
      return;
    }
    const cleanNotes = String(notes || 'Full-service creator campaign & lookbook management').slice(0, 300);

    // Managing someone else's brand needs the owner's approval: until then the link is 'pending'
    // and grants no access to campaigns or budgets.
    const [existing] = await db
      .select()
      .from(agencyClients)
      .where(and(eq(agencyClients.agencyUserId, user.id), eq(agencyClients.brandId, targetBrandId)))
      .limit(1);
    const status = ownsBrand ? 'active' : existing?.status === 'active' ? 'active' : 'pending';
    const [createdClient] = await db
      .insert(agencyClients)
      .values({ agencyUserId: user.id, brandId: targetBrandId, retainerInr: retainer, status, notes: cleanNotes })
      .onConflictDoUpdate({
        target: [agencyClients.agencyUserId, agencyClients.brandId],
        set: { retainerInr: retainer, notes: cleanNotes, status },
      })
      .returning();

    if (status === 'pending' && existing?.status !== 'pending') {
      await db.insert(notifications).values({
        userId: brand.ownerUserId,
        type: 'campaign',
        title: 'Agency access request',
        body: `${user.displayName} asked to manage ${brand.name}. Approve or decline it in your brand portal.`,
      });
    }

    if (user.role === 'user') {
      await db.update(users).set({ role: 'agency' }).where(eq(users.id, user.id));
    }

    res.status(201).json({ client: createdClient });
  } catch (err) {
    console.error('Add agency client error:', err);
    res.status(500).json({ error: 'Failed to add agency client.' });
  }
});

marketplaceRouter.get('/agency/requests', requireAuth, async (req: AuthRequest, res) => {
  try {
    const rows = await db
      .select({
        id: agencyClients.id,
        brandId: agencyClients.brandId,
        brandName: brands.name,
        agencyUserId: agencyClients.agencyUserId,
        agencyName: users.displayName,
        agencyUsername: users.username,
        retainerInr: agencyClients.retainerInr,
        notes: agencyClients.notes,
        createdAt: agencyClients.createdAt,
      })
      .from(agencyClients)
      .innerJoin(brands, eq(agencyClients.brandId, brands.id))
      .innerJoin(users, eq(agencyClients.agencyUserId, users.id))
      .where(and(eq(brands.ownerUserId, req.dbUser!.id), eq(agencyClients.status, 'pending')))
      .orderBy(desc(agencyClients.createdAt));
    res.json({ requests: rows });
  } catch (err) {
    console.error('Agency requests fetch error:', err);
    res.status(500).json({ error: 'Failed to load agency requests.' });
  }
});

/** The brand owner approves or declines an agency's request to manage their brand. */
marketplaceRouter.post('/agency/requests/:id/decide', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const decision = req.body?.decision;
    if (decision !== 'approve' && decision !== 'decline') {
      res.status(400).json({ error: 'Decision must be approve or decline.' });
      return;
    }
    const [link] = await db
      .select({ id: agencyClients.id, status: agencyClients.status, agencyUserId: agencyClients.agencyUserId, ownerUserId: brands.ownerUserId, brandName: brands.name })
      .from(agencyClients)
      .innerJoin(brands, eq(agencyClients.brandId, brands.id))
      .where(eq(agencyClients.id, Number(req.params.id)))
      .limit(1);
    if (!link || (link.ownerUserId !== user.id && user.role !== 'admin')) {
      res.status(404).json({ error: 'Request not found.' });
      return;
    }
    const [updated] = await db
      .update(agencyClients)
      .set({ status: decision === 'approve' ? 'active' : 'declined' })
      .where(and(eq(agencyClients.id, link.id), eq(agencyClients.status, 'pending')))
      .returning();
    if (!updated) {
      res.status(409).json({ error: 'This request was already decided.' });
      return;
    }
    await db.insert(notifications).values({
      userId: link.agencyUserId,
      type: 'campaign',
      title: decision === 'approve' ? 'Agency access approved' : 'Agency access declined',
      body: `${link.brandName} ${decision === 'approve' ? 'approved' : 'declined'} your request to manage the brand.`,
    });
    res.json({ client: updated });
  } catch (err) {
    console.error('Agency decision error:', err);
    res.status(500).json({ error: 'Failed to record the decision.' });
  }
});

// --- SPONSORED ADS / PROMOTED CONTENT ---

marketplaceRouter.get('/ads', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const rows = await db
      .select({
        id: adCampaigns.id,
        advertiserUserId: adCampaigns.advertiserUserId,
        brandId: adCampaigns.brandId,
        brandName: brands.name,
        title: adCampaigns.title,
        targetType: adCampaigns.targetType,
        targetId: adCampaigns.targetId,
        budgetInr: adCampaigns.budgetInr,
        dailyBudgetInr: adCampaigns.dailyBudgetInr,
        impressionsCount: adCampaigns.impressionsCount,
        clicksCount: adCampaigns.clicksCount,
        status: adCampaigns.status,
        createdAt: adCampaigns.createdAt,
      })
      .from(adCampaigns)
      .leftJoin(brands, eq(adCampaigns.brandId, brands.id))
      .orderBy(desc(adCampaigns.createdAt));

    const visible =
      user.role === 'admin'
        ? rows
        : rows.filter((a) => a.advertiserUserId === user.id);

    res.json({ ads: visible });
  } catch (err) {
    console.error('Ads fetch error:', err);
    res.status(500).json({ error: 'Failed to load ad campaigns.' });
  }
});

marketplaceRouter.post('/ads', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { title, targetType, targetId, budgetInr, dailyBudgetInr, brandId } = req.body ?? {};
    const budget = Number(budgetInr || 0);
    const cleanTitle = typeof title === 'string' ? title.trim().slice(0, 120) : '';
    const cleanTargetId = Number(targetId);
    if (!cleanTitle || !Number.isInteger(cleanTargetId) || cleanTargetId < 1 || !Number.isInteger(budget) || budget < 500 || budget > 10_000_000) {
      res.status(400).json({ error: 'Provide ad title, valid target post/product, and a whole-rupee budget of at least ₹500.' });
      return;
    }
    const daily = dailyBudgetInr === undefined || dailyBudgetInr === '' ? Math.max(200, Math.round(budget / 5)) : Number(dailyBudgetInr);
    if (!Number.isInteger(daily) || daily < 200 || daily > budget) {
      res.status(400).json({ error: 'Daily budget must be a whole amount between ₹200 and the total budget.' });
      return;
    }

    const cleanType = targetType === 'product' ? 'product' : 'post';
    const managed = await getManagedBrandIds(user.id);
    const cleanBrandId = brandId === undefined || brandId === null || brandId === '' ? null : Number(brandId);
    if (cleanBrandId !== null && !(managed.includes(cleanBrandId) || user.role === 'admin')) {
      res.status(403).json({ error: 'You can only advertise for brands you manage.' });
      return;
    }

    // You may only promote your own post, or a product from a brand you manage.
    if (cleanType === 'post') {
      const [post] = await db.select({ authorId: posts.authorId, status: posts.status }).from(posts).where(eq(posts.id, cleanTargetId)).limit(1);
      if (!post || post.status !== 'published') {
        res.status(404).json({ error: 'Post not found.' });
        return;
      }
      if (post.authorId !== user.id && user.role !== 'admin') {
        res.status(403).json({ error: 'You can only promote your own posts.' });
        return;
      }
    } else {
      const [product] = await db.select({ brandId: products.brandId }).from(products).where(eq(products.id, cleanTargetId)).limit(1);
      if (!product) {
        res.status(404).json({ error: 'Product not found.' });
        return;
      }
      if (!managed.includes(product.brandId) && user.role !== 'admin') {
        res.status(403).json({ error: 'You can only promote products from brands you manage.' });
        return;
      }
    }

    const sponsorName = cleanBrandId
      ? (await db.select({ name: brands.name }).from(brands).where(eq(brands.id, cleanBrandId)).limit(1))[0]?.name ?? user.displayName
      : user.displayName;

    const created = await db.transaction(async (tx) => {
      const [ad] = await tx
        .insert(adCampaigns)
        .values({
          advertiserUserId: user.id,
          brandId: cleanBrandId,
          title: cleanTitle,
          targetType: cleanType,
          targetId: cleanTargetId,
          budgetInr: budget,
          dailyBudgetInr: daily,
          impressionsCount: 0,
          clicksCount: 0,
          status: 'active',
        })
        .returning();

      const billingAcc = await getOrCreateLedgerAccount(user.id, 'brand_billing', tx);
      const platformRev = await getOrCreateLedgerAccount(null, 'platform_revenue', tx);
      await recordBalancedLedgerTransfer(
        {
          debitAccountId: billingAcc.id,
          creditAccountId: platformRev.id,
          amountInr: budget,
          referenceType: 'sponsored_ad',
          referenceId: String(ad.id),
          description: `Sponsored Boost Campaign: ${ad.title}`,
          idempotencyKey: `ad_fund_${ad.id}`,
        },
        tx,
      );

      if (cleanType === 'post') {
        await tx.update(posts).set({ isSponsored: true, sponsorBrandName: sponsorName }).where(eq(posts.id, cleanTargetId));
      }
      return ad;
    });

    res.status(201).json({ ad: created });
  } catch (err) {
    console.error('Create ad error:', err);
    res.status(500).json({ error: 'Failed to launch sponsored ad campaign.' });
  }
});

marketplaceRouter.patch('/ads/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const adId = Number(req.params.id);
    const user = req.dbUser!;
    const [existing] = await db.select().from(adCampaigns).where(eq(adCampaigns.id, adId)).limit(1);
    if (!existing || (existing.advertiserUserId !== user.id && user.role !== 'admin')) {
      res.status(403).json({ error: 'Unauthorized to update this ad campaign.' });
      return;
    }
    const nextStatus = req.body?.status === 'paused' ? 'paused' : 'active';
    const [updated] = await db
      .update(adCampaigns)
      .set({ status: nextStatus })
      .where(eq(adCampaigns.id, adId))
      .returning();
    res.json({ ad: updated });
  } catch (err) {
    console.error('Update ad status error:', err);
    res.status(500).json({ error: 'Failed to update ad status.' });
  }
});

marketplaceRouter.post('/ads/:id/click', async (req, res) => {
  try {
    const adId = Number(req.params.id);
    const [updated] = await db
      .update(adCampaigns)
      .set({
        clicksCount: sql`${adCampaigns.clicksCount} + 1`,
        impressionsCount: sql`${adCampaigns.impressionsCount} + 5`,
      })
      .where(eq(adCampaigns.id, adId))
      .returning();
    res.json({ ad: updated });
  } catch (err) {
    console.error('Ad click track error:', err);
    res.status(500).json({ error: 'Failed to record ad engagement.' });
  }
});

