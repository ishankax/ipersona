import { describe, expect, it, vi } from "vitest";
import { TursoDb, fromHrana, httpUrl, toHrana } from "../src/lib/turso.ts";
import { db, hasModel, storeName, type Env } from "../src/env.ts";
import { displayName, noModelText } from "../src/turn.ts";
import { wellFormed } from "../src/memory.ts";

function fakeFetch(result: unknown, status = 200) {
  const calls: { url: string; body: any }[] = [];
  const f = vi.fn(async (url: any, init: any) => {
    calls.push({ url: String(url), body: JSON.parse(init.body) });
    return new Response(JSON.stringify({ results: [{ type: "ok", response: { type: "execute", result } }, { type: "ok", response: { type: "close" } }] }), { status });
  }) as unknown as typeof fetch;
  return { f, calls };
}

describe("turso client", () => {
  it("maps libsql:// to https:// and sends Hrana args", async () => {
    expect(httpUrl("libsql://x.turso.io/")).toBe("https://x.turso.io");
    const { f, calls } = fakeFetch({ cols: [{ name: "id" }, { name: "text" }, { name: "f" }, { name: "n" }],
      rows: [[{ type: "integer", value: "7" }, { type: "text", value: "hi" }, { type: "float", value: 1.5 }, { type: "null" }]],
      affected_row_count: 0, last_insert_rowid: null, rows_read: 1 });
    const t = new TursoDb("libsql://x.turso.io", "tok", f);
    const r = await t.prepare("SELECT * FROM m WHERE persona = ? AND ts > ?").bind("asha", 42).all<{ id: number; text: string; f: number; n: null }>();
    expect(r.results).toEqual([{ id: 7, text: "hi", f: 1.5, n: null }]);
    expect(r.meta.rows_read).toBe(1);
    expect(calls[0].url).toBe("https://x.turso.io/v2/pipeline");
    expect(calls[0].body.requests[0].stmt.args).toEqual([{ type: "text", value: "asha" }, { type: "integer", value: "42" }]);
    expect(calls[0].body.requests[1]).toEqual({ type: "close" });
  });
  it("first() returns null on no rows; run() exposes changes and last_row_id", async () => {
    const empty = fakeFetch({ cols: [{ name: "x" }], rows: [], affected_row_count: 0, last_insert_rowid: null });
    expect(await new TursoDb("libsql://x", "t", empty.f).prepare("SELECT 1 WHERE 0").first()).toBeNull();
    const ins = fakeFetch({ cols: [], rows: [], affected_row_count: 1, last_insert_rowid: "123", rows_written: 2 });
    const r = await new TursoDb("libsql://x", "t", ins.f).prepare("INSERT INTO m(text) VALUES (?)").bind("a").run();
    expect(r.meta.last_row_id).toBe(123);
    expect(r.meta.changes).toBe(1);
  });
  it("throws with the SQL on an error result", async () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ results: [{ type: "error", error: { message: "no such table: zz" } }] }))) as unknown as typeof fetch;
    await expect(new TursoDb("libsql://x", "t", f).prepare("SELECT * FROM zz").all()).rejects.toThrow(/no such table/);
  });
  it("value conversion round-trips the SQLite types", () => {
    expect(toHrana(null)).toEqual({ type: "null" });
    expect(toHrana(true)).toEqual({ type: "integer", value: "1" });
    expect(toHrana(2.5)).toEqual({ type: "float", value: 2.5 });
    expect(fromHrana({ type: "integer", value: "99999999999999999999" })).toBe("99999999999999999999");  // beyond safe int: kept as text
  });
  it("batch() sends every statement in one request and returns one result each", async () => {
    const calls: any[] = [];
    const f = (async (_u: any, init: any) => {
      const body = JSON.parse(init.body); calls.push(body);
      const n = body.requests.length - 1;
      return new Response(JSON.stringify({ results: [
        ...Array.from({ length: n }, (_, i) => ({ type: "ok", response: { type: "execute", result: { cols: [], rows: [], affected_row_count: 1, last_insert_rowid: String(i + 1) } } })),
        { type: "ok", response: { type: "close" } }] }));
    }) as unknown as typeof fetch;
    const t = new TursoDb("libsql://x", "t", f);
    const res = await t.batch([1, 2, 3].map((i) => t.prepare("UPDATE s SET e = ? WHERE id = ?").bind(9, i)));
    expect(calls.length).toBe(1);
    expect(calls[0].requests.length).toBe(4);
    expect(res.map((r) => r.meta.last_row_id)).toEqual([1, 2, 3]);
    expect(await t.batch([])).toEqual([]);
  });
  it("db(env) picks Turso only when both the URL and the token are set", () => {
    const env = { DB: { prepare: () => ({}) }, TURSO_URL: "libsql://x", TURSO_AUTH_TOKEN: "" } as unknown as Env;
    expect(storeName(env)).toBe("d1");
    expect(db(env)).toBe(env.DB);
    const env2 = { ...env, TURSO_AUTH_TOKEN: "t" } as Env;
    expect(storeName(env2)).toBe("turso");
    expect(db(env2)).toBeInstanceOf(TursoDb);
  });
});

describe("several personas", () => {
  it("display names come back as the folder names the training used", () => {
    expect(displayName("chathu_dilki")).toBe("Chathu Dilki");
    expect(displayName("asha")).toBe("Asha");
    expect(displayName("")).toBe("the subject");
  });
  it("only personas listed in PERSONA_MODELS chat once the map is set", () => {
    const one = { PERSONA_MODELS: "" } as Env;
    expect(hasModel(one, "anyone")).toBe(true);
    const env = { PERSONA_MODELS: "asha=ipersona, Bimali = me/ipersona-bimali" } as Env;
    expect(hasModel(env, "asha")).toBe(true);
    expect(hasModel(env, "bimali")).toBe(true);
    expect(hasModel(env, "fathima")).toBe(false);
    expect(noModelText("chathu_dilki")).toContain("Chathu Dilki is not trained");
  });
});

describe("embedding text", () => {
  it("replaces half emojis, keeps whole ones", () => {
    expect(wellFormed("ok \uD83D")).toBe("ok \uFFFD");
    expect(wellFormed("\uDE00 x")).toBe("\uFFFD x");
    expect(wellFormed("haha 😂 ane")).toBe("haha 😂 ane");
    expect(() => JSON.stringify({ t: wellFormed("a\uD83Db") })).not.toThrow();
  });
});
