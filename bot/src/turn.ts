/** One conversational turn: store → recall → prompt → infer → store → (summary) → split. Shared by Telegram and the web app. */
import type { Env } from "./env.ts";
import { hasModel, inferTarget, intVar, now, personas } from "./env.ts";
import * as mem from "./memory.ts";
import { chat as infer } from "./lib/infer.ts";
import { buildPrompt, summaryPrompt, type Turn } from "./lib/prompt.ts";
import { cleanReply, splitReply } from "./lib/telegram.ts";
import { captionPrompt, detectIntent, intentPrompt, parseIntentReply, pickMedia, type MediaRow } from "./media.ts";

export interface TurnResult {
  parts: { text: string; pauseMs: number }[];
  media?: MediaRow;
  caption?: string;
  hints?: string[];
  persona: string;
  ms: number;
  attempts: number;
  promptTokens: number;
}

export interface TurnOpts {
  chatId: string;
  userText: string;
  source: "bot" | "web" | "app";
  channel: "telegram" | "web" | "app";
  persona?: string;          // the app chats with a chosen person directly (no chat-state lookup)
  mediaRef?: string;         // "upload:<id>" when the owner sent a photo/video
  onSlow?: () => Promise<void> | void;
  mediaMaxLevel?: number;
}

/** "chathu_dilki" → "Chathu Dilki": the name the training cards used (the folder name). */
export function displayName(persona: string): string {
  if (!persona) return "the subject";
  return persona.split(/[_\s]+/).filter(Boolean).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}

export function noModelText(persona: string): string {
  return `(${displayName(persona)} is not trained — too little chat history for a convincing voice. Ask, Search and /memories work.)`;
}

export async function runTurn(env: Env, o: TurnOpts): Promise<TurnResult> {
  const state = await mem.chatState(env, o.chatId);
  const persona = o.persona && personas(env).includes(o.persona) ? o.persona
    : personas(env).includes(state.persona) ? state.persona : env.DEFAULT_PERSONA;
  if (!hasModel(env, persona)) return { parts: [{ text: noModelText(persona), pauseMs: 0 }], persona, ms: 0, attempts: 0, promptTokens: 0 };
  const target = inferTarget(env, persona);
  const ts = now();
  await mem.storeMessage(env, { persona, ts, role: "user", source: o.source, channel: o.channel, chat_id: o.chatId, correspondent: env.OWNER_NAME || "owner", text: o.userText, media_ref: o.mediaRef ?? "" });

  const historyTurns = intVar(env.HISTORY_TURNS, 20);
  const [history, memories, facts, summary, card] = await Promise.all([
    mem.recentTurns(env, persona, o.chatId, historyTurns),
    mem.recall(env, persona, o.userText, intVar(env.MEMORY_MAX, 5), o.chatId),
    mem.activeFacts(env, persona),
    mem.latestSummary(env, persona),
    mem.styleCard(env, persona),
  ]);
  const prompt = buildPrompt({
    subject: displayName(persona), owner: env.OWNER_NAME || "me", relation: env.OWNER_RELATION || "partner",
    channel: o.channel === "web" ? "whatsapp" : "whatsapp",   // the model was trained on chat-app transcripts
    styleCard: card, summary, facts, memories, history, mood: state.mood, now: ts,
  });

  const res = await infer(prompt.messages, { ...target, onSlow: o.onSlow });
  const reply = cleanReply(res.text) || "…";
  await mem.storeMessage(env, { persona, ts: now(), role: "assistant", source: o.source, channel: o.channel, chat_id: o.chatId, correspondent: env.OWNER_NAME || "owner", text: reply, media_ref: "" });

  // rolling summary every 40 turns (20 exchanges)
  const turns = state.turns_since_summary + 2;
  if (turns >= 40) {
    const recent = await mem.recentTurns(env, persona, o.chatId, 40);
    try {
      const s = await infer(summaryPrompt(displayName(persona), summary, recent as Turn[]), {
        ...target, retries: 0, sampling: { temperature: 0.4, max_tokens: 260 },
      });
      const text = cleanReply(s.text);
      if (text) await mem.saveSummary(env, persona, text.slice(0, 1200));
    } catch { /* a failed summary never breaks the chat */ }
    await mem.setChat(env, o.chatId, { turns_since_summary: 0 });
  } else {
    await mem.setChat(env, o.chatId, { turns_since_summary: turns });
  }

  // Media: word list first; when unsure, ask the model (temperature 0). Rules are enforced in pickMedia.
  let media: MediaRow | undefined;
  let caption = "";
  let intent = detectIntent(o.userText);
  if (intent.wants && !intent.sure) {
    try {
      const r = await infer(intentPrompt([...history.slice(-3), { role: "user", content: o.userText }]), {
        ...target, retries: 0, sampling: { temperature: 0, max_tokens: 80 },
      });
      intent = parseIntentReply(cleanReply(r.text)) ?? intent;
    } catch { /* keep the word-list guess */ }
  }
  if (intent.wants && intent.kind) {
    const row = await pickMedia(env, persona, intent.kind, intent.hints, o.mediaMaxLevel ?? 2).catch(() => null);
    if (row) {
      media = row;
      const cp = captionPrompt(displayName(persona), row, o.userText);
      if (cp) {
        try {
          const c = await infer(cp, { ...target, retries: 0, sampling: { max_tokens: 30 } });
          caption = cleanReply(c.text).split("\n")[0].slice(0, 120);
        } catch { caption = ""; }
      }
    }
  }
  return { parts: splitReply(reply), media, caption, hints: intent.hints, persona, ms: res.ms, attempts: res.attempts, promptTokens: res.promptTokens };
}
