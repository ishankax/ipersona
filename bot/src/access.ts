/** Cloudflare Access JWT verification for /app (RS256 via WebCrypto, certs cached per isolate). */

interface Jwk { kid: string; kty: string; n: string; e: string; alg?: string }
let certCache: { team: string; keys: Jwk[]; fetched: number } | null = null;

function b64url(s: string): Uint8Array {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

async function keys(team: string, fetchFn: typeof fetch): Promise<Jwk[]> {
  if (certCache && certCache.team === team && Date.now() - certCache.fetched < 3600_000) return certCache.keys;
  const r = await fetchFn(`https://${team}.cloudflareaccess.com/cdn-cgi/access/certs`);
  if (!r.ok) throw new Error("access certs " + r.status);
  const j: any = await r.json();
  certCache = { team, keys: j.keys ?? [], fetched: Date.now() };
  return certCache.keys;
}

/** Returns the user's email when the token is valid for `aud`, else null. */
export async function verifyAccessJwt(token: string, team: string, aud: string, fetchFn: typeof fetch = fetch): Promise<string | null> {
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  const header = JSON.parse(new TextDecoder().decode(b64url(parts[0])));
  const payload = JSON.parse(new TextDecoder().decode(b64url(parts[1])));
  const auds: string[] = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (!auds.includes(aud)) return null;
  if (typeof payload.exp !== "number" || payload.exp < Date.now() / 1000) return null;
  const jwk = (await keys(team, fetchFn)).find((k) => k.kid === header.kid);
  if (!jwk) return null;
  const key = await crypto.subtle.importKey("jwk", { kty: "RSA", n: jwk.n, e: jwk.e, alg: "RS256", ext: true }, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64url(parts[2]), new TextEncoder().encode(parts[0] + "." + parts[1]));
  return ok ? String(payload.email ?? payload.sub ?? "user") : null;
}

/** Constant-time-ish token compare for the fallback (no Access configured). */
export function tokenEquals(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}
