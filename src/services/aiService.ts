import { GoogleGenAI } from '@google/genai';
import { eq, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { aiCredits, aiRequests } from '../db/schema.ts';

function getAiClient() {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) {
    throw new Error('GEMINI_API_KEY is not configured in Secrets. Please configure your Gemini API key.');
  }
  return new GoogleGenAI({
    apiKey,
    httpOptions: { headers: { 'User-Agent': 'aistudio-build' } },
  });
}

export async function consumeAiCredit(userId: number, cost = 1): Promise<number> {
  const existing = await db.select().from(aiCredits).where(eq(aiCredits.userId, userId)).limit(1);
  if (existing.length === 0) {
    const [created] = await db
      .insert(aiCredits)
      .values({ userId, balance: 25, monthlyUsed: 0 })
      .returning();
    if (created.balance < cost) {
      throw new Error('Insufficient AI credits. Please upgrade your plan or purchase a credit pack.');
    }
  } else if (existing[0].balance < cost) {
    throw new Error('Insufficient AI credits. Please upgrade your plan or purchase a credit pack.');
  }

  const [updated] = await db
    .update(aiCredits)
    .set({
      balance: sql`${aiCredits.balance} - ${cost}`,
      monthlyUsed: sql`${aiCredits.monthlyUsed} + ${cost}`,
      updatedAt: new Date(),
    })
    .where(eq(aiCredits.userId, userId))
    .returning();

  return updated.balance;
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
  const ai = getAiClient();
  const interaction = await ai.interactions.create({
    model: 'gemini-4-hydrogen',
    system_instruction:
      'You are FashionVerse AI Personal Stylist—an editorial, inclusive, constructive fashion advisor for Indian and global fashion. Recommend cohesive outfits, color harmonies, footwear, and accessories. Never infer sensitive personal attributes or make discriminatory remarks. Return concise, practical styling guidance.',
    input: `User profile & preferences: ${params.userPreferences}\nUser digital wardrobe items: ${params.wardrobeSummary}\n\nRequest: ${params.message}`,
    store: false,
    response_format: {
      type: 'text',
      mime_type: 'application/json',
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
    },
  });

  const text = interaction.output_text?.trim();
  if (!text) throw new Error('AI Stylist returned an empty response.');
  return JSON.parse(text) as Record<string, unknown>;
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
  const ai = getAiClient();
  const interaction = await ai.interactions.create({
    model: 'gemini-4-hydrogen',
    system_instruction:
      'You are an editorial fashion curator generating structured outfit looks combining the user wardrobe and available catalog items. Keep recommendations practical, weather-aware, and budget-respecting.',
    input: `Occasion: ${params.occasion}
Style: ${params.style}
Budget (INR): ${params.budgetInr}
Weather: ${params.weather}
Color preference: ${params.colorPreference}
User wardrobe: ${params.wardrobeList}
Platform catalog items: ${params.catalogSummary}`,
    store: false,
    response_format: {
      type: 'text',
      mime_type: 'application/json',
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
    },
  });

  const text = interaction.output_text?.trim();
  if (!text) throw new Error('Outfit generator returned an empty response.');
  return JSON.parse(text) as Record<string, unknown>;
}

export async function runAiOutfitImageAnalysis(params: {
  base64Image?: string;
  mimeType?: string;
  description?: string;
}) {
  const ai = getAiClient();
  const inputBlocks: Array<
    | { type: 'image'; mime_type: string; data: string }
    | { type: 'text'; text: string }
  > = [];

  if (params.base64Image && params.mimeType) {
    inputBlocks.push({
      type: 'image',
      mime_type: params.mimeType,
      data: params.base64Image,
    });
  }

  inputBlocks.push({
    type: 'text',
    text:
      params.description ||
      'Analyze the garments, main colors, patterns, accessories, and overall fashion style category in this outfit photo. Give constructive styling elevation tips.',
  });

  const interaction = await ai.interactions.create({
    model: 'gemini-4-hydrogen',
    system_instruction:
      'Analyze clothing items, color palette, patterns, accessories, and style category objectively and constructively. Never infer personal demographics or sensitive attributes.',
    input: inputBlocks,
    store: false,
    response_format: {
      type: 'text',
      mime_type: 'application/json',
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
    },
  });

  const text = interaction.output_text?.trim();
  if (!text) throw new Error('Outfit analysis returned an empty response.');
  return JSON.parse(text) as Record<string, unknown>;
}

export async function runAiVisualSearch(params: {
  queryText: string;
  base64Image?: string;
  mimeType?: string;
  catalogItems: Array<{ id: number; name: string; category: string; colors: string[]; priceInr: number }>;
}) {
  const ai = getAiClient();
  const inputBlocks: Array<
    | { type: 'image'; mime_type: string; data: string }
    | { type: 'text'; text: string }
  > = [];

  if (params.base64Image && params.mimeType) {
    inputBlocks.push({
      type: 'image',
      mime_type: params.mimeType,
      data: params.base64Image,
    });
  }

  inputBlocks.push({
    type: 'text',
    text: `Visual fashion search query: "${params.queryText}".\nAvailable catalog products: ${JSON.stringify(
      params.catalogItems,
    )}\nIdentify the visual attributes (silhouette, fabric, colors, occasion) and return the most relevant product IDs ranked by similarity.`,
  });

  const interaction = await ai.interactions.create({
    model: 'gemini-4-hydrogen',
    system_instruction:
      'Match fashion inspiration images or style descriptions to the closest catalog items by silhouette, color, category, and aesthetic.',
    input: inputBlocks,
    store: false,
    response_format: {
      type: 'text',
      mime_type: 'application/json',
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
    },
  });

  const text = interaction.output_text?.trim();
  if (!text) throw new Error('Visual search returned an empty response.');
  return JSON.parse(text) as {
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
  const ai = getAiClient();
  const inputBlocks: Array<
    | { type: 'image'; mime_type: string; data: string }
    | { type: 'text'; text: string }
  > = [];

  if (params.base64Image && params.mimeType) {
    inputBlocks.push({
      type: 'image',
      mime_type: params.mimeType,
      data: params.base64Image,
    });
  }

  inputBlocks.push({
    type: 'text',
    text: `Classify this wardrobe garment into exactly one of [Shirts, T-shirts, Jeans, Trousers, Dresses, Skirts, Jackets, Coats, Shoes, Bags, Accessories, Ethnic Wear, Sportswear, Watches]. Garment details: "${params.description}". Suggest a concise item name, primary color, fabric composition, fashion styleTag, 3-5 style tags, and a pairing tip.`,
  });

  const interaction = await ai.interactions.create({
    model: 'gemini-4-hydrogen',
    system_instruction:
      'You are a digital wardrobe cataloger. Return clean, structured garment classification attributes suitable for manual review.',
    input: inputBlocks,
    store: false,
    response_format: {
      type: 'text',
      mime_type: 'application/json',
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
    },
  });

  const text = interaction.output_text?.trim();
  if (!text) throw new Error('Wardrobe classification returned an empty response.');
  return JSON.parse(text) as {
    suggestedName: string;
    category: string;
    color: string;
    fabric: string;
    styleTag: string;
    tags: string[];
    pairingTip: string;
  };
}
