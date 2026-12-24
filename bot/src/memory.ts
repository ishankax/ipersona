/** Memory: D1 tables, FTS, session vectors in Vectorize (bge-m3 via Workers AI), facts, summaries. */
import type { Env } from "./env.ts";
import { db, now, storeName } from "./env.ts";
import { ftsQuery, keyText, skeletonText } from "./lib/singlish.ts";
import { dedupe, rrf, type Hit } from "./lib/rrf.ts";
import type { Memory, Turn } from "./lib/prompt.ts";

export const SESSION_GAP = 30 * 60;
export const EMBED_MODEL = "@cf/baai/bge-m3";
const SNIPPET = 320;

export interface StoredMessage {
  id: number; persona: string; ts: number; role: string; source: string; channel: string;
  chat_id: string; correspondent: string; session_id: number | null; text: string; media_ref: string;
}

// ---- sessions ---------------------------------------------------------------

async function currentSession(env: Env, persona: string, chatId: string, correspondent: string, channel: string, ts: number): Promise<number> {
  const last = await db(env).prepare(
    "SELECT id, end_ts FROM sessions WHERE persona = ? AND correspondent = ? AND channel = ? ORDER BY end_ts DESC LIMIT 1",
  ).bind(persona, correspondent, channel).first<{ id: number; end_ts: number }>();
  if (last && ts - last.end_ts <= SESSION_GAP) return last.id;
  const r = await db(env).prepare(
    "INSERT INTO sessions (persona, correspondent, channel, start_ts, end_ts, n_messages) VALUES (?, ?, ?, ?, ?, 0)",
  ).bind(persona, correspondent, channel, ts, ts).run();
  return Number(r.meta.last_row_id);
}

export async function storeMessage(env: Env, m: Omit<StoredMessage, "id" | "session_id">): Promise<number> {
  const sid = await currentSession(env, m.persona, m.chat_id, m.correspondent, m.channel, m.ts);
  const r = await db(env).prepare(
    "INSERT INTO messages (persona, ts, role, source, channel, chat_id, correspondent, session_id, text, key, skeleton, media_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
  ).bind(m.persona, m.ts, m.role, m.source, m.channel, m.chat_id, m.correspondent, sid, m.text, keyText(m.text), skeletonText(m.text), m.media_ref).run();
  await db(env).prepare("UPDATE sessions SET end_ts = MAX(end_ts, ?), n_messages = n_messages + 1, embedded_ts = NULL WHERE id = ?").bind(m.ts, sid).run();
  return Number(r.meta.last_row_id);
}

/** The last live turns with this person — from Telegram AND the app (one shared history per
 *  person, 2026-11-18). `chatId` is kept for the signature; uses ix_messages_live. */
export async function recentTurns(env: Env, persona: string, _chatId: string, limit: number): Promise<Turn[]> {
  const rows = await db(env).prepare(
    "SELECT role, text, ts FROM messages WHERE persona = ? AND source != 'history' ORDER BY ts DESC LIMIT ?",
  ).bind(persona, limit).all<{ role: string; text: string; ts: number }>();
  return rows.results.reverse().map((r) => ({ role: r.role === "assistant" ? "assistant" : "user", content: r.text, ts: r.ts }));
}

// ---- embeddings -------------------------------------------------------------

/** bge-m3 accepts at most 60,000 tokens per call; a session text is ≤ 1,500 characters
 *  (Sinhala script can be ~1 token per character), so 20 texts per call stays well under it. */
export const EMBED_CHUNK = 20;

export function wellFormed(t: string): string {
  return t.replace(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g, "\uFFFD");
}

export async function embed(env: Env, texts: string[]): Promise<number[][]> {
  if (!texts.length) return [];
  const out: number[][] = [];
  for (let i = 0; i < texts.length; i += EMBED_CHUNK) {
    // Exports sometimes contain half an emoji (an unpaired UTF-16 surrogate); Workers AI then
    // rejects the whole request ("8006 … must be valid JSON"), so replace those with U+FFFD.
    const chunk = texts.slice(i, i + EMBED_CHUNK).map(wellFormed);
    const r: any = await env.AI.run(EMBED_MODEL as any, { text: chunk } as any);
    out.push(...((r?.data ?? []) as number[][]));
  }
  return out;
}

function sessionText(rows: { role: string; text: string; correspondent: string }[]): string {
  const parts: string[] = [];
  let n = 0;
  for (const r of rows) {
    const who = r.role === "assistant" ? "me" : (r.correspondent || "them");
    const line = `${who}: ${r.text.replace(/\s+/g, " ").trim()}`;
    if (n + line.length > 1500) {
      if (!parts.length) parts.push(line.slice(0, 1500));   // one huge first message: keep its start
      break;
    }
    parts.push(line);
    n += line.length + 1;
  }
  return parts.join("\n");
}

/** Embed sessions that closed and have no (fresh) vector. Returns how many were embedded. */
export async function embedBacklog(env: Env, limit = 50): Promise<number> {
  // Three store round trips whatever the limit (sessions, their first lines, one batch of
  // updates): on Workers Free each Turso query is a subrequest and one request may make ≤ 50.
  const cutoff = now() - SESSION_GAP;
  const store = db(env);
  const sessions = await store.prepare(
    "SELECT id, persona, correspondent, channel, end_ts FROM sessions WHERE embedded_ts IS NULL AND end_ts < ? AND n_messages > 0 ORDER BY end_ts DESC LIMIT ?",
  ).bind(cutoff, limit).all<{ id: number; persona: string; correspondent: string; channel: string; end_ts: number }>();
  if (!sessions.results.length) return 0;
  const idList = sessions.results.map((s) => s.id);
  const marks = idList.map(() => "?").join(",");
  // sessionText stops at 1,500 characters, so the first 80 lines of a session are always enough.
  const lines = await store.prepare(
    `SELECT session_id, role, text, correspondent FROM (
       SELECT session_id, role, text, correspondent, ts, id,
              ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY ts, id) AS rn
       FROM messages WHERE session_id IN (${marks})
     ) WHERE rn <= 80 ORDER BY session_id, ts, id`,
  ).bind(...idList).all<{ session_id: number; role: string; text: string; correspondent: string }>();
  const bySession = new Map<number, { role: string; text: string; correspondent: string }[]>();
  for (const r of lines.results) {
    const list = bySession.get(r.session_id) ?? [];
    list.push(r);
    bySession.set(r.session_id, list);
  }
  const texts: string[] = [];
  const ids: typeof sessions.results = [];
  const empty: number[] = [];
  for (const s of sessions.results) {
    const t = sessionText(bySession.get(s.id) ?? []);
    if (!t) { empty.push(s.id); continue; }
    texts.push(t);
    ids.push(s);
  }
  // Sessions with no text at all (media only) are marked done, or they would block the queue.
  // Run the embed loop only AFTER an import has finished, or half-loaded sessions land here.
  if (empty.length) await store.batch(empty.map((id) => store.prepare("UPDATE sessions SET embedded_ts = ? WHERE id = ?").bind(now(), id)));
  if (!ids.length) return empty.length;
  const vectors = await embed(env, texts);
  const t = now();
  const done = ids.map((s, i) => ({ s, v: vectors[i], text: texts[i] })).filter((x) => Array.isArray(x.v) && x.v.length);
  if (!done.length) return 0;
  const updates = done.map((x) => store.prepare("UPDATE sessions SET summary = ?, embedded_ts = ? WHERE id = ?").bind(x.text, t, x.s.id));
  if (storeName(env) === "turso") {
    // Vectors live next to the sessions: one request writes vectors + session updates.
    const inserts = done.map((x) => store.prepare(
      "INSERT OR REPLACE INTO session_vectors (session_id, persona, ts, correspondent, channel, emb) VALUES (?, ?, ?, ?, ?, vector32(?))",
    ).bind(x.s.id, x.s.persona, x.s.end_ts, x.s.correspondent || "", x.s.channel || "", JSON.stringify(x.v)));
    await store.batch([...inserts, ...updates]);
  } else {
    await env.VECTORS.upsert(done.map((x) => ({
      id: `s:${x.s.id}`, values: x.v,
      metadata: { persona: x.s.persona, ts: x.s.end_ts, correspondent: x.s.correspondent, channel: x.s.channel },
    })) as any);
    await store.batch(updates);
  }
  return done.length;
}

// ---- retrieval --------------------------------------------------------------

export async function searchFts(env: Env, persona: string, query: string, limit: number, excludeChat?: string): Promise<Hit[]> {
  return searchFtsMatch(env, persona, ftsQuery(query), limit, excludeChat);
}

/** Same as searchFts but with a ready FTS5 MATCH expression (used by /ask's keyword search). */
export async function searchFtsMatch(env: Env, persona: string, q: string, limit: number, excludeChat?: string): Promise<Hit[]> {
  if (!q) return [];
  const sql = `SELECT m.id, m.ts, m.role, m.text, m.correspondent, m.source, bm25(messages_fts) AS rank
               FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid
               WHERE messages_fts MATCH ? AND m.persona = ? ${excludeChat ? "AND NOT (m.chat_id = ? AND m.source != 'history')" : ""}
               ORDER BY rank LIMIT ?`;
  const stmt = excludeChat ? db(env).prepare(sql).bind(q, persona, excludeChat, limit) : db(env).prepare(sql).bind(q, persona, limit);
  let rows: { id: number; ts: number; role: string; text: string; correspondent: string; source: string; rank: number }[] = [];
  try {
    rows = (await stmt.all<any>()).results;
  } catch {
    return [];   // a malformed MATCH expression must never break a reply
  }
  return rows.map((r) => ({
    id: `m:${r.id}`, ts: r.ts, source: "fts" as const, score: r.rank,
    correspondent: r.source === "history" ? r.correspondent : undefined,
    text: (r.role === "assistant" ? "I said: " : (r.source === "history" && r.correspondent ? r.correspondent + " said: " : "they said: ")) + r.text.slice(0, SNIPPET),
  }));
}

export async function searchVectors(env: Env, persona: string, query: string, topK: number): Promise<Hit[]> {
  const [v] = await embed(env, [query]);
  if (!v) return [];
  if (storeName(env) === "turso") {
    // Exact cosine search over this persona's sessions, one round trip (a few thousand rows).
    const rows = await db(env).prepare(
      `SELECT s.id, s.summary, s.end_ts, s.correspondent, vector_distance_cos(v.emb, vector32(?)) AS d
       FROM session_vectors v JOIN sessions s ON s.id = v.session_id
       WHERE v.persona = ? ORDER BY d LIMIT ?`,
    ).bind(JSON.stringify(v), persona, topK).all<{ id: number; summary: string; end_ts: number; correspondent: string; d: number }>();
    return rows.results.filter((r) => r.summary).map((r) => ({
      id: `s:${r.id}`, ts: r.end_ts, source: "vector" as const, score: 1 - r.d,
      correspondent: r.correspondent || undefined, text: r.summary.slice(0, SNIPPET),
    }));
  }
  const res: any = await env.VECTORS.query(v, { topK, filter: { persona } as any, returnMetadata: "all" } as any);
  const hits: Hit[] = [];
  for (const m of res?.matches ?? []) {
    const sid = String(m.id).replace(/^s:/, "");
    const row = await db(env).prepare("SELECT summary, end_ts, correspondent FROM sessions WHERE id = ?").bind(Number(sid)).first<{ summary: string; end_ts: number; correspondent: string }>();
    if (!row?.summary) continue;
    hits.push({ id: `s:${sid}`, ts: row.end_ts, source: "vector", score: m.score, correspondent: row.correspondent || undefined, text: row.summary.slice(0, SNIPPET) });
  }
  return hits;
}

export async function recall(env: Env, persona: string, query: string, max: number, excludeChat?: string): Promise<Memory[]> {
  const [fts, vec] = await Promise.all([
    searchFts(env, persona, query, 8, excludeChat),
    searchVectors(env, persona, query, 8).catch(() => [] as Hit[]),
  ]);
  const fused = dedupe(rrf([fts, vec], { now: now() }), max);
  return fused.map((f) => ({ ts: f.ts, text: f.text, correspondent: f.correspondent }));
}

// ---- facts, summaries, style card, chat state ----------------------------------

export async function activeFacts(env: Env, persona: string, limit = 12): Promise<string[]> {
  const rows = await db(env).prepare("SELECT text FROM facts WHERE persona = ? AND active = 1 ORDER BY confidence DESC, ts DESC LIMIT ?").bind(persona, limit).all<{ text: string }>();
  return rows.results.map((r) => r.text);
}

export async function addFacts(env: Env, persona: string, facts: string[], source: string, confidence = 0.6): Promise<number> {
  let n = 0;
  for (const f of facts) {
    const dup = await db(env).prepare("SELECT id FROM facts WHERE persona = ? AND lower(text) = lower(?)").bind(persona, f).first();
    if (dup) continue;
    await db(env).prepare("INSERT INTO facts (persona, text, source, ts, confidence) VALUES (?,?,?,?,?)").bind(persona, f, source, now(), confidence).run();
    n++;
  }
  return n;
}

export async function latestSummary(env: Env, persona: string): Promise<string> {
  const r = await db(env).prepare("SELECT text FROM summaries WHERE persona = ? AND period = 'rolling' ORDER BY ts DESC LIMIT 1").bind(persona).first<{ text: string }>();
  return r?.text ?? "";
}

export async function saveSummary(env: Env, persona: string, text: string): Promise<void> {
  await db(env).prepare("INSERT INTO summaries (persona, period, ts, text) VALUES (?, 'rolling', ?, ?)").bind(persona, now(), text).run();
}

export async function styleCard(env: Env, persona: string): Promise<string> {
  const r = await db(env).prepare("SELECT text FROM style_cards WHERE persona = ?").bind(persona).first<{ text: string }>();
  return r?.text ?? "";
}

export interface ChatState { chat_id: string; persona: string; paused: number; mood: string; turns_since_summary: number }

export async function chatState(env: Env, chatId: string): Promise<ChatState> {
  const r = await db(env).prepare("SELECT chat_id, persona, paused, mood, turns_since_summary FROM chats WHERE chat_id = ?").bind(chatId).first<ChatState>();
  if (r) return r;
  const s: ChatState = { chat_id: chatId, persona: env.DEFAULT_PERSONA, paused: 0, mood: "", turns_since_summary: 0 };
  await db(env).prepare("INSERT INTO chats (chat_id, persona, paused, mood, turns_since_summary, updated_ts) VALUES (?,?,?,?,?,?)").bind(chatId, s.persona, 0, "", 0, now()).run();
  return s;
}

export async function setChat(env: Env, chatId: string, patch: Partial<ChatState>): Promise<void> {
  const cur = await chatState(env, chatId);
  const n = { ...cur, ...patch };
  await db(env).prepare("UPDATE chats SET persona = ?, paused = ?, mood = ?, turns_since_summary = ?, updated_ts = ? WHERE chat_id = ?")
    .bind(n.persona, n.paused, n.mood, n.turns_since_summary, now(), chatId).run();
}

export async function forget(env: Env, persona: string, ref: string): Promise<string> {
  const m = /^([mfs])(\d+)$/i.exec(ref.trim());
  if (!m) return "say /forget m123 (a message), f12 (a fact) or s4 (a session) — ids are shown by /memories";
  const id = Number(m[2]);
  if (m[1].toLowerCase() === "f") {
    const r = await db(env).prepare("UPDATE facts SET active = 0 WHERE id = ? AND persona = ?").bind(id, persona).run();
    return r.meta.changes ? `forgot fact f${id}` : `no fact f${id}`;
  }
  if (m[1].toLowerCase() === "s") {
    await db(env).prepare("DELETE FROM messages WHERE session_id = ? AND persona = ?").bind(id, persona).run();
    await db(env).prepare("DELETE FROM sessions WHERE id = ? AND persona = ?").bind(id, persona).run();
    if (storeName(env) === "turso") await db(env).prepare("DELETE FROM session_vectors WHERE session_id = ? AND persona = ?").bind(id, persona).run();
    else await env.VECTORS.deleteByIds([`s:${id}`]).catch(() => undefined);
    return `forgot session s${id}`;
  }
  const r = await db(env).prepare("DELETE FROM messages WHERE id = ? AND persona = ?").bind(id, persona).run();
  return r.meta.changes ? `forgot message m${id}` : `no message m${id}`;
}

export async function listMemories(env: Env, persona: string, query: string): Promise<string> {
  const fts = await searchFts(env, persona, query, 10);
  const facts = await db(env).prepare("SELECT id, text FROM facts WHERE persona = ? AND active = 1 ORDER BY ts DESC LIMIT 10").bind(persona).all<{ id: number; text: string }>();
  const lines = [
    ...fts.map((h) => `${h.id.replace(":", "")} ${new Date(h.ts * 1000).toISOString().slice(0, 10)} ${h.text.slice(0, 80)}`),
    ...facts.results.map((f) => `f${f.id} ${f.text.slice(0, 80)}`),
  ];
  return lines.length ? lines.join("\n") : "nothing found";
}

/** Each FTS hit "m:<id>" widened to the messages around it in the same chat (±10 min, ≤ 9 lines),
 *  in ONE round trip. Uses ix_messages_chat (persona, chat_id, ts). */
export async function withContext(env: Env, persona: string, ids: number[]): Promise<Map<number, { ts: number; role: string; text: string; correspondent: string }[]>> {
  const out = new Map<number, { ts: number; role: string; text: string; correspondent: string }[]>();
  if (!ids.length) return out;
  const store = db(env);
  const res = await store.batch<{ ts: number; role: string; text: string; correspondent: string }>(ids.map((id) => store.prepare(
    `SELECT n.ts, n.role, n.text, n.correspondent FROM messages h JOIN messages n
       ON n.persona = h.persona AND n.chat_id = h.chat_id AND n.ts BETWEEN h.ts - 600 AND h.ts + 600
     WHERE h.id = ? AND h.persona = ? ORDER BY n.ts, n.id LIMIT 9`,
  ).bind(id, persona)));
  ids.forEach((id, i) => out.set(id, res[i]?.results ?? []));
  return out;
}
