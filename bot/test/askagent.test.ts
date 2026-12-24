import { describe, expect, it } from "vitest";
import { day, parseAction, parseDay, stampLocal } from "../src/askagent.ts";

describe("ask agent", () => {
  it("reads one JSON action even with prose or code fences around it", () => {
    expect(parseAction('{"tool":"find","args":{"words":"kandy"}}')).toEqual({ tool: "find", args: { words: "kandy" } });
    expect(parseAction('Sure:\n```json\n{"answer":"yes","sources":[12]}\n```')).toEqual({ answer: "yes", sources: [12] });
    expect(parseAction("no json here")).toBeNull();
  });
  it("dates are Sri Lanka time both ways", () => {
    const t = parseDay("2024-05-08")!;
    expect(day(t)).toBe("2024-05-08");
    expect(stampLocal(t)).toBe("2024-05-08 00:00");
    expect(parseDay("2024", true)! - parseDay("2024")!).toBe(366 * 86400);
    expect(parseDay("nonsense")).toBeUndefined();
  });
});
