/** OpenAI-compatible chat completion with cold-start handling. */

export interface InferOpts {
  url: string;              // base URL ending in /v1
  apiKey?: string;
  model: string;
  timeoutMs?: number;       // per attempt (default 240 s — a scale-to-zero host may be waking)
  retries?: number;         // on 502/503/504/timeouts (default 2)
  fetchFn?: typeof fetch;
  onSlow?: () => Promise<void> | void;   // called once when the first attempt exceeds slowAfterMs
  slowAfterMs?: number;     // default 5000
  sampling?: Partial<{ temperature: number; min_p: number; repetition_penalty: number; max_tokens: number }>;
  plainSampling?: boolean;  // send only o.sampling (no min_p/repetition_penalty/stop defaults) — hosted APIs
  extraBody?: Record<string, unknown>;   // e.g. OpenRouter's { provider: { data_collection: "deny" } }
}

export const SAMPLING = { temperature: 0.9, min_p: 0.05, repetition_penalty: 1.05, max_tokens: 160 };
export const STOP = ["<|eot_id|>", "<end_of_turn>", "<|im_end|>", "</s>"];

export class InferError extends Error {
  constructor(message: string, public status?: number) { super(message); }
}

export async function chat(messages: { role: string; content: string }[], o: InferOpts): Promise<{ text: string; promptTokens: number; completionTokens: number; ms: number; attempts: number; cost: number }> {
  const fetchFn = o.fetchFn ?? fetch;
  const sampling = o.plainSampling ? { ...(o.sampling ?? {}) } : { stop: STOP, ...SAMPLING, ...(o.sampling ?? {}) };
  const body = JSON.stringify({ model: o.model, messages, ...sampling, ...(o.extraBody ?? {}) });
  const headers: Record<string, string> = { "Content-Type": "application/json", "X-Scale-Up-Timeout": "600" };
  if (o.apiKey) headers.Authorization = "Bearer " + o.apiKey;
  const retries = o.retries ?? 2;
  const timeoutMs = o.timeoutMs ?? 240_000;
  let slowFired = false;
  const t0 = Date.now();
  let lastErr: unknown;
  for (let attempt = 1; attempt <= retries + 1; attempt++) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    const slow = !slowFired && o.onSlow
      ? setTimeout(() => { slowFired = true; void o.onSlow!(); }, o.slowAfterMs ?? 5000)
      : undefined;
    try {
      const r = await fetchFn(o.url.replace(/\/$/, "") + "/chat/completions", { method: "POST", headers, body, signal: ctl.signal });
      if (r.status === 502 || r.status === 503 || r.status === 504 || r.status === 429) {
        lastErr = new InferError(`endpoint ${r.status}`, r.status);
        await new Promise((res) => setTimeout(res, Math.min(15_000, 3000 * attempt)));
        continue;
      }
      if (!r.ok) throw new InferError(`endpoint ${r.status}: ${(await r.text()).slice(0, 200)}`, r.status);
      const j: any = await r.json();
      const text: string = j?.choices?.[0]?.message?.content ?? j?.choices?.[0]?.text ?? "";
      return {
        text, promptTokens: j?.usage?.prompt_tokens ?? 0, completionTokens: j?.usage?.completion_tokens ?? 0,
        ms: Date.now() - t0, attempts: attempt, cost: Number(j?.usage?.cost ?? 0) || 0,
      };
    } catch (e) {
      if (e instanceof InferError && e.status && e.status < 500 && e.status !== 429) throw e;
      lastErr = e;
    } finally {
      clearTimeout(timer);
      if (slow) clearTimeout(slow);
    }
  }
  throw lastErr instanceof Error ? lastErr : new InferError(String(lastErr));
}
