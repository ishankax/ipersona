/**
 * Approved media: rows in D1 `media`, bytes in R2. The rules of media/catalog.py, again:
 * only allowed=1, explicit (consent_level) >= 2 needs consent_ref, least-recently-sent first,
 * every send logged. Pure functions (intent, eligibility, ranking) are tested in vitest.
 */
import type { Env } from "./env.ts";
import { db, now } from "./env.ts";
import { keyText } from "./lib/singlish.ts";

export interface MediaRow {
  id: string; persona: string; kind: string; r2_key: string; filename: string; consent_level: number; tags: string; bytes: number;
  sent_count: number; last_sent_ts: number | null;
  people?: string; setting?: string; mood?: string; clothing?: string; place?: string; taken_on?: string; caption_style?: string;
  allowed?: number; consent_ref?: string;
}

export interface MediaIntent { wants: boolean; kind: "photo" | "video" | "audio" | null; hints: string[]; sure: boolean }

// Words (and Singlish variants) that ask for a file. Matched on the Singlish key, so spelling varies freely.
const KIND_WORDS: Record<string, "photo" | "video" | "audio"> = {
  photo: "photo", photos: "photo", pic: "photo", pics: "photo", picture: "photo", selfie: "photo", foto: "photo", photowak: "photo", photoekak: "photo",
  video: "video", videos: "video", clip: "video", vid: "video", videoekak: "video",
  voice: "audio", voicenote: "audio", audio: "audio", kata: "audio",
};
const ASK_WORDS = ["send", "ewanna", "evanna", "denna", "dapan", "dapanko", "show", "pennanna", "pennan", "want", "one", "ekak", "eka", "give", "share", "post"];
const STOP = new Set(["a", "an", "the", "me", "of", "your", "you", "ur", "mata", "mage", "oyage", "oyaage", "ekak", "eka", "one", "please", "pls", "plz", "ne", "da", "ada", "now", "dan", ...ASK_WORDS, ...Object.keys(KIND_WORDS)]);
const KEY_KIND = new Map(Object.entries(KIND_WORDS).map(([w, k]) => [keyText(w), k] as const));
const KEY_ASK = new Set(ASK_WORDS.map((w) => keyText(w)));

/** Word-list detection. `sure` is true when both a kind word and an asking word are present. */
export function detectIntent(text: string): MediaIntent {
  const words = text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const keys = words.map((w) => keyText(w));
  let kind: MediaIntent["kind"] = null;
  let ask = false;
  for (const k of keys) {
    if (!kind && KEY_KIND.has(k)) kind = KEY_KIND.get(k)!;
    if (KEY_ASK.has(k)) ask = true;
  }
  const hints = words.filter((w) => !STOP.has(w) && w.length > 2);
  if (!kind) return { wants: false, kind: null, hints: [], sure: !/\b(pic|photo|video|selfie)/i.test(text) };
  return { wants: true, kind, hints, sure: ask || /\?$/.test(text.trim()) };
}

/** The classifier prompt for the unsure cases (temperature 0, JSON answer). */
export function intentPrompt(turns: { role: string; content: string }[]): { role: string; content: string }[] {
  const convo = turns.slice(-4).map((t) => `${t.role === "assistant" ? "me" : "them"}: ${t.content}`).join("\n");
  return [
    { role: "system", content: 'Decide whether the last message from "them" asks me to send a photo, video or voice note. Answer only JSON: {"wants_media": true|false, "kind": "photo"|"video"|"audio"|null, "hints": ["words describing what they want"]}' },
    { role: "user", content: convo },
  ];
}

export function parseIntentReply(text: string): MediaIntent | null {
  const m = text.match(/\{[\s\S]*\}/);
  if (!m) return null;
  try {
    const j = JSON.parse(m[0]);
    const kind = j.kind === "photo" || j.kind === "video" || j.kind === "audio" ? j.kind : null;
    return { wants: !!j.wants_media && !!kind, kind, hints: Array.isArray(j.hints) ? j.hints.map(String).slice(0, 6) : [], sure: true };
  } catch {
    return null;
  }
}

/** Rule check, identical to media/catalog.py row_problems() for the fields the Worker has. */
export function eligible(r: MediaRow): boolean {
  if ((r.allowed ?? 1) !== 1) return false;
  if (r.consent_level >= 2 && !(r.consent_ref ?? "").trim()) return false;
  return r.kind === "photo" || r.kind === "video" || r.kind === "audio";
}

/** Score = hint matches (on Singlish keys) over tags/setting/mood/clothing/place, then least recently sent. */
export function rank(rows: MediaRow[], hints: string[]): { row: MediaRow; score: number }[] {
  const hintKeys = hints.map((h) => keyText(h)).filter(Boolean);
  const scored = rows.filter(eligible).map((r) => {
    const haystack = keyText([r.tags, r.setting, r.mood, r.clothing, r.place, r.people, r.filename].filter(Boolean).join(" ")).split(" ");
    const set = new Set(haystack);
    let score = 0;
    for (const h of hintKeys) if (set.has(h) || haystack.some((w) => w.startsWith(h) && h.length >= 3)) score++;
    return { row: r, score };
  });
  scored.sort((a, b) => b.score - a.score || a.row.sent_count - b.row.sent_count || (a.row.last_sent_ts ?? 0) - (b.row.last_sent_ts ?? 0) || a.row.id.localeCompare(b.row.id));
  return scored;
}

export async function pickMedia(env: Env, persona: string, kind: "photo" | "video" | "audio", hints: string[] | string, maxLevel: number): Promise<MediaRow | null> {
  const list = typeof hints === "string" ? hints.split(/[\s,]+/).filter(Boolean) : hints;
  const rows = await db(env).prepare("SELECT * FROM media WHERE persona = ? AND kind = ? AND consent_level <= ?").bind(persona, kind, maxLevel).all<MediaRow>();
  const ranked = rank(rows.results, list);
  if (!ranked.length) return null;
  // with hints, require at least one match; without hints anything eligible goes
  if (list.length && ranked[0].score === 0) return null;
  return ranked[0].row;
}

export async function markSent(env: Env, row: MediaRow, chatId: string, hints: string[], caption: string, channel: string): Promise<void> {
  const t = now();
  await db(env).prepare("UPDATE media SET sent_count = sent_count + 1, last_sent_ts = ? WHERE id = ?").bind(t, row.id).run();
  await db(env).prepare("INSERT INTO media_sends (ts, persona, chat_id, media_id, kind, hints, caption, channel) VALUES (?,?,?,?,?,?,?,?)")
    .bind(t, row.persona, chatId, row.id, row.kind, hints.join(" "), caption, channel).run();
}

export async function listMedia(env: Env, persona: string, maxLevel: number, limit = 200): Promise<MediaRow[]> {
  const rows = await db(env).prepare("SELECT * FROM media WHERE persona = ? AND consent_level <= ? ORDER BY kind, filename LIMIT ?").bind(persona, maxLevel, limit).all<MediaRow>();
  return rows.results.filter(eligible);
}

export async function mediaBytes(env: Env, row: MediaRow): Promise<ArrayBuffer | null> {
  const obj = await env.MEDIA.get(row.r2_key);
  return obj ? await obj.arrayBuffer() : null;
}

export async function sendStats(env: Env, persona: string): Promise<string> {
  const t = await db(env).prepare("SELECT COUNT(*) AS n, COUNT(DISTINCT media_id) AS d FROM media_sends WHERE persona = ?").bind(persona).first<{ n: number; d: number }>();
  const last = await db(env).prepare("SELECT ts, media_id, kind, hints FROM media_sends WHERE persona = ? ORDER BY ts DESC LIMIT 5").bind(persona).all<{ ts: number; media_id: string; kind: string; hints: string }>();
  const lines = [`sends: ${t?.n ?? 0} (${t?.d ?? 0} distinct files)`];
  for (const r of last.results) lines.push(`${new Date(r.ts * 1000).toISOString().slice(0, 16)} ${r.kind} ${r.media_id} ${r.hints ? "(" + r.hints + ")" : ""}`);
  return lines.join("\n");
}

/** A caption request in the persona's voice (≤ 12 words), or "" for caption_style none/empty. */
export function captionPrompt(subject: string, row: MediaRow, lastUserText: string): { role: string; content: string }[] | null {
  const style = (row.caption_style ?? "").toLowerCase();
  if (style === "none") return null;
  const desc = [row.setting, row.mood, row.clothing, row.place].filter(Boolean).join(", ");
  return [
    { role: "system", content: `You are ${subject}. Write the one short line (at most 12 words, your usual texting style, emoji allowed) you would type when sending this ${row.kind}${desc ? ` (${desc})` : ""}${style && style !== "none" ? `; style: ${style}` : ""}. Only the line.` },
    { role: "user", content: lastUserText },
  ];
}

export const TELEGRAM_LIMIT: Record<string, number> = { photo: 10 * 1024 * 1024, video: 50 * 1024 * 1024, audio: 50 * 1024 * 1024 };
