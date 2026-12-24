/**
 * ChatSession Durable Object: one per Telegram chat. The webhook drops messages
 * here and returns 200 at once; an alarm 1.5 s later processes everything that
 * arrived (a burst of user messages becomes one turn), calls the model (which
 * may take minutes on a cold endpoint) and sends the reply line by line with
 * human-like delays. Being single-threaded per chat, it also serialises turns.
 */
import type { Env } from "./env.ts";
import { Telegram } from "./lib/telegram.ts";
import { runTurn } from "./turn.ts";
import { handleCommand } from "./commands.ts";
import { markSent, mediaBytes, pickMedia, TELEGRAM_LIMIT, type MediaRow } from "./media.ts";
import * as mem from "./memory.ts";

interface Pending { text: string; ts: number }

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class ChatSession {
  constructor(private state: DurableObjectState, private env: Env) {}

  async fetch(req: Request): Promise<Response> {
    const url = new URL(req.url);
    if (url.pathname === "/enqueue" && req.method === "POST") {
      const body = await req.json<{ chatId: string; text: string; ts: number }>();
      const queue = (await this.state.storage.get<Pending[]>("queue")) ?? [];
      queue.push({ text: body.text, ts: body.ts });
      await this.state.storage.put("queue", queue);
      await this.state.storage.put("chatId", body.chatId);
      const current = await this.state.storage.getAlarm();
      if (!current) await this.state.storage.setAlarm(Date.now() + 1500);
      return new Response("queued");
    }
    return new Response("not found", { status: 404 });
  }

  async alarm(): Promise<void> {
    const chatId = (await this.state.storage.get<string>("chatId")) ?? "";
    const queue = (await this.state.storage.get<Pending[]>("queue")) ?? [];
    await this.state.storage.put("queue", []);
    if (!chatId || !queue.length) return;
    const tg = new Telegram(this.env.BOT_TOKEN);

    // Commands are answered one by one; plain messages are merged into one turn.
    const plain: string[] = [];
    for (const q of queue) {
      if (q.text.startsWith("/")) {
        await this.command(tg, chatId, q.text);
      } else {
        plain.push(q.text);
      }
    }
    if (!plain.length) return;
    const state = await mem.chatState(this.env, chatId);
    if (state.paused) return;

    const userText = plain.join("\n");
    let slowSent = false;
    await tg.typing(chatId);
    const typingTimer = setInterval(() => void tg.typing(chatId), 4500);
    try {
      const result = await runTurn(this.env, {
        chatId, userText, source: "bot", channel: "telegram",
        onSlow: async () => { if (!slowSent) { slowSent = true; await tg.sendMessage(chatId, "waking up… give me a minute 😴").catch(() => undefined); } },
      });
      clearInterval(typingTimer);
      for (const part of result.parts) {
        await tg.typing(chatId);
        await sleep(part.pauseMs);
        await tg.sendMessage(chatId, part.text);
      }
      if (result.media) await this.sendMedia(tg, chatId, result.media, result.caption ?? "", result.hints ?? []);
    } catch (e) {
      clearInterval(typingTimer);
      await tg.sendMessage(chatId, friendlyError(e)).catch(() => undefined);
    }
    // anything that arrived meanwhile
    const again = (await this.state.storage.get<Pending[]>("queue")) ?? [];
    if (again.length) await this.state.storage.setAlarm(Date.now() + 500);
  }

  private async command(tg: Telegram, chatId: string, text: string): Promise<void> {
    try {
      const r = await handleCommand(this.env, chatId, text);
      if (!r) return;
      if (r.text) await tg.sendMessage(chatId, r.text);
      if (r.document) await tg.sendMedia(chatId, "document" as any, new TextEncoder().encode(r.document.body).buffer as ArrayBuffer, r.document.name);
      if (r.media) {
        const state = await mem.chatState(this.env, chatId);
        const hints = r.media.tag.split(/[\s,]+/).filter(Boolean);
        const row = await pickMedia(this.env, state.persona, r.media.kind, hints, 2);
        if (!row) await tg.sendMessage(chatId, `no approved ${r.media.kind}${r.media.tag ? ` matching "${r.media.tag}"` : ""} for ${state.persona}`);
        else await this.sendMedia(tg, chatId, row, "", hints);
      }
    } catch (e) {
      await tg.sendMessage(chatId, `(command error: ${String(e).slice(0, 160)})`).catch(() => undefined);
    }
  }

  private async sendMedia(tg: Telegram, chatId: string, row: MediaRow, caption: string, hints: string[]): Promise<void> {
    if (row.bytes > (TELEGRAM_LIMIT[row.kind] ?? 50 * 1024 * 1024)) {
      await tg.sendMessage(chatId, `(${row.filename} is too big for Telegram — open it in the web app)`);
      return;
    }
    const bytes = await mediaBytes(this.env, row);
    if (!bytes) { await tg.sendMessage(chatId, "(file missing in storage)"); return; }
    await tg.typing(chatId, row.kind === "video" ? "upload_video" : row.kind === "audio" ? "upload_voice" : "upload_photo");
    await tg.sendMedia(chatId, row.kind as "photo" | "video" | "audio", bytes, row.filename, caption || undefined);
    await markSent(this.env, row, chatId, hints, caption, "telegram");
  }
}

/** What the owner sees when a turn fails. The message itself is already stored, so nothing is lost. */
export function friendlyError(e: unknown): string {
  const t = String(e);
  // 52x = Cloudflare could not reach the GPU host; 502/503/504, refused or timed out = server off or asleep
  if (/endpoint (52\d|50[234])\b|fetch failed|ECONNREFUSED|timed? ?out|aborted/i.test(t)) {
    return "(the model server is off right now — start it to chat. Your message is saved.)";
  }
  if (/endpoint 40[13]\b/.test(t)) return "(the model server refused the key — check INFER_API_KEY.)";
  if (/endpoint 404\b/.test(t)) return "(the model server does not know this persona's model — check PERSONA_MODELS.)";
  return `(bot error: ${t.slice(0, 160)})`;
}
