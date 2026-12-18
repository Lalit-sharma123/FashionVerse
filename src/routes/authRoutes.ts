import { Router } from 'express';
import { and, desc, eq, ilike, inArray, or, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import {
  aiCredits,
  blockedUsers,
  brands,
  communities,
  communityMembers,
  creatorProfiles,
  follows,
  mutedUsers,
  notificationPreferences,
  postBookmarks,
  posts,
  stylingServices,
  stylists,
  subscriptionPlans,
  subscriptions,
  supportTickets,
  userCredentials,
  userSessions,
  users,
  verificationRequests,
  wardrobeItems,
} from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { ensureSeeded } from '../services/seedService.ts';
import { validateIdParams } from '../middleware/params.ts';
import { isUploadUrl } from '../services/uploadService.ts';
import { verifyPassword } from '../services/authService.ts';

export const authRouter = validateIdParams(Router());

function computeUserBadges(user: {
  role: string;
  isVerified: boolean;
  points: number;
  streakDays: number;
}, postsCount: number, followersCount: number): string[] {
  const badges: string[] = [];
  if (user.isVerified) badges.push('Verified Member');
  if (user.role === 'creator') badges.push('Editorial Creator');
  if (user.role === 'stylist') badges.push('Certified Stylist');
  if (user.role === 'brand') badges.push('Fashion House');
  if (user.streakDays >= 7) badges.push(`${user.streakDays}-Day Style Streak`);
  if (user.points >= 1000) badges.push('Tastemaker 1K+');
  if (postsCount >= 1) badges.push('Lookbook Contributor');
  if (followersCount >= 3) badges.push('Community Voice');
  return badges;
}

authRouter.get('/me', requireAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const user = req.dbUser!;
    const [credits] = await db.select().from(aiCredits).where(eq(aiCredits.userId, user.id)).limit(1);
    const activeSubs = await db
      .select({
        id: subscriptions.id,
        status: subscriptions.status,
        billingCycle: subscriptions.billingCycle,
        currentPeriodEnd: subscriptions.currentPeriodEnd,
        planName: subscriptionPlans.name,
        planSlug: subscriptionPlans.slug,
        aiCreditsMonthly: subscriptionPlans.aiCreditsMonthly,
        maxWardrobeItems: subscriptionPlans.maxWardrobeItems,
      })
      .from(subscriptions)
      .innerJoin(subscriptionPlans, eq(subscriptions.planId, subscriptionPlans.id))
      .where(eq(subscriptions.userId, user.id))
      .orderBy(desc(subscriptions.createdAt))
      .limit(1);

    const verifications = await db
      .select()
      .from(verificationRequests)
      .where(eq(verificationRequests.userId, user.id))
      .orderBy(desc(verificationRequests.createdAt));

    const [followerRows, followingRows] = await Promise.all([
      db.select({ id: follows.id }).from(follows).where(eq(follows.followingId, user.id)),
      db.select({ id: follows.id }).from(follows).where(eq(follows.followerId, user.id)),
    ]);

    // Record/refresh login session history
    const ua = String(req.headers['user-agent'] || 'Web Browser').slice(0, 140);
    const ipHint = String(req.headers['x-forwarded-for'] || req.ip || 'session').split(',')[0].trim().slice(0, 64);
    const latestSessions = await db
      .select()
      .from(userSessions)
      .where(eq(userSessions.userId, user.id))
      .orderBy(desc(userSessions.lastActiveAt))
      .limit(1);
    const latest = latestSessions[0];
    if (!latest || latest.userAgent !== ua || Date.now() - new Date(latest.lastActiveAt).getTime() > 60 * 60 * 1000) {
      await db.insert(userSessions).values({ userId: user.id, userAgent: ua, ipHint });
    } else {
      await db.update(userSessions).set({ lastActiveAt: new Date() }).where(eq(userSessions.id, latest.id));
    }

    res.json({
      user: {
        ...user,
        followersCount: followerRows.length,
        followingCount: followingRows.length,
      },
      aiCredits: credits ?? { balance: 25, monthlyUsed: 0 },
      subscription: activeSubs[0] ?? {
        planName: 'Free Explorer',
        planSlug: 'free',
        status: 'active',
        billingCycle: 'monthly',
        aiCreditsMonthly: 25,
        maxWardrobeItems: 40,
      },
      verificationRequests: verifications,
    });
  } catch (err) {
    console.error('Failed to fetch current user:', err);
    res.status(500).json({ error: 'Failed to load account profile.' });
  }
});

authRouter.put('/me/onboarding', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const {
      displayName,
      username,
      bio,
      avatarUrl,
      coverUrl,
      location,
      genderPreference,
      fashionInterests,
      preferredCategories,
      favoriteBrands,
      favoriteStyles,
      preferredColors,
      privacyPrivate,
      accountType,
    } = req.body ?? {};

    let cleanUsername = user.username;
    if (typeof username === 'string' && username.trim() && username.trim().toLowerCase() !== user.username) {
      cleanUsername = username.trim().toLowerCase().replace(/[^a-z0-9_]/g, '');
      if (!/^[a-z0-9_]{3,30}$/.test(cleanUsername)) {
        res.status(400).json({ error: 'Usernames are 3 to 30 letters, numbers or underscores.' });
        return;
      }
    }
    // Profile images must be our own uploads or bundled looks (an unchanged value is kept as is).
    const imageField = (v: unknown, current: string): string | null => {
      if (typeof v !== 'string') return current;
      const u = v.trim();
      if (u === current) return current;
      if (!u) return '';
      if (isUploadUrl(u) || /^\/src\/assets\/images\/[\w.-]+\.(jpe?g|png|webp)$/i.test(u)) return u.slice(0, 300);
      return null;
    };
    const nextAvatar = imageField(avatarUrl, user.avatarUrl);
    const nextCover = imageField(coverUrl, user.coverUrl);
    if (nextAvatar === null || nextCover === null) {
      res.status(400).json({ error: 'Upload a photo or choose one of the preset portraits.' });
      return;
    }

    const [updated] = await db
      .update(users)
      .set({
        displayName:
          typeof displayName === 'string' && displayName.trim()
            ? displayName.trim().slice(0, 80)
            : user.displayName,
        username: cleanUsername,
        bio: typeof bio === 'string' ? bio.slice(0, 400) : user.bio,
        avatarUrl: nextAvatar || user.avatarUrl,
        coverUrl: nextCover,
        location: typeof location === 'string' ? location.slice(0, 80) : user.location,
        genderPreference:
          typeof genderPreference === 'string' ? genderPreference.slice(0, 40) : user.genderPreference,
        fashionInterests: Array.isArray(fashionInterests)
          ? fashionInterests.slice(0, 12).map((x) => String(x).slice(0, 40))
          : user.fashionInterests,
        preferredCategories: Array.isArray(preferredCategories)
          ? preferredCategories.slice(0, 12).map(String)
          : user.preferredCategories,
        favoriteBrands: Array.isArray(favoriteBrands)
          ? favoriteBrands.slice(0, 12).map(String)
          : user.favoriteBrands,
        favoriteStyles: Array.isArray(favoriteStyles)
          ? favoriteStyles.slice(0, 12).map(String)
          : user.favoriteStyles,
        preferredColors: Array.isArray(preferredColors)
          ? preferredColors.slice(0, 10).map(String)
          : user.preferredColors,
        privacyPrivate: typeof privacyPrivate === 'boolean' ? privacyPrivate : user.privacyPrivate,
        onboardingCompleted: true,
        updatedAt: new Date(),
      })
      .where(eq(users.id, user.id))
      .returning();

    // If user chose creator/brand/stylist during onboarding and hasn't applied yet, record draft verification request
    if (
      typeof accountType === 'string' &&
      ['creator', 'brand', 'stylist'].includes(accountType) &&
      user.role === 'user'
    ) {
      const existingVerif = await db
        .select()
        .from(verificationRequests)
        .where(
          and(
            eq(verificationRequests.userId, user.id),
            eq(verificationRequests.targetRole, accountType),
          ),
        )
        .limit(1);

      if (existingVerif.length === 0) {
        await db.insert(verificationRequests).values({
          userId: user.id,
          targetRole: accountType,
          businessName: updated.displayName,
          notes: `Submitted via onboarding as ${accountType}`,
          status: 'pending',
        });
      }
      if (accountType === 'creator') {
        await db
          .insert(creatorProfiles)
          .values({
            userId: user.id,
            niche: (updated.fashionInterests || []).join(', ') || 'Editorial & Streetwear',
            audienceSize: 1000,
            engagementRatePct: 5,
            ratePerPostInr: 10000,
          })
          .onConflictDoNothing();
      }
    }

    res.json({ user: updated });
  } catch (err) {
    if ((err as { code?: string; cause?: { code?: string } })?.code === '23505' || (err as { cause?: { code?: string } })?.cause?.code === '23505') {
      res.status(409).json({ error: 'That username is already taken.' });
      return;
    }
    console.error('Onboarding update failed:', err);
    res.status(500).json({ error: 'Could not update your profile.' });
  }
});

authRouter.post('/verifications', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { targetRole, businessName, portfolioUrl, notes } = req.body ?? {};
    if (!['creator', 'brand', 'stylist', 'agency'].includes(targetRole)) {
      res.status(400).json({ error: 'Invalid verification target role.' });
      return;
    }

    const [created] = await db
      .insert(verificationRequests)
      .values({
        userId: user.id,
        targetRole,
        businessName: String(businessName || user.displayName).slice(0, 120),
        portfolioUrl: String(portfolioUrl || '').slice(0, 240),
        notes: String(notes || '').slice(0, 500),
        status: 'pending',
      })
      .returning();

    if (targetRole === 'creator') {
      await db
        .insert(creatorProfiles)
        .values({
          userId: user.id,
          niche: String(notes || 'Editorial & Streetwear').slice(0, 100),
          audienceSize: 5000,
          engagementRatePct: 5,
          ratePerPostInr: 12000,
        })
        .onConflictDoNothing();
    } else if (targetRole === 'brand') {
      const brandName = String(businessName || `${user.displayName} Studio`).slice(0, 80);
      const slug = `${brandName.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${user.id}`;
      await db
        .insert(brands)
        .values({
          ownerUserId: user.id,
          name: brandName,
          slug,
          description: String(notes || 'Independent contemporary fashion label.').slice(0, 300),
          website: String(portfolioUrl || ''),
          category: 'Contemporary',
        })
        .onConflictDoNothing();
    } else if (targetRole === 'stylist') {
      await db
        .insert(stylists)
        .values({
          userId: user.id,
          specialty: String(businessName || 'Personal Wardrobe Curation').slice(0, 100),
          bio: String(notes || 'Certified fashion stylist offering personalized outfit edits.').slice(0, 300),
          hourlyRateInr: 2500,
        })
        .onConflictDoNothing();
    }

    res.status(201).json({ verification: created });
  } catch (err) {
    console.error('Verification request failed:', err);
    res.status(500).json({ error: 'Failed to submit verification application.' });
  }
});

// Member directory with follower counts and live follow status
authRouter.get('/users/directory', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const q = String(req.query.q || '').trim();
    const roleFilter = String(req.query.role || 'all');

    const userRows = q
      ? await db
          .select()
          .from(users)
          .where(
            and(
              eq(users.isActive, true),
              or(ilike(users.displayName, `%${q}%`), ilike(users.username, `%${q}%`), ilike(users.bio, `%${q}%`)),
            ),
          )
          .limit(50)
      : await db.select().from(users).where(eq(users.isActive, true)).orderBy(desc(users.points)).limit(50);

    const filtered = roleFilter !== 'all' ? userRows.filter((u) => u.role === roleFilter) : userRows;

    const [allFollows, allPosts] = await Promise.all([
      db.select().from(follows),
      db.select({ authorId: posts.authorId }).from(posts).where(eq(posts.status, 'published')),
    ]);

    const followerCountMap = new Map<number, number>();
    const followingCountMap = new Map<number, number>();
    const myFollowingSet = new Set<number>();

    for (const f of allFollows) {
      followerCountMap.set(f.followingId, (followerCountMap.get(f.followingId) || 0) + 1);
      followingCountMap.set(f.followerId, (followingCountMap.get(f.followerId) || 0) + 1);
      if (req.dbUser && f.followerId === req.dbUser.id) {
        myFollowingSet.add(f.followingId);
      }
    }

    const postCountMap = new Map<number, number>();
    for (const p of allPosts) {
      postCountMap.set(p.authorId, (postCountMap.get(p.authorId) || 0) + 1);
    }

    res.json({
      users: filtered.map((u) => ({
        id: u.id,
        username: u.username,
        displayName: u.displayName,
        bio: u.bio,
        avatarUrl: u.avatarUrl,
        coverUrl: u.coverUrl,
        role: u.role,
        isVerified: u.isVerified,
        location: u.location,
        fashionInterests: u.fashionInterests,
        points: u.points,
        followersCount: followerCountMap.get(u.id) || 0,
        followingCount: followingCountMap.get(u.id) || 0,
        postsCount: postCountMap.get(u.id) || 0,
        isFollowing: myFollowingSet.has(u.id),
      })),
    });
  } catch (err) {
    console.error('Directory fetch error:', err);
    res.status(500).json({ error: 'Failed to load community directory.' });
  }
});

// Complete User Profile (Normal / Creator / Brand / Stylist)
authRouter.get('/profiles/:username', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const username = String(req.params.username).toLowerCase();
    const [profile] = await db.select().from(users).where(eq(users.username, username)).limit(1);
    const viewerIsStaff = req.dbUser?.role === 'admin' || req.dbUser?.role === 'moderator';
    const hiddenAccount = profile && (profile.isSuspended || !profile.isActive) && req.dbUser?.id !== profile.id && !viewerIsStaff;
    if (!profile || hiddenAccount) {
      res.status(404).json({ error: 'Profile not found.' });
      return;
    }
    if (req.dbUser && req.dbUser.id !== profile.id && !viewerIsStaff) {
      const [blockedMe] = await db
        .select({ id: blockedUsers.id })
        .from(blockedUsers)
        .where(and(eq(blockedUsers.blockerId, profile.id), eq(blockedUsers.blockedId, req.dbUser.id)))
        .limit(1);
      if (blockedMe) {
        res.status(404).json({ error: 'Profile not found.' });
        return;
      }
    }

    const [followerRows, followingRows] = await Promise.all([
      db.select().from(follows).where(eq(follows.followingId, profile.id)),
      db.select().from(follows).where(eq(follows.followerId, profile.id)),
    ]);

    const viewerId = req.dbUser?.id ?? null;
    const isOwner = viewerId === profile.id;
    const isFollowing = viewerId ? followerRows.some((f) => f.followerId === viewerId) : false;
    const isFollowedBy = viewerId ? followingRows.some((f) => f.followingId === viewerId) : false;

    let isBlocked = false;
    if (viewerId && !isOwner) {
      const [blk] = await db
        .select()
        .from(blockedUsers)
        .where(and(eq(blockedUsers.blockerId, viewerId), eq(blockedUsers.blockedId, profile.id)))
        .limit(1);
      isBlocked = Boolean(blk);
    }

    const canViewPrivate =
      !isBlocked && (!profile.privacyPrivate || isOwner || isFollowing || req.dbUser?.role === 'admin');

    const allUserPosts = canViewPrivate
      ? await db
          .select()
          .from(posts)
          .where(eq(posts.authorId, profile.id))
          .orderBy(desc(posts.createdAt))
          .limit(30)
      : [];

    const now = new Date();
    const canSeeFollowersOnly = isOwner || isFollowing || viewerIsStaff;
    const visiblePosts = isOwner
      ? allUserPosts
      : allUserPosts.filter(
          (p) =>
            (p.status === 'published' || (p.status === 'scheduled' && p.scheduledAt && new Date(p.scheduledAt) <= now)) &&
            (p.visibility !== 'private' || canSeeFollowersOnly),
        );

    const [creatorRows, brandRows, stylistRows, membershipRows, bookmarkRows, wardrobeRows] =
      await Promise.all([
        db.select().from(creatorProfiles).where(eq(creatorProfiles.userId, profile.id)).limit(1),
        db.select().from(brands).where(eq(brands.ownerUserId, profile.id)),
        db.select().from(stylists).where(eq(stylists.userId, profile.id)).limit(1),
        db
          .select({
            id: communities.id,
            name: communities.name,
            slug: communities.slug,
            category: communities.category,
            membersCount: communities.membersCount,
          })
          .from(communityMembers)
          .innerJoin(communities, eq(communityMembers.communityId, communities.id))
          .where(eq(communityMembers.userId, profile.id)),
        // Saved collections are personal: only the owner sees them.
        isOwner
          ? db
              .select({
                id: posts.id,
                title: posts.title,
                imageUrl: posts.imageUrl,
                category: posts.category,
                collectionName: postBookmarks.collectionName,
              })
              .from(postBookmarks)
              .innerJoin(posts, eq(postBookmarks.postId, posts.id))
              .where(eq(postBookmarks.userId, profile.id))
              .orderBy(desc(postBookmarks.createdAt))
              .limit(20)
          : Promise.resolve([]),
        canViewPrivate
          ? db
              .select()
              .from(wardrobeItems)
              .where(eq(wardrobeItems.userId, profile.id))
              .orderBy(desc(wardrobeItems.wearCount))
              .limit(12)
          : Promise.resolve([]),
      ]);

    const stylistData = stylistRows[0] ?? null;
    const stylistSrv = stylistData
      ? await db.select().from(stylingServices).where(eq(stylingServices.stylistId, stylistData.id))
      : [];

    const badges = computeUserBadges(profile, visiblePosts.length, followerRows.length);

    res.json({
      profile: {
        id: profile.id,
        username: profile.username,
        displayName: profile.displayName,
        bio: profile.bio,
        avatarUrl: profile.avatarUrl,
        coverUrl: profile.coverUrl,
        role: profile.role,
        isVerified: profile.isVerified,
        fashionInterests: profile.fashionInterests,
        preferredCategories: profile.preferredCategories,
        favoriteBrands: profile.favoriteBrands,
        favoriteStyles: profile.favoriteStyles,
        preferredColors: profile.preferredColors,
        location: profile.location,
        privacyPrivate: profile.privacyPrivate,
        points: profile.points,
        streakDays: profile.streakDays,
        followersCount: followerRows.length,
        followingCount: followingRows.length,
        postsCount: visiblePosts.filter((p) => p.status === 'published').length,
        isFollowing,
        isFollowedBy,
        isBlocked,
        canViewPrivate,
        badges,
      },
      posts: visiblePosts,
      creatorProfile: creatorRows[0] ?? null,
      brands: brandRows,
      stylistProfile: stylistData ? { ...stylistData, services: stylistSrv } : null,
      joinedCommunities: membershipRows,
      savedCollections: bookmarkRows,
      wardrobePreview: wardrobeRows,
    });
  } catch (err) {
    console.error('Profile lookup failed:', err);
    res.status(500).json({ error: 'Failed to fetch user profile.' });
  }
});

// Followers list by username
authRouter.get('/profiles/:username/followers', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const username = String(req.params.username).toLowerCase();
    const [target] = await db.select().from(users).where(eq(users.username, username)).limit(1);
    if (!target) {
      res.status(404).json({ error: 'User not found.' });
      return;
    }

    const followerEdges = await db
      .select({ followerId: follows.followerId })
      .from(follows)
      .where(eq(follows.followingId, target.id));

    const ids = followerEdges.map((f) => f.followerId);
    if (ids.length === 0) {
      res.json({ users: [] });
      return;
    }

    const rows = await db.select().from(users).where(inArray(users.id, ids));
    let myFollowing = new Set<number>();
    if (req.dbUser) {
      const mine = await db
        .select({ followingId: follows.followingId })
        .from(follows)
        .where(eq(follows.followerId, req.dbUser.id));
      myFollowing = new Set(mine.map((m) => m.followingId));
    }

    res.json({
      users: rows.map((u) => ({
        id: u.id,
        username: u.username,
        displayName: u.displayName,
        bio: u.bio,
        avatarUrl: u.avatarUrl,
        role: u.role,
        isVerified: u.isVerified,
        location: u.location,
        points: u.points,
        isFollowing: myFollowing.has(u.id),
      })),
    });
  } catch (err) {
    console.error('Followers list error:', err);
    res.status(500).json({ error: 'Failed to load followers.' });
  }
});

// Following list by username
authRouter.get('/profiles/:username/following', optionalAuth, async (req: AuthRequest, res) => {
  try {
    await ensureSeeded();
    const username = String(req.params.username).toLowerCase();
    const [target] = await db.select().from(users).where(eq(users.username, username)).limit(1);
    if (!target) {
      res.status(404).json({ error: 'User not found.' });
      return;
    }

    const followingEdges = await db
      .select({ followingId: follows.followingId })
      .from(follows)
      .where(eq(follows.followerId, target.id));

    const ids = followingEdges.map((f) => f.followingId);
    if (ids.length === 0) {
      res.json({ users: [] });
      return;
    }

    const rows = await db.select().from(users).where(inArray(users.id, ids));
    let myFollowing = new Set<number>();
    if (req.dbUser) {
      const mine = await db
        .select({ followingId: follows.followingId })
        .from(follows)
        .where(eq(follows.followerId, req.dbUser.id));
      myFollowing = new Set(mine.map((m) => m.followingId));
    }

    res.json({
      users: rows.map((u) => ({
        id: u.id,
        username: u.username,
        displayName: u.displayName,
        bio: u.bio,
        avatarUrl: u.avatarUrl,
        role: u.role,
        isVerified: u.isVerified,
        location: u.location,
        points: u.points,
        isFollowing: myFollowing.has(u.id),
      })),
    });
  } catch (err) {
    console.error('Following list error:', err);
    res.status(500).json({ error: 'Failed to load following list.' });
  }
});

// Personal Profile Analytics
authRouter.get('/profiles/me/analytics', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const [userPosts, followerRows, followingRows] = await Promise.all([
      db.select().from(posts).where(eq(posts.authorId, user.id)),
      db.select().from(follows).where(eq(follows.followingId, user.id)),
      db.select().from(follows).where(eq(follows.followerId, user.id)),
    ]);

    const totalViews = userPosts.reduce((s, p) => s + p.impressionsCount, 0);
    const totalLikes = userPosts.reduce((s, p) => s + p.likesCount, 0);
    const totalSaves = userPosts.reduce((s, p) => s + p.savesCount, 0);
    const totalComments = userPosts.reduce((s, p) => s + p.commentsCount, 0);

    res.json({
      followersCount: followerRows.length,
      followingCount: followingRows.length,
      postsCount: userPosts.length,
      totalViews,
      totalLikes,
      totalSaves,
      totalComments,
    });
  } catch (err) {
    console.error('Profile analytics error:', err);
    res.status(500).json({ error: 'Failed to compute profile analytics.' });
  }
});

// Block / Unblock users
authRouter.get('/me/blocked', requireAuth, async (req: AuthRequest, res) => {
  try {
    const rows = await db
      .select({
        id: users.id,
        username: users.username,
        displayName: users.displayName,
        avatarUrl: users.avatarUrl,
      })
      .from(blockedUsers)
      .innerJoin(users, eq(blockedUsers.blockedId, users.id))
      .where(eq(blockedUsers.blockerId, req.dbUser!.id));
    res.json({ blockedUsers: rows });
  } catch (err) {
    console.error('Blocked users fetch error:', err);
    res.status(500).json({ error: 'Failed to load blocked accounts.' });
  }
});

authRouter.post('/users/:id/block', requireAuth, async (req: AuthRequest, res) => {
  try {
    const targetId = Number(req.params.id);
    const user = req.dbUser!;
    if (targetId === user.id) {
      res.status(400).json({ error: 'Cannot block your own account.' });
      return;
    }
    const [target] = await db.select({ id: users.id }).from(users).where(eq(users.id, targetId)).limit(1);
    if (!target) {
      res.status(404).json({ error: 'User not found.' });
      return;
    }

    const existing = await db
      .select()
      .from(blockedUsers)
      .where(and(eq(blockedUsers.blockerId, user.id), eq(blockedUsers.blockedId, targetId)))
      .limit(1);

    if (existing.length > 0) {
      await db
        .delete(blockedUsers)
        .where(and(eq(blockedUsers.blockerId, user.id), eq(blockedUsers.blockedId, targetId)));
      res.json({ blocked: false });
      return;
    }

    await db.insert(blockedUsers).values({ blockerId: user.id, blockedId: targetId }).onConflictDoNothing();
    // Remove mutual follow edges on block
    await db
      .delete(follows)
      .where(
        or(
          and(eq(follows.followerId, user.id), eq(follows.followingId, targetId)),
          and(eq(follows.followerId, targetId), eq(follows.followingId, user.id)),
        ),
      );
    res.json({ blocked: true });
  } catch (err) {
    console.error('Block toggle error:', err);
    res.status(500).json({ error: 'Failed to update block status.' });
  }
});

// Notification preferences
authRouter.get('/me/notification-preferences', requireAuth, async (req: AuthRequest, res) => {
  try {
    const [prefs] = await db
      .select()
      .from(notificationPreferences)
      .where(eq(notificationPreferences.userId, req.dbUser!.id))
      .limit(1);
    res.json({
      preferences: prefs ?? {
        emailFollows: true,
        emailComments: true,
        emailCampaigns: true,
        pushMessages: true,
      },
    });
  } catch (err) {
    console.error('Notification prefs error:', err);
    res.status(500).json({ error: 'Failed to load notification preferences.' });
  }
});

authRouter.put('/me/notification-preferences', requireAuth, async (req: AuthRequest, res) => {
  try {
    const { emailFollows, emailComments, emailCampaigns, pushMessages } = req.body ?? {};
    const [saved] = await db
      .insert(notificationPreferences)
      .values({
        userId: req.dbUser!.id,
        emailFollows: emailFollows !== false,
        emailComments: emailComments !== false,
        emailCampaigns: emailCampaigns !== false,
        pushMessages: pushMessages !== false,
      })
      .onConflictDoUpdate({
        target: notificationPreferences.userId,
        set: {
          emailFollows: emailFollows !== false,
          emailComments: emailComments !== false,
          emailCampaigns: emailCampaigns !== false,
          pushMessages: pushMessages !== false,
          updatedAt: new Date(),
        },
      })
      .returning();
    res.json({ preferences: saved });
  } catch (err) {
    console.error('Update notification prefs error:', err);
    res.status(500).json({ error: 'Failed to save notification preferences.' });
  }
});

// Account deactivation toggle
authRouter.post('/me/deactivate', requireAuth, async (req: AuthRequest, res) => {
  try {
    const [updated] = await db
      .update(users)
      .set({ isActive: false, privacyPrivate: true, updatedAt: new Date() })
      .where(eq(users.id, req.dbUser!.id))
      .returning();
    // Sign out every device; signing in again reactivates the account.
    await db
      .update(userCredentials)
      .set({ sessionVersion: sql`${userCredentials.sessionVersion} + 1`, updatedAt: new Date() })
      .where(eq(userCredentials.userId, req.dbUser!.id));
    res.json({ deactivated: true, user: updated });
  } catch (err) {
    console.error('Deactivate account error:', err);
    res.status(500).json({ error: 'Failed to deactivate account.' });
  }
});

// Login & active session history
authRouter.get('/me/sessions', requireAuth, async (req: AuthRequest, res) => {
  try {
    const sessions = await db
      .select()
      .from(userSessions)
      .where(eq(userSessions.userId, req.dbUser!.id))
      .orderBy(desc(userSessions.lastActiveAt))
      .limit(10);
    res.json({ sessions });
  } catch (err) {
    console.error('Sessions fetch error:', err);
    res.status(500).json({ error: 'Failed to load session history.' });
  }
});

// Permanent account deletion (cascades user-owned social & wardrobe records)
authRouter.delete('/me', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (req.body?.confirmDelete !== true) {
      res.status(400).json({ error: 'Account deletion must be explicitly confirmed.' });
      return;
    }
    // Re-authenticate: a stolen session token alone must not be able to erase the account.
    const [cred] = await db.select().from(userCredentials).where(eq(userCredentials.userId, user.id)).limit(1);
    const password = typeof req.body?.password === 'string' ? req.body.password : '';
    if (cred && !(await verifyPassword(password, cred.passwordHash))) {
      res.status(401).json({ error: 'Enter your current password to delete the account.' });
      return;
    }
    await db.delete(users).where(eq(users.id, user.id));
    res.json({ deleted: true });
  } catch (err) {
    console.error('Delete account error:', err);
    res.status(500).json({ error: 'Failed to delete account.' });
  }
});

// Mute / Unmute users from feed
authRouter.get('/me/muted', requireAuth, async (req: AuthRequest, res) => {
  try {
    const rows = await db
      .select({
        id: users.id,
        username: users.username,
        displayName: users.displayName,
        avatarUrl: users.avatarUrl,
      })
      .from(mutedUsers)
      .innerJoin(users, eq(mutedUsers.mutedId, users.id))
      .where(eq(mutedUsers.muterId, req.dbUser!.id));
    res.json({ mutedUsers: rows });
  } catch (err) {
    console.error('Muted users fetch error:', err);
    res.status(500).json({ error: 'Failed to load muted accounts.' });
  }
});

authRouter.post('/users/:id/mute', requireAuth, async (req: AuthRequest, res) => {
  try {
    const targetId = Number(req.params.id);
    const user = req.dbUser!;
    if (targetId === user.id) {
      res.status(400).json({ error: 'Cannot mute your own account.' });
      return;
    }
    const [target] = await db.select({ id: users.id }).from(users).where(eq(users.id, targetId)).limit(1);
    if (!target) {
      res.status(404).json({ error: 'User not found.' });
      return;
    }

    const existing = await db
      .select()
      .from(mutedUsers)
      .where(and(eq(mutedUsers.muterId, user.id), eq(mutedUsers.mutedId, targetId)))
      .limit(1);

    if (existing.length > 0) {
      await db
        .delete(mutedUsers)
        .where(and(eq(mutedUsers.muterId, user.id), eq(mutedUsers.mutedId, targetId)));
      res.json({ muted: false });
      return;
    }

    await db.insert(mutedUsers).values({ muterId: user.id, mutedId: targetId }).onConflictDoNothing();
    res.json({ muted: true });
  } catch (err) {
    console.error('Mute toggle error:', err);
    res.status(500).json({ error: 'Failed to update mute status.' });
  }
});

// User Support Tickets
authRouter.get('/support-tickets', requireAuth, async (req: AuthRequest, res) => {
  try {
    const rows = await db
      .select()
      .from(supportTickets)
      .where(eq(supportTickets.userId, req.dbUser!.id))
      .orderBy(desc(supportTickets.createdAt));
    res.json({ tickets: rows });
  } catch (err) {
    console.error('Support tickets fetch error:', err);
    res.status(500).json({ error: 'Failed to load support tickets.' });
  }
});

authRouter.post('/support-tickets', requireAuth, async (req: AuthRequest, res) => {
  try {
    const { subject, category, priority, message } = req.body ?? {};
    if (!subject || !message) {
      res.status(400).json({ error: 'Subject and detailed message are required.' });
      return;
    }
    const [created] = await db
      .insert(supportTickets)
      .values({
        userId: req.dbUser!.id,
        subject: String(subject).slice(0, 140),
        category: String(category || 'general').slice(0, 40),
        priority: ['low', 'normal', 'high'].includes(String(priority)) ? String(priority) : 'normal',
        message: String(message).slice(0, 1200),
        status: 'open',
      })
      .returning();
    res.status(201).json({ ticket: created });
  } catch (err) {
    console.error('Create support ticket error:', err);
    res.status(500).json({ error: 'Failed to submit support ticket.' });
  }
});

// Creator Self Media Kit & Profile Management
authRouter.get('/creators/me', requireAuth, async (req: AuthRequest, res) => {
  try {
    const [profile] = await db
      .select()
      .from(creatorProfiles)
      .where(eq(creatorProfiles.userId, req.dbUser!.id))
      .limit(1);
    res.json({ creatorProfile: profile ?? null });
  } catch (err) {
    console.error('Creator self profile fetch error:', err);
    res.status(500).json({ error: 'Failed to load creator profile.' });
  }
});

authRouter.put('/creators/me', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const {
      niche,
      audienceSize,
      engagementRatePct,
      ratePerPostInr,
      availabilityStatus,
      mediaKitSummary,
    } = req.body ?? {};

    const cleanNiche = String(niche || (user.fashionInterests || []).join(', ') || 'Editorial & Streetwear').slice(0, 140);
    const cleanAudience = Math.max(0, Number(audienceSize || 1000));
    const cleanEngagement = Math.max(1, Math.min(50, Number(engagementRatePct || 5)));
    const cleanRate = Math.max(500, Number(ratePerPostInr || 12000));
    const cleanAvail = ['available', 'limited', 'booked'].includes(String(availabilityStatus))
      ? String(availabilityStatus)
      : 'available';
    const cleanSummary = String(mediaKitSummary || '').slice(0, 800);

    const [saved] = await db
      .insert(creatorProfiles)
      .values({
        userId: user.id,
        niche: cleanNiche,
        audienceSize: cleanAudience,
        engagementRatePct: cleanEngagement,
        ratePerPostInr: cleanRate,
        availabilityStatus: cleanAvail,
        mediaKitSummary: cleanSummary,
      })
      .onConflictDoUpdate({
        target: creatorProfiles.userId,
        set: {
          niche: cleanNiche,
          audienceSize: cleanAudience,
          engagementRatePct: cleanEngagement,
          ratePerPostInr: cleanRate,
          availabilityStatus: cleanAvail,
          mediaKitSummary: cleanSummary,
        },
      })
      .returning();

    res.json({ creatorProfile: saved });
  } catch (err) {
    console.error('Creator self profile update error:', err);
    res.status(500).json({ error: 'Failed to update creator media kit.' });
  }
});

