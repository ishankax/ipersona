/** Slash commands. Returns the text to send, or null when the message is not a command. */
import type { Env } from "./env.ts";
import { db, inferTarget, personas, storeName } from "./env.ts";
import * as mem from "./memory.ts";
import { runAsk } from "./ask.ts";
import { sendStats } from "./media.ts";

export const HELP = [
  "/persona <name> — switch persona (" + "%PERSONAS%" + ")",
  "/ask <question> — ask anything about the chat history; plain, uncensored answer with dates",
  "/memories <words> — list matching memories with their ids",
  "/forget m123 | f12 | s4 — delete a message, fact or whole session",
  "/mood <text> — set the persona's mood for now (/mood clear)",
  "/pause, /resume — stop/start replying",
  "/photo [words], /video [words] — send an approved file matching the words",
  "/mediastats — what has been sent",
  "/export — last 500 messages as a file",
  "/status — persona, counts, endpoint",
].join("\n");

export interface CommandResult { text?: string; media?: { kind: "photo" | "video"; tag: string }; document?: { name: string; body: string } }

export function parseCommand(text: string): { cmd: string; arg: string } | null {
  const m = /^\/([a-z_]+)(?:@\w+)?(?:\s+([\s\S]*))?$/i.exec(text.trim());
  return m ? { cmd: m[1].toLowerCase(), arg: (m[2] ?? "").trim() } : null;
}

export async function handleCommand(env: Env, chatId: string, text: string): Promise<CommandResult | null> {
  const p = parseCommand(text);
  if (!p) return null;
  const state = await mem.chatState(env, chatId);
  const list = personas(env);
  switch (p.cmd) {
    case "start":
    case "help":
      return { text: HELP.replace("%PERSONAS%", list.join(", ")) };
    case "persona": {
      if (!p.arg) return { text: `current persona: ${state.persona}. choose: ${list.join(", ")}` };
      const name = p.arg.toLowerCase();
      if (!list.includes(name)) return { text: `unknown persona "${name}". choose: ${list.join(", ")}` };
      await mem.setChat(env, chatId, { persona: name, turns_since_summary: 0 });
      return { text: `ok, now talking as ${name}` };
    }
    case "ask":
      if (!p.arg) return { text: "ask what? e.g. /ask when did we last talk about kandy" };
      return { text: await runAsk(env, chatId, p.arg) };
    case "memories":
      return { text: await mem.listMemories(env, state.persona, p.arg || "") };
    case "forget":
      return { text: await mem.forget(env, state.persona, p.arg) };
    case "mood": {
      const mood = p.arg.toLowerCase() === "clear" ? "" : p.arg;
      await mem.setChat(env, chatId, { mood });
      return { text: mood ? `mood set: ${mood}` : "mood cleared" };
    }
    case "pause":
      await mem.setChat(env, chatId, { paused: 1 });
      return { text: "paused. /resume to continue" };
    case "resume":
      await mem.setChat(env, chatId, { paused: 0 });
      return { text: "back 🙂" };
    case "photo":
    case "video":
      return { media: { kind: p.cmd, tag: p.arg } };
    case "mediastats":
      return { text: await sendStats(env, state.persona) };
    case "export": {
      const rows = await db(env).prepare("SELECT ts, role, text FROM messages WHERE persona = ? AND chat_id = ? ORDER BY ts DESC LIMIT 500").bind(state.persona, chatId).all<{ ts: number; role: string; text: string }>();
      const body = rows.results.reverse().map((r) => `${new Date(r.ts * 1000).toISOString()}\t${r.role}\t${r.text.replace(/\n/g, " / ")}`).join("\n");
      return { document: { name: `ipersona-${state.persona}-${new Date().toISOString().slice(0, 10)}.txt`, body } };
    }
    case "status": {
      // Counts come from the sessions table (thousands of rows), never COUNT(*) over messages (100k+ reads).
      const c = await db(env).prepare("SELECT SUM(n_messages) AS n, SUM(CASE WHEN channel IN ('telegram','web') THEN 0 ELSE n_messages END) AS h FROM sessions WHERE persona = ?").bind(state.persona).first<{ n: number; h: number }>();
      const f = await db(env).prepare("SELECT COUNT(*) AS n FROM facts WHERE persona = ? AND active = 1").bind(state.persona).first<{ n: number }>();
      const s = await db(env).prepare("SELECT COUNT(*) AS n, SUM(embedded_ts IS NOT NULL) AS e FROM sessions WHERE persona = ?").bind(state.persona).first<{ n: number; e: number }>();
      const t = inferTarget(env, state.persona);
      return {
        text: [
          `persona: ${state.persona}${state.paused ? " (paused)" : ""}${state.mood ? `, mood: ${state.mood}` : ""}`,
          `messages: ${c?.n ?? 0} (${c?.h ?? 0} imported)`, `facts: ${f?.n ?? 0}`,
          `sessions: ${s?.n ?? 0} (${s?.e ?? 0} embedded)`, `endpoint: ${t.url ? "set" : "NOT SET"} / model ${t.model}`, `store: ${storeName(env)}`,
        ].join("\n"),
      };
    }
    default:
      return { text: "unknown command. /help" };
  }
}
