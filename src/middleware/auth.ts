import type { Request, Response, NextFunction } from 'express';
import type { DecodedIdToken } from 'firebase-admin/auth';
import { eq } from 'drizzle-orm';
import { adminAuth } from '../lib/firebase-admin.ts';
import { db } from '../db/index.ts';
import { aiCredits, users } from '../db/schema.ts';
import { hasPermission, type Permission } from '../lib/rbac.ts';

export type DbUser = typeof users.$inferSelect;

export interface AuthRequest extends Request {
  firebaseUser?: DecodedIdToken;
  dbUser?: DbUser;
}

const ADMIN_OWNER_EMAIL = 'sharmalalit1800@gmail.com';

export async function syncFirebaseUser(decoded: DecodedIdToken): Promise<DbUser> {
  const email = decoded.email ?? `${decoded.uid}@fashionverse.local`;
  const rawName = decoded.name || email.split('@')[0] || 'Fashion Member';
  const baseSlug = rawName
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '')
    .slice(0, 16) || 'member';
  const username = `${baseSlug}_${decoded.uid.slice(0, 5).toLowerCase()}`;
  const isOwner = email.toLowerCase() === ADMIN_OWNER_EMAIL;

  const existing = await db.select().from(users).where(eq(users.uid, decoded.uid)).limit(1);
  if (existing.length > 0) {
    const updated = await db
      .update(users)
      .set({
        email,
        avatarUrl: existing[0].avatarUrl || decoded.picture || '',
        updatedAt: new Date(),
      })
      .where(eq(users.uid, decoded.uid))
      .returning();
    return updated[0];
  }

  const inserted = await db
    .insert(users)
    .values({
      uid: decoded.uid,
      email,
      username,
      displayName: rawName,
      avatarUrl: decoded.picture || '',
      role: isOwner ? 'admin' : 'user',
      isVerified: isOwner,
      fashionInterests: ['Streetwear', 'Minimalist', 'Editorial'],
      preferredColors: ['Ivory', 'Midnight Black', 'Sand'],
    })
    .onConflictDoUpdate({
      target: users.uid,
      set: { email, updatedAt: new Date() },
    })
    .returning();

  const user = inserted[0];

  // Ensure initial AI credits record
  await db
    .insert(aiCredits)
    .values({ userId: user.id, balance: 25, monthlyUsed: 0 })
    .onConflictDoNothing();

  return user;
}

export const requireAuth = async (
  req: AuthRequest,
  res: Response,
  next: NextFunction,
): Promise<void> => {
  const authHeader = req.headers.authorization;
  if (!authHeader || !authHeader.startsWith('Bearer ')) {
    res.status(401).json({ error: 'Authentication required. Please sign in.' });
    return;
  }

  const token = authHeader.slice('Bearer '.length).trim();
  if (!token) {
    res.status(401).json({ error: 'Empty authorization token.' });
    return;
  }

  try {
    const decoded = await adminAuth.verifyIdToken(token);
    req.firebaseUser = decoded;
    const dbUser = await syncFirebaseUser(decoded);
    if (dbUser.isSuspended) {
      res.status(403).json({ error: 'Your account has been suspended by moderation.' });
      return;
    }
    req.dbUser = dbUser;
    next();
  } catch (err) {
    console.error('Auth verification error:', err);
    res.status(401).json({ error: 'Invalid or expired authentication token.' });
  }
};

export const optionalAuth = async (
  req: AuthRequest,
  _res: Response,
  next: NextFunction,
): Promise<void> => {
  const authHeader = req.headers.authorization;
  if (authHeader && authHeader.startsWith('Bearer ')) {
    const token = authHeader.slice('Bearer '.length).trim();
    if (token) {
      try {
        const decoded = await adminAuth.verifyIdToken(token);
        req.firebaseUser = decoded;
        req.dbUser = await syncFirebaseUser(decoded);
      } catch {
        // Proceed unauthenticated for public endpoints
      }
    }
  }
  next();
};

export const requirePermission = (permission: Permission) => {
  return (req: AuthRequest, res: Response, next: NextFunction): void => {
    if (!req.dbUser) {
      res.status(401).json({ error: 'Authentication required.' });
      return;
    }
    if (!hasPermission(req.dbUser.role, permission)) {
      res.status(403).json({ error: `Permission denied: requires ${permission}` });
      return;
    }
    next();
  };
};
