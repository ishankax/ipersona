import { describe, expect, it, vi } from "vitest";
import { cleanReply, splitReply, Telegram, typingDelayMs } from "../src/lib/telegram.ts";
import { chat } from "../src/lib/infer.ts";
import { parseCommand } from "../src/commands.ts";
import { detectIntent } from "../src/media.ts";
import { tokenEquals } from "../src/access.ts";
import { inferTarget, type Env } from "../src/env.ts";
import { friendlyError } from "../src/do.ts";

describe("per-persona inference target", () => {
  const base = { INFER_URL: "https://main/v1", INFER_API_KEY: "k0", INFER_MODEL: "ipersona" } as unknown as Env;
  it("falls back to the shared endpoint and model", () => {
    expect(inferTarget(base, "asha")).toEqual({ url: "https://main/v1", apiKey: "k0", model: "ipersona" });
    expect(inferTarget({ ...base, INFER_MODEL: "" } as Env, "x").model).toBe("ipersona");
  });
  it("maps a model per persona, with an optional endpoint after @", () => {
    const env = { ...base, PERSONA_MODELS: "asha=me/ipersona-asha, Chathu_S = me/ipersona-chathu@https://other/v1 ,bad" } as Env;
    expect(inferTarget(env, "asha")).toEqual({ url: "https://main/v1", apiKey: "k0", model: "me/ipersona-asha" });
    expect(inferTarget(env, "chathu_s")).toEqual({ url: "https://other/v1", apiKey: "k0", model: "me/ipersona-chathu" });
    expect(inferTarget(env, "bimali").model).toBe("ipersona");
  });
  it("a per-persona secret overrides the shared key", () => {
    const env = { ...base, PERSONA_MODELS: "chathu_s=m@https://other/v1", INFER_API_KEY_CHATHU_S: "k1" } as unknown as Env;
    expect(inferTarget(env, "chathu_s").apiKey).toBe("k1");
    expect(inferTarget(env, "asha").apiKey).toBe("k0");
  });
});

describe("reply splitting", () => {
  it("one Telegram message per line, pauses on ellipsis lines", () => {
    const parts = splitReply("ow machan 😂\n...\nheta enne\n\n");
    expect(parts.map((p) => p.text)).toEqual(["ow machan 😂", "heta enne"]);
    expect(parts[0].pauseMs).toBeGreaterThan(2500);
    expect(parts[1].pauseMs).toBeGreaterThanOrEqual(900);
    expect(parts[1].pauseMs).toBeLessThanOrEqual(3000);
  });
  it("caps the number of parts", () => {
    const parts = splitReply(Array.from({ length: 10 }, (_, i) => "l" + i).join("\n"));
    expect(parts.length).toBe(6);
    expect(parts[5].text).toContain("l9");
  });
  it("delay grows with length but stays within 1–3 s", () => {
    expect(typingDelayMs("ok")).toBeLessThan(typingDelayMs("a much longer line of text here"));
    expect(typingDelayMs("x".repeat(500))).toBe(3000);
  });
  it("cleanReply strips template leftovers and role labels", () => {
    expect(cleanReply("assistant: hari hari<|eot_id|>")).toBe("hari hari");
    expect(cleanReply("<start_of_turn>model\nenna<end_of_turn>")).toBe("enna");
  });
});

describe("infer client", () => {
  const ok = (text: string) => new Response(JSON.stringify({ choices: [{ message: { content: text } }], usage: { prompt_tokens: 50, completion_tokens: 7 } }), { status: 200 });
  it("retries on 503 and fires onSlow once", async () => {
    let calls = 0;
    const fetchFn = vi.fn(async () => (++calls < 3 ? new Response("waking", { status: 503 }) : ok("ow")));
    const slow = vi.fn();
    const r = await chat([{ role: "user", content: "hi" }], { url: "http://x/v1", model: "m", fetchFn: fetchFn as any, onSlow: slow, slowAfterMs: 1, retries: 2 });
    expect(r.text).toBe("ow");
    expect(r.attempts).toBe(3);
    expect(r.completionTokens).toBe(7);
    expect(fetchFn).toHaveBeenCalledTimes(3);
    expect((fetchFn.mock.calls[0] as any)[1].headers.Authorization).toBeUndefined();
  }, 20000);
  it("sends the key, the sampling and the stop list; gives up after retries", async () => {
    const fetchFn = vi.fn(async () => new Response("x", { status: 503 }));
    await expect(chat([{ role: "user", content: "hi" }], { url: "http://x/v1/", apiKey: "K", model: "m", fetchFn: fetchFn as any, retries: 1 })).rejects.toThrow(/503/);
    const [url, init] = fetchFn.mock.calls[0] as any;
    expect(url).toBe("http://x/v1/chat/completions");
    expect(init.headers.Authorization).toBe("Bearer K");
    const body = JSON.parse(init.body);
    expect(body.temperature).toBe(0.9);
    expect(body.stop).toContain("<|eot_id|>");
  }, 20000);
  it("does not retry a 4xx", async () => {
    const fetchFn = vi.fn(async () => new Response("bad", { status: 401 }));
    await expect(chat([{ role: "user", content: "hi" }], { url: "http://x/v1", model: "m", fetchFn: fetchFn as any })).rejects.toThrow(/401/);
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });
});

describe("telegram api wrapper", () => {
  it("posts JSON to the bot method and unwraps result", async () => {
    const fetchFn = vi.fn(async (url: string) => new Response(JSON.stringify({ ok: true, result: { message_id: 7, url } }), { status: 200 }));
    const tg = new Telegram("TOKEN", fetchFn as any);
    const r = await tg.sendMessage(5, "hi");
    expect(r.message_id).toBe(7);
    expect((fetchFn.mock.calls[0] as any)[0]).toBe("https://api.telegram.org/botTOKEN/sendMessage");
    expect(JSON.parse((fetchFn.mock.calls[0] as any)[1].body)).toEqual({ chat_id: 5, text: "hi" });
  });
  it("throws on a telegram error", async () => {
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ ok: false, description: "nope" }), { status: 400 }));
    await expect(new Telegram("T", fetchFn as any).sendMessage(1, "x")).rejects.toThrow(/sendMessage: 400/);
  });
});

describe("commands and media intent", () => {
  it("parses commands with and without args and @botname", () => {
    expect(parseCommand("/persona fathima")).toEqual({ cmd: "persona", arg: "fathima" });
    expect(parseCommand("/help@ipersona_bot")).toEqual({ cmd: "help", arg: "" });
    expect(parseCommand("/ask when did we go to kandy?")).toEqual({ cmd: "ask", arg: "when did we go to kandy?" });
    expect(parseCommand("hello /there")).toBeNull();
  });
  it("detects photo / video requests", () => {
    expect(detectIntent("send me a photo").kind).toBe("photo");
    expect(detectIntent("video ekak ewanna").kind).toBe("video");
    expect(detectIntent("mokada karanne").wants).toBe(false);
  });
  it("token compare", () => {
    expect(tokenEquals("abc", "abc")).toBe(true);
    expect(tokenEquals("abc", "abd")).toBe(false);
    expect(tokenEquals("", "")).toBe(false);
    expect(tokenEquals(undefined, "x")).toBe(false);
  });
});

describe("error messages", () => {
  it("explains a stopped GPU server in plain words", () => {
    expect(friendlyError(new Error("endpoint 521: error code: 521"))).toContain("model server is off");
    expect(friendlyError(new Error("endpoint 503: Service Unavailable"))).toContain("model server is off");
    expect(friendlyError(new Error("fetch failed"))).toContain("model server is off");
    expect(friendlyError(new Error("endpoint 401: bad key"))).toContain("INFER_API_KEY");
    expect(friendlyError(new Error("D1_ERROR: x"))).toContain("bot error");
  });
});
