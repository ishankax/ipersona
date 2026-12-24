import { romanize } from "./sinhala.ts";
/**
 * Port of singlish/normalize.py — SEARCH ONLY. The raw text is never modified.
 * test/singlish.test.ts checks this port against outputs of the Python code.
 */

const VOWELS = "aeiou";
const CONSONANT_FOLDS: [string, string][] = [["th", "t"], ["dh", "d"], ["sh", "s"], ["ch", "c"]];
const VOWEL_DIGRAPHS: [string, string][] = [["ee", "i"], ["oo", "u"], ["aa", "a"], ["ii", "i"], ["uu", "u"]];
const SILENT_FINAL: [string, string][] = [["ng", "n"], ["g", ""], ["h", ""]];
const REPEAT3 = /(.)\1{2,}/g;
const DOUBLE_CONS = /([bcdfghjklmnpqrstvwxyz])\1/g;
const TRAIL_VOWEL_RUN = /([aeiou])\1$/;
const PUNCT = new Set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~");
const JOINERS = new Set(["️", "‍", "⃣", "﻿"]);
const SINHALA = /[඀-෿]/;

const EMOJI_RANGES: [number, number][] = [
  [0x1f000, 0x1faff], [0x2600, 0x27bf], [0x2b00, 0x2bff], [0x1f1e6, 0x1f1ff],
  [0x2190, 0x21ff], [0x2049, 0x2049], [0x203c, 0x203c], [0x20e3, 0x20e3],
];

export function hasSinhala(text: string): boolean {
  return SINHALA.test(text);
}

export function isEmojiChar(ch: string): boolean {
  const cp = ch.codePointAt(0);
  if (cp === undefined) return false;
  for (const [lo, hi] of EMOJI_RANGES) if (cp >= lo && cp <= hi) return true;
  return false;
}

export function hasEmoji(text: string): boolean {
  for (const ch of text) if (isEmojiChar(ch)) return true;
  return false;
}

/** Split a text into (letters-and-digits, emoji list, punctuation list). */
export function stripDecorations(text: string): { kept: string; emoji: string[]; punct: string[] } {
  const emoji: string[] = [];
  const punct: string[] = [];
  let kept = "";
  for (const ch of text ?? "") {
    if (isEmojiChar(ch)) { emoji.push(ch); continue; }
    if (JOINERS.has(ch)) continue;
    if (PUNCT.has(ch)) { punct.push(ch); continue; }
    kept += ch;
  }
  return { kept, emoji, punct };
}

export function tokenize(text: string): string[] {
  return stripDecorations(text).kept.split(/\s+/).filter((t) => t.length > 0);
}

function foldVowels(tok: string): string {
  const m = TRAIL_VOWEL_RUN.exec(tok);
  if (m && m.index !== undefined) tok = tok.slice(0, m.index) + m[1];
  for (const [src, dst] of VOWEL_DIGRAPHS) tok = tok.split(src).join(dst);
  return tok;
}

function foldUnstressedE(tok: string): string {
  let last = -1;
  const chars = Array.from(tok);
  chars.forEach((ch, i) => { if (VOWELS.includes(ch)) last = i; });
  if (last < 0) return tok;
  return chars.map((ch, i) => (ch === "e" && i !== last ? "a" : ch)).join("");
}

export function keyToken(token: string, foldE = true): string {
  let s = (token ?? "").normalize("NFKC").toLowerCase();
  if (!s) return "";
  if (hasSinhala(s)) s = romanize(s);       // Sinhala script → Singlish letters, then the same folding
  s = s.replace(REPEAT3, "$1");
  for (const [src, dst] of CONSONANT_FOLDS) s = s.split(src).join(dst);
  s = s.split("w").join("v");
  s = s.replace(DOUBLE_CONS, "$1");
  s = foldVowels(s);
  if (foldE) s = foldUnstressedE(s);
  for (const [src, dst] of SILENT_FINAL) {
    if (s.endsWith(src) && s.length > src.length) s = s.slice(0, -src.length) + dst;
  }
  return s;
}

export function skeletonToken(token: string): string {
  const k = keyToken(token);
  if (!k) return "";
  if (hasSinhala(k)) return k;
  const sk = Array.from(k).filter((ch) => !VOWELS.includes(ch)).join("");
  return sk.replace(DOUBLE_CONS, "$1");
}

export function keyText(text: string): string {
  return tokenize(text).map((t) => keyToken(t)).filter((t) => t.length > 0).join(" ");
}

export function skeletonText(text: string): string {
  return tokenize(text).map((t) => skeletonToken(t)).filter((t) => t.length > 0).join(" ");
}

/** FTS5 MATCH expression: each word as typed OR its key, all words required. */
export function ftsQuery(query: string): string {
  const words = tokenize(query).map((w) => w.toLowerCase()).filter((w) => /\p{L}|\p{N}/u.test(w));
  if (words.length === 0) return "";
  const esc = (s: string) => '"' + s.replace(/"/g, '""') + '"';
  return words
    .map((w) => {
      const k = keyToken(w) || w;
      const alts = Array.from(new Set([w, k]));
      return "(" + alts.flatMap((a) => [`text:${esc(a)}*`, `key:${esc(a)}*`]).join(" OR ") + ")";
    })
    .join(" AND ");
}
