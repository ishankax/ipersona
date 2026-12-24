import { describe, expect, it } from "vitest";
import { captionPrompt, detectIntent, eligible, parseIntentReply, rank, type MediaRow } from "../src/media.ts";

const row = (o: Partial<MediaRow>): MediaRow => ({
  id: "x", persona: "p", kind: "photo", r2_key: "k", filename: "f.jpg", consent_level: 0, tags: "", bytes: 1,
  sent_count: 0, last_sent_ts: null, allowed: 1, consent_ref: "", ...o,
});

describe("media intent", () => {
  it("word list with Singlish variants", () => {
    expect(detectIntent("send me a pic")).toMatchObject({ wants: true, kind: "photo", sure: true });
    expect(detectIntent("photo ekak ewanna")).toMatchObject({ wants: true, kind: "photo", sure: true });
    expect(detectIntent("video eka dapan")).toMatchObject({ wants: true, kind: "video", sure: true });
    expect(detectIntent("mokada karanne")).toMatchObject({ wants: false });
    const i = detectIntent("that beach photo was nice");
    expect(i.wants).toBe(true);
    expect(i.sure).toBe(false);          // kind word but no asking word → ask the model
    expect(i.hints).toContain("beach");
    expect(i.hints).not.toContain("photo");
  });
  it("parses the model's JSON answer", () => {
    expect(parseIntentReply('{"wants_media": true, "kind": "video", "hints": ["kandy", "night"]}')).toMatchObject({ wants: true, kind: "video", hints: ["kandy", "night"] });
    expect(parseIntentReply('sure: {"wants_media": false, "kind": null, "hints": []}')!.wants).toBe(false);
    expect(parseIntentReply("nope")).toBeNull();
  });
});

describe("media rules", () => {
  it("only allowed rows; explicit >= 2 needs a consent_ref", () => {
    expect(eligible(row({}))).toBe(true);
    expect(eligible(row({ allowed: 0 }))).toBe(false);
    expect(eligible(row({ consent_level: 2 }))).toBe(false);
    expect(eligible(row({ consent_level: 2, consent_ref: "consent-2026-11-01" }))).toBe(true);
    expect(eligible(row({ consent_level: 3, consent_ref: "  " }))).toBe(false);
    expect(eligible(row({ kind: "document" }))).toBe(false);
  });
  it("ranks by hint matches on Singlish keys, then least recently sent", () => {
    const rows = [
      row({ id: "a", tags: "beach, sunset", sent_count: 2 }),
      row({ id: "b", tags: "home, sleepy", sent_count: 0 }),
      row({ id: "c", setting: "Beachh", sent_count: 0 }),       // key of "beachh" == key of "beach"
      row({ id: "d", tags: "beach", allowed: 0 }),               // never
    ];
    const r = rank(rows, ["beach"]);
    expect(r.map((x) => x.row.id)).toEqual(["c", "a", "b"]);   // c: match + unsent, a: match, b: no match
    expect(r[0].score).toBe(1);
    expect(r[2].score).toBe(0);
    const none = rank(rows, []);
    expect(none[0].row.id).toBe("b");                            // no hints: least sent, then id
  });
  it("caption prompt respects caption_style none", () => {
    expect(captionPrompt("Nuwan", row({ caption_style: "none" }), "pic?")).toBeNull();
    const p = captionPrompt("Nuwan", row({ setting: "beach", mood: "happy", caption_style: "teasing" }), "pic?");
    expect(p![0].content).toContain("beach, happy");
    expect(p![0].content).toContain("teasing");
  });
});
