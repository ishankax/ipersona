/** Telegram Bot API helpers and the burst splitter. */

export interface TgUpdate {
  update_id: number;
  message?: TgMessage;
  edited_message?: TgMessage;
}
export interface TgMessage {
  message_id: number;
  date: number;
  chat: { id: number; type: string };
  from?: { id: number; username?: string; first_name?: string };
  text?: string;
  caption?: string;
  photo?: { file_id: string; file_size?: number }[];
  voice?: { file_id: string; duration: number };
}

export class Telegram {
  // Workers: a bare `fetch` stored as a property throws "Illegal invocation" when called via
  // `this.fetchFn`; wrap it so the call keeps the global `this`.
  constructor(private token: string, private fetchFn: typeof fetch = (input, init) => fetch(input, init)) {}

  private async call(method: string, body: Record<string, unknown>): Promise<any> {
    const r = await this.fetchFn(`https://api.telegram.org/bot${this.token}/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j: any = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(`telegram ${method}: ${r.status} ${JSON.stringify(j).slice(0, 200)}`);
    return j.result;
  }

  sendMessage(chatId: number | string, text: string, extra: Record<string, unknown> = {}) {
    return this.call("sendMessage", { chat_id: chatId, text, ...extra });
  }
  typing(chatId: number | string, action = "typing") {
    return this.call("sendChatAction", { chat_id: chatId, action }).catch(() => undefined);
  }
  setWebhook(url: string, secret: string) {
    return this.call("setWebhook", { url, secret_token: secret, allowed_updates: ["message"] });
  }
  async getFileUrl(fileId: string): Promise<string> {
    const f = await this.call("getFile", { file_id: fileId });
    return `https://api.telegram.org/file/bot${this.token}/${f.file_path}`;
  }

  /** Send a photo/video from bytes (multipart), caption optional. ≤ 10 MB photos, ≤ 50 MB files. */
  async sendMedia(chatId: number | string, kind: "photo" | "video" | "audio", bytes: ArrayBuffer, filename: string, caption?: string) {
    const form = new FormData();
    form.append("chat_id", String(chatId));
    form.append(kind, new Blob([bytes]), filename);
    if (caption) form.append("caption", caption);
    const method = kind === "photo" ? "sendPhoto" : kind === "video" ? "sendVideo" : "sendAudio";
    const r = await this.fetchFn(`https://api.telegram.org/bot${this.token}/${method}`, { method: "POST", body: form });
    const j: any = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(`telegram ${method}: ${r.status} ${JSON.stringify(j).slice(0, 200)}`);
    return j.result;
  }
}

/**
 * Split a reply into the separate messages the person would have sent: one per
 * line (bursts were joined with "\n" in training), "…" lines become a pause.
 */
export function splitReply(reply: string, maxParts = 6): { text: string; pauseMs: number }[] {
  const parts: { text: string; pauseMs: number }[] = [];
  const lines = reply.replace(/\r/g, "").split("\n").map((l) => l.trim()).filter((l) => l.length > 0);
  for (const line of lines) {
    if (/^(\.\.\.|…)+$/.test(line)) {
      if (parts.length) parts[parts.length - 1].pauseMs += 2500;
      continue;
    }
    if (parts.length >= maxParts) {
      parts[parts.length - 1].text += "\n" + line;
      continue;
    }
    parts.push({ text: line, pauseMs: typingDelayMs(line) });
  }
  if (!parts.length && reply.trim()) parts.push({ text: reply.trim(), pauseMs: typingDelayMs(reply) });
  return parts;
}

/** 1–3 s, longer for longer lines, like a person typing. */
export function typingDelayMs(text: string): number {
  const base = 900 + Math.min(2100, text.length * 45);
  return Math.round(base);
}

export function cleanReply(text: string): string {
  // Strip template leftovers and role labels a confused model may emit.
  return text
    .replace(/<\|.*?\|>/g, "")
    .replace(/<end_of_turn>|<start_of_turn>(model|user)?|<\/s>|\[\/?INST\]/g, "")
    .replace(/^\s*(assistant|user|them|me)\s*:\s*/i, "")
    .trim();
}
