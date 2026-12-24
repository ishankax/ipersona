/** The prompt the persona model sees: system card + style card + memories + recent turns. */

export interface Turn {
  role: "user" | "assistant";
  content: string;
  ts?: number;
}

export interface Memory {
  ts: number;
  text: string;
  correspondent?: string;
}

export interface PromptInput {
  subject: string;        // persona display name
  owner: string;          // how the persona addresses the owner
  relation: string;
  channel: string;        // "telegram" | "web"
  styleCard?: string;
  summary?: string;       // latest rolling summary (persona's own notes)
  facts?: string[];       // profile facts
  memories: Memory[];
  history: Turn[];
  mood?: string;
  maxInputTokens?: number;   // default 3000
  now?: number;
}

export const CHARS_PER_TOKEN = 3.5;

export function estimateTokens(text: string): number {
  return Math.ceil(text.length / CHARS_PER_TOKEN);
}

export function dateLabel(ts: number, now?: number): string {
  const d = new Date(ts * 1000);
  const iso = d.toISOString().slice(0, 10);
  if (now !== undefined) {
    const days = Math.floor((now - ts) / 86400);
    if (days <= 0) return "today";
    if (days === 1) return "yesterday";
    if (days < 14) return `${days} days ago`;
  }
  return iso;
}

export function systemCard(i: PromptInput): string {
  const lines = [
    `You are ${i.subject}, texting ${i.owner} (${i.relation}) on ${i.channel}.`,
    `Reply the way ${i.subject} really texts: short, casual messages, Singlish and English mixed, ` +
      `emoji and typos kept as they are. Never mention that you are an AI or a model.`,
  ];
  if (i.styleCard?.trim()) lines.push(i.styleCard.trim());
  if (i.mood?.trim()) lines.push(`Right now you are feeling ${i.mood.trim()}.`);
  if (i.facts && i.facts.length) lines.push("About you: " + i.facts.join("; ") + ".");
  if (i.summary?.trim()) lines.push("Your own notes on what has been going on lately:\n" + i.summary.trim());
  if (i.memories.length) {
    lines.push("Things you remember (your own words, do not read them out loud unless it fits):");
    for (const m of i.memories) {
      const who = m.correspondent ? ` with ${m.correspondent}` : "";
      lines.push(`[You remember (${dateLabel(m.ts, i.now)}${who}): ${m.text.replace(/\s+/g, " ").trim()}]`);
    }
  }
  return lines.join("\n");
}

/**
 * Build the chat messages within the token budget: the system card is kept whole,
 * memories are dropped from the oldest first, then history from the oldest.
 */
export function buildPrompt(i: PromptInput): { messages: { role: string; content: string }[]; tokens: number; droppedMemories: number; droppedTurns: number } {
  const budget = i.maxInputTokens ?? 3000;
  let memories = [...i.memories];
  let history = [...i.history];
  let droppedMemories = 0;
  let droppedTurns = 0;
  const assemble = () => {
    const sys = systemCard({ ...i, memories });
    const msgs = [{ role: "system", content: sys }, ...history.map((t) => ({ role: t.role, content: t.content }))];
    const tokens = msgs.reduce((n, m) => n + estimateTokens(m.content) + 4, 0);
    return { msgs, tokens };
  };
  let { msgs, tokens } = assemble();
  while (tokens > budget && (memories.length > 1 || history.length > 2)) {
    if (memories.length > 1 && (history.length <= 6 || memories.length > 2)) {
      memories.sort((a, b) => b.ts - a.ts).pop();
      droppedMemories++;
    } else {
      history.shift();
      droppedTurns++;
      // never start the history with the persona's own line
      while (history.length && history[0].role === "assistant") { history.shift(); droppedTurns++; }
    }
    ({ msgs, tokens } = assemble());
  }
  return { messages: msgs, tokens, droppedMemories, droppedTurns };
}

/** The summary request: the persona's own ≤150-word notes. */
export function summaryPrompt(subject: string, previous: string, turns: Turn[]): { role: string; content: string }[] {
  const convo = turns.map((t) => `${t.role === "assistant" ? subject : "them"}: ${t.content}`).join("\n");
  return [
    { role: "system", content: `You are ${subject}. Write private notes to yourself, in your own texting voice, at most 150 words. Keep what matters: plans, feelings, names, things promised, running jokes. No headings.` },
    { role: "user", content: (previous ? `Your earlier notes:\n${previous}\n\n` : "") + `New chat since then:\n${convo}\n\nUpdate your notes (replace, do not append). Only the notes.` },
  ];
}

/** The nightly fact-extraction request. */
export function factsPrompt(subject: string, turns: Turn[]): { role: string; content: string }[] {
  const convo = turns.map((t) => `${t.role === "assistant" ? subject : "them"}: ${t.content}`).join("\n");
  return [
    { role: "system", content: "Extract durable facts from a chat as a JSON array of short strings (max 12). A fact is something that will still be true next month: a plan with a date, a preference, a name, a place, an event that happened. No feelings of the moment, no greetings. Return only the JSON array." },
    { role: "user", content: convo },
  ];
}

export function parseFactsReply(text: string): string[] {
  const m = text.match(/\[[\s\S]*\]/);
  if (!m) return [];
  try {
    const arr = JSON.parse(m[0]);
    return Array.isArray(arr) ? arr.filter((x) => typeof x === "string" && x.trim()).map((x) => x.trim().slice(0, 200)) : [];
  } catch {
    return [];
  }
}
