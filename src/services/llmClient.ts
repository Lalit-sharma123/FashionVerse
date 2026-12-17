/**
 * Client for self-hosted LLMs behind an OpenAI-compatible `/v1/chat/completions` API
 * (vLLM, SGLang, Ollama, llama.cpp server, LM Studio, TGI, ...).
 *
 * Two model roles, configured in .env:
 *   - text   (LLM_TEXT_*):   stylist chat and outfit generation, e.g. gpt-oss-120b
 *   - vision (LLM_VISION_*): anything that looks at a photo, e.g. a Qwen VL model
 * Each role has its own base URL so the two models can run on different GPU servers.
 * When no vision model is configured, photo features fall back to the text model using the
 * text description only.
 */

export type JsonSchema = Record<string, unknown>;

type ContentPart =
  | { type: 'text'; text: string }
  | { type: 'image_url'; image_url: { url: string } };

type ChatMessage = { role: 'system' | 'user'; content: string | ContentPart[] };

type Role = 'text' | 'vision';

interface ModelConfig {
  baseUrl: string;
  apiKey: string;
  model: string;
}

const env = (name: string) => (process.env[name] ?? '').trim();

/** Accepts a server root, a /v1 base or a full .../chat/completions URL and returns the /v1-style base. */
export function normalizeBaseUrl(url: string): string {
  return url.trim().replace(/\/+$/, '').replace(/\/chat\/completions$/, '').replace(/\/+$/, '');
}

/**
 * Reads the model settings. Two spellings are supported:
 *   text:   LLM_TEXT_BASE_URL + LLM_TEXT_MODEL      or  OLLAMA_URL + MODEL
 *   vision: LLM_VISION_BASE_URL + LLM_VISION_MODEL  or  VISION_API_BASE + VISION_MODEL
 * OLLAMA_URL may be the full /v1/chat/completions URL; the suffix is stripped.
 */
function modelConfig(role: Role): ModelConfig | null {
  const prefix = role === 'text' ? 'LLM_TEXT' : 'LLM_VISION';
  const rawBase =
    role === 'text'
      ? env(`${prefix}_BASE_URL`) || env('OLLAMA_URL') || env('LLM_BASE_URL')
      : env(`${prefix}_BASE_URL`) || env('VISION_API_BASE') || env('LLM_BASE_URL');
  const model = role === 'text' ? env(`${prefix}_MODEL`) || env('MODEL') : env(`${prefix}_MODEL`) || env('VISION_MODEL');
  const baseUrl = normalizeBaseUrl(rawBase);
  if (!baseUrl || !model) return null;
  return {
    baseUrl,
    apiKey: env(`${prefix}_API_KEY`) || (role === 'vision' ? env('VISION_API_KEY') : '') || env('LLM_API_KEY'),
    model,
  };
}

export function hasTextModel(): boolean {
  return modelConfig('text') !== null;
}

export function hasVisionModel(): boolean {
  return modelConfig('vision') !== null;
}

/** Pull the JSON object out of a reply that may be wrapped in ```json fences or surrounded by prose. */
export function extractJson(text: string): Record<string, unknown> {
  const cleaned = text.trim().replace(/^```(?:json)?\s*/i, '').replace(/```\s*$/, '');
  try {
    return JSON.parse(cleaned);
  } catch {
    const start = cleaned.indexOf('{');
    const end = cleaned.lastIndexOf('}');
    if (start >= 0 && end > start) return JSON.parse(cleaned.slice(start, end + 1));
    throw new Error('The AI model did not return valid JSON.');
  }
}

async function post(cfg: ModelConfig, body: Record<string, unknown>): Promise<Response> {
  const timeoutMs = Number(env('LLM_TIMEOUT_MS') || 120_000);
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (cfg.apiKey) headers.Authorization = `Bearer ${cfg.apiKey}`;
  try {
    return await fetch(`${cfg.baseUrl}/chat/completions`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    const reason = err instanceof Error && err.name === 'TimeoutError' ? `timed out after ${timeoutMs} ms` : 'is unreachable';
    throw new Error(`AI model server ${cfg.baseUrl} ${reason}.`);
  }
}

/**
 * Ask a model for a JSON object matching `schema`.
 * Uses structured output (`response_format: json_schema`) when the server supports it, and otherwise
 * retries with the schema written into the prompt.
 */
export async function generateJson(params: {
  system: string;
  prompt: string;
  schema: JsonSchema;
  schemaName: string;
  image?: { base64: string; mimeType: string };
  temperature?: number;
  maxTokens?: number;
}): Promise<Record<string, unknown>> {
  const useVision = Boolean(params.image) && hasVisionModel();
  const cfg = modelConfig(useVision ? 'vision' : 'text');
  if (!cfg) {
    throw new Error('No AI model is configured. Set LLM_TEXT_BASE_URL and LLM_TEXT_MODEL in .env.');
  }

  const userContent: string | ContentPart[] = useVision && params.image
    ? [
        { type: 'image_url', image_url: { url: `data:${params.image.mimeType};base64,${params.image.base64}` } },
        { type: 'text', text: params.prompt },
      ]
    : params.prompt;

  const base: Record<string, unknown> = {
    model: cfg.model,
    temperature: params.temperature ?? 0.4,
    max_tokens: params.maxTokens ?? Number(env('LLM_MAX_TOKENS') || 2048),
  };
  const effort = env('LLM_REASONING_EFFORT'); // gpt-oss: low | medium | high
  if (effort && !useVision) base.reasoning_effort = effort;

  const structured = {
    ...base,
    messages: [{ role: 'system', content: params.system }, { role: 'user', content: userContent }] as ChatMessage[],
    response_format: { type: 'json_schema', json_schema: { name: params.schemaName, schema: params.schema, strict: true } },
  };

  let res = await post(cfg, structured);
  if (res.status === 400 || res.status === 422) {
    // Server without json_schema support: describe the schema in the prompt instead.
    const system = `${params.system}\n\nRespond with ONLY a JSON object (no markdown, no commentary) that matches this JSON Schema:\n${JSON.stringify(params.schema)}`;
    res = await post(cfg, {
      ...base,
      messages: [{ role: 'system', content: system }, { role: 'user', content: userContent }] as ChatMessage[],
    });
  }
  if (!res.ok) {
    const detail = (await res.text()).slice(0, 300);
    throw new Error(`AI model request failed (${res.status}): ${detail}`);
  }

  const data = (await res.json()) as { choices?: Array<{ message?: { content?: string | null } }> };
  const content = data.choices?.[0]?.message?.content?.trim();
  if (!content) throw new Error('The AI model returned an empty response.');
  return extractJson(content);
}
