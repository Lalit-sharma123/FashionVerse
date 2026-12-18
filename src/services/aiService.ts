import { and, eq, gte, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { aiCredits, aiRequests } from '../db/schema.ts';
import { generateJson } from './llmClient.ts';

/** Starter balance for an account that has never used AI. */
export const STARTER_AI_CREDITS = 25;

export class InsufficientCreditsError extends Error {
  constructor() {
    super('Insufficient AI credits. Please upgrade your plan or purchase a credit pack.');
  }
}

/**
 * Take `cost` credits in one conditional UPDATE, so parallel requests can never push the balance below zero.
 * Returns the remaining balance, or throws InsufficientCreditsError.
 */
export async function consumeAiCredit(userId: number, cost = 1): Promise<number> {
  // First use: create the starter row. Safe if two first requests race (unique user_id).
  await db.insert(aiCredits).values({ userId, balance: STARTER_AI_CREDITS, monthlyUsed: 0 }).onConflictDoNothing();
  const [updated] = await db
    .update(aiCredits)
    .set({
      balance: sql`${aiCredits.balance} - ${cost}`,
      monthlyUsed: sql`${aiCredits.monthlyUsed} + ${cost}`,
      updatedAt: new Date(),
    })
    .where(and(eq(aiCredits.userId, userId), gte(aiCredits.balance, cost)))
    .returning();
  if (!updated) throw new InsufficientCreditsError();
  return updated.balance;
}

/** Give credits back after a reserved AI call failed. */
export async function refundAiCredit(userId: number, cost = 1): Promise<void> {
  await db
    .update(aiCredits)
    .set({
      balance: sql`${aiCredits.balance} + ${cost}`,
      monthlyUsed: sql`GREATEST(0, ${aiCredits.monthlyUsed} - ${cost})`,
      updatedAt: new Date(),
    })
    .where(eq(aiCredits.userId, userId));
}

/**
 * Reserve credits before calling the model, run it, and refund if it fails.
 * Users without credits are refused before any GPU time is spent.
 */
export async function withAiCredits<T>(userId: number, cost: number, run: () => Promise<T>): Promise<{ result: T; remainingCredits: number }> {
  const remainingCredits = await consumeAiCredit(userId, cost);
  try {
    return { result: await run(), remainingCredits };
  } catch (err) {
    await refundAiCredit(userId, cost).catch((refundErr) => console.error('AI credit refund failed:', refundErr));
    throw err;
  }
}

export async function logAiRequest(
  userId: number,
  feature: string,
  creditsSpent: number,
  promptSummary: string,
  responseJson: Record<string, unknown>,
) {
  await db.insert(aiRequests).values({
    userId,
    feature,
    creditsSpent,
    promptSummary: promptSummary.slice(0, 300),
    responseJson,
  });
}

export async function runAiStylistChat(params: {
  message: string;
  wardrobeSummary: string;
  userPreferences: string;
}) {
  const result = await generateJson({
    schemaName: 'stylist_advice',
    system:
      'You are FashionVerse AI Personal Stylist—an editorial, inclusive, constructive fashion advisor for Indian and global fashion. Recommend cohesive outfits, color harmonies, footwear, and accessories. Never infer sensitive personal attributes or make discriminatory remarks. Return concise, practical styling guidance.',
    prompt: `User profile & preferences: ${params.userPreferences}\nUser digital wardrobe items: ${params.wardrobeSummary}\n\nRequest: ${params.message}`,
    schema: {
      type: 'object',
      properties: {
        headline: { type: 'string' },
        advice: { type: 'string' },
        recommendedColors: { type: 'array', items: { type: 'string' } },
        outfitPieces: { type: 'array', items: { type: 'string' } },
        footwearAndAccessories: { type: 'array', items: { type: 'string' } },
        stylingTips: { type: 'array', items: { type: 'string' } },
      },
      required: [
        'headline',
        'advice',
        'recommendedColors',
        'outfitPieces',
        'footwearAndAccessories',
        'stylingTips',
      ],
    },
  });
  return result as unknown as Record<string, unknown>;
}

export async function runAiOutfitGenerator(params: {
  occasion: string;
  style: string;
  budgetInr: number;
  weather: string;
  colorPreference: string;
  wardrobeList: string;
  catalogSummary: string;
}) {
  const result = await generateJson({
    schemaName: 'outfit_look',
    system:
      'You are an editorial fashion curator generating structured outfit looks combining the user wardrobe and available catalog items. Keep recommendations practical, weather-aware, and budget-respecting.',
    prompt: `Occasion: ${params.occasion}
Style: ${params.style}
Budget (INR): ${params.budgetInr}
Weather: ${params.weather}
Color preference: ${params.colorPreference}
User wardrobe: ${params.wardrobeList}
Platform catalog items: ${params.catalogSummary}`,
    schema: {
      type: 'object',
      properties: {
        lookTitle: { type: 'string' },
        primaryOutfit: { type: 'string' },
        colorPalette: { type: 'array', items: { type: 'string' } },
        footwear: { type: 'string' },
        accessories: { type: 'array', items: { type: 'string' } },
        alternativeLook: { type: 'string' },
        stylingNotes: { type: 'string' },
        matchedProductNames: { type: 'array', items: { type: 'string' } },
      },
      required: [
        'lookTitle',
        'primaryOutfit',
        'colorPalette',
        'footwear',
        'accessories',
        'alternativeLook',
        'stylingNotes',
        'matchedProductNames',
      ],
    },
  });
  return result as unknown as Record<string, unknown>;
}

export async function runAiOutfitImageAnalysis(params: {
  base64Image?: string;
  mimeType?: string;
  description?: string;
}) {
  const image =
    params.base64Image && params.mimeType ? { base64: params.base64Image, mimeType: params.mimeType } : undefined;
  const promptText =
    params.description ||
      'Analyze the garments, main colors, patterns, accessories, and overall fashion style category in this outfit photo. Give constructive styling elevation tips.';

  const result = await generateJson({
    schemaName: 'outfit_analysis',
    system:
      'Analyze clothing items, color palette, patterns, accessories, and style category objectively and constructively. Never infer personal demographics or sensitive attributes.',
    prompt: promptText,
    image,
    schema: {
      type: 'object',
      properties: {
        detectedItems: { type: 'array', items: { type: 'string' } },
        mainColors: { type: 'array', items: { type: 'string' } },
        patternInfo: { type: 'string' },
        styleCategory: { type: 'string' },
        accessories: { type: 'array', items: { type: 'string' } },
        constructiveSuggestions: { type: 'array', items: { type: 'string' } },
      },
      required: [
        'detectedItems',
        'mainColors',
        'patternInfo',
        'styleCategory',
        'accessories',
        'constructiveSuggestions',
      ],
    },
  });
  return result as unknown as Record<string, unknown>;
}

export async function runAiVisualSearch(params: {
  queryText: string;
  base64Image?: string;
  mimeType?: string;
  catalogItems: Array<{ id: number; name: string; category: string; colors: string[]; priceInr: number }>;
}) {
  const image =
    params.base64Image && params.mimeType ? { base64: params.base64Image, mimeType: params.mimeType } : undefined;
  const promptText =
    `Visual fashion search query: "${params.queryText}".\nAvailable catalog products: ${JSON.stringify(
      params.catalogItems,
    )}\nIdentify the visual attributes (silhouette, fabric, colors, occasion) and return the most relevant product IDs ranked by similarity.`;

  const result = await generateJson({
    schemaName: 'visual_search',
    system:
      'Match fashion inspiration images or style descriptions to the closest catalog items by silhouette, color, category, and aesthetic.',
    prompt: promptText,
    image,
    schema: {
      type: 'object',
      properties: {
        detectedAesthetic: { type: 'string' },
        dominantColors: { type: 'array', items: { type: 'string' } },
        matchedProductIds: { type: 'array', items: { type: 'integer' } },
        matchReasoning: { type: 'string' },
      },
      required: ['detectedAesthetic', 'dominantColors', 'matchedProductIds', 'matchReasoning'],
    },
  });
  return result as unknown as {
    detectedAesthetic: string;
    dominantColors: string[];
    matchedProductIds: number[];
    matchReasoning: string;
  };
}

export async function runAiWardrobeClassify(params: {
  base64Image?: string;
  mimeType?: string;
  description: string;
}) {
  const image =
    params.base64Image && params.mimeType ? { base64: params.base64Image, mimeType: params.mimeType } : undefined;
  const promptText =
    `Classify this wardrobe garment into exactly one of [Shirts, T-shirts, Jeans, Trousers, Dresses, Skirts, Jackets, Coats, Shoes, Bags, Accessories, Ethnic Wear, Sportswear, Watches]. Garment details: "${params.description}". Suggest a concise item name, primary color, fabric composition, fashion styleTag, 3-5 style tags, and a pairing tip.`;

  const result = await generateJson({
    schemaName: 'wardrobe_item',
    system:
      'You are a digital wardrobe cataloger. Return clean, structured garment classification attributes suitable for manual review.',
    prompt: promptText,
    image,
    schema: {
      type: 'object',
      properties: {
        suggestedName: { type: 'string' },
        category: { type: 'string' },
        color: { type: 'string' },
        fabric: { type: 'string' },
        styleTag: { type: 'string' },
        tags: { type: 'array', items: { type: 'string' } },
        pairingTip: { type: 'string' },
      },
      required: ['suggestedName', 'category', 'color', 'fabric', 'styleTag', 'tags', 'pairingTip'],
    },
  });
  return result as unknown as {
    suggestedName: string;
    category: string;
    color: string;
    fabric: string;
    styleTag: string;
    tags: string[];
    pairingTip: string;
  };
}
