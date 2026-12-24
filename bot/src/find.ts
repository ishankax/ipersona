/** Search v2 (2026-11-18): every match like WhatsApp search, by meaning, and the conversation
 *  around any result. Used by the app (/app/api/v2/find, /meaning, /around) and by /ask's tools. */
import type { Env } from "./env.ts";
import { db, now } from "./env.ts";
import { ftsQuery } from "./lib/singlish.ts";
import { embed } from "./memory.ts";

export type Who = "her" | "me" | "any";
export interface Found { id: number; ts: number; role: string; text: string; chat_id: string; via: string }
export interface FindResult { total: number; first_ts: number; last_ts: number; results: Found[]; next: { ts: number; id: number } | null }

const FAR_FUTURE = 4_102_444_800;   // 2100-01-01

function roleOf(who: Who | undefined): string {
  return who === "her" ? "assistant" : who === "me" ? "user" : "";
}

// CROSS JOIN forces SQLite to read the full-text index FIRST. With a plain JOIN plus the date
// filter it chose to walk all of a person's messages (100k) and probe the index for each —
// 40 s and a timeout on 2026-11-18. tests/test_bot_query_plans.py checks the order.

/** Every message containing all the words (any spelling, Sinhala or English letters), newest first. */
export async function findWords(env: Env, o: { persona: string; q: string; who?: Who; from?: number; to?: number; before?: { ts: number; id: number } | null; limit?: number; withCount?: boolean }): Promise<FindResult> {
  const match = ftsQuery(o.q);
  if (!match) return { total: 0, first_ts: 0, last_ts: 0, results: [], next: null };
  const role = roleOf(o.who);
  const from = o.from ?? 0, to = o.to ?? FAR_FUTURE;
  const limit = Math.min(200, Math.max(1, o.limit ?? 50));
  const bts = o.before?.ts ?? FAR_FUTURE, bid = o.before?.id ?? 2_147_483_647;
  let total = 0, first = 0, last = 0;
  try {
    if (o.withCount !== false) {
      const c = await db(env).prepare(
        "SELECT COUNT(*) AS n, MIN(m.ts) AS first_ts, MAX(m.ts) AS last_ts FROM messages_fts CROSS JOIN messages m ON m.id = messages_fts.rowid WHERE messages_fts MATCH ? AND m.persona = ? AND (? = '' OR m.role = ?) AND m.ts >= ? AND m.ts < ?",
      ).bind(match, o.persona, role, role, from, to).first<{ n: number; first_ts: number; last_ts: number }>();
      total = c?.n ?? 0; first = c?.first_ts ?? 0; last = c?.last_ts ?? 0;
    }
    const rows = await db(env).prepare(
      "SELECT m.id, m.ts, m.role, m.text, m.chat_id, m.channel FROM messages_fts CROSS JOIN messages m ON m.id = messages_fts.rowid WHERE messages_fts MATCH ? AND m.persona = ? AND (? = '' OR m.role = ?) AND m.ts >= ? AND m.ts < ? AND (m.ts < ? OR (m.ts = ? AND m.id < ?)) ORDER BY m.ts DESC, m.id DESC LIMIT ?",
    ).bind(match, o.persona, role, role, from, to, bts, bts, bid, limit).all<any>();
    const results: Found[] = rows.results.map((r) => ({ id: r.id, ts: r.ts, role: r.role, text: r.text, chat_id: r.chat_id, via: r.channel }));
    const tail = results[results.length - 1];
    return { total, first_ts: first, last_ts: last, results, next: results.length === limit && tail ? { ts: tail.ts, id: tail.id } : null };
  } catch {
    return { total: 0, first_ts: 0, last_ts: 0, results: [], next: null };   // a malformed MATCH never breaks the app
  }
}

/** Matches per year (and the busiest months) for counts and timelines. */
export async function countByYear(env: Env, persona: string, q: string, who?: Who): Promise<{ year: string; n: number }[]> {
  const match = ftsQuery(q);
  if (!match) return [];
  const role = roleOf(who);
  try {
    const r = await db(env).prepare(
      "SELECT strftime('%Y', m.ts, 'unixepoch') AS year, COUNT(*) AS n FROM messages_fts CROSS JOIN messages m ON m.id = messages_fts.rowid WHERE messages_fts MATCH ? AND m.persona = ? AND (? = '' OR m.role = ?) GROUP BY year ORDER BY year",
    ).bind(match, persona, role, role).all<{ year: string; n: number }>();
    return r.results;
  } catch { return []; }
}

export interface Chunk { id: number; ts: number; end_ts: number; chat_id: string; text: string; score: number }

/** Conversation pieces closest in meaning (CHUNKS index), best first. */
export async function findMeaning(env: Env, o: { persona: string; q: string; from?: number; to?: number; limit?: number }): Promise<Chunk[]> {
  if (!env.CHUNKS) return [];
  const [v] = await embed(env, [o.q]);
  if (!v) return [];
  const filter: Record<string, unknown> = { persona: o.persona };
  if (o.from || o.to) filter.ts = { ...(o.from ? { $gte: o.from } : {}), ...(o.to ? { $lt: o.to } : {}) };
  const res: any = await env.CHUNKS.query(v, { topK: Math.min(50, o.limit ?? 30), filter, returnMetadata: "none" } as any);
  const matches: { id: string; score: number }[] = res?.matches ?? [];
  const ids = matches.map((m) => Number(String(m.id).replace(/^c:/, ""))).filter((n) => Number.isFinite(n));
  if (!ids.length) return [];
  const rows = await db(env).prepare(`SELECT id, start_ts, end_ts, chat_id, text FROM chunks WHERE id IN (${ids.map(() => "?").join(",")})`).bind(...ids)
    .all<{ id: number; start_ts: number; end_ts: number; chat_id: string; text: string }>();
  const byId = new Map(rows.results.map((r) => [r.id, r]));
  return matches.map((m) => {
    const r = byId.get(Number(String(m.id).replace(/^c:/, "")));
    return r ? { id: r.id, ts: r.start_ts, end_ts: r.end_ts, chat_id: r.chat_id, text: r.text, score: m.score } : null;
  }).filter((x): x is Chunk => !!x);
}

/** Messages around one message (or around a time in a chat), with paging older/newer. */
export async function around(env: Env, o: { persona: string; id?: number; chat_id?: string; ts?: number; older?: number; newer?: number }): Promise<{ anchor: number; messages: Found[] }> {
  let anchor = o.id ?? 0, chat = o.chat_id ?? "", ts = o.ts ?? 0;
  if (anchor) {
    const a = await db(env).prepare("SELECT chat_id, ts FROM messages WHERE id = ? AND persona = ?").bind(anchor, o.persona).first<{ chat_id: string; ts: number }>();
    if (!a) return { anchor: 0, messages: [] };
    chat = a.chat_id; ts = a.ts;
  } else {
    const a = await db(env).prepare("SELECT id, ts FROM messages WHERE persona = ? AND chat_id = ? AND ts >= ? ORDER BY ts LIMIT 1").bind(o.persona, chat, ts).first<{ id: number; ts: number }>();
    if (!a) return { anchor: 0, messages: [] };
    anchor = a.id; ts = a.ts;
  }
  const older = Math.min(200, o.older ?? 30), newer = Math.min(200, o.newer ?? 30);
  const [b, f] = await Promise.all([
    db(env).prepare("SELECT id, ts, role, text, chat_id, channel FROM messages WHERE persona = ? AND chat_id = ? AND (ts < ? OR (ts = ? AND id <= ?)) ORDER BY ts DESC, id DESC LIMIT ?")
      .bind(o.persona, chat, ts, ts, anchor, older + 1).all<any>(),
    db(env).prepare("SELECT id, ts, role, text, chat_id, channel FROM messages WHERE persona = ? AND chat_id = ? AND (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts, id LIMIT ?")
      .bind(o.persona, chat, ts, ts, anchor, newer).all<any>(),
  ]);
  const msgs = [...b.results.reverse(), ...f.results].map((r) => ({ id: r.id, ts: r.ts, role: r.role, text: r.text, chat_id: r.chat_id, via: r.channel }));
  return { anchor, messages: msgs };
}

/** Embeds the next chunks (meaning search). Three store round trips per call + ≤ 20 texts per AI call. */
export async function embedChunks(env: Env, limit = 200): Promise<number> {
  if (!env.CHUNKS) return 0;
  const store = db(env);
  const rows = await store.prepare("SELECT id, persona, start_ts, text FROM chunks WHERE embedded_ts IS NULL ORDER BY id LIMIT ?").bind(limit)
    .all<{ id: number; persona: string; start_ts: number; text: string }>();
  if (!rows.results.length) return 0;
  const vecs = await embed(env, rows.results.map((r) => r.text));
  const items = rows.results.map((r, i) => ({ r, v: vecs[i] })).filter((x) => Array.isArray(x.v) && x.v.length);
  if (items.length) await env.CHUNKS.upsert(items.map((x) => ({ id: `c:${x.r.id}`, values: x.v, metadata: { persona: x.r.persona, ts: x.r.start_ts } })) as any);
  const t = now();
  await store.batch(rows.results.map((r) => store.prepare("UPDATE chunks SET embedded_ts = ? WHERE id = ?").bind(t, r.id)));
  return rows.results.length;
}
