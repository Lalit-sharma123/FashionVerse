import type { Request, Response, NextFunction } from 'express';
import { eq } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { userCredentials, users } from '../db/schema.ts';
import { hasPermission, type Permission } from '../lib/rbac.ts';
import { verifySessionToken } from '../services/authService.ts';

export type DbUser = typeof users.$inferSelect;

export interface AuthRequest extends Request {
  dbUser?: DbUser;
}

function bearerToken(req: Request): string | null {
  const header = req.headers.authorization;
  if (!header || !header.startsWith('Bearer ')) return null;
  return header.slice('Bearer '.length).trim() || null;
}

/** The signed-in user for a session token, or null if the token is invalid, expired or revoked. */
export async function userForToken(token: string): Promise<DbUser | null> {
  const claims = verifySessionToken(token);
  if (!claims) return null;
  const [row] = await db
    .select({ user: users, sessionVersion: userCredentials.sessionVersion })
    .from(users)
    .innerJoin(userCredentials, eq(userCredentials.userId, users.id))
    .where(eq(users.id, claims.sub))
    .limit(1);
  if (!row || row.sessionVersion !== claims.ver) return null;
  return row.user;
}

export const requireAuth = async (req: AuthRequest, res: Response, next: NextFunction): Promise<void> => {
  const token = bearerToken(req);
  if (!token) {
    res.status(401).json({ error: 'Authentication required. Please sign in.' });
    return;
  }
  try {
    const user = await userForToken(token);
    if (!user) {
      res.status(401).json({ error: 'Your session has expired. Please sign in again.' });
      return;
    }
    if (user.isSuspended) {
      res.status(403).json({ error: 'Your account has been suspended by moderation.' });
      return;
    }
    req.dbUser = user;
    next();
  } catch (err) {
    console.error('Auth verification error:', err);
    res.status(500).json({ error: 'Could not verify your session.' });
  }
};

export const optionalAuth = async (req: AuthRequest, _res: Response, next: NextFunction): Promise<void> => {
  const token = bearerToken(req);
  if (token) {
    try {
      const user = await userForToken(token);
      if (user && !user.isSuspended) req.dbUser = user;
    } catch {
      // Proceed unauthenticated for public endpoints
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
