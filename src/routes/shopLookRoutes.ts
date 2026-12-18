import { Router } from 'express';
import { optionalAuth, requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { buildLookResponse, canViewPost, getOrCreateLook, loadPost, refreshLook } from '../services/shopLookService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const shopLookRouter = validateIdParams(Router());

function parsePostId(raw: unknown): number | null {
  if (typeof raw !== 'string' || !/^\d{1,10}$/.test(raw)) return null;
  const id = Number(raw);
  return id > 0 && id <= 2_147_483_647 ? id : null;
}

/** The shoppable pieces of a post, computed on first view and cached. */
shopLookRouter.get('/posts/:id/look', optionalAuth, async (req: AuthRequest, res) => {
  try {
    const postId = parsePostId(req.params.id);
    if (!postId) {
      res.status(400).json({ error: 'That post id is not valid.' });
      return;
    }
    const post = await loadPost(postId);
    if (!post || !canViewPost(post, req.dbUser?.id)) {
      res.status(404).json({ error: 'This post could not be found.' });
      return;
    }
    const look = await getOrCreateLook(post);
    res.json(await buildLookResponse(post.id, look));
  } catch (err) {
    console.error('Shop the look error:', err);
    res.status(500).json({ error: 'Could not load the shoppable pieces for this look.' });
  }
});

/** Recompute the look (after the author edits tags, or to retry detection). Author or staff only. */
shopLookRouter.post('/posts/:id/look/refresh', requireAuth, async (req: AuthRequest, res) => {
  try {
    const postId = parsePostId(req.params.id);
    if (!postId) {
      res.status(400).json({ error: 'That post id is not valid.' });
      return;
    }
    const user = req.dbUser!;
    const post = await loadPost(postId);
    const isStaff = user.role === 'admin' || user.role === 'moderator';
    if (!post || (!isStaff && !canViewPost(post, user.id))) {
      res.status(404).json({ error: 'This post could not be found.' });
      return;
    }
    if (post.authorId !== user.id && !isStaff) {
      res.status(403).json({ error: 'Only the author of this post can refresh its shoppable pieces.' });
      return;
    }
    const look = await refreshLook(post);
    res.json(await buildLookResponse(post.id, look));
  } catch (err) {
    console.error('Shop the look refresh error:', err);
    res.status(500).json({ error: 'Could not refresh the shoppable pieces for this look.' });
  }
});
