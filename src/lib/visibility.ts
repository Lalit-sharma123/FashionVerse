import { and, eq, or } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { blockedUsers, follows, posts, users } from '../db/schema.ts';

type Viewer = { id: number; role: string } | null | undefined;

export interface PostForView {
  authorId: number;
  status: string;
  visibility: string;
  scheduledAt?: Date | string | null;
}

export interface AuthorForView {
  id: number;
  isSuspended: boolean;
  isActive: boolean;
  privacyPrivate: boolean;
}

const isStaff = (v: Viewer) => Boolean(v && (v.role === 'admin' || v.role === 'moderator'));

/** Ids of users the viewer blocked, or who blocked the viewer (both directions hide content). */
export async function blockedEitherWay(viewerId: number | undefined): Promise<Set<number>> {
  if (!viewerId) return new Set();
  const rows = await db
    .select({ blockerId: blockedUsers.blockerId, blockedId: blockedUsers.blockedId })
    .from(blockedUsers)
    .where(or(eq(blockedUsers.blockerId, viewerId), eq(blockedUsers.blockedId, viewerId)));
  return new Set(rows.map((r) => (r.blockerId === viewerId ? r.blockedId : r.blockerId)));
}

export async function isBlockedEitherWay(a: number, b: number): Promise<boolean> {
  const [row] = await db
    .select({ id: blockedUsers.id })
    .from(blockedUsers)
    .where(
      or(
        and(eq(blockedUsers.blockerId, a), eq(blockedUsers.blockedId, b)),
        and(eq(blockedUsers.blockerId, b), eq(blockedUsers.blockedId, a)),
      ),
    )
    .limit(1);
  return Boolean(row);
}

export async function isFollowing(followerId: number, followingId: number): Promise<boolean> {
  const [row] = await db
    .select({ id: follows.id })
    .from(follows)
    .where(and(eq(follows.followerId, followerId), eq(follows.followingId, followingId)))
    .limit(1);
  return Boolean(row);
}

/**
 * Pure rule: may the viewer see this post? `follows` says whether the viewer follows the author.
 * Drafts and removed posts are author-only; followers-only posts and private accounts need a follow;
 * suspended or deactivated authors are hidden from everyone but staff.
 */
export function postVisibleTo(viewer: Viewer, post: PostForView, author: AuthorForView, followsAuthor: boolean, now = new Date()): boolean {
  const self = Boolean(viewer && viewer.id === post.authorId);
  if (self) return true;
  if (isStaff(viewer)) return post.status !== 'draft';
  if (author.isSuspended || !author.isActive) return false;
  if (post.status === 'scheduled') {
    if (!post.scheduledAt || new Date(post.scheduledAt) > now) return false;
  } else if (post.status !== 'published') {
    return false;
  }
  if ((post.visibility === 'private' || author.privacyPrivate) && !followsAuthor) return false;
  return true;
}

/** Loads a post with its author and checks visibility (including blocks). Returns null when hidden or missing. */
export async function loadVisiblePost(postId: number, viewer: Viewer) {
  const [row] = await db
    .select({
      post: posts,
      author: {
        id: users.id,
        isSuspended: users.isSuspended,
        isActive: users.isActive,
        privacyPrivate: users.privacyPrivate,
      },
    })
    .from(posts)
    .innerJoin(users, eq(posts.authorId, users.id))
    .where(eq(posts.id, postId))
    .limit(1);
  if (!row) return null;
  if (viewer && viewer.id !== row.post.authorId && !isStaff(viewer)) {
    if (await isBlockedEitherWay(viewer.id, row.post.authorId)) return null;
  }
  const followsAuthor = viewer ? await isFollowing(viewer.id, row.post.authorId) : false;
  return postVisibleTo(viewer, row.post, row.author, followsAuthor) ? row : null;
}
