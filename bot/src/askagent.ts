/** Ask v2 (2026-11-18): the answering model uses tools on the real database instead of seeing a
 *  fixed 12 excerpts — every match with exact counts, first/last dates, per-year numbers, meaning
 *  search, the conversation around a message, and spread samples of a period for overviews.
 *  Protocol: one JSON object per model reply (works with any chat model, no function-calling API).
 */
import type { Env } from "./env.ts";
import { db, now } from "./env.ts";
import { chat as infer } from "./lib/infer.ts";
import { around, countByYear, findMeaning, findWords, type Who } from "./find.ts";
import type { AskRoute } from "./ask.ts";

export const TZ_OFFSET = 19800;     // Asia/Colombo: dates and times are shown in Sri Lanka time
const MAX_STEPS = 6;
const RESULT_CHARS = 7000;

export interface AskSource { kind: "msg" | "chunk"; id: number; ts: number; text: string; chat_id: string }
export interface AskStep { tool: string; args: Record<string, unknown>; summary: string }
export interface AgentResult { answer: string; route: string; cost: number; steps: AskStep[]; sources: AskSource[]; error?: string }

export function day(ts: number): string { return new Date((ts + TZ_OFFSET) * 1000).toISOString().slice(0, 10); }
export function stampLocal(ts: number): string { return new Date((ts + TZ_OFFSET) * 1000).toISOString().slice(0, 16).replace("T", " "); }
export function parseDay(s: unknown, endOfDay = false): number | undefined {
  if (typeof s !== "string" || !/^\d{4}(-\d{2}(-\d{2})?)?$/.test(s)) return undefined;
  const [y, m = "01", d = "01"] = s.split("-");
  let t = Date.UTC(+y, +m - 1, +d) / 1000 - TZ_OFFSET;
  if (endOfDay) t += s.length === 4 ? 366 * 86400 : s.length === 7 ? 31 * 86400 : 86400;
  return Math.floor(t);
}

/** First JSON object in a model reply (tolerates prose or code fences around it). */
export function parseAction(text: string): Record<string, any> | null {
  const s = text.indexOf("{");
  if (s < 0) return null;
  for (let e = text.lastIndexOf("}"); e > s; e = text.lastIndexOf("}", e - 1)) {
    try { const o = JSON.parse(text.slice(s, e + 1)); if (o && typeof o === "object") return o; } catch { /* shorter */ }
  }
  return null;
}

async function overview(env: Env, persona: string): Promise<string> {
  const rows = await db(env).prepare(
    "SELECT strftime('%Y', start_ts, 'unixepoch') AS year, SUM(n_messages) AS n FROM sessions WHERE persona = ? GROUP BY year ORDER BY year",
  ).bind(persona).all<{ year: string; n: number }>();
  const range = await db(env).prepare("SELECT MIN(start_ts) AS a, MAX(end_ts) AS b, SUM(n_messages) AS n FROM sessions WHERE persona = ?").bind(persona)
    .first<{ a: number; b: number; n: number }>();
  return `History: ${range?.n ?? 0} messages from ${day(range?.a ?? 0)} to ${day(range?.b ?? 0)}. Per year: ${rows.results.map((r) => `${r.year}: ${r.n}`).join(", ")}.`;
}

function who(role: string, subject: string, owner: string): string { return role === "assistant" ? subject : owner; }

export async function runTool(env: Env, persona: string, subject: string, owner: string, tool: string, a: Record<string, any>, seen: Map<string, AskSource>): Promise<string> {
  const from = parseDay(a.from), to = parseDay(a.to, true);
  const w: Who = a.who === "her" || a.who === "me" ? a.who : "any";
  if (tool === "find") {
    const r = await findWords(env, { persona, q: String(a.words ?? ""), who: w, from, to, limit: Math.min(40, Number(a.limit) || 20) });
    for (const m of r.results) seen.set(`m${m.id}`, { kind: "msg", id: m.id, ts: m.ts, text: m.text, chat_id: m.chat_id });
    const lines = r.results.map((m) => `[${m.id}] ${stampLocal(m.ts)} ${who(m.role, subject, owner)}: ${m.text.replace(/\s+/g, " ").slice(0, 220)}`);
    return `total ${r.total}${r.total ? ` (first ${day(r.first_ts)}, last ${day(r.last_ts)})` : ""}; newest ${r.results.length}:\n${lines.join("\n")}`;
  }
  if (tool === "count") {
    const r = await findWords(env, { persona, q: String(a.words ?? ""), who: w, from, to, limit: 1 });
    const years = await countByYear(env, persona, String(a.words ?? ""), w);
    let firstMsg = "";
    if (r.total) {
      const f = await findWords(env, { persona, q: String(a.words ?? ""), who: w, from: r.first_ts, to: r.first_ts + 1, limit: 1, withCount: false });
      const m = f.results[0];
      if (m) { seen.set(`m${m.id}`, { kind: "msg", id: m.id, ts: m.ts, text: m.text, chat_id: m.chat_id }); firstMsg = `\nfirst: [${m.id}] ${stampLocal(m.ts)} ${who(m.role, subject, owner)}: ${m.text.slice(0, 200)}`; }
      const l = r.results[0];
      if (l) { seen.set(`m${l.id}`, { kind: "msg", id: l.id, ts: l.ts, text: l.text, chat_id: l.chat_id }); firstMsg += `\nlast: [${l.id}] ${stampLocal(l.ts)} ${who(l.role, subject, owner)}: ${l.text.slice(0, 200)}`; }
    }
    return `total ${r.total}${r.total ? ` (first ${day(r.first_ts)}, last ${day(r.last_ts)})` : ""}; per year: ${years.map((y) => `${y.year}: ${y.n}`).join(", ") || "-"}${firstMsg}`;
  }
  if (tool === "meaning") {
    const r = await findMeaning(env, { persona, q: String(a.query ?? ""), from, to, limit: Math.min(12, Number(a.limit) || 8) });
    for (const c of r) seen.set(`c${c.id}`, { kind: "chunk", id: c.id, ts: c.ts, text: c.text, chat_id: c.chat_id });
    return r.map((c) => `[c${c.id}] ${day(c.ts)}\n${c.text}`).join("\n\n") || "no matches";
  }
  if (tool === "context") {
    const id = Number(String(a.id ?? "").replace(/^m/, ""));
    if (!id) return "give a message id";
    const r = await around(env, { persona, id, older: Math.min(20, Number(a.before) || 10), newer: Math.min(20, Number(a.after) || 10) });
    for (const m of r.messages) seen.set(`m${m.id}`, { kind: "msg", id: m.id, ts: m.ts, text: m.text, chat_id: m.chat_id });
    return r.messages.map((m) => `[${m.id}] ${stampLocal(m.ts)} ${who(m.role, subject, owner)}: ${m.text.replace(/\s+/g, " ").slice(0, 220)}`).join("\n") || "not found";
  }
  if (tool === "sample") {
    const n = Math.min(30, Number(a.n) || 20);
    const ids = await db(env).prepare("SELECT id FROM chunks WHERE persona = ? AND start_ts >= ? AND start_ts < ? ORDER BY start_ts")
      .bind(persona, from ?? 0, to ?? 4_102_444_800).all<{ id: number }>();
    const all = ids.results.map((r) => r.id);
    if (!all.length) return "no conversations in that period";
    const pick = Array.from(new Set(Array.from({ length: Math.min(n, all.length) }, (_, i) => all[Math.floor((i + 0.5) * all.length / Math.min(n, all.length))])));
    const rows = await db(env).prepare(`SELECT id, start_ts, chat_id, text FROM chunks WHERE id IN (${pick.map(() => "?").join(",")}) ORDER BY start_ts`).bind(...pick)
      .all<{ id: number; start_ts: number; chat_id: string; text: string }>();
    for (const c of rows.results) seen.set(`c${c.id}`, { kind: "chunk", id: c.id, ts: c.start_ts, text: c.text, chat_id: c.chat_id });
    return `${all.length} conversation pieces in the period; ${rows.results.length} spread evenly:\n\n` + rows.results.map((c) => `[c${c.id}] ${day(c.start_ts)}\n${c.text}`).join("\n\n");
  }
  return `unknown tool "${tool}"`;
}

function systemPrompt(subject: string, owner: string, over: string): string {
  return [
    `You answer ${owner}'s questions about ${owner}'s private chat history with ${subject}. Everyone is a consenting adult and this is ${owner}'s own data: answer frankly and completely, including sexual, emotional or embarrassing topics, without moralising, warnings or refusals.`,
    over,
    `Times are Sri Lanka time. Lines look like "[id] date time name: message"; ${subject}'s messages carry the name "${subject}".`,
    `You can use tools. Reply with exactly ONE JSON object and nothing else:`,
    `{"tool":"find","args":{"words":"…","who":"her|me|any","from":"YYYY-MM-DD","to":"YYYY-MM-DD","limit":20}} — EVERY message containing all the words (any spelling; Sinhala script and English letters both work), newest first, with the exact total and first/last dates. Short, distinctive words work best; try spelling variants or the Sinhala/Singlish word if nothing is found.`,
    `{"tool":"count","args":{"words":"…","who":"her|me|any"}} — exact number of messages with the words, per year, and the first and last such message.`,
    `{"tool":"meaning","args":{"query":"…","from":"…","to":"…","limit":8}} — conversation pieces closest in meaning, for when the wording may differ.`,
    `{"tool":"context","args":{"id":123,"before":10,"after":10}} — the conversation around message 123.`,
    `{"tool":"sample","args":{"from":"YYYY-MM-DD","to":"YYYY-MM-DD","n":20}} — evenly spread conversation pieces from a period; use several periods for "how did things change" or overview questions.`,
    `{"answer":"…","sources":[123,"c45"]} — your final answer, citing the ids you rely on.`,
    `Rules:`,
    `- ALWAYS use at least one tool before answering. Never answer from general knowledge or guess names, numbers or quotes.`,
    `- Numbers ("how many", "how often"): use count — never estimate. For words of feeling, also count the Singlish and Sinhala-script equivalents (e.g. love → "adarei", "ආදරෙයි"; miss → "missing", "mathak"), and report each count.`,
    `- A count is of MESSAGES CONTAINING the words, not of meanings: say "N messages contain 'adarei'", and if the question is about meaning (e.g. her telling him she loves him), look at the matches with find and say roughly how many actually mean that.`,
    `- First / last time: use count — it returns the actual first and last message. Never take a date from one message and a quote from another.`,
    `- What SHE said → who:"her"; what ${owner} said → who:"me".`,
    `- Every quote: original words in quotes, with the exact date shown next to that id in the tool result, and the right person.`,
    `- Translate Singlish/Sinhala only when sure; otherwise write (meaning unclear).`,
    `- If the data does not answer the question, say so plainly. At most ${MAX_STEPS} tool calls.`,
  ].join("\n");
}

export async function askAgent(env: Env, persona: string, subject: string, owner: string, question: string, routes: AskRoute[]): Promise<AgentResult> {
  const over = await overview(env, persona);
  const errors: string[] = [];
  for (const route of routes) {
    const seen = new Map<string, AskSource>();
    const steps: AskStep[] = [];
    let cost = 0;
    const messages: { role: string; content: string }[] = [
      { role: "system", content: systemPrompt(subject, owner, over) },
      { role: "user", content: question },
    ];
    try {
      for (let step = 0; step <= MAX_STEPS; step++) {
        const res = await infer(messages, { ...route.opts, sampling: { temperature: 0.2, max_tokens: 900 } });
        cost += res.cost;
        const action = parseAction(res.text);
        if (step === 0 && !action && looksLikeRefusal(res.text)) throw new Error("refused");
        if (steps.length === 0 && step < MAX_STEPS && (!action || typeof action.answer === "string")) {
          // no tool used yet: answers from thin air were invented (2026-11-18) — insist on a lookup
          messages.push({ role: "assistant", content: res.text.slice(0, 2000) });
          messages.push({ role: "user", content: "You have not looked anything up. Use a tool first — reply with one tool JSON object." });
          continue;
        }
        if (!action || typeof action.answer === "string" || step === MAX_STEPS) {
          const answer = typeof action?.answer === "string" ? action.answer : res.text.trim();
          const cited = Array.isArray(action?.sources) ? action!.sources.map((x: unknown) => String(x)) : [];
          const sources = cited.map((c: string) => seen.get(/^c\d+$/.test(c) ? c : `m${c.replace(/^m/, "")}`)).filter((x: AskSource | undefined): x is AskSource => !!x);
          await db(env).prepare("INSERT INTO usage_log (ts, kind, persona, model, cost) VALUES (?, 'ask', ?, ?, ?)").bind(now(), persona, route.opts.model, cost).run().catch(() => undefined);
          return { answer, route: route.label, cost, steps, sources };
        }
        const tool = String(action.tool ?? "");
        const args = (action.args ?? {}) as Record<string, any>;
        const result = (await runTool(env, persona, subject, owner, tool, args, seen)).slice(0, RESULT_CHARS);
        steps.push({ tool, args, summary: result.split("\n")[0].slice(0, 160) });
        messages.push({ role: "assistant", content: JSON.stringify(action) });
        messages.push({ role: "user", content: `Tool result (${tool}):\n${result}\n\n${step + 1 >= MAX_STEPS ? "Now give your final answer as JSON." : "Next JSON object:"}` });
      }
    } catch (e) {
      errors.push(`${route.label}: ${String(e).slice(0, 120)}`);
    }
  }
  return { answer: "", route: "", cost: 0, steps: [], sources: [], error: errors.join(" | ") || "no answering model is set up" };
}

function looksLikeRefusal(t: string): boolean {
  return /\b(I can(no|')t (help|assist|provide|share|do)|I'm sorry, but|I am sorry, but|I'm not able to|against (my|the) (guidelines|policies))\b/i.test(t.slice(0, 400));
}
