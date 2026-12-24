import { describe, expect, it } from "vitest";
import { dedupe, rrf, type Hit } from "../src/lib/rrf.ts";
import { buildPrompt, dateLabel, estimateTokens, parseFactsReply, summaryPrompt, systemCard } from "../src/lib/prompt.ts";

const NOW = 1_800_000_000;
const h = (id: string, ts: number, source: "fts" | "vector", text = id): Hit => ({ id, ts, source, text });

describe("rrf", () => {
  it("fuses two lists; an item in both ranks first", () => {
    const fts = [h("m:1", NOW - 10 * 86400, "fts"), h("m:2", NOW - 5 * 86400, "fts"), h("s:9", NOW - 400 * 86400, "fts")];
    const vec = [h("s:9", NOW - 400 * 86400, "vector"), h("m:2", NOW - 5 * 86400, "vector")];
    const out = rrf([fts, vec], { now: NOW });
    expect(out[0].id).toBe("m:2");          // in both lists, recent
    expect(out.map((o) => o.id)).toContain("s:9");
    expect(out.length).toBe(3);
  });
  it("recency breaks ties", () => {
    const a = [h("m:old", NOW - 365 * 86400, "fts")];
    const b = [h("m:new", NOW - 1 * 86400, "vector")];
    const out = rrf([a, b], { now: NOW });
    expect(out[0].id).toBe("m:new");
  });
  it("dedupe drops near-identical snippets and caps the count", () => {
    const out = dedupe(rrf([[h("m:1", NOW, "fts", "same text here"), h("m:2", NOW, "fts", "same text here"), h("m:3", NOW, "fts", "other")]], { now: NOW }), 5);
    expect(out.map((o) => o.id)).toEqual(["m:1", "m:3"]);
    expect(dedupe(rrf([[h("a", NOW, "fts", "a"), h("b", NOW, "fts", "b")]]), 1).length).toBe(1);
  });
});

describe("prompt builder", () => {
  const base = {
    subject: "Nuwan", owner: "Kamani", relation: "partner", channel: "whatsapp", now: NOW,
    styleCard: "Texts like Nuwan: short lines, lowercase.",
    memories: [{ ts: NOW - 86400, text: "they said: kandy trip next week" }, { ts: NOW - 40 * 86400, text: "I said: mata wada", correspondent: "Rohan" }],
    history: [{ role: "user" as const, content: "mokada karanne" }, { role: "assistant" as const, content: "nikan" }, { role: "user" as const, content: "enawada" }],
  };
  it("system card has the pieces in the subject's register", () => {
    const card = systemCard({ ...base, facts: ["Lives in Colombo"], summary: "notes here", mood: "sleepy" });
    expect(card).toContain("You are Nuwan, texting Kamani (partner) on whatsapp.");
    expect(card).toContain("Texts like Nuwan");
    expect(card).toContain("[You remember (yesterday): they said: kandy trip next week]");
    expect(card).toContain("with Rohan");
    expect(card).toContain("About you: Lives in Colombo.");
    expect(card).toContain("feeling sleepy");
    expect(card).toContain("notes here");
  });
  it("messages are system + history and fit the budget", () => {
    const p = buildPrompt(base);
    expect(p.messages[0].role).toBe("system");
    expect(p.messages.length).toBe(4);
    expect(p.tokens).toBeLessThan(3000);
    expect(p.droppedMemories + p.droppedTurns).toBe(0);
  });
  it("drops old memories first, then old turns, to meet a small budget", () => {
    const long = Array.from({ length: 30 }, (_, i) => ({ role: (i % 2 ? "assistant" : "user") as "user" | "assistant", content: "x".repeat(300) }));
    const p = buildPrompt({ ...base, history: long, maxInputTokens: 800 });
    expect(p.tokens).toBeLessThanOrEqual(820);
    expect(p.droppedMemories).toBe(0);           // two memories are kept; the long history is trimmed
    expect(p.droppedTurns).toBeGreaterThan(0);
    expect(p.messages[1].role).toBe("user");     // history never starts with the persona
    const many = Array.from({ length: 6 }, (_, i) => ({ ts: NOW - i * 86400, text: "memory " + i + " " + "y".repeat(200) }));
    const p2 = buildPrompt({ ...base, memories: many, history: long.slice(0, 4), maxInputTokens: 500 });
    expect(p2.droppedMemories).toBeGreaterThan(0);  // memories go first when the history is already short
    expect(p2.messages[0].content).toContain("memory 0");  // the newest memory survives
  });
  it("date labels", () => {
    expect(dateLabel(NOW, NOW)).toBe("today");
    expect(dateLabel(NOW - 86400, NOW)).toBe("yesterday");
    expect(dateLabel(NOW - 5 * 86400, NOW)).toBe("5 days ago");
    expect(dateLabel(NOW - 100 * 86400, NOW)).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(estimateTokens("a".repeat(35))).toBe(10);
  });
  it("summary and facts prompts", () => {
    const s = summaryPrompt("Nuwan", "old notes", [{ role: "user", content: "hi" }, { role: "assistant", content: "hello" }]);
    expect(s[1].content).toContain("old notes");
    expect(s[1].content).toContain("Nuwan: hello");
    expect(parseFactsReply('Sure: ["Trip to Kandy on Dec 5", "Likes kottu", ""] ok')).toEqual(["Trip to Kandy on Dec 5", "Likes kottu"]);
    expect(parseFactsReply("no json")).toEqual([]);
  });
});
