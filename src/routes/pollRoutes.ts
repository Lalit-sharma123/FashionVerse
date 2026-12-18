import { Router } from 'express';
import { and, desc, eq, gt, inArray, notInArray, or, sql, type SQL } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { blockedUsers, brands, follows, products, stylePolls, stylePollVotes, users } from '../db/schema.ts';
import { optionalAuth, requireAuth, type AuthRequest, type DbUser } from '../middleware/auth.ts';
import { isUploadUrl } from '../services/uploadService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const pollRouter = validateIdParams(Router());

const MAX_ACTIVE_POLLS = 10;
const FEED_SIZE = 20;
const QUESTION_MIN = 3;
const QUESTION_MAX = 140;
const LABEL_MAX = 40;

type Choice = 'a' | 'b';

// ---------- shared helpers ----------

const pollSelect = {
  id: stylePolls.id,
  authorId: stylePolls.authorId,
  question: stylePolls.question,
  optionALabel: stylePolls.optionALabel,
  optionAImageUrl: stylePolls.optionAImageUrl,
  optionAProductId: stylePolls.optionAProductId,
  optionBLabel: stylePolls.optionBLabel,
  optionBImageUrl: stylePolls.optionBImageUrl,
  optionBProductId: stylePolls.optionBProductId,
  expiresAt: stylePolls.expiresAt,
  createdAt: stylePolls.createdAt,
  authorUsername: users.username,
  authorDisplayName: users.displayName,
  authorAvatarUrl: users.avatarUrl,
  authorIsVerified: users.isVerified,
  authorRole: users.role,
};

type PollRow = {
  id: number;
  authorId: number;
  question: string;
  optionALabel: string;
  optionAImageUrl: string;
  optionAProductId: number | null;
  optionBLabel: string;
  optionBImageUrl: string;
  optionBProductId: number | null;
  expiresAt: Date;
  createdAt: Date;
  authorUsername: string;
  authorDisplayName: string;
  authorAvatarUrl: string;
  authorIsVerified: boolean;
  authorRole: string;
};

interface ProductSummary {
  id: number;
  name: string;
  brandName: string;
  priceInr: number;
  imageUrl: string;
  merchantUrl: string;
}

function parseId(raw: unknown): number | null {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 && n <= 2_147_483_647 ? n : null;
}

/** Ids of users blocked by, or blocking, this user. */
async function blockedSet(userId: number): Promise<Set<number>> {
  const rows = await db
    .select({ blockerId: blockedUsers.blockerId, blockedId: blockedUsers.blockedId })
    .from(blockedUsers)
    .where(or(eq(blockedUsers.blockerId, userId), eq(blockedUsers.blockedId, userId)));
  const set = new Set<number>();
  for (const r of rows) set.add(r.blockerId === userId ? r.blockedId : r.blockerId);
  return set;
}

async function isFollowing(followerId: number, followingId: number): Promise<boolean> {
  const [row] = await db
    .select({ id: follows.id })
    .from(follows)
    .where(and(eq(follows.followerId, followerId), eq(follows.followingId, followingId)))
    .limit(1);
  return Boolean(row);
}

async function productSummaries(ids: number[]): Promise<Map<number, ProductSummary>> {
  const map = new Map<number, ProductSummary>();
  if (ids.length === 0) return map;
  const rows = await db
    .select({
      id: products.id,
      name: products.name,
      brandName: brands.name,
      priceInr: products.priceInr,
      imageUrl: products.imageUrl,
      merchantUrl: products.merchantUrl,
    })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .where(inArray(products.id, ids));
  for (const r of rows) map.set(r.id, r);
  return map;
}

/**
 * Turn poll rows into the client shape. Votes are aggregated in one grouped query,
 * the viewer's own votes and the linked products in one query each.
 * `fullResults` forces results to be shown (used by /polls/mine).
 */
async function hydratePolls(rows: PollRow[], viewer: DbUser | undefined, fullResults = false) {
  if (rows.length === 0) return [];
  const ids = rows.map((r) => r.id);

  const counts = await db
    .select({
      pollId: stylePollVotes.pollId,
      a: sql<number>`count(*) filter (where ${stylePollVotes.choice} = 'a')`.mapWith(Number),
      b: sql<number>`count(*) filter (where ${stylePollVotes.choice} = 'b')`.mapWith(Number),
    })
    .from(stylePollVotes)
    .where(inArray(stylePollVotes.pollId, ids))
    .groupBy(stylePollVotes.pollId);
  const countMap = new Map(counts.map((c) => [c.pollId, c]));

  const myVotes = new Map<number, Choice>();
  if (viewer) {
    const mine = await db
      .select({ pollId: stylePollVotes.pollId, choice: stylePollVotes.choice })
      .from(stylePollVotes)
      .where(and(eq(stylePollVotes.userId, viewer.id), inArray(stylePollVotes.pollId, ids)));
    for (const v of mine) myVotes.set(v.pollId, v.choice === 'b' ? 'b' : 'a');
  }

  const productIds = new Set<number>();
  for (const r of rows) {
    if (r.optionAProductId) productIds.add(r.optionAProductId);
    if (r.optionBProductId) productIds.add(r.optionBProductId);
  }
  const productMap = await productSummaries([...productIds]);

  const now = Date.now();
  return rows.map((r) => {
    const c = countMap.get(r.id) ?? { a: 0, b: 0 };
    const total = c.a + c.b;
    const myVote = myVotes.get(r.id) ?? null;
    const ended = r.expiresAt.getTime() <= now;
    const isMine = viewer?.id === r.authorId;
    const showResults = fullResults || isMine || myVote !== null || ended;
    const aPct = total > 0 ? Math.round((c.a / total) * 100) : 0;
    return {
      id: r.id,
      question: r.question,
      author: {
        id: r.authorId,
        username: r.authorUsername,
        displayName: r.authorDisplayName,
        avatarUrl: r.authorAvatarUrl,
        isVerified: r.authorIsVerified,
        role: r.authorRole,
      },
      options: {
        a: {
          label: r.optionALabel,
          imageUrl: r.optionAImageUrl,
          product: r.optionAProductId ? (productMap.get(r.optionAProductId) ?? null) : null,
        },
        b: {
          label: r.optionBLabel,
          imageUrl: r.optionBImageUrl,
          product: r.optionBProductId ? (productMap.get(r.optionBProductId) ?? null) : null,
        },
      },
      myVote,
      totalVotes: total,
      results: showResults ? { a: c.a, b: c.b, aPct, bPct: total > 0 ? 100 - aPct : 0 } : null,
      isMine,
      ended,
      expiresAt: r.expiresAt.toISOString(),
      createdAt: r.createdAt.toISOString(),
    };
  });
}

async function loadPoll(id: number): Promise<(PollRow & { authorSuspended: boolean; authorPrivate: boolean }) | null> {
  const [row] = await db
    .select({ ...pollSelect, authorSuspended: users.isSuspended, authorPrivate: users.privacyPrivate })
    .from(stylePolls)
    .innerJoin(users, eq(stylePolls.authorId, users.id))
    .where(eq(stylePolls.id, id))
    .limit(1);
  return row ?? null;
}

interface OptionInput {
  label: string;
  imageUrl: string;
  productId: number | null;
}

async function parseOption(raw: unknown, name: string): Promise<OptionInput | string> {
  if (!raw || typeof raw !== 'object') return `Add a photo or a product for option ${name}.`;
  const o = raw as Record<string, unknown>;
  if (o.label !== undefined && o.label !== null && typeof o.label !== 'string') return `Option ${name}'s label must be text.`;
  let label = typeof o.label === 'string' ? o.label.trim() : '';
  if (label.length > LABEL_MAX) return `Option ${name}'s label must be ${LABEL_MAX} characters or fewer.`;

  const hasImage = o.imageUrl !== undefined && o.imageUrl !== null && o.imageUrl !== '';
  const hasProduct = o.productId !== undefined && o.productId !== null && o.productId !== '';
  if (!hasImage && !hasProduct) return `Add a photo or a product for option ${name}.`;
  if (hasImage && !isUploadUrl(o.imageUrl)) return `Option ${name}'s photo must be an image uploaded to FashionVerse.`;

  let imageUrl = hasImage ? (o.imageUrl as string) : '';
  let productId: number | null = null;
  if (hasProduct) {
    productId = parseId(o.productId);
    if (!productId) return `Option ${name}'s product is not valid.`;
    const [p] = await db
      .select({ id: products.id, name: products.name, imageUrl: products.imageUrl })
      .from(products)
      .where(eq(products.id, productId))
      .limit(1);
    if (!p) return `The product picked for option ${name} no longer exists.`;
    if (!imageUrl) imageUrl = p.imageUrl;
    if (!label) label = p.name.slice(0, LABEL_MAX).trim();
  }
  if (!imageUrl) return `The product picked for option ${name} has no photo. Upload one instead.`;
  return { label, imageUrl, productId };
}

// ---------- routes ----------

pollRouter.post('/polls', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const body = (req.body ?? {}) as Record<string, unknown>;

    if (typeof body.question !== 'string') {
      res.status(400).json({ error: 'Ask a question for your poll.' });
      return;
    }
    const question = body.question.trim().replace(/\s+/g, ' ');
    if (question.length < QUESTION_MIN || question.length > QUESTION_MAX) {
      res.status(400).json({ error: `The question must be ${QUESTION_MIN}–${QUESTION_MAX} characters.` });
      return;
    }

    let durationHours = 24;
    if (body.durationHours !== undefined && body.durationHours !== null) {
      const d = Number(body.durationHours);
      if (!Number.isInteger(d) || d < 1 || d > 72) {
        res.status(400).json({ error: 'The poll can run between 1 and 72 hours.' });
        return;
      }
      durationHours = d;
    }

    const a = await parseOption(body.optionA, 'A');
    if (typeof a === 'string') {
      res.status(400).json({ error: a });
      return;
    }
    const b = await parseOption(body.optionB, 'B');
    if (typeof b === 'string') {
      res.status(400).json({ error: b });
      return;
    }

    const [{ active }] = await db
      .select({ active: sql<number>`count(*)`.mapWith(Number) })
      .from(stylePolls)
      .where(and(eq(stylePolls.authorId, user.id), gt(stylePolls.expiresAt, new Date())));
    if (active >= MAX_ACTIVE_POLLS) {
      res.status(429).json({
        error: `You already have ${MAX_ACTIVE_POLLS} polls running. Wait for one to end or delete one first.`,
      });
      return;
    }

    const [created] = await db
      .insert(stylePolls)
      .values({
        authorId: user.id,
        question,
        optionALabel: a.label,
        optionAImageUrl: a.imageUrl,
        optionAProductId: a.productId,
        optionBLabel: b.label,
        optionBImageUrl: b.imageUrl,
        optionBProductId: b.productId,
        expiresAt: new Date(Date.now() + durationHours * 3600_000),
      })
      .returning({ id: stylePolls.id });

    const row = await loadPoll(created.id);
    const [poll] = await hydratePolls(row ? [row] : [], user);
    res.status(201).json({ poll });
  } catch (err) {
    console.error('Create poll error:', err);
    res.status(500).json({ error: 'Could not create the poll. Please try again.' });
  }
});

pollRouter.get('/polls/feed', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const viewer = req.dbUser;
    const now = new Date();
    let blocked = new Set<number>();
    let followingIds: number[] = [];
    if (viewer) {
      blocked = await blockedSet(viewer.id);
      const f = await db
        .select({ id: follows.followingId })
        .from(follows)
        .where(eq(follows.followerId, viewer.id));
      followingIds = f.map((r) => r.id);
    }
    const blockedIds = [...blocked];

    const base: SQL[] = [gt(stylePolls.expiresAt, now), eq(users.isSuspended, false)];
    if (blockedIds.length) base.push(notInArray(stylePolls.authorId, blockedIds));

    // 1) People I follow, me, and brand accounts (public brands, or ones I follow).
    const circleIds = viewer ? [viewer.id, ...followingIds] : [];
    const circle = circleIds.length
      ? or(inArray(stylePolls.authorId, circleIds), and(eq(users.role, 'brand'), eq(users.privacyPrivate, false)))!
      : and(eq(users.role, 'brand'), eq(users.privacyPrivate, false))!;
    const primary = await db
      .select(pollSelect)
      .from(stylePolls)
      .innerJoin(users, eq(stylePolls.authorId, users.id))
      .where(and(...base, circle))
      .orderBy(desc(stylePolls.createdAt))
      .limit(FEED_SIZE);

    // 2) Fill with the most-voted recent public polls.
    let rows: PollRow[] = primary;
    if (rows.length < FEED_SIZE) {
      const voteCounts = db
        .select({ pollId: stylePollVotes.pollId, n: sql<number>`count(*)`.as('n') })
        .from(stylePollVotes)
        .groupBy(stylePollVotes.pollId)
        .as('vc');
      const fillWhere: SQL[] = [...base, eq(users.privacyPrivate, false)];
      if (rows.length) fillWhere.push(notInArray(stylePolls.id, rows.map((r) => r.id)));
      const fill = await db
        .select(pollSelect)
        .from(stylePolls)
        .innerJoin(users, eq(stylePolls.authorId, users.id))
        .leftJoin(voteCounts, eq(voteCounts.pollId, stylePolls.id))
        .where(and(...fillWhere))
        .orderBy(desc(sql`coalesce(${voteCounts.n}, 0)`), desc(stylePolls.createdAt))
        .limit(FEED_SIZE - rows.length);
      rows = [...rows, ...fill];
    }

    const polls = await hydratePolls(rows, viewer);
    // Polls I can still vote on first, then newest.
    const actionable = (p: (typeof polls)[number]) => (p.myVote === null && !p.isMine ? 0 : 1);
    polls.sort((x, y) => actionable(x) - actionable(y) || y.createdAt.localeCompare(x.createdAt));
    res.json({ polls });
  } catch (err) {
    console.error('Poll feed error:', err);
    res.status(500).json({ error: 'Could not load polls.' });
  }
});

pollRouter.get('/polls/mine', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const rows = await db
      .select(pollSelect)
      .from(stylePolls)
      .innerJoin(users, eq(stylePolls.authorId, users.id))
      .where(eq(stylePolls.authorId, user.id))
      .orderBy(desc(stylePolls.createdAt))
      .limit(100);
    res.json({ polls: await hydratePolls(rows, user, true) });
  } catch (err) {
    console.error('My polls error:', err);
    res.status(500).json({ error: 'Could not load your polls.' });
  }
});

pollRouter.post('/polls/:id/vote', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    const choice = (req.body ?? {}).choice;
    if (!id) {
      res.status(400).json({ error: 'That poll does not exist.' });
      return;
    }
    if (choice !== 'a' && choice !== 'b') {
      res.status(400).json({ error: 'Pick option A or option B.' });
      return;
    }
    const poll = await loadPoll(id);
    if (!poll || poll.authorSuspended) {
      res.status(404).json({ error: 'That poll does not exist.' });
      return;
    }
    if (poll.authorId === user.id) {
      res.status(403).json({ error: 'You cannot vote on your own poll.' });
      return;
    }
    if (poll.expiresAt.getTime() <= Date.now()) {
      res.status(409).json({ error: 'This poll has ended.' });
      return;
    }
    if ((await blockedSet(user.id)).has(poll.authorId)) {
      res.status(403).json({ error: 'You cannot vote on this poll.' });
      return;
    }
    if (poll.authorPrivate && !(await isFollowing(user.id, poll.authorId))) {
      res.status(403).json({ error: 'Follow this account to vote on its polls.' });
      return;
    }

    await db
      .insert(stylePollVotes)
      .values({ pollId: id, userId: user.id, choice })
      .onConflictDoUpdate({
        target: [stylePollVotes.pollId, stylePollVotes.userId],
        set: { choice, createdAt: new Date() },
      });

    const [updated] = await hydratePolls([poll], user);
    res.json({ poll: updated });
  } catch (err) {
    console.error('Poll vote error:', err);
    res.status(500).json({ error: 'Could not save your vote. Please try again.' });
  }
});

pollRouter.delete('/polls/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const id = parseId(req.params.id);
    if (!id) {
      res.status(404).json({ error: 'That poll does not exist.' });
      return;
    }
    const [poll] = await db
      .select({ id: stylePolls.id, authorId: stylePolls.authorId })
      .from(stylePolls)
      .where(eq(stylePolls.id, id))
      .limit(1);
    if (!poll) {
      res.status(404).json({ error: 'That poll does not exist.' });
      return;
    }
    if (poll.authorId !== user.id && user.role !== 'admin' && user.role !== 'moderator') {
      res.status(403).json({ error: 'Only the person who asked can delete this poll.' });
      return;
    }
    await db.delete(stylePolls).where(eq(stylePolls.id, id));
    res.json({ ok: true });
  } catch (err) {
    console.error('Delete poll error:', err);
    res.status(500).json({ error: 'Could not delete the poll. Please try again.' });
  }
});
