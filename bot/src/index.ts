/** iPersona Worker: Telegram webhook, web app, admin endpoints, nightly cron. */
import type { Env } from "./env.ts";
import { allowedUsers, db, inferTarget, intVar, now, personas, storeName } from "./env.ts";
import { Telegram, type TgUpdate } from "./lib/telegram.ts";
import { verifyAccessJwt, tokenEquals } from "./access.ts";
import { APP_HTML } from "./app_page.ts";
import { runTurn } from "./turn.ts";
import { askAbout } from "./ask.ts";
import { appApi } from "./appapi.ts";
import { createPairCode, redeemPairCode } from "./pairing.ts";
import { embedChunks } from "./find.ts";
import * as mem from "./memory.ts";
import { listMedia, markSent } from "./media.ts";
import { chat as infer } from "./lib/infer.ts";
import { factsPrompt, parseFactsReply } from "./lib/prompt.ts";
import { cleanReply } from "./lib/telegram.ts";
export { ChatSession } from "./do.ts";

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });

// ---- auth for /app ---------------------------------------------------------------

async function appUser(req: Request, env: Env): Promise<string | null> {
  if (env.ACCESS_AUD && env.ACCESS_TEAM) {
    const jwt = req.headers.get("Cf-Access-Jwt-Assertion") || (req.headers.get("cookie") || "").match(/CF_Authorization=([^;]+)/)?.[1];
    if (!jwt) return null;
    return verifyAccessJwt(jwt, env.ACCESS_TEAM, env.ACCESS_AUD).catch(() => null);
  }
  // Fallback when Access is not configured: the ADMIN_TOKEN as a cookie or bearer.
  const bearer = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  const cookie = (req.headers.get("cookie") || "").match(/ipersona_token=([^;]+)/)?.[1];
  if (env.ADMIN_TOKEN && (tokenEquals(bearer, env.ADMIN_TOKEN) || tokenEquals(cookie, env.ADMIN_TOKEN))) return "owner";
  return null;
}

function isAdmin(req: Request, env: Env): boolean {
  const bearer = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  return !!env.ADMIN_TOKEN && tokenEquals(bearer, env.ADMIN_TOKEN);
}

// ---- telegram ---------------------------------------------------------------------

async function webhook(req: Request, env: Env): Promise<Response> {
  if (req.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) return new Response("forbidden", { status: 403 });
  const update = await req.json<TgUpdate>().catch(() => null);
  const msg = update?.message;
  if (!msg?.from) return new Response("ok");
  const allowed = allowedUsers(env);
  if (!allowed.has(msg.from.id)) {
    // Silently ignore strangers; tell the owner once per stranger would leak the bot's existence — do nothing.
    return new Response("ok");
  }
  const text = (msg.text ?? msg.caption ?? "").trim();
  if (!text) {
    if (msg.voice || msg.photo) {
      const tg = new Telegram(env.BOT_TOKEN);
      await tg.sendMessage(msg.chat.id, msg.voice ? "(voice notes come in a later phase — type it for now 🙂)" : "(photos from you are not stored yet)");
    }
    return new Response("ok");
  }
  const id = env.CHAT.idFromName(String(msg.chat.id));
  await env.CHAT.get(id).fetch("https://do/enqueue", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ chatId: String(msg.chat.id), text, ts: msg.date }),
  });
  return new Response("ok");
}

// ---- web app ----------------------------------------------------------------------

async function app(req: Request, env: Env, url: URL): Promise<Response> {
  if (url.pathname === "/app/login" && req.method === "POST") {
    const form = await req.formData();
    const token = String(form.get("token") ?? "");
    if (!env.ADMIN_TOKEN || !tokenEquals(token, env.ADMIN_TOKEN)) return new Response("wrong token", { status: 403 });
    return new Response(null, { status: 302, headers: { location: "/app", "set-cookie": `ipersona_token=${token}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=2592000` } });
  }
  if (url.pathname === "/app/pair" && req.method === "POST") return redeemPairCode(req, env);   // no auth: the code IS the auth
  const user = await appUser(req, env);
  if (!user) {
    if (url.pathname === "/app" && !env.ACCESS_AUD) {
      return new Response(`<form method="post" action="/app/login" style="font-family:sans-serif;padding:40px"><input name="token" type="password" placeholder="admin token" autofocus> <button>enter</button></form>`, { status: 401, headers: { "content-type": "text/html" } });
    }
    return json({ error: "unauthorized" }, 401);
  }
  if (url.pathname.startsWith("/app/api/v2/")) return appApi(req, env, url);
  const chatId = `web:${user}`;
  if (url.pathname === "/app") return new Response(APP_HTML, { headers: { "content-type": "text/html; charset=utf-8" } });
  if (url.pathname === "/app/api/state") {
    const state = await mem.chatState(env, chatId);
    const history = await db(env).prepare("SELECT role, text, ts FROM messages WHERE persona = ? AND chat_id = ? ORDER BY ts DESC, id DESC LIMIT 100").bind(state.persona, chatId).all<{ role: string; text: string; ts: number }>();
    return json({ email: user, persona: state.persona, personas: personas(env), history: history.results.reverse() });
  }
  if (url.pathname === "/app/api/persona" && req.method === "POST") {
    const b = await req.json<{ persona: string }>();
    if (!personas(env).includes(b.persona)) return json({ error: "unknown persona" }, 400);
    await mem.setChat(env, chatId, { persona: b.persona, turns_since_summary: 0 });
    return json({ ok: true });
  }
  if (url.pathname === "/app/api/chat" && req.method === "POST") {
    const b = await req.json<{ text: string }>();
    const text = (b.text ?? "").trim();
    if (!text) return json({ error: "empty" }, 400);
    try {
      const r = await runTurn(env, { chatId, userText: text, source: "web", channel: "web" });
      if (r.media) await markSent(env, r.media, chatId, r.hints ?? [], r.caption ?? "", "web").catch(() => undefined);
      return json({ parts: r.parts, media: r.media ? { id: r.media.id, kind: r.media.kind, caption: r.caption ?? "" } : null, ms: r.ms, persona: r.persona });
    } catch (e) {
      return json({ error: String(e).slice(0, 200) }, 502);
    }
  }
  if (url.pathname === "/app/api/media") {
    const state = await mem.chatState(env, chatId);
    const rows = await listMedia(env, state.persona, 2);
    return json({ media: rows.map((r) => ({ id: r.id, kind: r.kind, filename: r.filename, tags: r.tags })) });
  }
  return json({ error: "not found" }, 404);
}

async function media(req: Request, env: Env, id: string): Promise<Response> {
  const user = await appUser(req, env);
  if (!user) return new Response("unauthorized", { status: 401 });
  const row = await db(env).prepare("SELECT * FROM media WHERE id = ?").bind(id).first<any>();
  if (!row) return new Response("not found", { status: 404 });
  const obj = await env.MEDIA.get(row.r2_key);
  if (!obj) return new Response("missing", { status: 404 });
  const h = new Headers();
  obj.writeHttpMetadata(h);
  h.set("cache-control", "private, max-age=3600");
  return new Response(obj.body, { headers: h });
}

// ---- admin (owner's scripts) -------------------------------------------------------

async function admin(req: Request, env: Env, url: URL): Promise<Response> {
  if (!isAdmin(req, env)) return json({ error: "unauthorized" }, 401);
  if (url.pathname === "/admin/pair" && req.method === "POST") return createPairCode(env);
  if (url.pathname === "/admin/embed-chunks" && req.method === "POST") {
    try { return json({ embedded: await embedChunks(env, intVar(url.searchParams.get("limit") ?? "", 200)) }); }
    catch (e) { return json({ error: String(e).slice(0, 300) }, 500); }
  }
  if (url.pathname === "/admin/ask" && req.method === "POST") {
    // Test /ask without Telegram: {"persona": "asha", "question": "…"} → the same answer text.
    const b = await req.json<{ persona: string; question: string; model?: string }>();
    if (!personas(env).includes(b.persona)) return json({ error: "unknown persona" }, 400);
    return json({ answer: await askAbout(env, b.persona, b.question, b.model) });
  }
  if (url.pathname === "/admin/ai-check") {
    // One tiny embedding: shows whether Workers AI answers (e.g. the free daily neuron quota).
    try {
      const v = await mem.embed(env, ["ayubowan"]);
      return json({ ok: true, dims: v[0]?.length ?? 0 });
    } catch (e) {
      return json({ ok: false, error: String(e).slice(0, 400) }, 500);
    }
  }
  if (url.pathname === "/admin/embed" && req.method === "POST") {
    try {
      const n = await mem.embedBacklog(env, intVar(url.searchParams.get("limit") ?? "", 50));
      return json({ embedded: n });
    } catch (e) {
      return json({ error: String(e).slice(0, 400) }, 500);   // e.g. the free Workers AI daily quota
    }
  }
  if (url.pathname === "/admin/style-card" && req.method === "POST") {
    const b = await req.json<{ persona: string; text: string }>();
    await db(env).prepare("INSERT INTO style_cards (persona, text, updated_ts) VALUES (?,?,?) ON CONFLICT(persona) DO UPDATE SET text = excluded.text, updated_ts = excluded.updated_ts").bind(b.persona, b.text, now()).run();
    return json({ ok: true });
  }
  if (url.pathname === "/admin/facts" && req.method === "POST") {
    const b = await req.json<{ persona: string; facts: string[] }>();
    const n = await mem.addFacts(env, b.persona, b.facts, "profile", 0.9);
    return json({ added: n });
  }
  if (url.pathname === "/admin/set-webhook" && req.method === "POST") {
    const tg = new Telegram(env.BOT_TOKEN);
    const r = await tg.setWebhook(`${url.origin}/webhook`, env.WEBHOOK_SECRET);
    return json({ ok: true, result: r });
  }
  if (url.pathname === "/admin/health") {
    const c = await db(env).prepare("SELECT MAX(id) AS n FROM messages").first<{ n: number }>();   // 1 row read, not a full count
    const targets = Object.fromEntries(personas(env).map((p) => { const t = inferTarget(env, p); return [p, { model: t.model, endpoint: !!t.url }]; }));
    return json({ ok: true, store: storeName(env), messages: c?.n ?? 0, personas: personas(env), infer: !!env.INFER_URL, targets });
  }
  return json({ error: "not found" }, 404);
}

// ---- cron: nightly facts + vector backlog ---------------------------------------------

async function nightly(env: Env): Promise<void> {
  // Up to 5 × 200 sessions a night (≈ 450 neurons per 1,000 sessions; ~20 subrequests), so a
  // backlog left by an import or by the free 10k-neuron daily cap clears itself.
  for (let i = 0; i < 5; i++) {
    const n = await mem.embedBacklog(env, 200).catch(() => 0);
    if (!n) break;
  }
  for (let i = 0; i < 5; i++) {
    const n = await embedChunks(env, 200).catch(() => 0);
    if (!n) break;
  }
  const since = now() - 86400;
  for (const persona of personas(env)) {
    const rows = await db(env).prepare("SELECT id, role, text FROM messages WHERE persona = ? AND ts >= ? AND source != 'history' ORDER BY ts LIMIT 400").bind(persona, since).all<{ id: number; role: string; text: string }>();
    if (rows.results.length < 6) continue;
    try {
      const r = await infer(factsPrompt(persona, rows.results.map((m) => ({ role: m.role === "assistant" ? "assistant" : "user", content: m.text }))), {
        ...inferTarget(env, persona), retries: 1, sampling: { temperature: 0.2, max_tokens: 400 },
      });
      const facts = parseFactsReply(cleanReply(r.text));
      const ids = rows.results.map((m) => m.id);
      await mem.addFacts(env, persona, facts, `chat:${ids[0]}-${ids[ids.length - 1]}`, 0.6);
    } catch { /* next night */ }
  }
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    if (url.pathname === "/webhook" && req.method === "POST") return webhook(req, env);
    if (url.pathname === "/app" || url.pathname.startsWith("/app/")) return app(req, env, url);
    if (url.pathname.startsWith("/media/")) return media(req, env, url.pathname.slice(7));
    if (url.pathname.startsWith("/admin/")) return admin(req, env, url);
    if (url.pathname === "/") return new Response("ipersona", { status: 200 });
    return new Response("not found", { status: 404 });
  },
  async scheduled(_ev: ScheduledEvent, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(nightly(env));
  },
};
