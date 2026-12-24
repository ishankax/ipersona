/** API for the Android app: /app/api/v2/*. Auth is the same as the web app (Bearer ADMIN_TOKEN).
 *
 *  One shared live history per person (Telegram + app). The app talks to a chosen person
 *  directly; its chat state (mood, paused) lives under chat id "app:<persona>".
 */
import type { Env } from "./env.ts";
import { db, hasModel, now, personas, storeName } from "./env.ts";
import * as mem from "./memory.ts";
import { runTurn, displayName } from "./turn.ts";
import { askDetailed, gatherExcerpts } from "./ask.ts";
import { markSent } from "./media.ts";
import { around, findMeaning, findWords } from "./find.ts";
import { generateBio } from "./bio.ts";

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json; charset=utf-8" } });
const appChat = (persona: string) => `app:${persona}`;
const MAX_UPLOAD = 95 * 1024 * 1024;   // Workers Paid accepts 100 MB request bodies

function kindOf(mime: string): string {
  if (mime.startsWith("image/")) return "photo";
  if (mime.startsWith("video/")) return "video";
  if (mime.startsWith("audio/")) return "audio";
  return "file";
}

function mediaOf(ref: string): { kind: string; url: string } | null {
  if (!ref) return null;
  if (ref.startsWith("upload:")) return { kind: "upload", url: `/app/api/v2/upload/${encodeURIComponent(ref.slice(7))}` };
  if (ref.startsWith("media:")) return { kind: "media", url: `/media/${encodeURIComponent(ref.slice(6))}` };
  return null;
}

function needPersona(env: Env, p: string | null | undefined): string | null {
  const id = (p ?? "").trim().toLowerCase();
  return personas(env).includes(id) ? id : null;
}

async function profileRow(env: Env, persona: string) {
  return db(env).prepare("SELECT display_name, about, photo_key, updated_ts, bio, bio_ts, bio_model FROM persona_profiles WHERE persona = ?").bind(persona)
    .first<{ display_name: string; about: string; photo_key: string; updated_ts: number; bio: string; bio_ts: number; bio_model: string }>();
}

export async function appApi(req: Request, env: Env, url: URL): Promise<Response> {
  const path = url.pathname.slice("/app/api/v2/".length);
  const q = url.searchParams;

  // ---- people: the list screen ------------------------------------------------------
  if (path === "people") {
    const list = personas(env);
    const store = db(env);
    const res = await store.batch<any>(list.flatMap((p) => [
      store.prepare("SELECT display_name, about, photo_key, updated_ts FROM persona_profiles WHERE persona = ?").bind(p),
      store.prepare("SELECT id, role, text, ts, media_ref FROM messages WHERE persona = ? AND source != 'history' ORDER BY ts DESC LIMIT 1").bind(p),
      store.prepare("SELECT SUM(n_messages) AS n, MIN(start_ts) AS first_ts, MAX(end_ts) AS last_ts FROM sessions WHERE persona = ?").bind(p),
    ]));
    const people = list.map((p, i) => {
      const prof = res[i * 3]?.results?.[0];
      const last = res[i * 3 + 1]?.results?.[0];
      const st = res[i * 3 + 2]?.results?.[0];
      return {
        id: p, name: prof?.display_name || displayName(p), about: prof?.about || "",
        photo: prof?.photo_key ? `/app/api/v2/photo/${p}?v=${prof.updated_ts}` : "",
        can_chat: hasModel(env, p),
        last: last ? { role: last.role, text: last.text, ts: last.ts, media: !!last.media_ref } : null,
        messages: st?.n ?? 0, first_ts: st?.first_ts ?? 0, last_history_ts: st?.last_ts ?? 0,
      };
    });
    people.sort((a, b) => (b.last?.ts ?? 0) - (a.last?.ts ?? 0) || b.messages - a.messages);
    return json({ people, default: env.DEFAULT_PERSONA, owner: env.OWNER_NAME || "me" });
  }

  // ---- history: the shared live conversation, paged backwards --------------------------
  if (path === "history") {
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const limit = Math.min(200, Math.max(1, parseInt(q.get("limit") ?? "60", 10) || 60));
    const before = parseInt(q.get("before") ?? "0", 10) || 0;     // a ts; 0 = newest
    const rows = before
      ? await db(env).prepare("SELECT id, ts, role, text, source, channel, media_ref FROM messages WHERE persona = ? AND source != 'history' AND ts < ? ORDER BY ts DESC LIMIT ?").bind(persona, before, limit).all<any>()
      : await db(env).prepare("SELECT id, ts, role, text, source, channel, media_ref FROM messages WHERE persona = ? AND source != 'history' ORDER BY ts DESC LIMIT ?").bind(persona, limit).all<any>();
    rows.results.reverse();
    const msgs = rows.results.map((r) => ({ id: r.id, ts: r.ts, role: r.role, text: r.text, via: r.channel, media: mediaOf(r.media_ref) }));
    // photo or video? (one lookup per table, only for messages that carry media)
    const upIds = rows.results.filter((r) => String(r.media_ref).startsWith("upload:")).map((r) => String(r.media_ref).slice(7));
    const mdIds = rows.results.filter((r) => String(r.media_ref).startsWith("media:")).map((r) => String(r.media_ref).slice(6));
    const kinds = new Map<string, string>();
    if (upIds.length) {
      const k = await db(env).prepare(`SELECT id, kind FROM uploads WHERE id IN (${upIds.map(() => "?").join(",")})`).bind(...upIds).all<{ id: string; kind: string }>();
      for (const r of k.results) kinds.set("upload:" + r.id, r.kind);
    }
    if (mdIds.length) {
      const k = await db(env).prepare(`SELECT id, kind FROM media WHERE id IN (${mdIds.map(() => "?").join(",")})`).bind(...mdIds).all<{ id: string; kind: string }>();
      for (const r of k.results) kinds.set("media:" + r.id, r.kind);
    }
    rows.results.forEach((r, i) => { const m = msgs[i]; if (m.media) m.media.kind = kinds.get(String(r.media_ref)) ?? "photo"; });
    return json({ persona, messages: msgs, more: rows.results.length === limit });
  }

  // ---- chat: one turn -------------------------------------------------------------------
  if (path === "chat" && req.method === "POST") {
    const b = await req.json<{ persona: string; text?: string; upload_id?: string }>();
    const persona = needPersona(env, b.persona);
    if (!persona) return json({ error: "unknown persona" }, 400);
    let text = (b.text ?? "").trim();
    let mediaRef = "";
    if (b.upload_id) {
      const up = await db(env).prepare("SELECT kind FROM uploads WHERE id = ? AND persona = ?").bind(b.upload_id, persona).first<{ kind: string }>();
      if (!up) return json({ error: "unknown upload" }, 400);
      mediaRef = `upload:${b.upload_id}`;
      if (!text) text = `(sent you a ${up.kind})`;
    }
    if (!text) return json({ error: "empty" }, 400);
    const chatId = appChat(persona);
    const state = await mem.chatState(env, chatId);
    if (state.paused) {
      await mem.storeMessage(env, { persona, ts: now(), role: "user", source: "app", channel: "app", chat_id: chatId, correspondent: env.OWNER_NAME || "owner", text, media_ref: mediaRef });
      return json({ parts: [], note: "paused — message saved, no reply" });
    }
    try {
      const r = await runTurn(env, { chatId, userText: text, source: "app", channel: "app", persona, mediaRef });
      let media = null;
      if (r.media) {
        await markSent(env, r.media, chatId, r.hints ?? [], r.caption ?? "", "web").catch(() => undefined);
        await mem.storeMessage(env, { persona, ts: now(), role: "assistant", source: "app", channel: "app", chat_id: chatId, correspondent: env.OWNER_NAME || "owner", text: r.caption || "", media_ref: `media:${r.media.id}` });
        media = { kind: r.media.kind === "video" ? "video" : "photo", url: `/media/${encodeURIComponent(r.media.id)}`, caption: r.caption ?? "" };
      }
      return json({ parts: r.parts, media, ms: r.ms });
    } catch (e) {
      const t = String(e);
      const off = /endpoint (52\d|50[234])\b|fetch failed|ECONNREFUSED|timed? ?out|aborted/i.test(t);
      return json({ error: off ? "model_server_off" : t.slice(0, 200), message: off ? "The model server is off — start it to chat. Your message is saved." : t.slice(0, 200) }, 502);
    }
  }

  // ---- uploads: the owner's photos/videos -------------------------------------------------
  if (path === "upload" && req.method === "POST") {
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const mime = (req.headers.get("content-type") || "application/octet-stream").split(";")[0].trim();
    const len = parseInt(req.headers.get("content-length") || "0", 10);
    if (len > MAX_UPLOAD) return json({ error: "file too large (max 95 MB)" }, 413);
    const id = crypto.randomUUID().replace(/-/g, "");
    const key = `uploads/${persona}/${id}`;
    const body = await req.arrayBuffer();
    if (!body.byteLength) return json({ error: "empty file" }, 400);
    await env.MEDIA.put(key, body, { httpMetadata: { contentType: mime } });
    const kind = kindOf(mime);
    await db(env).prepare("INSERT INTO uploads (id, persona, r2_key, kind, mime, bytes, ts) VALUES (?,?,?,?,?,?,?)").bind(id, persona, key, kind, mime, body.byteLength, now()).run();
    return json({ id, kind, url: `/app/api/v2/upload/${id}` });
  }
  if (path.startsWith("upload/")) {
    const id = decodeURIComponent(path.slice(7));
    const row = await db(env).prepare("SELECT r2_key FROM uploads WHERE id = ?").bind(id).first<{ r2_key: string }>();
    if (!row) return json({ error: "not found" }, 404);
    return r2File(env, row.r2_key);
  }

  // ---- profile photos ----------------------------------------------------------------------
  if (path.startsWith("photo/")) {
    const persona = needPersona(env, path.slice(6));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const prof = await profileRow(env, persona);
    if (!prof?.photo_key) return json({ error: "no photo" }, 404);
    return r2File(env, prof.photo_key);
  }
  if (path === "photo" && req.method === "POST") {
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const mime = (req.headers.get("content-type") || "image/jpeg").split(";")[0].trim();
    if (!mime.startsWith("image/")) return json({ error: "not an image" }, 400);
    const body = await req.arrayBuffer();
    if (!body.byteLength || body.byteLength > 15 * 1024 * 1024) return json({ error: "image empty or over 15 MB" }, 400);
    const key = `avatars/${persona}`;
    await env.MEDIA.put(key, body, { httpMetadata: { contentType: mime } });
    await db(env).prepare("INSERT INTO persona_profiles (persona, photo_key, updated_ts) VALUES (?, ?, ?) ON CONFLICT(persona) DO UPDATE SET photo_key = excluded.photo_key, updated_ts = excluded.updated_ts")
      .bind(persona, key, now()).run();
    return json({ ok: true, photo: `/app/api/v2/photo/${persona}?v=${now()}` });
  }

  // ---- profile: details, stats, style card, facts, mood --------------------------------------
  if (path === "profile" && req.method === "GET") {
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const [prof, st, card, facts, state, live] = await Promise.all([
      profileRow(env, persona),
      db(env).prepare("SELECT SUM(n_messages) AS n, COUNT(*) AS sessions, MIN(start_ts) AS first_ts, MAX(end_ts) AS last_ts FROM sessions WHERE persona = ?").bind(persona).first<any>(),
      mem.styleCard(env, persona),
      db(env).prepare("SELECT id, text, source FROM facts WHERE persona = ? AND active = 1 ORDER BY ts DESC LIMIT 50").bind(persona).all<any>(),
      mem.chatState(env, appChat(persona)),
      db(env).prepare("SELECT COUNT(*) AS n FROM (SELECT 1 FROM messages WHERE persona = ? AND source != 'history' ORDER BY ts DESC LIMIT 100000)").bind(persona).first<{ n: number }>(),
    ]);
    return json({
      id: persona, name: prof?.display_name || displayName(persona), about: prof?.about || "",
      photo: prof?.photo_key ? `/app/api/v2/photo/${persona}?v=${prof.updated_ts}` : "",
      can_chat: hasModel(env, persona), mood: state.mood, paused: !!state.paused,
      stats: { messages: st?.n ?? 0, sessions: st?.sessions ?? 0, first_ts: st?.first_ts ?? 0, last_ts: st?.last_ts ?? 0, live_messages: live?.n ?? 0 },
      style_card: card, facts: facts.results,
      bio: prof?.bio ?? "", bio_ts: prof?.bio_ts ?? 0, bio_model: prof?.bio_model ?? "",
    });
  }
  if (path === "profile" && req.method === "POST") {
    const b = await req.json<{ persona: string; display_name?: string; about?: string; mood?: string; paused?: boolean }>();
    const persona = needPersona(env, b.persona);
    if (!persona) return json({ error: "unknown persona" }, 400);
    if (b.display_name !== undefined || b.about !== undefined) {
      await db(env).prepare(`INSERT INTO persona_profiles (persona, display_name, about, updated_ts) VALUES (?, ?, ?, ?)
        ON CONFLICT(persona) DO UPDATE SET display_name = COALESCE(?, display_name), about = COALESCE(?, about), updated_ts = excluded.updated_ts`)
        .bind(persona, (b.display_name ?? "").slice(0, 60), (b.about ?? "").slice(0, 500), now(),
              b.display_name === undefined ? null : b.display_name.slice(0, 60), b.about === undefined ? null : b.about.slice(0, 500)).run();
    }
    const patch: Record<string, unknown> = {};
    if (b.mood !== undefined) patch.mood = b.mood.slice(0, 60);
    if (b.paused !== undefined) patch.paused = b.paused ? 1 : 0;
    if (Object.keys(patch).length) {
      await mem.chatState(env, appChat(persona));               // creates the row if missing
      await mem.setChat(env, appChat(persona), patch as any);
    }
    return json({ ok: true });
  }
  if (path === "bio" && req.method === "POST") {
    // (Re)write the person's Sinhala biography — takes 1–3 minutes.
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const r = await generateBio(env, persona);
    return json(r, r.bio ? 200 : 502);
  }
  if (path === "fact" && req.method === "POST") {
    const b = await req.json<{ persona: string; text: string }>();
    const persona = needPersona(env, b.persona);
    if (!persona || !(b.text ?? "").trim()) return json({ error: "persona and text needed" }, 400);
    const n = await mem.addFacts(env, persona, [b.text.trim().slice(0, 300)], "owner", 0.95);
    return json({ added: n });
  }
  if (path === "forget" && req.method === "POST") {
    const b = await req.json<{ persona: string; ref: string }>();
    const persona = needPersona(env, b.persona);
    if (!persona) return json({ error: "unknown persona" }, 400);
    return json({ result: await mem.forget(env, persona, b.ref) });
  }

  // ---- ask + search -------------------------------------------------------------------------
  if (path === "ask" && req.method === "POST") {
    const b = await req.json<{ persona: string; question: string }>();
    const persona = needPersona(env, b.persona);
    if (!persona || !(b.question ?? "").trim()) return json({ error: "persona and question needed" }, 400);
    const r = await askDetailed(env, persona, b.question.trim());
    return json({ answer: r.answer, error: r.error ?? null, model: r.route, cost: r.cost,
      steps: r.steps.map((s) => ({ tool: s.tool, args: JSON.stringify(s.args), summary: s.summary })),
      sources: r.sources.map((x) => ({ kind: x.kind, id: x.id, ts: x.ts, text: x.text, chat_id: x.chat_id })),
      excerpts: r.excerpts.map((m, i) => ({ n: i + 1, ts: m.ts, text: m.text })) });
  }
  if (path === "search") {
    const persona = needPersona(env, q.get("persona"));
    const text = (q.get("q") ?? "").trim();
    if (!persona || !text) return json({ error: "persona and q needed" }, 400);
    const ex = await gatherExcerpts(env, persona, text);
    return json({ results: ex.map((m) => ({ ts: m.ts, text: m.text })) });
  }

  // ---- search v2: every match, meaning, conversation around a result ----------------------------
  if (path === "find") {
    const persona = needPersona(env, q.get("persona"));
    const text = (q.get("q") ?? "").trim();
    if (!persona || !text) return json({ error: "persona and q needed" }, 400);
    const who = (q.get("who") === "her" || q.get("who") === "me") ? q.get("who") as "her" | "me" : "any";
    const from = parseInt(q.get("from") ?? "0", 10) || undefined, to = parseInt(q.get("to") ?? "0", 10) || undefined;
    const bts = parseInt(q.get("before_ts") ?? "0", 10), bid = parseInt(q.get("before_id") ?? "0", 10);
    const r = await findWords(env, { persona, q: text, who, from, to, before: bts ? { ts: bts, id: bid || 2_147_483_647 } : null,
      limit: parseInt(q.get("limit") ?? "50", 10) || 50, withCount: !bts });
    return json({ total: r.total, first_ts: r.first_ts, last_ts: r.last_ts, next: r.next,
      results: r.results.map((m) => ({ id: m.id, ts: m.ts, who: m.role === "assistant" ? "her" : "me", text: m.text, via: m.via })) });
  }
  if (path === "meaning") {
    const persona = needPersona(env, q.get("persona"));
    const text = (q.get("q") ?? "").trim();
    if (!persona || !text) return json({ error: "persona and q needed" }, 400);
    const from = parseInt(q.get("from") ?? "0", 10) || undefined, to = parseInt(q.get("to") ?? "0", 10) || undefined;
    const r = await findMeaning(env, { persona, q: text, from, to, limit: 30 });
    return json({ results: r.map((c) => ({ id: c.id, ts: c.ts, end_ts: c.end_ts, chat_id: c.chat_id, text: c.text, score: c.score })) });
  }
  if (path === "around") {
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const r = await around(env, { persona, id: parseInt(q.get("id") ?? "0", 10) || undefined, chat_id: q.get("chat_id") ?? undefined,
      ts: parseInt(q.get("ts") ?? "0", 10) || undefined, older: parseInt(q.get("older") ?? "30", 10), newer: parseInt(q.get("newer") ?? "30", 10) });
    return json({ anchor: r.anchor, messages: r.messages.map((m) => ({ id: m.id, ts: m.ts, who: m.role === "assistant" ? "her" : "me", text: m.text, via: m.via })) });
  }

  // ---- status + costs -----------------------------------------------------------------------
  if (path === "status") {
    return json({ store: storeName(env), gpu: await gpuStatus(env), ask: !!env.ASK_API_KEY || !!env.ASK_GPU_MODEL });
  }
  if (path === "costs") {
    const monthStart = Math.floor(Date.UTC(new Date().getUTCFullYear(), new Date().getUTCMonth(), 1) / 1000);
    const [usage, openrouter, gpu] = await Promise.all([
      db(env).prepare("SELECT kind, COUNT(*) AS calls, SUM(cost) AS cost, SUM(tokens_in) AS tin, SUM(tokens_out) AS tout FROM usage_log WHERE ts >= ? GROUP BY kind").bind(monthStart).all<any>(),
      openrouterCredits(env),
      gpuStatus(env),
    ]);
    return json({
      month_start: monthStart, usage: usage.results, openrouter, gpu,
      fixed: [{ name: "Cloudflare Workers Paid", usd_per_month: 5 }],
      gpu_hourly_usd: parseFloat(env.GPU_HOURLY || "0.44"),
    });
  }

  // ---- export -------------------------------------------------------------------------------
  if (path === "export") {
    const persona = needPersona(env, q.get("persona"));
    if (!persona) return json({ error: "unknown persona" }, 400);
    const scope = q.get("scope") === "all" ? "all" : "chat";
    const fmt = q.get("format") === "json" ? "json" : "txt";
    return exportStream(env, persona, scope, fmt);
  }

  return json({ error: "not found" }, 404);
}

async function r2File(env: Env, key: string): Promise<Response> {
  const obj = await env.MEDIA.get(key);
  if (!obj) return json({ error: "missing" }, 404);
  const h = new Headers();
  obj.writeHttpMetadata(h);
  h.set("cache-control", "private, max-age=86400");
  return new Response(obj.body, { headers: h });
}

async function gpuStatus(env: Env): Promise<{ configured: boolean; reachable: boolean }> {
  if (!env.INFER_URL) return { configured: false, reachable: false };
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 4000);
    const r = await fetch(env.INFER_URL.replace(/\/$/, "") + "/models", { headers: env.INFER_API_KEY ? { Authorization: "Bearer " + env.INFER_API_KEY } : {}, signal: ctl.signal });
    clearTimeout(t);
    return { configured: true, reachable: r.ok };
  } catch {
    return { configured: true, reachable: false };
  }
}

async function openrouterCredits(env: Env): Promise<{ total: number; used: number } | null> {
  if (!env.ASK_API_KEY || !(env.ASK_URL || "").includes("openrouter.ai")) return null;
  try {
    const r = await fetch("https://openrouter.ai/api/v1/credits", { headers: { Authorization: "Bearer " + env.ASK_API_KEY } });
    const j: any = await r.json();
    return { total: Number(j?.data?.total_credits ?? 0), used: Number(j?.data?.total_usage ?? 0) };
  } catch {
    return null;
  }
}

/** Streams a person's conversation (scope=chat: live only; scope=all: imported + live) as text
 *  or NDJSON, 2,000 rows per query, chronological, via the (persona, ts) indexes. */
function exportStream(env: Env, persona: string, scope: "chat" | "all", fmt: "txt" | "json"): Response {
  const subject = displayName(persona);
  const owner = env.OWNER_NAME || "me";
  let cursorTs = -1, cursorId = 0, done = false;
  const enc = new TextEncoder();
  const stream = new ReadableStream({
    async pull(ctl) {
      if (done) { ctl.close(); return; }
      const sql = scope === "chat"
        ? "SELECT id, ts, role, text, correspondent, channel, source, media_ref FROM messages WHERE persona = ? AND source != 'history' AND (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts, id LIMIT 2000"
        : "SELECT id, ts, role, text, correspondent, channel, source, media_ref FROM messages WHERE persona = ? AND (ts > ? OR (ts = ? AND id > ?)) ORDER BY ts, id LIMIT 2000";
      const rows = await db(env).prepare(sql).bind(persona, cursorTs, cursorTs, cursorId).all<any>();
      if (!rows.results.length) { done = true; ctl.close(); return; }
      const out = rows.results.map((r) => {
        const who = r.role === "assistant" ? subject : (r.source === "history" ? (r.correspondent || owner) : owner);
        if (fmt === "json") return JSON.stringify({ ts: r.ts, who, text: r.text, via: r.channel, media: r.media_ref || undefined }) + "\n";
        const t = new Date(r.ts * 1000).toISOString().slice(0, 16).replace("T", " ");
        return `${t}  ${who}: ${String(r.text).replace(/\n/g, " / ")}${r.media_ref ? "  [media]" : ""}\n`;
      }).join("");
      const last = rows.results[rows.results.length - 1];
      cursorTs = last.ts; cursorId = last.id;
      ctl.enqueue(enc.encode(out));
    },
  });
  const name = `ipersona-${persona}-${scope}-${new Date().toISOString().slice(0, 10)}.${fmt === "json" ? "jsonl" : "txt"}`;
  return new Response(stream, { headers: {
    "content-type": fmt === "json" ? "application/x-ndjson; charset=utf-8" : "text/plain; charset=utf-8",
    "content-disposition": `attachment; filename="${name}"`,
  } });
}
