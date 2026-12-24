import { TursoDb, type Db } from "./lib/turso.ts";

export interface Env {
  DB: D1Database;
  VECTORS: VectorizeIndex;
  CHUNKS?: VectorizeIndex;          // meaning search over conversation chunks (find.ts)
  MEDIA: R2Bucket;
  AI: Ai;
  CHAT: DurableObjectNamespace;
  // vars
  ALLOWED_USER_IDS: string;
  DEFAULT_PERSONA: string;
  PERSONAS: string;
  INFER_URL: string;
  INFER_MODEL: string;
  PERSONA_MODELS: string;
  TURSO_URL: string;
  ASK_URL: string;                  // /ask hosted model API (OpenAI-compatible), default OpenRouter
  ASK_MODEL: string;                // /ask hosted model id
  ASK_FALLBACK_MODEL: string;       // /ask hosted model used when ASK_MODEL refuses or fails ("" = none)
  ASK_GPU_MODEL: string;            // /ask on the own GPU first: model name served at INFER_URL (empty = skip)
  ASK_PRIVATE: string;
  GPU_HOURLY: string;
  BIO_MODEL: string;                // model that writes the Sinhala biographies (default x-ai/grok-4.3)               // shown in the app's cost screen (USD per GPU hour)              // "0" lets OpenRouter use providers that collect data                // set → the chat store is Turso instead of D1 (secret TURSO_AUTH_TOKEN)
  ACCESS_AUD: string;
  ACCESS_TEAM: string;
  OWNER_NAME: string;
  OWNER_RELATION: string;
  MEMORY_MAX: string;
  HISTORY_TURNS: string;
  // secrets
  BOT_TOKEN: string;
  WEBHOOK_SECRET: string;
  INFER_API_KEY: string;
  ADMIN_TOKEN: string;
  TURSO_AUTH_TOKEN: string;
  ASK_API_KEY: string;
}

/** The chat store: Turso when TURSO_URL + TURSO_AUTH_TOKEN are set, else the D1 binding.
 *  Same SQL either way — Turso is SQLite with FTS5 and triggers, like D1. */
export function db(env: Env): Db {
  if (env.TURSO_URL && env.TURSO_AUTH_TOKEN) return new TursoDb(env.TURSO_URL, env.TURSO_AUTH_TOKEN);
  return env.DB as unknown as Db;
}

export function storeName(env: Env): string {
  return env.TURSO_URL && env.TURSO_AUTH_TOKEN ? "turso" : "d1";
}

export function personas(env: Env): string[] {
  return (env.PERSONAS || env.DEFAULT_PERSONA || "").split(",").map((s) => s.trim()).filter(Boolean);
}

/** Whether a persona has its own trained model. When PERSONA_MODELS is empty every persona
 *  uses INFER_MODEL (single-persona setups); once it lists anyone, only the listed ones chat —
 *  the others have memory and search but would otherwise answer with someone else's model. */
export function hasModel(env: Env, persona: string): boolean {
  const map = (env.PERSONA_MODELS || "").trim();
  if (!map) return true;
  const id = (persona || "").trim().toLowerCase();
  return map.split(",").some((item) => item.split("=")[0].trim().toLowerCase() === id);
}

export interface InferTarget { url: string; apiKey: string; model: string }

/** Which endpoint and model serve a persona.
 *  PERSONA_MODELS = "asha=you/ipersona-asha, chathu_s=you/ipersona-chathu@https://other.endpoint/v1"
 *  — a model name per persona, with its own endpoint after '@' when it is not on INFER_URL.
 *  Personas missing from the map use INFER_URL / INFER_MODEL. A secret INFER_API_KEY_<PERSONA>
 *  (upper-case; anything that is not a letter or digit becomes '_') overrides INFER_API_KEY. */
export function inferTarget(env: Env, persona: string): InferTarget {
  const id = (persona || "").trim().toLowerCase();
  const keyVar = "INFER_API_KEY_" + id.toUpperCase().replace(/[^A-Z0-9]/g, "_");
  const ownKey = (env as unknown as Record<string, string | undefined>)[keyVar];
  const target: InferTarget = { url: env.INFER_URL || "", apiKey: ownKey || env.INFER_API_KEY || "", model: env.INFER_MODEL || "ipersona" };
  for (const item of (env.PERSONA_MODELS || "").split(",")) {
    const eq = item.indexOf("=");
    if (eq < 0 || item.slice(0, eq).trim().toLowerCase() !== id) continue;
    const spec = item.slice(eq + 1).trim();
    const at = spec.indexOf("@");
    const model = (at < 0 ? spec : spec.slice(0, at)).trim();
    const url = at < 0 ? "" : spec.slice(at + 1).trim();
    if (model) target.model = model;
    if (url) target.url = url;
    break;
  }
  return target;
}

export function allowedUsers(env: Env): Set<number> {
  return new Set((env.ALLOWED_USER_IDS || "").split(",").map((s) => parseInt(s.trim(), 10)).filter((n) => !isNaN(n)));
}

export function intVar(v: string | undefined, dflt: number): number {
  const n = parseInt(v ?? "", 10);
  return isNaN(n) ? dflt : n;
}

export const now = () => Math.floor(Date.now() / 1000);
