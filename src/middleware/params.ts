import type { Router } from 'express';

/** Route parameters that always hold a database id (Postgres int4). */
const NUMERIC_PARAMS = ['id', 'brandId', 'conversationId', 'eventId', 'reqId', 'postId', 'userId'];
const MAX_INT4 = 2_147_483_647;

/**
 * Reject non-numeric or out-of-range ids with a 400 before any handler runs,
 * so `/posts/abc` or `/posts/99999999999` never reach the database as NaN / overflow.
 */
export function validateIdParams(router: Router): Router {
  for (const name of NUMERIC_PARAMS) {
    router.param(name, (_req, res, next, value: string) => {
      const n = Number(value);
      if (!/^\d{1,10}$/.test(value) || n < 1 || n > MAX_INT4) {
        res.status(400).json({ error: `Invalid ${name === 'id' ? 'id' : name}.` });
        return;
      }
      next();
    });
  }
  return router;
}
