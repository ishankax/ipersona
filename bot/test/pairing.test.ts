import { describe, expect, it } from "vitest";
import { newCode, CODE_TTL } from "../src/pairing.ts";

describe("pairing codes", () => {
  it("are six digits and vary", () => {
    const codes = new Set(Array.from({ length: 50 }, () => newCode()));
    for (const c of codes) expect(c).toMatch(/^\d{6}$/);
    expect(codes.size).toBeGreaterThan(40);
    expect(CODE_TTL).toBe(600);
  });
});
