import { Router } from 'express';
import { desc, eq, sql } from 'drizzle-orm';
import { randomUUID } from 'crypto';
import { db } from '../db/index.ts';
import { aiCredits, aiRequests, brands, products, wardrobeItems } from '../db/schema.ts';
import { requireAuth, type AuthRequest } from '../middleware/auth.ts';
import {
  InsufficientCreditsError,
  STARTER_AI_CREDITS,
  logAiRequest,
  withAiCredits,
  runAiOutfitGenerator,
  runAiOutfitImageAnalysis,
  runAiStylistChat,
  runAiVisualSearch,
  runAiWardrobeClassify,
} from '../services/aiService.ts';
import { getOrCreateLedgerAccount, recordBalancedLedgerTransfer } from '../services/ledgerService.ts';
import { validateIdParams } from '../middleware/params.ts';
import { hasTextModel, hasVisionModel } from '../services/llmClient.ts';
import type { Response } from 'express';

const IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif']);
const MAX_IMAGE_BASE64 = 10 * 1024 * 1024; // ~7 MB of image bytes

/** Answer before spending credits when no model is configured, or a photo was sent that no model can see. */
function rejectUnavailable(
  res: Response,
  body: { base64Image?: unknown; mimeType?: unknown; description?: unknown },
  opts: { photoOptional: boolean },
): boolean {
  if (!hasTextModel() && !hasVisionModel()) {
    res.status(503).json({ error: 'The AI stylist is not available right now. Please try again later.' });
    return true;
  }
  if (body.base64Image) {
    if (typeof body.base64Image !== 'string' || body.base64Image.length > MAX_IMAGE_BASE64) {
      res.status(413).json({ error: 'That photo is too large. Please use one under 7 MB.' });
      return true;
    }
    if (typeof body.mimeType !== 'string' || !IMAGE_TYPES.has(body.mimeType)) {
      res.status(400).json({ error: 'Upload a JPEG, PNG, WebP or GIF photo.' });
      return true;
    }
    if (!hasVisionModel() && !(opts.photoOptional && body.description)) {
      res.status(503).json({ error: 'Photo analysis is not available right now. Describe the outfit in words instead.' });
      return true;
    }
  }
  return false;
}

/** Honest status codes, without leaking model-server addresses or upstream error bodies. */
function sendAiError(res: Response, err: unknown, fallback: string) {
  if (err instanceof InsufficientCreditsError) {
    res.status(402).json({ error: err.message });
    return;
  }
  console.error(fallback, err);
  res.status(502).json({ error: `${fallback} The AI model did not respond, and no credits were used.` });
}

export const aiRouter = validateIdParams(Router());

aiRouter.get('/credits', requireAuth, async (req: AuthRequest, res) => {
  try {
    const [credits] = await db
      .select()
      .from(aiCredits)
      .where(eq(aiCredits.userId, req.dbUser!.id))
      .limit(1);

    const history = await db
      .select({
        id: aiRequests.id,
        feature: aiRequests.feature,
        creditsSpent: aiRequests.creditsSpent,
        promptSummary: aiRequests.promptSummary,
        createdAt: aiRequests.createdAt,
      })
      .from(aiRequests)
      .where(eq(aiRequests.userId, req.dbUser!.id))
      .orderBy(desc(aiRequests.createdAt))
      .limit(15);

    res.json({ credits: credits ?? { balance: 25, monthlyUsed: 0 }, history });
  } catch (err) {
    console.error('AI credits fetch error:', err);
    res.status(500).json({ error: 'Failed to fetch AI credits.' });
  }
});

aiRouter.post('/credits/topup', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const packCredits = 50;
    const packPriceInr = 299;

    // Charge and credit together, and add to the balance in SQL so parallel top-ups each count.
    const updated = await db.transaction(async (tx) => {
      const userBilling = await getOrCreateLedgerAccount(user.id, 'brand_billing', tx);
      const platformRev = await getOrCreateLedgerAccount(null, 'platform_revenue', tx);
      const ref = `${user.id}_${randomUUID()}`;
      await recordBalancedLedgerTransfer(
        {
          debitAccountId: userBilling.id,
          creditAccountId: platformRev.id,
          amountInr: packPriceInr,
          referenceType: 'ai_credits',
          referenceId: ref,
          description: '50 AI Stylist & Virtual Try-On Credits Pack',
          idempotencyKey: `ai_pack_${ref}`,
        },
        tx,
      );
      const [row] = await tx
        .insert(aiCredits)
        .values({ userId: user.id, balance: STARTER_AI_CREDITS + packCredits, monthlyUsed: 0 })
        .onConflictDoUpdate({
          target: aiCredits.userId,
          set: { balance: sql`${aiCredits.balance} + ${packCredits}`, updatedAt: new Date() },
        })
        .returning();
      return row;
    });

    res.json({ credits: updated });
  } catch (err) {
    console.error('AI top-up error:', err);
    res.status(500).json({ error: 'Failed to purchase AI credits pack.' });
  }
});

aiRouter.post('/stylist/chat', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (rejectUnavailable(res, {}, { photoOptional: true })) return;
    const message = String(req.body?.message || '').trim();
    if (!message) {
      res.status(400).json({ error: 'Please enter a styling question.' });
      return;
    }

    const wardrobe = await db
      .select()
      .from(wardrobeItems)
      .where(eq(wardrobeItems.userId, user.id))
      .limit(20);

    const wardrobeSummary =
      wardrobe.length > 0
        ? wardrobe.map((w) => `${w.name} (${w.category}, ${w.color})`).join(', ')
        : 'No wardrobe items uploaded yet.';

    const userPreferences = `Interests: ${(user.fashionInterests || []).join(', ')}. Preferred colors: ${(user.preferredColors || []).join(', ')}. Location: ${user.location}.`;

    const { result, remainingCredits } = await withAiCredits(user.id, 1, () =>
      runAiStylistChat({ message, wardrobeSummary, userPreferences }),
    );
    await logAiRequest(user.id, 'stylist_chat', 1, message, result);

    res.json({ result, remainingCredits });
  } catch (err) {
    sendAiError(res, err, 'AI Stylist failed.');
  }
});

aiRouter.post('/outfits/generate', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (rejectUnavailable(res, {}, { photoOptional: true })) return;
    const { occasion, style, budgetInr, weather, colorPreference } = req.body ?? {};

    const [wardrobe, catalog] = await Promise.all([
      db.select().from(wardrobeItems).where(eq(wardrobeItems.userId, user.id)).limit(25),
      db.select().from(products).limit(15),
    ]);

    const { result, remainingCredits } = await withAiCredits(user.id, 1, () =>
      runAiOutfitGenerator({
      occasion: String(occasion || 'Creative Studio Workday'),
      style: String(style || 'Minimalist Tailoring'),
      budgetInr: Number(budgetInr || 15000),
      weather: String(weather || 'Warm 28°C'),
      colorPreference: String(colorPreference || 'Ivory, Slate, Charcoal'),
      wardrobeList:
        wardrobe.length > 0
          ? wardrobe.map((w) => `${w.name} (${w.category}, ${w.color})`).join(', ')
          : 'Empty wardrobe',
      catalogSummary: catalog
        .map((p) => `${p.name} (₹${p.priceInr}, ${p.category})`)
        .join(', '),
    }),
    );

    
    await logAiRequest(
      user.id,
      'outfit_generate',
      1,
      `${occasion} · ${style}`,
      result,
    );

    res.json({ result, remainingCredits });
  } catch (err) {
    sendAiError(res, err, 'Outfit generation failed.');
  }
});

aiRouter.post('/outfits/analyze', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (rejectUnavailable(res, req.body ?? {}, { photoOptional: true })) return;
    const { base64Image, mimeType, description } = req.body ?? {};
    if (!base64Image && !description) {
      res.status(400).json({ error: 'Provide an outfit photo or garment description.' });
      return;
    }

    const { result, remainingCredits } = await withAiCredits(user.id, 1, () =>
      runAiOutfitImageAnalysis({
      base64Image: base64Image ? String(base64Image) : undefined,
      mimeType: mimeType ? String(mimeType) : undefined,
      description: description ? String(description) : undefined,
    }),
    );

    
    await logAiRequest(
      user.id,
      'outfit_analyze',
      1,
      String(description || 'Uploaded outfit photo analysis'),
      result,
    );

    res.json({ result, remainingCredits });
  } catch (err) {
    sendAiError(res, err, 'Outfit analysis failed.');
  }
});

aiRouter.post('/visual-search', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (rejectUnavailable(res, { ...(req.body ?? {}), description: req.body?.queryText }, { photoOptional: true })) return;
    const { queryText, base64Image, mimeType } = req.body ?? {};
    const catalog = await db.select().from(products).limit(30);

    const { result: searchRes, remainingCredits } = await withAiCredits(user.id, 1, () =>
      runAiVisualSearch({
        queryText: String(queryText || 'Editorial monochrome outerwear and sculptural leather bag'),
        base64Image: base64Image ? String(base64Image) : undefined,
        mimeType: mimeType ? String(mimeType) : undefined,
        catalogItems: catalog.map((c) => ({
          id: c.id,
          name: c.name,
          category: c.category,
          colors: c.colors,
          priceInr: c.priceInr,
        })),
      }),
    );

    // Only trust ids from the shortlist we sent; the model may invent or mangle them.
    const shortlist = new Set(catalog.map((c) => c.id));
    const ids = (Array.isArray(searchRes.matchedProductIds) ? searchRes.matchedProductIds : [])
      .map(Number)
      .filter((n: number) => Number.isInteger(n) && shortlist.has(n));
    const matchedProducts = ids.length > 0 ? catalog.filter((c) => ids.includes(c.id)) : catalog.slice(0, 3);

    await logAiRequest(user.id, 'visual_search', 1, String(queryText || 'Image search'), searchRes);

    res.json({
      analysis: searchRes,
      matchedProducts,
      remainingCredits,
    });
  } catch (err) {
    sendAiError(res, err, 'Visual search failed.');
  }
});

aiRouter.post('/virtual-tryon', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (rejectUnavailable(res, { ...(req.body ?? {}), description: 'product context' }, { photoOptional: true })) return;
    const { productId, consentAccepted, bodyNotes, base64Image, mimeType } = req.body ?? {};
    if (!consentAccepted) {
      res.status(400).json({ error: 'Explicit photo processing consent is required for Virtual Try-On.' });
      return;
    }

    const pid = Number(productId);
    if (!Number.isInteger(pid) || pid < 1) {
      res.status(400).json({ error: 'Choose a product to try on.' });
      return;
    }
    const [product] = await db
      .select({
        id: products.id,
        brandId: products.brandId,
        brandName: brands.name,
        name: products.name,
        category: products.category,
        colors: products.colors,
        imageUrl: products.imageUrl,
        priceInr: products.priceInr,
        discountPct: products.discountPct,
        sizes: products.sizes,
      })
      .from(products)
      .innerJoin(brands, eq(products.brandId, brands.id))
      .where(eq(products.id, pid))
      .limit(1);

    if (!product) {
      res.status(404).json({ error: 'Selected product not found.' });
      return;
    }

    const { result: analysis, remainingCredits } = await withAiCredits(user.id, 2, () =>
      runAiOutfitImageAnalysis({
      base64Image: base64Image ? String(base64Image) : undefined,
      mimeType: mimeType ? String(mimeType) : undefined,
      description: `Evaluate how "${product.name}" (${product.category}, colors: ${product.colors.join(', ')}) pairs with the user's look. User styling context: ${String(bodyNotes || 'Standard proportions, editorial layering')}. Note: provide drape and proportion guidance without promising exact garment sizing.`,
    }),
    );

    
    await logAiRequest(user.id, 'virtual_tryon', 2, `Virtual Try-On: ${product.name}`, analysis);

    res.json({
      product,
      previewGuidance: analysis,
      disclaimer:
        'Virtual try-on styling previews illustrate silhouette and color harmony only and do not guarantee exact garment sizing or fit.',
      remainingCredits,
    });
  } catch (err) {
    sendAiError(res, err, 'Virtual try-on failed.');
  }
});

aiRouter.post('/wardrobe/classify', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    if (rejectUnavailable(res, req.body ?? {}, { photoOptional: true })) return;
    const { base64Image, mimeType, description } = req.body ?? {};
    if (!base64Image && !description) {
      res.status(400).json({ error: 'Provide a garment image or short description to auto-classify.' });
      return;
    }

    const { result: classification, remainingCredits } = await withAiCredits(user.id, 1, () =>
      runAiWardrobeClassify({
      base64Image: base64Image ? String(base64Image) : undefined,
      mimeType: mimeType ? String(mimeType) : undefined,
      description: String(description || 'Garment photo upload'),
    }),
    );

    
    await logAiRequest(
      user.id,
      'wardrobe_classify',
      1,
      String(description || classification.suggestedName),
      classification as unknown as Record<string, unknown>,
    );

    res.json({ result: classification, classification, remainingCredits });
  } catch (err) {
    sendAiError(res, err, 'Garment classification failed.');
  }
});
