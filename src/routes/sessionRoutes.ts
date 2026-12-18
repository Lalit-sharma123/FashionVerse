import { Router } from 'express';
import { randomUUID } from 'crypto';
import { eq, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { aiCredits, userCredentials, users } from '../db/schema.ts';
import { requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { createRateLimiter } from '../middleware/rateLimit.ts';
import {
  EMAIL_PATTERN,
  MIN_PASSWORD_LENGTH,
  burnPasswordCheck,
  hashPassword,
  signSessionToken,
  verifyPassword,
} from '../services/authService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const sessionRouter = validateIdParams(Router());

const MAX_FAILED_ATTEMPTS = 10;
const LOCK_MINUTES = 15;

// Per-IP limit on register/login attempts, on top of the per-account lockout below.
const authAttemptLimiter = createRateLimiter({ name: 'sign-in attempts', windowMs: 60_000, maxRequests: 10 });

function cleanEmail(v: unknown): string {
  return typeof v === 'string' ? v.trim().toLowerCase() : '';
}

async function uniqueUsername(displayName: string): Promise<string> {
  const base =
    displayName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '')
      .slice(0, 16) || 'member';
  for (let i = 0; i < 20; i++) {
    const candidate = i === 0 ? base : `${base}${Math.floor(1000 + Math.random() * 9000)}`;
    const [taken] = await db.select({ id: users.id }).from(users).where(eq(users.username, candidate)).limit(1);
    if (!taken) return candidate;
  }
  return `${base}_${randomUUID().slice(0, 8)}`;
}

sessionRouter.post('/register', authAttemptLimiter, async (req, res) => {
  const email = cleanEmail(req.body?.email);
  const password = typeof req.body?.password === 'string' ? req.body.password : '';
  const displayName =
    typeof req.body?.displayName === 'string' && req.body.displayName.trim()
      ? req.body.displayName.trim().slice(0, 80)
      : email.split('@')[0];

  if (!EMAIL_PATTERN.test(email) || email.length > 254) {
    res.status(400).json({ error: 'Enter a valid email address.' });
    return;
  }
  if (password.length < MIN_PASSWORD_LENGTH || password.length > 200) {
    res.status(400).json({ error: `Password must be at least ${MIN_PASSWORD_LENGTH} characters.` });
    return;
  }

  try {
    const [existing] = await db
      .select({ id: userCredentials.id })
      .from(userCredentials)
      .where(eq(userCredentials.email, email))
      .limit(1);
    if (existing) {
      res.status(409).json({ error: 'An account with this email already exists. Sign in instead.' });
      return;
    }

    const passwordHash = await hashPassword(password);
    const username = await uniqueUsername(displayName);
    const { user, sessionVersion } = await db.transaction(async (tx) => {
      const [created] = await tx
        .insert(users)
        .values({
          uid: `local_${randomUUID()}`,
          email,
          username,
          displayName,
          role: 'user',
          isVerified: false,
          fashionInterests: ['Streetwear', 'Minimalist', 'Editorial'],
          preferredColors: ['Ivory', 'Midnight Black', 'Sand'],
        })
        .returning();
      const [cred] = await tx
        .insert(userCredentials)
        .values({ userId: created.id, email, passwordHash })
        .returning({ sessionVersion: userCredentials.sessionVersion });
      await tx.insert(aiCredits).values({ userId: created.id, balance: 25, monthlyUsed: 0 }).onConflictDoNothing();
      return { user: created, sessionVersion: cred.sessionVersion };
    });

    res.status(201).json({ token: signSessionToken(user.id, sessionVersion), user });
  } catch (err) {
    // Two sign-ups racing for the same email: the unique index rejects the second one.
    if (String((err as { cause?: { code?: string } })?.cause?.code) === '23505') {
      res.status(409).json({ error: 'An account with this email already exists. Sign in instead.' });
      return;
    }
    console.error('Registration failed:', err);
    res.status(500).json({ error: 'Could not create the account.' });
  }
});

sessionRouter.post('/login', authAttemptLimiter, async (req, res) => {
  const email = cleanEmail(req.body?.email);
  const password = typeof req.body?.password === 'string' ? req.body.password : '';
  const invalid = () => res.status(401).json({ error: 'Incorrect email or password.' });

  try {
    const [cred] = await db.select().from(userCredentials).where(eq(userCredentials.email, email)).limit(1);
    if (!cred || !password) {
      await burnPasswordCheck(password || 'x');
      invalid();
      return;
    }
    if (cred.lockedUntil && cred.lockedUntil > new Date()) {
      res.status(429).json({ error: `Too many failed attempts. Try again in ${LOCK_MINUTES} minutes.` });
      return;
    }

    if (!(await verifyPassword(password, cred.passwordHash))) {
      // Count in SQL so parallel wrong guesses can't overwrite each other's increment.
      await db
        .update(userCredentials)
        .set({
          failedAttempts: sql`CASE WHEN ${userCredentials.failedAttempts} + 1 >= ${MAX_FAILED_ATTEMPTS} THEN 0 ELSE ${userCredentials.failedAttempts} + 1 END`,
          lockedUntil: sql`CASE WHEN ${userCredentials.failedAttempts} + 1 >= ${MAX_FAILED_ATTEMPTS} THEN now() + make_interval(mins => ${LOCK_MINUTES}) ELSE ${userCredentials.lockedUntil} END`,
        })
        .where(eq(userCredentials.id, cred.id));
      invalid();
      return;
    }

    if (cred.failedAttempts || cred.lockedUntil) {
      await db
        .update(userCredentials)
        .set({ failedAttempts: 0, lockedUntil: null })
        .where(eq(userCredentials.id, cred.id));
    }
    const [user] = await db.select().from(users).where(eq(users.id, cred.userId)).limit(1);
    if (!user || user.isSuspended) {
      res.status(403).json({ error: 'This account has been suspended.' });
      return;
    }
    // Signing in again reactivates a deactivated account (as on most social apps).
    let signedIn = user;
    if (!user.isActive) {
      [signedIn] = await db.update(users).set({ isActive: true, updatedAt: new Date() }).where(eq(users.id, user.id)).returning();
    }
    res.json({ token: signSessionToken(user.id, cred.sessionVersion), user: signedIn, reactivated: !user.isActive });
  } catch (err) {
    console.error('Login failed:', err);
    res.status(500).json({ error: 'Could not sign in.' });
  }
});

/** Ends every session of this account (all devices). */
sessionRouter.post('/logout-all', requireAuth, async (req: AuthRequest, res) => {
  try {
    await db
      .update(userCredentials)
      .set({ sessionVersion: sql`${userCredentials.sessionVersion} + 1`, updatedAt: new Date() })
      .where(eq(userCredentials.userId, req.dbUser!.id));
    res.json({ signedOut: true });
  } catch (err) {
    console.error('Logout-all failed:', err);
    res.status(500).json({ error: 'Could not sign out other devices.' });
  }
});

sessionRouter.post('/change-password', requireAuth, authAttemptLimiter, async (req: AuthRequest, res) => {
  const current = typeof req.body?.currentPassword === 'string' ? req.body.currentPassword : '';
  const next = typeof req.body?.newPassword === 'string' ? req.body.newPassword : '';
  if (next.length < MIN_PASSWORD_LENGTH || next.length > 200) {
    res.status(400).json({ error: `Password must be at least ${MIN_PASSWORD_LENGTH} characters.` });
    return;
  }
  try {
    const [cred] = await db.select().from(userCredentials).where(eq(userCredentials.userId, req.dbUser!.id)).limit(1);
    if (!cred || !(await verifyPassword(current, cred.passwordHash))) {
      res.status(401).json({ error: 'Current password is incorrect.' });
      return;
    }
    const [updated] = await db
      .update(userCredentials)
      .set({ passwordHash: await hashPassword(next), sessionVersion: sql`${userCredentials.sessionVersion} + 1`, updatedAt: new Date() })
      .where(eq(userCredentials.id, cred.id))
      .returning({ sessionVersion: userCredentials.sessionVersion });
    // Other devices are signed out; this one gets a fresh token.
    res.json({ token: signSessionToken(req.dbUser!.id, updated.sessionVersion) });
  } catch (err) {
    console.error('Change password failed:', err);
    res.status(500).json({ error: 'Could not change the password.' });
  }
});
