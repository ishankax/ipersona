/** Turso / libSQL over its HTTP pipeline API, exposing the small subset of the D1 statement
 *  interface the bot uses (prepare → bind → first / all / run). One request per statement;
 *  no connection to hold, so it runs anywhere fetch runs (Workers, Node, tests).
 *
 *  Why: D1 Free meters 5M row reads/day; Turso Free gives 500M/month on the same SQLite
 *  dialect (FTS5, triggers), so the schema and every query stay identical. */

export interface DbMeta { changes: number; last_row_id: number; rows_read: number; rows_written: number; duration: number }
export interface DbResult<T> { results: T[]; success: boolean; meta: DbMeta }
export interface DbStmt {
  bind(...values: unknown[]): DbStmt;
  first<T = Record<string, unknown>>(): Promise<T | null>;
  all<T = Record<string, unknown>>(): Promise<DbResult<T>>;
  run(): Promise<{ success: boolean; meta: DbMeta }>;
}
export interface Db {
  prepare(sql: string): DbStmt;
  /** Many statements in ONE round trip (D1: db.batch; Turso: one pipeline request).
   *  Matters on Workers Free, where each Turso query is a subrequest and a request may make ≤ 50. */
  batch<T = Record<string, unknown>>(stmts: DbStmt[]): Promise<DbResult<T>[]>;
}

type HranaValue =
  | { type: "null" } | { type: "integer"; value: string } | { type: "float"; value: number }
  | { type: "text"; value: string } | { type: "blob"; base64: string };

export function toHrana(v: unknown): HranaValue {
  if (v === null || v === undefined) return { type: "null" };
  if (typeof v === "number") return Number.isInteger(v) ? { type: "integer", value: String(v) } : { type: "float", value: v };
  if (typeof v === "bigint") return { type: "integer", value: v.toString() };
  if (typeof v === "boolean") return { type: "integer", value: v ? "1" : "0" };
  if (v instanceof ArrayBuffer || ArrayBuffer.isView(v)) {
    const bytes = v instanceof ArrayBuffer ? new Uint8Array(v) : new Uint8Array((v as ArrayBufferView).buffer);
    let s = ""; for (const b of bytes) s += String.fromCharCode(b);
    return { type: "blob", base64: btoa(s) };
  }
  return { type: "text", value: String(v) };
}

export function fromHrana(v: HranaValue): unknown {
  switch (v.type) {
    case "null": return null;
    case "integer": { const n = Number(v.value); return Number.isSafeInteger(n) ? n : v.value; }
    case "float": return v.value;
    case "text": return v.value;
    case "blob": return v.base64;
    default: return null;
  }
}

/** libsql://host → https://host (the HTTP API lives on the same host). */
export function httpUrl(url: string): string {
  return url.replace(/^libsql:\/\//, "https://").replace(/^ws(s)?:\/\//, "https://").replace(/\/+$/, "");
}

interface ExecResult {
  cols: { name: string }[]; rows: HranaValue[][];
  affected_row_count: number; last_insert_rowid: string | null; rows_read?: number; rows_written?: number; query_duration_ms?: number;
}

export class TursoDb implements Db {
  private readonly base: string;
  constructor(url: string, private readonly token: string, private readonly fetchFn: typeof fetch = (i, o) => fetch(i, o)) {
    this.base = httpUrl(url);
  }

  prepare(sql: string): DbStmt { return new TursoStmt(this, sql, []); }

  async execute(sql: string, args: unknown[]): Promise<ExecResult> {
    return (await this.pipeline([{ sql, args }]))[0];
  }

  async batch<T = Record<string, unknown>>(stmts: DbStmt[]): Promise<DbResult<T>[]> {
    if (!stmts.length) return [];
    const parts = stmts.map((st) => {
      if (!(st instanceof TursoStmt)) throw new Error("turso batch: statement from another database");
      return { sql: st.sql, args: st.args };
    });
    const res = await this.pipeline(parts);
    return res.map((r) => ({ results: TursoStmt.rows<T>(r), success: true, meta: TursoStmt.meta(r) }));
  }

  /** Statements run in order on one stream; the first error aborts with its SQL in the message. */
  private async pipeline(stmts: { sql: string; args: unknown[] }[]): Promise<ExecResult[]> {
    const body = { requests: [...stmts.map((st) => ({ type: "execute", stmt: { sql: st.sql, args: st.args.map(toHrana) } })), { type: "close" }] };
    const r = await this.fetchFn(this.base + "/v2/pipeline", {
      method: "POST", headers: { "content-type": "application/json", authorization: "Bearer " + this.token }, body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(`turso ${r.status}: ${(await r.text()).slice(0, 200)}`);
    const j: any = await r.json();
    const out: ExecResult[] = [];
    for (let i = 0; i < stmts.length; i++) {
      const it = j.results?.[i];
      if (!it || it.type !== "ok") throw new Error(`turso: ${it?.error?.message ?? "no result"} — ${stmts[i].sql.slice(0, 80)}`);
      out.push(it.response.result as ExecResult);
    }
    return out;
  }
}

class TursoStmt implements DbStmt {
  constructor(private readonly db: TursoDb, readonly sql: string, readonly args: unknown[]) {}
  bind(...values: unknown[]): DbStmt { return new TursoStmt(this.db, this.sql, values); }

  static meta(r: ExecResult): DbMeta {
    return { changes: r.affected_row_count ?? 0, last_row_id: r.last_insert_rowid === null || r.last_insert_rowid === undefined ? 0 : Number(r.last_insert_rowid),
             rows_read: r.rows_read ?? 0, rows_written: r.rows_written ?? 0, duration: r.query_duration_ms ?? 0 };
  }
  static rows<T>(r: ExecResult): T[] {
    const names = r.cols.map((c) => c.name);
    return r.rows.map((row) => { const o: Record<string, unknown> = {}; row.forEach((v, i) => { o[names[i]] = fromHrana(v); }); return o as T; });
  }
  async all<T = Record<string, unknown>>(): Promise<DbResult<T>> {
    const r = await this.db.execute(this.sql, this.args);
    return { results: TursoStmt.rows<T>(r), success: true, meta: TursoStmt.meta(r) };
  }
  async first<T = Record<string, unknown>>(): Promise<T | null> {
    const r = await this.db.execute(this.sql, this.args);
    const rows = TursoStmt.rows<T>(r);
    return rows.length ? rows[0] : null;
  }
  async run(): Promise<{ success: boolean; meta: DbMeta }> {
    const r = await this.db.execute(this.sql, this.args);
    return { success: true, meta: TursoStmt.meta(r) };
  }
}
