import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { ftsQuery, keyText, keyToken, skeletonText, stripDecorations, tokenize } from "../src/lib/singlish.ts";

const cases = JSON.parse(readFileSync(new URL("./fixtures/normalize_cases.json", import.meta.url).pathname, "utf-8")) as
  { text: string; key: string; skeleton: string; tokens: string[]; emoji: string[] }[];

describe("singlish port matches the Python implementation", () => {
  for (const c of cases) {
    it(JSON.stringify(c.text), () => {
      expect(tokenize(c.text)).toEqual(c.tokens);
      expect(keyText(c.text)).toBe(c.key);
      expect(skeletonText(c.text)).toBe(c.skeleton);
      expect(stripDecorations(c.text).emoji).toEqual(c.emoji);
    });
  }
  it("variant spellings share a key", () => {
    expect(keyToken("kawada")).toBe(keyToken("kewada"));
    expect(keyToken("machang")).toBe(keyToken("machan"));
    expect(keyToken("aiyooo")).toBe(keyToken("aiyo"));
  });
  it("fts query uses typed word and key, all words required", () => {
    const q = ftsQuery("Kewada enne?");
    expect(q).toContain('text:"kewada"*');
    expect(q).toContain('key:"kavada"*');
    expect(q.split(" AND ").length).toBe(2);
    expect(ftsQuery("!!! ???")).toBe("");
    expect(ftsQuery('say "hi"')).toContain('text:"hi"*');
  });
});
