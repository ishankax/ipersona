/** Reciprocal-rank fusion of keyword and vector hits, with a recency bonus. */

export interface Hit {
  id: string;          // "m:<message id>" or "s:<session id>"
  ts: number;          // unix seconds
  text: string;        // what will be shown to the model
  correspondent?: string;
  source: "fts" | "vector";
  score?: number;      // the source's own score (fts rank or cosine), informational
}

export interface Fused extends Hit {
  fused: number;
}

const DAY = 86400;

/**
 * RRF: sum over lists of 1 / (k + rank). Recency adds up to `recencyWeight` for
 * something from today, decaying with a half-life of `halfLifeDays`.
 */
export function rrf(lists: Hit[][], opts: { k?: number; recencyWeight?: number; halfLifeDays?: number; now?: number } = {}): Fused[] {
  const k = opts.k ?? 60;
  const recencyWeight = opts.recencyWeight ?? 0.01;
  const halfLife = (opts.halfLifeDays ?? 90) * DAY;
  const now = opts.now ?? Math.floor(Date.now() / 1000);
  const byId = new Map<string, Fused>();
  for (const list of lists) {
    list.forEach((hit, rank) => {
      const cur = byId.get(hit.id) ?? { ...hit, fused: 0 };
      cur.fused += 1 / (k + rank + 1);
      if (!cur.text && hit.text) cur.text = hit.text;
      byId.set(hit.id, cur);
    });
  }
  for (const f of byId.values()) {
    const age = Math.max(0, now - f.ts);
    f.fused += recencyWeight * Math.pow(0.5, age / halfLife);
  }
  return Array.from(byId.values()).sort((a, b) => b.fused - a.fused || b.ts - a.ts);
}

/** Keep at most `max` snippets, dropping near-duplicates (same first 60 chars). */
export function dedupe(hits: Fused[], max: number): Fused[] {
  const seen = new Set<string>();
  const out: Fused[] = [];
  for (const h of hits) {
    const sig = h.text.toLowerCase().replace(/\s+/g, " ").slice(0, 60);
    if (!sig || seen.has(sig)) continue;
    seen.add(sig);
    out.push(h);
    if (out.length >= max) break;
  }
  return out;
}
