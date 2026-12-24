#!/usr/bin/env node --experimental-strip-types
/**
 * Load the imported chat history (the importer's filtered.jsonl) into the bot's memory.
 *
 *   node --experimental-strip-types scripts/import_history.ts \
 *       --persona nuwan --input ~/ipersona-data/out/nuwan/filtered.jsonl \
 *       --facts ~/ipersona-data/out/nuwan/facts.jsonl \
 *       --style-card ~/ipersona-data/out/nuwan/style_card.txt --out ./import-nuwan
 *
 * Writes SQL batch files (messages + sessions, with the Singlish keys computed
 * here) that you apply with `wrangler d1 execute ipersona --remote --file=…`,
 * plus `facts.json` and `style_card.json` to POST to /admin. Runs on the Mac;
 * nothing leaves the machine until you run the wrangler/curl commands it prints.
 * The vectors are made afterwards by POST /admin/embed (bge-m3 runs on Workers AI).
 */
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { keyText, skeletonText } from "../src/lib/singlish.ts";

const SESSION_GAP = 30 * 60;
const BATCH = 400;

function arg(name: string, dflt = ""): string {
  const i = process.argv.indexOf("--" + name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const q = (s: string) => "'" + String(s ?? "").replace(/'/g, "''") + "'";

const persona = arg("persona");
const input = arg("input");
const out = arg("out", "./import-" + persona);
if (!persona || !input) {
  console.error("usage: --persona NAME --input filtered.jsonl [--facts facts.jsonl] [--style-card style_card.txt] [--out DIR]");
  process.exit(2);
}
mkdirSync(out, { recursive: true });

interface Msg { ts: number; channel: string; correspondent: string; speaker: string; text: string; media_ref: string; chat_id: string }
const rows: Msg[] = readFileSync(input, "utf-8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
rows.sort((a, b) => (a.chat_id || "").localeCompare(b.chat_id || "") || a.ts - b.ts);

// sessions: per chat, a gap > 30 min starts a new one. Session ids are negative
// offsets from a base so they cannot collide with live ones: we let SQLite assign
// them by inserting sessions first and referencing them by a deterministic key.
let files = 0;
let sql: string[] = [];
const flush = () => {
  if (!sql.length) return;
  files++;
  writeFileSync(join(out, `batch-${String(files).padStart(3, "0")}.sql`), sql.join("\n") + "\n");
  sql = [];
};

let current: { key: string; start: number; end: number; n: number } | null = null;
const sessions: { key: string; chat: string; corr: string; channel: string; start: number; end: number; n: number }[] = [];
for (const m of rows) {
  const chat = m.chat_id || m.correspondent || "";
  if (!current || current.key.split("|")[0] !== chat || m.ts - current.end > SESSION_GAP) {
    current = { key: `${chat}|${m.ts}`, start: m.ts, end: m.ts, n: 0 };
    sessions.push({ key: current.key, chat, corr: m.correspondent || "", channel: m.channel || "", start: m.ts, end: m.ts, n: 0 });
  }
  current.end = m.ts;
  current.n++;
  sessions[sessions.length - 1].end = m.ts;
  sessions[sessions.length - 1].n++;
}

// 1) sessions, keyed by a temp column-free trick: we store the key in `summary` and fix it after.
for (let i = 0; i < sessions.length; i += BATCH) {
  for (const s of sessions.slice(i, i + BATCH)) {
    sql.push(`INSERT INTO sessions (persona, correspondent, channel, start_ts, end_ts, n_messages, summary) VALUES (${q(persona)}, ${q(s.corr)}, ${q(s.channel)}, ${s.start}, ${s.end}, ${s.n}, ${q("KEY:" + s.key)});`);
  }
  flush();
}
// 2) messages, joined to their session by the key.
let sessionKey = "";
let count = 0;
for (const m of rows) {
  const chat = m.chat_id || m.correspondent || "";
  const s = sessions.find((x) => x.chat === chat && m.ts >= x.start && m.ts <= x.end);
  sessionKey = s ? "KEY:" + s.key : "";
  sql.push(
    `INSERT INTO messages (persona, ts, role, source, channel, chat_id, correspondent, session_id, text, key, skeleton, media_ref) VALUES (` +
      `${q(persona)}, ${m.ts}, ${q(m.speaker === "subject" ? "assistant" : "user")}, 'history', ${q(m.channel || "")}, ${q(chat)}, ${q(m.correspondent || "")}, ` +
      `(SELECT id FROM sessions WHERE persona = ${q(persona)} AND summary = ${q(sessionKey)}), ${q(m.text || "")}, ${q(keyText(m.text || ""))}, ${q(skeletonText(m.text || ""))}, ${q(m.media_ref || "")});`,
  );
  if (++count % BATCH === 0) flush();
}
flush();
// 3) clear the temporary keys so the sessions get embedded (summary rebuilt by /admin/embed)
sql.push(`UPDATE sessions SET summary = '' WHERE persona = ${q(persona)} AND summary LIKE 'KEY:%';`);
flush();

const facts = arg("facts");
if (facts) {
  const f = readFileSync(facts, "utf-8").split("\n").filter(Boolean).map((l) => JSON.parse(l).text).filter(Boolean);
  writeFileSync(join(out, "facts.json"), JSON.stringify({ persona, facts: f }, null, 1));
}
const card = arg("style-card");
if (card) writeFileSync(join(out, "style_card.json"), JSON.stringify({ persona, text: readFileSync(card, "utf-8").trim() }));

const run = join(out, "RUN.md");
writeFileSync(run, [
  `# Apply the import for ${persona}`, "",
  `${rows.length} messages in ${sessions.length} sessions → ${files} SQL files. From \`ipersona/bot\`:`, "",
  "```bash",
  `for f in ${out}/batch-*.sql; do npx wrangler d1 execute ipersona --remote --file="$f" || break; done`,
  "```", "",
  "Then (WORKER = your worker URL, TOKEN = the ADMIN_TOKEN secret):", "",
  "```bash",
  facts ? `curl -s -X POST "$WORKER/admin/facts" -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" --data @${out}/facts.json` : "# (no facts file given)",
  card ? `curl -s -X POST "$WORKER/admin/style-card" -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" --data @${out}/style_card.json` : "# (no style card given)",
  `for i in $(seq 1 ${Math.ceil(sessions.length / 50)}); do curl -s -X POST "$WORKER/admin/embed?limit=50" -H "Authorization: Bearer $TOKEN"; echo; done`,
  "```", "",
  "D1 Free allows 100,000 row writes per day: an import bigger than that is spread over days (the loop above just stops at the limit; rerun it tomorrow from the file it stopped at).",
].join("\n"));
console.log(`${rows.length} messages, ${sessions.length} sessions → ${files} SQL files in ${out}. Next steps: ${run}`);
