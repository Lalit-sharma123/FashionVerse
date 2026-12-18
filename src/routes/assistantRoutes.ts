import { Router } from 'express';
import { optionalAuth, type AuthRequest } from '../middleware/auth.ts';
import { createRateLimiter } from '../middleware/rateLimit.ts';
import { ensureSeeded } from '../services/seedService.ts';
import { MAX_MESSAGE_LENGTH, runShoppingAssistant } from '../services/shoppingAssistantService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const assistantRouter = validateIdParams(Router());

// Each turn may call the GPU model twice, so keep a per-shopper ceiling.
const assistantLimiter = createRateLimiter({ name: 'shopping_assistant', windowMs: 60_000, maxRequests: 20 });

/**
 * POST /api/v1/assistant/shop
 * Body: { message?: string, need?: object (from the previous reply), remove?: string (constraint key),
 *         history?: string[] (recent turns, for the model) }
 * Works signed out; signed-in shoppers also get their fit-profile size and wishlist state.
 */
assistantRouter.post('/assistant/shop', optionalAuth, assistantLimiter, async (req: AuthRequest, res) => {
  const body = (req.body ?? {}) as Record<string, unknown>;
  if (body.message !== undefined && typeof body.message !== 'string') {
    res.status(400).json({ error: 'The message must be text.' });
    return;
  }
  const message = typeof body.message === 'string' ? body.message.trim() : '';
  if (message.length > MAX_MESSAGE_LENGTH) {
    res.status(400).json({ error: `Keep your message under ${MAX_MESSAGE_LENGTH} characters.` });
    return;
  }
  const remove = typeof body.remove === 'string' && body.remove.length <= 60 ? body.remove : undefined;
  const history = Array.isArray(body.history)
    ? body.history.filter((h): h is string => typeof h === 'string').slice(-6).map((h) => h.slice(0, MAX_MESSAGE_LENGTH))
    : [];

  try {
    await ensureSeeded();
    const result = await runShoppingAssistant({
      message,
      need: body.need,
      remove,
      history,
      userId: req.dbUser?.id ?? null,
    });
    res.json(result);
  } catch (err) {
    console.error('Shopping assistant error:', err);
    res.status(500).json({ error: 'The shopping assistant could not search right now. Please try again.' });
  }
});
