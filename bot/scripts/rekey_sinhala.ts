/** Recompute the Singlish search key for history messages that contain Sinhala script (after the
 *  2026-11-18 change: Sinhala is romanised into the key). Writes SQL UPDATEs, one file per person.
 *    node --experimental-strip-types scripts/rekey_sinhala.ts <persona-id> <filtered.jsonl> <out.sql> */
import { readFileSync, writeFileSync } from "node:fs";
import { keyText, skeletonText } from "../src/lib/singlish.ts";
import { hasSinhalaScript } from "../src/lib/sinhala.ts";

const [persona, input, out] = process.argv.slice(2);
if (!persona || !input || !out) { console.error("usage: <persona> <filtered.jsonl> <out.sql>"); process.exit(2); }
const q = (s: string) => "'" + s.replace(/'/g, "''") + "'";
const lines: string[] = [];
let n = 0;
for (const raw of readFileSync(input, "utf-8").split("\n")) {
  if (!raw.trim()) continue;
  const m = JSON.parse(raw);
  const text: string = m.text ?? "";
  if (!hasSinhalaScript(text)) continue;
  const ts = typeof m.ts === "number" ? Math.floor(m.ts) : Math.floor(Date.parse(m.ts) / 1000);
  if (!Number.isFinite(ts)) continue;
  lines.push(`UPDATE messages SET key = ${q(keyText(text))}, skeleton = ${q(skeletonText(text))} WHERE persona = ${q(persona)} AND ts = ${ts} AND text = ${q(text)};`);
  n++;
}
writeFileSync(out, lines.join("\n") + "\n");
console.log(`${persona}: ${n} messages with Sinhala script → ${out}`);
