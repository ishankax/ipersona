#!/usr/bin/env python3
"""Apply SQL files (migrations, import batches) to a Turso database over its HTTP API.

    python3 scripts/turso_apply.py migrations/0001_init.sql migrations/0002_media_rules.sql
    python3 scripts/turso_apply.py import-asha/batch-*.sql
    python3 scripts/turso_apply.py --sql "SELECT COUNT(*) AS n FROM messages"

URL from --url or TURSO_URL (also read from ~/ipersona-data/bot.env); token from TURSO_AUTH_TOKEN
(also read from ~/ipersona-data/secrets.env). Statements are split with sqlite3.complete_statement
(so triggers with BEGIN…END stay whole) and sent --chunk at a time. Stops at the first error and
prints the file and statement, so a rerun can start from there (--start N skips the first N files).
Writes are never retried automatically (a timed-out request may have been applied).
"""
import argparse, json, os, sqlite3, sys, urllib.request, time

def load_env(path):
    out = {}
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1); out[k] = v.strip().strip('"')
    except OSError:
        pass
    return out

def statements(text):
    buf = []
    for line in text.splitlines(keepends=True):
        buf.append(line)
        if sqlite3.complete_statement("".join(buf)):
            s = "".join(buf).strip()
            if s and not all(l.strip().startswith("--") or not l.strip() for l in s.splitlines()):
                yield s
            buf = []
    rest = "".join(buf).strip()
    if rest and not all(l.strip().startswith("--") or not l.strip() for l in rest.splitlines()):
        yield rest

def pipeline(base, token, stmts, retry=False):
    """One HTTP request. Writes are NOT retried: a request that timed out may still have been
    applied, and replaying it duplicates rows (it did once: 200 rows). Reads may retry."""
    body = {"requests": [{"type": "execute", "stmt": {"sql": s}} for s in stmts] + [{"type": "close"}]}
    req = urllib.request.Request(base + "/v2/pipeline", data=json.dumps(body).encode("utf-8"),
                                 headers={"content-type": "application/json", "authorization": "Bearer " + token})
    for attempt in range(4 if retry else 1):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if not retry or attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--sql", help="run one statement and print the rows")
    ap.add_argument("--url", default=None)
    ap.add_argument("--chunk", type=int, default=100, help="statements per request")
    ap.add_argument("--start", type=int, default=0, help="skip the first N files")
    args = ap.parse_args(argv)

    env = {**load_env("~/ipersona-data/bot.env"), **load_env("~/ipersona-data/secrets.env"), **os.environ}
    url = args.url or env.get("TURSO_URL"); token = env.get("TURSO_AUTH_TOKEN")
    if not url or not token:
        sys.exit("need TURSO_URL and TURSO_AUTH_TOKEN")
    base = url.replace("libsql://", "https://").rstrip("/")

    if args.sql:
        res = pipeline(base, token, [args.sql], retry=args.sql.lstrip().upper().startswith("SELECT"))["results"][0]
        if res["type"] != "ok":
            sys.exit("error: " + res["error"]["message"])
        r = res["response"]["result"]
        names = [c["name"] for c in r["cols"]]
        for row in r["rows"]:
            print({n: (v.get("value") if v["type"] != "null" else None) for n, v in zip(names, row)})
        print("rows_read", r.get("rows_read"), "rows_written", r.get("rows_written"))
        return 0

    files = args.files[args.start:]
    total_written = 0
    for fi, path in enumerate(files, start=args.start):
        with open(path, encoding="utf-8") as f:
            stmts = list(statements(f.read()))
        done = 0
        for i in range(0, len(stmts), args.chunk):
            chunk = stmts[i:i + args.chunk]
            try:
                out = pipeline(base, token, chunk)
            except Exception as e:
                print("NETWORK ERROR in {} at statement {}: {}".format(path, i + 1, e))
                print("The chunk may or may not have been applied. Check the row count, delete duplicates")
                print("(see bot/README.md §3b), then rerun with --start {}".format(fi))
                return 1
            for j, res in enumerate(out["results"][:len(chunk)]):
                if res["type"] != "ok":
                    print("ERROR in {} statement {}: {}\n  {}".format(path, i + j + 1, res["error"]["message"], chunk[j][:160]))
                    print("rerun with --start {} after fixing".format(fi))
                    return 1
                total_written += res["response"]["result"].get("rows_written", 0) or 0
            done += len(chunk)
        print("{:3d}/{} {}: {} statements".format(fi + 1, len(files) + args.start, os.path.basename(path), done), flush=True)
    print("done; rows_written (incl. index/FTS rows):", total_written)
    return 0

if __name__ == "__main__":
    sys.exit(main())
