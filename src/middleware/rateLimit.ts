import type { Response, NextFunction } from 'express';
import type { AuthRequest } from './auth.ts';

interface WindowBucket {
  count: number;
  resetAt: number;
}

const buckets = new Map<string, WindowBucket>();

// Periodically prune stale buckets so memory stays bounded
setInterval(() => {
  const now = Date.now();
  for (const [key, b] of buckets.entries()) {
    if (b.resetAt <= now) {
      buckets.delete(key);
    }
  }
}, 60_000).unref();

export function createRateLimiter(options: {
  name: string;
  windowMs: number;
  maxRequests: number;
}) {
  return (req: AuthRequest, res: Response, next: NextFunction): void => {
    const actor = req.dbUser?.id
      ? `user:${req.dbUser.id}`
      : `ip:${req.ip || req.socket.remoteAddress || 'anon'}`; // req.ip honours TRUST_PROXY only (see server.ts)
    const key = `${options.name}:${actor}`;
    const now = Date.now();

    const existing = buckets.get(key);
    if (!existing || existing.resetAt <= now) {
      buckets.set(key, { count: 1, resetAt: now + options.windowMs });
      res.setHeader('X-RateLimit-Limit', String(options.maxRequests));
      res.setHeader('X-RateLimit-Remaining', String(options.maxRequests - 1));
      next();
      return;
    }

    if (existing.count >= options.maxRequests) {
      const retrySec = Math.max(1, Math.ceil((existing.resetAt - now) / 1000));
      res.setHeader('Retry-After', String(retrySec));
      res.setHeader('X-RateLimit-Limit', String(options.maxRequests));
      res.setHeader('X-RateLimit-Remaining', '0');
      res.status(429).json({
        error: `Rate limit exceeded for ${options.name}. Try again in ${retrySec}s.`,
      });
      return;
    }

    existing.count += 1;
    res.setHeader('X-RateLimit-Limit', String(options.maxRequests));
    res.setHeader('X-RateLimit-Remaining', String(Math.max(0, options.maxRequests - existing.count)));
    next();
  };
}

export const aiRateLimiter = createRateLimiter({
  name: 'ai',
  windowMs: 60_000,
  maxRequests: 25,
});

export const writeRateLimiter = createRateLimiter({
  name: 'api_write',
  windowMs: 60_000,
  maxRequests: 90,
});
