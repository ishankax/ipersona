import { describe, expect, it } from "vitest";
import { romanize } from "../src/lib/sinhala.ts";
import { keyToken, ftsQuery } from "../src/lib/singlish.ts";

describe("Sinhala script ↔ Singlish letters", () => {
  it("romanizes the way people type Singlish", () => {
    expect(romanize("බබා")).toBe("baba");
    expect(romanize("ඔයගෙ")).toBe("oyage");
    expect(romanize("මට")).toBe("mata");
    expect(romanize("කොහෙද")).toBe("koheda");
    expect(romanize("ගෙදර")).toBe("gedara");
    expect(romanize("නින්ද")).toBe("ninda");
    expect(romanize("hari 😘")).toBe("hari 😘");
  });
  it("Sinhala script and Singlish spellings share a key", () => {
    const pairs: [string, string][] = [["බබා", "baba"], ["ඔයගෙ", "oyage"], ["කොහෙද", "koheda"], ["ගෙදර", "gedara"], ["නින්ද", "ninda"]];
    for (const [si, la] of pairs) expect(keyToken(si)).toBe(keyToken(la));
  });
  it("a Sinhala-script query also searches the Singlish key", () => {
    expect(ftsQuery("ගෙදර")).toContain(`key:"${keyToken("gedara")}"`);
  });
});
