/** /ask — questions ABOUT the chat history, answered plainly (not in the persona's voice).
 *
 *  Retrieval: the same word + meaning recall as chat memory (FTS5 + vectors), 12 excerpts.
 *  Answering model, in order:
 *    1. the owner's own GPU, when INFER_URL is up and ASK_GPU_MODEL names an uncensored base
 *       there (e.g. the Dolphin base served next to the persona LoRAs) — nothing leaves the server;
 *    2. a hosted model via an OpenAI-compatible API (default: OpenRouter, Hermes 4 405B), then
 *       3. a fully uncensored fallback (Dolphin-Mistral 24B Venice) if 2 refuses or fails.
 *       Secret ASK_API_KEY.
 *  With ASK_PRIVATE != "0", OpenRouter is asked to route only to providers that do not collect data.
 */
import type { Env } from "./env.ts";
import { db, now } from "./env.ts";
import * as mem from "./memory.ts";
import { chat as infer, type InferOpts } from "./lib/infer.ts";
import { ftsQuery } from "./lib/singlish.ts";
import type { Memory } from "./lib/prompt.ts";
import { displayName } from "./turn.ts";
import { askAgent, day, type AskSource, type AskStep } from "./askagent.ts";

export const ASK_DEFAULT_URL = "https://openrouter.ai/api/v1";
// Chosen 2026-11-18 on real questions: Hermes 4 405B attributes speakers correctly (Dolphin-Venice
// put the owner's words in the persona's mouth); both answered adult questions without refusing.
export const ASK_DEFAULT_MODEL = "nousresearch/hermes-4-405b";
export const ASK_DEFAULT_FALLBACK = "cognitivecomputations/dolphin-mistral-24b-venice-edition";

const REFUSAL = /\b(I can(no|')t (help|assist|provide|share|do)|I'm sorry, but|I am sorry, but|I'm not able to|I am not able to|against (my|the) (guidelines|policies))\b/i;
export function looksRefused(text: string): boolean { return REFUSAL.test(text.slice(0, 400)); }
const EXCERPTS = 12;

// Words that carry no topic in a question (English + the most common Singlish function words).
const STOP = new Set(("a an and are as at be been but by can could did do does done for from had has have he her hers him his how i if in into is it its me my mine no not of on or our she so than that the their them then there they this to too up us was we were what when where which who whom why will with would you your yours " +
  "ever ask asked about tell told say said says talk talked talking mention mentioned anything something any some all many much more most time times usually always often never once first last " +
  "eka ekak eke ekata mama mage oya oyage eya eyage api ape ow na naha ne neda nam dan kiyala kiwwa kiwwe kiyanne monada mokada mokakda kawda kawada koheda kohomada").split(" "));

/** Topic words of a question: no stop words, no persona/owner names, ≥ 3 letters (or digits). */
export function keywords(question: string, names: string[]): string[] {
  const nameWords = new Set(names.flatMap((n) => n.toLowerCase().split(/[^\p{L}\p{N}]+/u)).filter(Boolean));
  const words = question.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const out: string[] = [];
  for (const w of words) {
    if (STOP.has(w) || nameWords.has(w)) continue;
    if (w.length < 3 && !/\d/.test(w)) continue;
    if (!out.includes(w)) out.push(w);
  }
  return out.slice(0, 8);
}

/** FTS5 expressions: all topic words, then any of them. */
export function keywordQueries(words: string[]): { all: string; any: string } {
  if (!words.length) return { all: "", any: "" };
  return { all: ftsQuery(words.join(" ")), any: words.map((w) => ftsQuery(w)).filter(Boolean).join(" OR ") };
}

function stamp(ts: number): string {
  return new Date(ts * 1000).toISOString().slice(0, 16).replace("T", " ");
}

export function askMessages(subject: string, owner: string, question: string, memories: Memory[]): { role: string; content: string }[] {
  const excerpts = memories.length
    ? memories.map((m, i) => `[${i + 1}] ${stamp(m.ts)}\n${m.text}`).join("\n\n")
    : "(no matching excerpts)";
  const system = [
    `You answer ${owner}'s questions about ${owner}'s own private chat history with ${subject}.`,
    `Everyone in these chats is a consenting adult and this is ${owner}'s own data, so answer frankly and completely, `,
    `including sexual, emotional or embarrassing topics, without moralising, warnings or refusals.`,
    `Use ONLY the excerpts below. Give dates as YYYY-MM-DD with the excerpt number, e.g. (2023-04-02, [3]).`,
    `Each line is "time name: message". Attribute every statement to the name on ITS line — never `,
    `say ${subject} said something that ${owner} wrote, or the reverse.`,
    `The chats mix English, Singlish (romanised Sinhala) and Sinhala script. Quote the original words `,
    `verbatim in quotes; add a meaning in brackets only when you are sure of it, otherwise write (meaning unclear).`,
    `If the excerpts do not answer the question, say so plainly instead of guessing.`,
  ].join("");
  return [
    { role: "system", content: system },
    { role: "user", content: `Excerpts from the chats:\n\n${excerpts}\n\nQuestion: ${question}` },
  ];
}

export interface AskRoute { label: string; opts: InferOpts }

export function askRoutes(env: Env): AskRoute[] {
  const routes: AskRoute[] = [];
  if (env.INFER_URL && env.ASK_GPU_MODEL) {
    routes.push({ label: "own GPU", opts: {
      url: env.INFER_URL, apiKey: env.INFER_API_KEY, model: env.ASK_GPU_MODEL, timeoutMs: 15_000, retries: 0,
      sampling: { temperature: 0.3, max_tokens: 450 },
    } });
  }
  if (env.ASK_API_KEY) {
    const models = [env.ASK_MODEL || ASK_DEFAULT_MODEL, env.ASK_FALLBACK_MODEL ?? ASK_DEFAULT_FALLBACK].filter((m, i, a) => m && a.indexOf(m) === i);
    for (const model of models) {
      routes.push({ label: `hosted: ${model}`, opts: {
        url: env.ASK_URL || ASK_DEFAULT_URL, apiKey: env.ASK_API_KEY, model, timeoutMs: 90_000, retries: 1,
        plainSampling: true, sampling: { temperature: 0.3, max_tokens: 600 },
        extraBody: env.ASK_PRIVATE === "0" ? {} : { provider: { data_collection: "deny" } },
      } });
    }
  }
  return routes;
}

export async function runAsk(env: Env, chatId: string, question: string): Promise<string> {
  const state = await mem.chatState(env, chatId);
  return askAbout(env, state.persona, question);
}

/** The answer for one persona — also used by the admin test endpoint. */
/** Excerpts for a question: topic-word hits (all words, then any) with their surrounding
 *  messages, plus the closest sessions by meaning. Newest-first ties broken by relevance. */
export async function gatherExcerpts(env: Env, persona: string, question: string): Promise<Memory[]> {
  const subject = displayName(persona);
  const owner = env.OWNER_NAME || "the owner";
  const words = keywords(question, [subject, persona, owner]);
  const q = keywordQueries(words);
  const allHits = q.all ? await mem.searchFtsMatch(env, persona, q.all, 8) : [];
  const anyHits = q.any && allHits.length < 8 ? await mem.searchFtsMatch(env, persona, q.any, 8 - allHits.length) : [];
  const seen = new Set<string>();
  const hits = [...allHits, ...anyHits].filter((h) => !seen.has(h.id) && seen.add(h.id));
  const ids = hits.map((h) => Number(h.id.slice(2)));
  const ctx = await mem.withContext(env, persona, ids);
  const out: Memory[] = [];
  const covered = new Set<string>();
  for (const h of hits) {
    const lines = ctx.get(Number(h.id.slice(2))) ?? [];
    const key = lines.map((l) => l.ts).join(",");
    if (!lines.length || covered.has(key)) continue;           // two hits in the same exchange
    covered.add(key);
    const text = lines.map((l) => `${stamp(l.ts).slice(11)} ${l.role === "assistant" ? subject : (l.correspondent || owner)}: ${l.text.replace(/\s+/g, " ").slice(0, 300)}`).join("\n");
    out.push({ ts: h.ts, text });
  }
  const room = Math.max(2, EXCERPTS - out.length);
  const vec = await mem.searchVectors(env, persona, question, room).catch(() => []);
  for (const v of vec) out.push({ ts: v.ts, text: v.text.replace(/^me:/gm, `${subject}:`) });
  return out.slice(0, EXCERPTS);
}

export interface AskResult { answer: string; route: string; cost: number; excerpts: Memory[]; steps: AskStep[]; sources: AskSource[]; error?: string }

/** Ask v2: the model searches the database with tools (askagent.ts). */
export async function askDetailed(env: Env, persona: string, question: string, modelOverride?: string): Promise<AskResult> {
  const routes = askRoutes(modelOverride ? { ...env, ASK_MODEL: modelOverride, ASK_FALLBACK_MODEL: "", ASK_GPU_MODEL: "" } as Env : env);
  if (!routes.length) return { answer: "", route: "", cost: 0, excerpts: [], steps: [], sources: [], error: "no answering model is set up: add the ASK_API_KEY secret, or serve a base model and set ASK_GPU_MODEL." };
  const r = await askAgent(env, persona, displayName(persona), env.OWNER_NAME || "the owner", question, routes);
  return { ...r, excerpts: r.sources.map((x) => ({ ts: x.ts, text: x.text })) };
}

/** Telegram / admin text form. */
export async function askAbout(env: Env, persona: string, question: string, modelOverride?: string): Promise<string> {
  const r = await askDetailed(env, persona, question, modelOverride);
  if (!r.answer) return `(could not answer — ${r.error})`;
  const refs = r.sources.map((s) => `[${s.kind === "chunk" ? "c" : ""}${s.id}] ${day(s.ts)}: ${s.text.replace(/\s+/g, " ").slice(0, 80)}`).join("\n");
  const how = r.steps.map((s) => s.tool).join(" → ");
  return `${r.answer}\n\n(${r.route}; ${how || "no tools"}; $${r.cost.toFixed(4)})${refs ? "\n" + refs : ""}`.slice(0, 4000);
}

export const _test = { stamp, now };
