import { Router } from 'express';
import { and, eq } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { occasionPlans } from '../db/schema.ts';
import { requireAuth, type AuthRequest } from '../middleware/auth.ts';
import {
  MAX_BUDGET,
  NoCreditsError,
  OCCASION_IDS,
  ROLES,
  catalog,
  daysBetween,
  expandPlan,
  generatePlan,
  todayIso,
} from '../services/occasionService.ts';
import { validateIdParams } from '../middleware/params.ts';

export const occasionRouter = validateIdParams(Router());

const MAX_PLANS_PER_USER = 100;

type PlanInput = Partial<{
  occasion: string;
  title: string;
  eventDate: string;
  city: string;
  role: string;
  budgetInr: number;
  notes: string;
}>;

/** Validate a create (all required fields) or update (only provided fields) body. */
function validatePlanBody(body: unknown, partial: boolean): { value: PlanInput } | { error: string } {
  if (!body || typeof body !== 'object') return { error: 'Send the plan details as JSON.' };
  const b = body as Record<string, unknown>;
  const out: PlanInput = {};
  const has = (k: string) => b[k] !== undefined;

  if (!partial || has('title')) {
    if (typeof b.title !== 'string' || !b.title.trim()) return { error: 'Give your plan a title.' };
    const t = b.title.trim();
    if (t.length > 80) return { error: 'Keep the title under 80 characters.' };
    out.title = t;
  }
  if (!partial || has('occasion')) {
    if (typeof b.occasion !== 'string' || !OCCASION_IDS.includes(b.occasion)) return { error: 'Choose an occasion from the list.' };
    out.occasion = b.occasion;
  }
  if (has('eventDate')) {
    if (typeof b.eventDate !== 'string') return { error: 'The date must be in YYYY-MM-DD format.' };
    const d = b.eventDate.trim();
    if (d) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(d) || Number.isNaN(Date.parse(`${d}T00:00:00Z`)) || new Date(`${d}T00:00:00Z`).toISOString().slice(0, 10) !== d) {
        return { error: 'The date must be a real date in YYYY-MM-DD format.' };
      }
      const diff = daysBetween(todayIso(), d);
      if (diff < -30) return { error: 'That date is too far in the past. Pick an upcoming date.' };
      if (diff > 3 * 366) return { error: 'Pick a date within the next three years.' };
    }
    out.eventDate = d;
  }
  if (has('city')) {
    if (typeof b.city !== 'string') return { error: 'The city must be text.' };
    if (b.city.trim().length > 60) return { error: 'Keep the city under 60 characters.' };
    out.city = b.city.trim();
  }
  if (has('role')) {
    if (typeof b.role !== 'string' || !(ROLES as readonly string[]).includes(b.role)) {
      return { error: 'Role must be one of: guest, family, bride, groom or host.' };
    }
    out.role = b.role;
  }
  if (has('budgetInr')) {
    const n = typeof b.budgetInr === 'string' && b.budgetInr.trim() !== '' ? Number(b.budgetInr) : b.budgetInr;
    if (typeof n !== 'number' || !Number.isInteger(n) || n < 0 || n > MAX_BUDGET) {
      return { error: 'Budget must be a whole number of rupees between ₹0 and ₹10,00,000.' };
    }
    out.budgetInr = n;
  }
  if (has('notes')) {
    if (typeof b.notes !== 'string') return { error: 'Notes must be text.' };
    if (b.notes.length > 500) return { error: 'Keep notes under 500 characters.' };
    out.notes = b.notes.trim();
  }
  if (partial && Object.keys(out).length === 0) return { error: 'Nothing to update.' };
  return { value: out };
}

function parseId(raw: unknown): number | null {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 && n < 2_147_483_647 ? n : null;
}

async function ownPlan(id: number, userId: number) {
  const [row] = await db
    .select()
    .from(occasionPlans)
    .where(and(eq(occasionPlans.id, id), eq(occasionPlans.userId, userId)))
    .limit(1);
  return row ?? null;
}

function summary(row: typeof occasionPlans.$inferSelect) {
  const plan = (row.plan ?? {}) as { looks?: unknown[]; generatedAt?: string; source?: string; shoppingTotalInr?: number };
  const { plan: _plan, ...rest } = row;
  return {
    ...rest,
    lookCount: Array.isArray(plan.looks) ? plan.looks.length : 0,
    generatedAt: plan.generatedAt ?? null,
    source: plan.source ?? null,
  };
}

// ---------- public catalog ----------

occasionRouter.get('/occasions/catalog', (_req, res) => {
  try {
    res.json(catalog());
  } catch (err) {
    console.error('Occasion catalog error:', err);
    res.status(500).json({ error: 'Could not load occasions right now.' });
  }
});

// ---------- plans CRUD ----------

occasionRouter.get('/occasion-plans', requireAuth, async (req: AuthRequest, res) => {
  try {
    const rows = await db
      .select()
      .from(occasionPlans)
      .where(eq(occasionPlans.userId, req.dbUser!.id))
      .limit(MAX_PLANS_PER_USER);
    const today = todayIso();
    const rank = (d: string) => (!d ? 1 : d >= today ? 0 : 2);
    rows.sort((a, b) => {
      const ra = rank(a.eventDate);
      const rb = rank(b.eventDate);
      if (ra !== rb) return ra - rb;
      if (ra === 0) return a.eventDate.localeCompare(b.eventDate);
      if (ra === 2) return b.eventDate.localeCompare(a.eventDate);
      return b.createdAt.getTime() - a.createdAt.getTime();
    });
    res.json({ plans: rows.map(summary) });
  } catch (err) {
    console.error('List occasion plans error:', err);
    res.status(500).json({ error: 'Could not load your plans.' });
  }
});

occasionRouter.post('/occasion-plans', requireAuth, async (req: AuthRequest, res) => {
  try {
    const parsed = validatePlanBody(req.body, false);
    if ('error' in parsed) {
      res.status(400).json({ error: parsed.error });
      return;
    }
    const userId = req.dbUser!.id;
    const existing = await db.select({ id: occasionPlans.id }).from(occasionPlans).where(eq(occasionPlans.userId, userId)).limit(MAX_PLANS_PER_USER);
    if (existing.length >= MAX_PLANS_PER_USER) {
      res.status(400).json({ error: `You can keep up to ${MAX_PLANS_PER_USER} plans. Delete an old one first.` });
      return;
    }
    const v = parsed.value;
    const [row] = await db
      .insert(occasionPlans)
      .values({
        userId,
        occasion: v.occasion!,
        title: v.title!,
        eventDate: v.eventDate ?? '',
        city: v.city ?? '',
        role: v.role ?? 'guest',
        budgetInr: v.budgetInr ?? 0,
        notes: v.notes ?? '',
      })
      .returning();
    res.status(201).json({ plan: await expandPlan(row) });
  } catch (err) {
    console.error('Create occasion plan error:', err);
    res.status(500).json({ error: 'Could not save your plan.' });
  }
});

occasionRouter.get('/occasion-plans/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = parseId(req.params.id);
    if (!id) {
      res.status(400).json({ error: 'Invalid plan id.' });
      return;
    }
    const row = await ownPlan(id, req.dbUser!.id);
    if (!row) {
      res.status(404).json({ error: 'Plan not found.' });
      return;
    }
    res.json({ plan: await expandPlan(row) });
  } catch (err) {
    console.error('Get occasion plan error:', err);
    res.status(500).json({ error: 'Could not load this plan.' });
  }
});

occasionRouter.patch('/occasion-plans/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = parseId(req.params.id);
    if (!id) {
      res.status(400).json({ error: 'Invalid plan id.' });
      return;
    }
    const row = await ownPlan(id, req.dbUser!.id);
    if (!row) {
      res.status(404).json({ error: 'Plan not found.' });
      return;
    }
    const parsed = validatePlanBody(req.body, true);
    if ('error' in parsed) {
      res.status(400).json({ error: parsed.error });
      return;
    }
    const changes: Partial<typeof occasionPlans.$inferInsert> = { ...parsed.value, updatedAt: new Date() };
    // Looks for a different occasion no longer apply.
    if (parsed.value.occasion && parsed.value.occasion !== row.occasion) changes.plan = {};
    const [updated] = await db
      .update(occasionPlans)
      .set(changes)
      .where(and(eq(occasionPlans.id, id), eq(occasionPlans.userId, req.dbUser!.id)))
      .returning();
    if (!updated) {
      // The plan was deleted while we were working on it.
      res.status(404).json({ error: 'Plan not found.' });
      return;
    }
    res.json({ plan: await expandPlan(updated) });
  } catch (err) {
    console.error('Update occasion plan error:', err);
    res.status(500).json({ error: 'Could not update your plan.' });
  }
});

occasionRouter.delete('/occasion-plans/:id', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = parseId(req.params.id);
    if (!id) {
      res.status(400).json({ error: 'Invalid plan id.' });
      return;
    }
    const deleted = await db
      .delete(occasionPlans)
      .where(and(eq(occasionPlans.id, id), eq(occasionPlans.userId, req.dbUser!.id)))
      .returning({ id: occasionPlans.id });
    if (deleted.length === 0) {
      res.status(404).json({ error: 'Plan not found.' });
      return;
    }
    res.json({ ok: true });
  } catch (err) {
    console.error('Delete occasion plan error:', err);
    res.status(500).json({ error: 'Could not delete your plan.' });
  }
});

occasionRouter.post('/occasion-plans/:id/generate', requireAuth, async (req: AuthRequest, res) => {
  try {
    const id = parseId(req.params.id);
    if (!id) {
      res.status(400).json({ error: 'Invalid plan id.' });
      return;
    }
    const user = req.dbUser!;
    const row = await ownPlan(id, user.id);
    if (!row) {
      res.status(404).json({ error: 'Plan not found.' });
      return;
    }
    const useAi = req.body?.useAi !== false;
    let generated;
    try {
      generated = await generatePlan(row, user.genderPreference ?? '', useAi);
    } catch (err) {
      if (err instanceof NoCreditsError) {
        res.status(402).json({
          error: 'You are out of AI credits. Top up your credits, or use the free stylist to get rule-based looks.',
          code: 'no_credits',
        });
        return;
      }
      throw err;
    }
    const [updated] = await db
      .update(occasionPlans)
      .set({ plan: generated as unknown as Record<string, unknown>, updatedAt: new Date() })
      .where(and(eq(occasionPlans.id, id), eq(occasionPlans.userId, user.id)))
      .returning();
    if (!updated) {
      // The plan was deleted while we were working on it.
      res.status(404).json({ error: 'Plan not found.' });
      return;
    }
    res.json({ plan: await expandPlan(updated) });
  } catch (err) {
    console.error('Generate occasion plan error:', err);
    res.status(500).json({ error: 'Could not style your looks right now. Please try again.' });
  }
});
