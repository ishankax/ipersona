/** Sinhala script → Singlish-style Latin letters, so a search typed in English letters finds
 *  messages written in Sinhala script and the other way round (both meet in the Singlish key).
 *  Loose on purpose: long and short vowels fold together (ා/ැ/ෑ → a, ි/ී → i …), the way people
 *  type Singlish; keyToken() then folds spelling variants further. */

const CONS: Record<string, string> = {
  "ක": "k", "ඛ": "kh", "ග": "g", "ඝ": "gh", "ඞ": "ng", "ඟ": "ng",
  "ච": "ch", "ඡ": "ch", "ජ": "j", "ඣ": "jh", "ඤ": "gn", "ඥ": "gn", "ඦ": "nj",
  "ට": "t", "ඨ": "t", "ඩ": "d", "ඪ": "d", "ණ": "n", "ඬ": "nd",
  "ත": "th", "ථ": "th", "ද": "d", "ධ": "dh", "න": "n", "ඳ": "nd",
  "ප": "p", "ඵ": "ph", "බ": "b", "භ": "bh", "ම": "m", "ඹ": "mb",
  "ය": "y", "ර": "r", "ල": "l", "ව": "w", "ශ": "sh", "ෂ": "sh", "ස": "s", "හ": "h", "ළ": "l", "ෆ": "f",
};
const VOWELS: Record<string, string> = {
  "අ": "a", "ආ": "a", "ඇ": "a", "ඈ": "a", "ඉ": "i", "ඊ": "i", "උ": "u", "ඌ": "u",
  "ඍ": "ru", "ඎ": "ru", "ඏ": "lu", "ඐ": "lu", "එ": "e", "ඒ": "e", "ඓ": "ai", "ඔ": "o", "ඕ": "o", "ඖ": "au",
};
const SIGNS: Record<string, string> = {
  "ා": "a", "ැ": "a", "ෑ": "a", "ි": "i", "ී": "i", "ු": "u", "ූ": "u", "ෘ": "ru", "ෲ": "ru",
  "ෟ": "lu", "ෳ": "lu", "ෙ": "e", "ේ": "e", "ෛ": "ai", "ො": "o", "ෝ": "o", "ෞ": "au",
};
const VIRAMA = "්";
const OTHER: Record<string, string> = { "ං": "n", "ඃ": "h", "ඁ": "n" };

export const SINHALA_RE = /[඀-෿]/;
export function hasSinhalaScript(s: string): boolean { return SINHALA_RE.test(s); }

export function romanize(text: string): string {
  const chars = Array.from(text.normalize("NFC").replace(/[‌‍]/g, ""));
  let out = "";
  for (let i = 0; i < chars.length; i++) {
    const c = chars[i];
    const cons = CONS[c];
    if (cons !== undefined) {
      const next = chars[i + 1];
      if (next === VIRAMA) { out += cons; i++; continue; }          // dead consonant
      if (next !== undefined && SIGNS[next] !== undefined) { out += cons + SIGNS[next]; i++; continue; }
      out += cons + "a";                                              // inherent vowel
      continue;
    }
    if (VOWELS[c] !== undefined) { out += VOWELS[c]; continue; }
    if (OTHER[c] !== undefined) { out += OTHER[c]; continue; }
    if (SIGNS[c] !== undefined || c === VIRAMA) continue;              // stray sign
    out += c;
  }
  return out;
}
