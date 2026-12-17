import { Router } from 'express';
import { desc, eq, inArray } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { aiCredits, aiRequests, products, wardrobeItems } from '../db/schema.ts';
import { requireAuth, type AuthRequest } from '../middleware/auth.ts';
import {
  consumeAiCredit,
  logAiRequest,
  runAiOutfitGenerator,
  runAiOutfitImageAnalysis,
  runAiStylistChat,
  runAiVisualSearch,
  runAiWardrobeClassify,
} from '../services/aiService.ts';
import { getOrCreateLedgerAccount, recordBalancedLedgerTransfer } from '../services/ledgerService.ts';

export const aiRouter = Router();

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

    const userBilling = await getOrCreateLedgerAccount(user.id, 'brand_billing');
    const platformRev = await getOrCreateLedgerAccount(null, 'platform_revenue');

    await recordBalancedLedgerTransfer({
      debitAccountId: userBilling.id,
      creditAccountId: platformRev.id,
      amountInr: packPriceInr,
      referenceType: 'ai_credits',
      referenceId: `${user.id}_${Date.now()}`,
      description: '50 AI Stylist & Virtual Try-On Credits Pack',
      idempotencyKey: `ai_pack_${user.id}_${Date.now()}`,
    });

    const [existing] = await db
      .select()
      .from(aiCredits)
      .where(eq(aiCredits.userId, user.id))
      .limit(1);

    const nextBalance = (existing?.balance ?? 25) + packCredits;
    const [updated] = await db
      .insert(aiCredits)
      .values({ userId: user.id, balance: nextBalance, monthlyUsed: 0 })
      .onConflictDoUpdate({
        target: aiCredits.userId,
        set: { balance: nextBalance, updatedAt: new Date() },
      })
      .returning();

    res.json({ credits: updated });
  } catch (err) {
    console.error('AI top-up error:', err);
    res.status(500).json({ error: 'Failed to purchase AI credits pack.' });
  }
});

aiRouter.post('/stylist/chat', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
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

    const result = await runAiStylistChat({ message, wardrobeSummary, userPreferences });
    const remainingCredits = await consumeAiCredit(user.id, 1);
    await logAiRequest(user.id, 'stylist_chat', 1, message, result);

    res.json({ result, remainingCredits });
  } catch (err) {
    console.error('AI Stylist chat error:', err);
    const msg = err instanceof Error ? err.message : 'AI Stylist failed.';
    res.status(500).json({ error: msg });
  }
});

aiRouter.post('/outfits/generate', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { occasion, style, budgetInr, weather, colorPreference } = req.body ?? {};

    const [wardrobe, catalog] = await Promise.all([
      db.select().from(wardrobeItems).where(eq(wardrobeItems.userId, user.id)).limit(25),
      db.select().from(products).limit(15),
    ]);

    const result = await runAiOutfitGenerator({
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
    });

    const remainingCredits = await consumeAiCredit(user.id, 1);
    await logAiRequest(
      user.id,
      'outfit_generate',
      1,
      `${occasion} · ${style}`,
      result,
    );

    res.json({ result, remainingCredits });
  } catch (err) {
    console.error('AI Outfit generator error:', err);
    const msg = err instanceof Error ? err.message : 'Outfit generation failed.';
    res.status(500).json({ error: msg });
  }
});

aiRouter.post('/outfits/analyze', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { base64Image, mimeType, description } = req.body ?? {};
    if (!base64Image && !description) {
      res.status(400).json({ error: 'Provide an outfit photo or garment description.' });
      return;
    }

    const result = await runAiOutfitImageAnalysis({
      base64Image: base64Image ? String(base64Image) : undefined,
      mimeType: mimeType ? String(mimeType) : undefined,
      description: description ? String(description) : undefined,
    });

    const remainingCredits = await consumeAiCredit(user.id, 1);
    await logAiRequest(
      user.id,
      'outfit_analyze',
      1,
      String(description || 'Uploaded outfit photo analysis'),
      result,
    );

    res.json({ result, remainingCredits });
  } catch (err) {
    console.error('AI Outfit analyze error:', err);
    const msg = err instanceof Error ? err.message : 'Outfit analysis failed.';
    res.status(500).json({ error: msg });
  }
});

aiRouter.post('/visual-search', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { queryText, base64Image, mimeType } = req.body ?? {};
    const catalog = await db.select().from(products).limit(30);

    const searchRes = await runAiVisualSearch({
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
    });

    const matchedProducts =
      searchRes.matchedProductIds.length > 0
        ? await db.select().from(products).where(inArray(products.id, searchRes.matchedProductIds))
        : catalog.slice(0, 3);

    const remainingCredits = await consumeAiCredit(user.id, 1);
    await logAiRequest(user.id, 'visual_search', 1, String(queryText || 'Image search'), searchRes);

    res.json({
      analysis: searchRes,
      matchedProducts,
      remainingCredits,
    });
  } catch (err) {
    console.error('Visual search error:', err);
    const msg = err instanceof Error ? err.message : 'Visual search failed.';
    res.status(500).json({ error: msg });
  }
});

aiRouter.post('/virtual-tryon', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { productId, consentAccepted, bodyNotes, base64Image, mimeType } = req.body ?? {};
    if (!consentAccepted) {
      res.status(400).json({ error: 'Explicit photo processing consent is required for Virtual Try-On.' });
      return;
    }

    const [product] = await db
      .select()
      .from(products)
      .where(eq(products.id, Number(productId)))
      .limit(1);

    if (!product) {
      res.status(404).json({ error: 'Selected product not found.' });
      return;
    }

    const analysis = await runAiOutfitImageAnalysis({
      base64Image: base64Image ? String(base64Image) : undefined,
      mimeType: mimeType ? String(mimeType) : undefined,
      description: `Evaluate how "${product.name}" (${product.category}, colors: ${product.colors.join(', ')}) pairs with the user's look. User styling context: ${String(bodyNotes || 'Standard proportions, editorial layering')}. Note: provide drape and proportion guidance without promising exact garment sizing.`,
    });

    const remainingCredits = await consumeAiCredit(user.id, 2);
    await logAiRequest(user.id, 'virtual_tryon', 2, `Virtual Try-On: ${product.name}`, analysis);

    res.json({
      product,
      previewGuidance: analysis,
      disclaimer:
        'Virtual try-on styling previews illustrate silhouette and color harmony only and do not guarantee exact garment sizing or fit.',
      remainingCredits,
    });
  } catch (err) {
    console.error('Virtual try-on error:', err);
    const msg = err instanceof Error ? err.message : 'Virtual try-on failed.';
    res.status(500).json({ error: msg });
  }
});

aiRouter.post('/wardrobe/classify', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = req.dbUser!;
    const { base64Image, mimeType, description } = req.body ?? {};
    if (!base64Image && !description) {
      res.status(400).json({ error: 'Provide a garment image or short description to auto-classify.' });
      return;
    }

    const classification = await runAiWardrobeClassify({
      base64Image: base64Image ? String(base64Image) : undefined,
      mimeType: mimeType ? String(mimeType) : undefined,
      description: String(description || 'Garment photo upload'),
    });

    const remainingCredits = await consumeAiCredit(user.id, 1);
    await logAiRequest(
      user.id,
      'wardrobe_classify',
      1,
      String(description || classification.suggestedName),
      classification as unknown as Record<string, unknown>,
    );

    res.json({ result: classification, classification, remainingCredits });
  } catch (err) {
    console.error('AI Wardrobe classify error:', err);
    const msg = err instanceof Error ? err.message : 'Garment classification failed.';
    res.status(500).json({ error: msg });
  }
});
