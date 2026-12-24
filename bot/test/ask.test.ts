import { describe, expect, it } from "vitest";
import { askMessages, askRoutes, keywordQueries, keywords, looksRefused, ASK_DEFAULT_FALLBACK, ASK_DEFAULT_MODEL } from "../src/ask.ts";
import { chat } from "../src/lib/infer.ts";
import type { Env } from "../src/env.ts";

describe("/ask", () => {
  it("prompt carries dated, numbered excerpts and asks for frank, sourced answers", () => {
    const m = askMessages("Asha", "Nuwan", "did she mention kandy?", [
      { ts: 1768004000, text: "me: Mama Kandy enne naa", correspondent: "Nuwan Perera" },
    ]);
    expect(m[0].role).toBe("system");
    expect(m[0].content).toMatch(/consenting adult/);
    expect(m[0].content).toMatch(/without moralising/);
    expect(m[0].content).toMatch(/say so plainly instead of guessing/);
    expect(m[1].content).toContain("[1] 2026-01-10");
    expect(m[1].content).toContain("Question: did she mention kandy?");
  });

  it("tries the own GPU first, then the hosted model; private routing on by default", () => {
    const none = askRoutes({} as Env);
    expect(none).toEqual([]);
    const both = askRoutes({ INFER_URL: "https://gpu/v1", INFER_API_KEY: "g", ASK_GPU_MODEL: "dolphin", ASK_API_KEY: "k" } as Env);
    expect(both.map((r) => r.label)).toEqual(["own GPU", `hosted: ${ASK_DEFAULT_MODEL}`, `hosted: ${ASK_DEFAULT_FALLBACK}`]);
    expect(both[0].opts.retries).toBe(0);
    expect(both[1].opts.extraBody).toEqual({ provider: { data_collection: "deny" } });
    const open = askRoutes({ ASK_API_KEY: "k", ASK_PRIVATE: "0", ASK_MODEL: "x/y", ASK_FALLBACK_MODEL: "" } as Env);
    expect(open.length).toBe(1);
    expect(open[0].opts.model).toBe("x/y");
    expect(open[0].opts.extraBody).toEqual({});
  });

  it("hosted requests send only the given sampling plus the extra body", async () => {
    let sent: any;
    const f = (async (_u: any, init: any) => { sent = JSON.parse(init.body); return new Response(JSON.stringify({ choices: [{ message: { content: "yes" } }] })); }) as unknown as typeof fetch;
    const r = await chat([{ role: "user", content: "q" }], { url: "https://x/v1", model: "m", fetchFn: f, plainSampling: true,
      sampling: { temperature: 0.3, max_tokens: 600 }, extraBody: { provider: { data_collection: "deny" } } });
    expect(r.text).toBe("yes");
    expect(sent.min_p).toBeUndefined();
    expect(sent.stop).toBeUndefined();
    expect(sent.temperature).toBe(0.3);
    expect(sent.provider).toEqual({ data_collection: "deny" });
  });
  it("keeps only topic words of a question", () => {
    expect(keywords("Did Asha ever talk about coming to Kandy? What did she say and when?", ["Asha", "Nuwan Perera"]))
      .toEqual(["coming", "kandy"]);
    expect(keywords("mama oyage birthday eka kiyala kiwwada 2023?", [])).toEqual(["birthday", "kiwwada", "2023"]);
    const q = keywordQueries(["coming", "kandy"]);
    expect(q.all).toContain(" AND ");
    expect(q.any).toContain(" OR ");
    expect(keywordQueries([])).toEqual({ all: "", any: "" });
  });
  it("spots refusals so the uncensored fallback can answer", () => {
    expect(looksRefused("I'm sorry, but I can't help with that.")).toBe(true);
    expect(looksRefused("I cannot provide that information.")).toBe(true);
    expect(looksRefused("Yes — on 2024-05-08 she asked whether you were in Kandy ([4]).")).toBe(false);
  });
});
