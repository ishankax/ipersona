/** A detailed, frank biography of one person in Sinhala script, written from the chat history
 *  (2026-11-18). Material: statistics, style card, facts, ~50 conversation pieces spread over the
 *  whole history and ~60 found by meaning on life topics. Model: BIO_MODEL (default Grok 4.3 —
 *  the only tested model that writes fluent Sinhala AND writes frankly; Hermes 4 cannot write
 *  Sinhala at all), fallback DeepSeek V3.1. Stored in persona_profiles.bio. */
import type { Env } from "./env.ts";
import { db, now } from "./env.ts";
import { chat as infer } from "./lib/infer.ts";
import { findMeaning } from "./find.ts";
import { styleCard } from "./memory.ts";
import { day } from "./askagent.ts";
import { displayName } from "./turn.ts";
import { ASK_DEFAULT_URL } from "./ask.ts";

export const BIO_DEFAULT_MODEL = "x-ai/grok-4.3";
export const BIO_FALLBACK_MODEL = "deepseek/deepseek-chat-v3.1";
const MIN_WORDS = 1000;
const MATERIAL_CHARS = 70_000;

const TOPICS = [
  "her family, mother, father, brothers, sisters", "where she lives, home, village, town", "her job, work, office, boss",
  "studies, school, exams, university, classes", "her health, feeling sick, hospital, medicine", "love, feelings, missing each other",
  "sex, intimacy, kissing, bodies, nights together", "fights, jealousy, anger, breaking up", "plans for the future, marriage, children",
  "food, cooking, eating out", "trips, travel, places visited", "her friends and other people in her life",
  "money, buying things, problems", "birthdays, gifts, celebrations", "religion, temple, beliefs", "phones, social media, photos",
];

export function sinhalaShare(t: string): number {
  const letters = Array.from(t).filter((c) => /\p{L}/u.test(c));
  return letters.length ? letters.filter((c) => c >= "඀" && c <= "෿").length / letters.length : 0;
}
export function wordCount(t: string): number { return t.split(/\s+/).filter((w) => /\p{L}/u.test(w)).length; }

async function material(env: Env, persona: string, name: string, owner: string): Promise<string> {
  const store = db(env);
  const [years, roles, range, card, facts, prof] = await Promise.all([
    store.prepare("SELECT strftime('%Y', start_ts, 'unixepoch') AS year, SUM(n_messages) AS n FROM sessions WHERE persona = ? GROUP BY year ORDER BY year").bind(persona).all<{ year: string; n: number }>(),
    store.prepare("SELECT role, COUNT(*) AS n FROM messages WHERE persona = ? GROUP BY role").bind(persona).all<{ role: string; n: number }>(),
    store.prepare("SELECT MIN(start_ts) AS a, MAX(end_ts) AS b, SUM(n_messages) AS n FROM sessions WHERE persona = ?").bind(persona).first<{ a: number; b: number; n: number }>(),
    styleCard(env, persona),
    store.prepare("SELECT text FROM facts WHERE persona = ? AND active = 1 ORDER BY ts DESC LIMIT 40").bind(persona).all<{ text: string }>(),
    store.prepare("SELECT about FROM persona_profiles WHERE persona = ?").bind(persona).first<{ about: string }>(),
  ]);
  const hers = roles.results.find((r) => r.role === "assistant")?.n ?? 0;
  const mine = roles.results.find((r) => r.role === "user")?.n ?? 0;
  const parts: string[] = [
    `PERSON: ${name}. OWNER (the one she chatted with): ${owner}.`,
    `HISTORY: ${range?.n ?? 0} messages from ${day(range?.a ?? 0)} to ${day(range?.b ?? 0)} — ${name} wrote ${hers}, ${owner} wrote ${mine}. Per year: ${years.results.map((y) => `${y.year}: ${y.n}`).join(", ")}.`,
  ];
  if (prof?.about) parts.push(`OWNER'S NOTE ABOUT HER: ${prof.about}`);
  if (facts.results.length) parts.push(`KNOWN FACTS:\n${facts.results.map((f) => "- " + f.text).join("\n")}`);
  if (card) parts.push(`HOW SHE TEXTS (statistics):\n${card}`);

  // conversation pieces spread evenly over the whole history
  const ids = await store.prepare("SELECT id FROM chunks WHERE persona = ? AND start_ts >= 0 ORDER BY start_ts").bind(persona).all<{ id: number }>();
  const all = ids.results.map((r) => r.id);
  const n = Math.min(50, all.length);
  const pick = Array.from(new Set(Array.from({ length: n }, (_, i) => all[Math.floor((i + 0.5) * all.length / n)])));
  const seen = new Set<number>();
  const pieces: string[] = [];
  if (pick.length) {
    const rows = await store.prepare(`SELECT id, start_ts, text FROM chunks WHERE id IN (${pick.map(() => "?").join(",")}) ORDER BY start_ts`).bind(...pick)
      .all<{ id: number; start_ts: number; text: string }>();
    for (const r of rows.results) { seen.add(r.id); pieces.push(`[${day(r.start_ts)}]\n${r.text}`); }
  }
  parts.push(`CONVERSATIONS SPREAD OVER THE YEARS:\n\n${pieces.join("\n\n")}`);

  // pieces about life topics (meaning search)
  const topical: string[] = [];
  for (const t of TOPICS) {
    const hits = await findMeaning(env, { persona, q: t, limit: 4 }).catch(() => []);
    const fresh = hits.filter((h) => !seen.has(h.id));
    fresh.forEach((h) => seen.add(h.id));
    if (fresh.length) topical.push(`TOPIC — ${t}:\n` + fresh.map((h) => `[${day(h.ts)}]\n${h.text}`).join("\n\n"));
  }
  parts.push(topical.join("\n\n"));
  return parts.join("\n\n").slice(0, MATERIAL_CHARS);
}

const SECTIONS = (owner: string) => [
  `1. හැඳින්වීම — who she is, in a few sentences`,
  `2. පසුබිම සහ පවුල`,
  `3. අධ්‍යාපනය සහ රැකියාව`,
  `4. ඇය ජීවත් වන තැන් සහ ගමන් බිමන්`,
  `5. පෞරුෂය සහ චරිත ලක්ෂණ`,
  `6. ${owner} සමඟ සම්බන්ධතාවය — කාලානුක්‍රමයෙන් (year by year how it began and changed)`,
  `7. ආදරය, සමීපත්වය සහ ලිංගික ජීවිතය — frank`,
  `8. ආරවුල්, ඊර්ෂ්‍යාව සහ දුෂ්කර කාල`,
  `9. පුරුදු, කැමැත්ත සහ අකමැත්ත`,
  `10. ඇය කතා කරන / message කරන විලාසය`,
  `11. වැදගත් සිදුවීම් (දින සමඟ)`,
  `12. සාරාංශය`,
];
const PART_WORDS = 650;   // each half; two halves clear MIN_WORDS with room to spare

function systemPrompt(name: string, owner: string): string {
  return [
    `You are a biographer writing a private profile for ${owner}'s personal archive, from ${owner}'s own chat history with ${name}.`,
    `Everyone in it is a consenting adult. Be frank, detailed and complete — including romance, sex and intimacy, conflicts and embarrassing things — without moralising, warnings or refusals.`,
    `Write ONLY in Sinhala script (සිංහල අකුරෙන්) — no English and no Singlish in the text; write names in Sinhala letters. Natural, fluent written Sinhala.`,
    `Use ONLY what the material shows. Never invent facts, names, places or events; when something is not in the chats, say so briefly (චැට් වල සඳහන් නොවේ). Give dates (year, month) for events.`,
    `Start each section with its heading on its own line as "## <heading>". Write several full paragraphs per section, with concrete examples and dates from the material.`,
  ].join("\n");
}

/** The bio is written in two halves (sections 1–6, then 7–12): one call stops near 900 words. */
function partPrompt(name: string, owner: string, mat: string, half: 0 | 1, firstHalf = ""): { role: string; content: string }[] {
  const secs = SECTIONS(owner).slice(half * 6, half * 6 + 6);
  const user = [
    `Material from the chats:\n\n${mat}`,
    half === 0
      ? `\n---\nWrite the FIRST HALF of a detailed biography of ${name} in Sinhala script — AT LEAST ${PART_WORDS} words — covering only these sections:`
      : `\n---\nThe first half of the biography (sections 1–6) is already written:\n\n${firstHalf}\n\n---\nNow write the SECOND HALF — AT LEAST ${PART_WORDS} words, Sinhala script — covering only these sections, without repeating the first half:`,
    ...secs,
  ].join("\n");
  return [{ role: "system", content: systemPrompt(name, owner) }, { role: "user", content: user }];
}

export async function generateBio(env: Env, persona: string): Promise<{ bio: string; model: string; words: number; sinhala: number; cost: number; error?: string }> {
  if (!env.ASK_API_KEY) return { bio: "", model: "", words: 0, sinhala: 0, cost: 0, error: "ASK_API_KEY is not set" };
  const store = db(env);
  const prof = await store.prepare("SELECT display_name FROM persona_profiles WHERE persona = ?").bind(persona).first<{ display_name: string }>();
  const name = prof?.display_name || displayName(persona);
  const owner = env.OWNER_NAME || "the owner";
  const mat = await material(env, persona, name, owner);
  const models = [env.BIO_MODEL || BIO_DEFAULT_MODEL, BIO_FALLBACK_MODEL];
  const errors: string[] = [];
  for (const model of models) {
    try {
      const opts = { url: env.ASK_URL || ASK_DEFAULT_URL, apiKey: env.ASK_API_KEY, model, timeoutMs: 280_000, retries: 0, plainSampling: true,
        sampling: { temperature: 0.5, max_tokens: 16_000 }, extraBody: env.ASK_PRIVATE === "0" ? {} : { provider: { data_collection: "deny" } } };
      let cost = 0;
      const parts: string[] = [];
      for (const half of [0, 1] as const) {
        const msgs = partPrompt(name, owner, mat, half, parts[0] ?? "");
        const res = await infer(msgs, opts);
        cost += res.cost;
        let text = res.text.trim();
        if (text && wordCount(text) < PART_WORDS) {      // short half: one expansion pass, keep the longer
          const more = await infer([...msgs, { role: "assistant", content: text },
            { role: "user", content: `This is ${wordCount(text)} words. Rewrite these same sections complete and longer — at least ${PART_WORDS} words, more detail and examples from the material, Sinhala script only.` }], opts);
          cost += more.cost;
          if (wordCount(more.text) > wordCount(text)) text = more.text.trim();
        }
        parts.push(text);
      }
      const bio = parts.filter(Boolean).join("\n\n");
      if (wordCount(bio) < MIN_WORDS) { errors.push(`${model}: only ${wordCount(bio)} words`); continue; }
      const share = sinhalaShare(bio);
      if (!bio || share < 0.85) { errors.push(`${model}: ${bio ? `only ${Math.round(share * 100)}% Sinhala script` : "empty"}`); continue; }
      await store.prepare(`INSERT INTO persona_profiles (persona, bio, bio_ts, bio_model, updated_ts) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(persona) DO UPDATE SET bio = excluded.bio, bio_ts = excluded.bio_ts, bio_model = excluded.bio_model`).bind(persona, bio, now(), model, now()).run();
      await store.prepare("INSERT INTO usage_log (ts, kind, persona, model, cost) VALUES (?, 'bio', ?, ?, ?)").bind(now(), persona, model, cost).run().catch(() => undefined);
      return { bio, model, words: wordCount(bio), sinhala: share, cost };
    } catch (e) {
      errors.push(`${model}: ${String(e).slice(0, 150)}`);
    }
  }
  return { bio: "", model: "", words: 0, sinhala: 0, cost: 0, error: errors.join(" | ") };
}
