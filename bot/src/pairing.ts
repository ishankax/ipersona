/** Sign the app in with a one-time 6-digit code instead of the long password.
 *  POST /admin/pair (admin token) → { code, expires_in }   — run from the Mac: bot/pair.sh
 *  POST /app/pair { code } (no auth) → { token }          — the app, once, within 10 minutes
 *  More than 8 wrong codes in 10 minutes → everyone is refused for the rest of the window. */
import type { Env } from "./env.ts";
import { db, now } from "./env.ts";

export const CODE_TTL = 600;
const MAX_FAILS = 8;

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });

export function newCode(): string {
  const n = new Uint32Array(1);
  crypto.getRandomValues(n);
  return String(n[0] % 1_000_000).padStart(6, "0");
}

export async function createPairCode(env: Env): Promise<Response> {
  const t = now();
  await db(env).prepare("DELETE FROM pair_codes WHERE created_ts < ?").bind(t - CODE_TTL).run();
  const code = newCode();
  await db(env).prepare("INSERT OR REPLACE INTO pair_codes (code, created_ts, used_ts) VALUES (?, ?, 0)").bind(code, t).run();
  return json({ code, expires_in: CODE_TTL });
}

export async function redeemPairCode(req: Request, env: Env): Promise<Response> {
  const t = now();
  const fails = await db(env).prepare("SELECT COUNT(*) AS n FROM pair_attempts WHERE ts > ? AND ok = 0").bind(t - CODE_TTL).first<{ n: number }>();
  if ((fails?.n ?? 0) >= MAX_FAILS) return json({ error: "too many wrong codes — wait 10 minutes and make a new one" }, 429);
  const b = await req.json<{ code?: string }>().catch(() => ({} as { code?: string }));
  const code = String(b.code ?? "").replace(/\D/g, "");
  const row = code.length === 6
    ? await db(env).prepare("SELECT created_ts, used_ts FROM pair_codes WHERE code = ?").bind(code).first<{ created_ts: number; used_ts: number }>()
    : null;
  const ok = !!row && !row.used_ts && t - row.created_ts <= CODE_TTL;
  await db(env).prepare("INSERT INTO pair_attempts (ts, ok) VALUES (?, ?)").bind(t, ok ? 1 : 0).run();
  if (!ok) return json({ error: "wrong or expired code" }, 403);
  await db(env).prepare("UPDATE pair_codes SET used_ts = ? WHERE code = ?").bind(t, code).run();
  return json({ token: env.ADMIN_TOKEN });
}
