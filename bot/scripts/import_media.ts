#!/usr/bin/env node --experimental-strip-types
/**
 * Turn the importer's media_catalog.csv into R2 uploads + D1 rows for the bot.
 *
 *   node --experimental-strip-types scripts/import_media.ts \
 *       --persona nuwan --catalog ~/ipersona-data/out/nuwan/media_catalog.csv --out ./media-nuwan
 *
 * Only rows with a non-empty consent_level (0, 1 or 2 — you fill that column in)
 * are included; everything else stays on the Mac. Produces upload.sh (wrangler
 * r2 object put per file) and media.sql (the rows). Videos over 50 MB and photos
 * over 10 MB are included for the web app but flagged: Telegram cannot send them.
 */
import { readFileSync, writeFileSync, mkdirSync, statSync } from "node:fs";
import { join, basename, extname } from "node:path";

function arg(name: string, dflt = ""): string {
  const i = process.argv.indexOf("--" + name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}
const q = (s: string) => "'" + String(s ?? "").replace(/'/g, "''") + "'";

function parseCsv(text: string): Record<string, string>[] {
  const rows: string[][] = [];
  let row: string[] = [], cell = "", inQ = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inQ) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') inQ = false;
      else cell += c;
    } else if (c === '"') inQ = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
    else if (c !== "\r") cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  const [head, ...rest] = rows;
  return rest.filter((r) => r.length > 1).map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
}

const persona = arg("persona");
const catalog = arg("catalog");
const out = arg("out", "./media-" + persona);
const bucket = arg("bucket", "ipersona-media");
if (!persona || !catalog) {
  console.error("usage: --persona NAME --catalog media_catalog.csv [--out DIR] [--bucket ipersona-media]");
  process.exit(2);
}
mkdirSync(out, { recursive: true });
const rows = parseCsv(readFileSync(catalog, "utf-8")).filter((r) => r.consent_level !== "" && ["photo", "video", "audio"].includes(r.kind));
const limits: Record<string, number> = { photo: 10 * 1024 * 1024, video: 50 * 1024 * 1024, audio: 50 * 1024 * 1024 };
const mime: Record<string, string> = { ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp", ".heic": "image/heic", ".mp4": "video/mp4", ".mov": "video/quicktime", ".3gp": "video/3gpp", ".webm": "video/webm", ".opus": "audio/ogg", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".aac": "audio/aac" };

const sh: string[] = ["#!/usr/bin/env bash", "set -euo pipefail", `# ${rows.length} files for ${persona} → R2 bucket ${bucket}`];
const sql: string[] = [];
let tooBig = 0;
for (const r of rows) {
  const file = r.path;
  let bytes = Number(r.bytes || 0);
  try { bytes = statSync(file).size; } catch { console.error("missing:", file); continue; }
  const key = `${persona}/${r.kind}/${r.id}${extname(r.filename).toLowerCase()}`;
  const ct = mime[extname(r.filename).toLowerCase()] ?? "application/octet-stream";
  sh.push(`npx wrangler r2 object put "${bucket}/${key}" --file="${file.replace(/"/g, '\\"')}" --content-type "${ct}" --remote`);
  if (bytes > (limits[r.kind] ?? 0)) tooBig++;
  sql.push(`INSERT OR REPLACE INTO media (id, persona, kind, r2_key, filename, consent_level, tags, bytes) VALUES (${q(r.id)}, ${q(persona)}, ${q(r.kind)}, ${q(key)}, ${q(basename(r.filename))}, ${Number(r.consent_level) || 0}, ${q(r.tags || "")}, ${bytes});`);
}
writeFileSync(join(out, "upload.sh"), sh.join("\n") + "\n");
writeFileSync(join(out, "media.sql"), sql.join("\n") + "\n");
writeFileSync(join(out, "RUN.md"), [
  `# Media for ${persona}`, "",
  `${rows.length} approved files (${tooBig} too big for Telegram — web app only). From \`ipersona/bot\`:`, "",
  "```bash", `bash ${out}/upload.sh`, "```", "```bash", `npx wrangler d1 execute ipersona --remote --file=${out}/media.sql`, "```", "",
  "R2 Free: 10 GB stored, 1 M writes/month. Check the total size of the approved files first (`du -ch` on the paths).",
].join("\n"));
console.log(`${rows.length} files → ${out}/upload.sh + media.sql (${tooBig} over Telegram's limit). Next: ${out}/RUN.md`);
