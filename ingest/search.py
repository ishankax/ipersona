#!/usr/bin/env python3
"""Search the imported chat history from the terminal.

    python3 ingest/search.py --person nuwan "kandy trip"
    python3 ingest/search.py --person nuwan "kawada enne" --who fathima --since 2023-06-01
    python3 ingest/search.py --person nuwan --list-people

Matches the words as typed **and** their Singlish search key (so ``kawada`` also
finds ``kewada`` / ``kawda`` once the Singlish layer is present). Shows the date,
who said it, and the two messages before and after for context.

The index (``search.sqlite`` next to the person's output) is rebuilt by
``ingest/run.py``; this script only reads it. Asking questions *about* the
history in plain language is the bot's ``/ask`` command (Phase 6) — it uses this
same index plus the persona model.
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pipeline"))
sys.path.insert(0, os.path.join(HERE, "..", "singlish"))

try:                                  # Singlish layer (Phase 3) — optional
    from normalize import key_text    # type: ignore
except Exception:                     # pragma: no cover
    def key_text(text: str) -> str:   # type: ignore
        return re.sub(r"[^\w\s]", " ", (text or "").lower())

DEFAULT_ROOT = os.path.expanduser("~/ipersona-data")


def _fts5_available(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _probe USING fts5(x)")
        conn.execute("DROP TABLE _probe")
        return True
    except sqlite3.OperationalError:
        return False


def build_index(messages: List[dict], path: str) -> int:
    """(Re)build the search index from pipeline messages. Returns the row count."""
    if os.path.exists(path):
        os.remove(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    fts = _fts5_available(conn)
    conn.execute("""CREATE TABLE messages(
        id INTEGER PRIMARY KEY, ts INTEGER, channel TEXT, chat_id TEXT,
        correspondent TEXT, speaker TEXT, text TEXT, key TEXT, media_ref TEXT)""")
    conn.execute("CREATE INDEX ix_ts ON messages(ts)")
    conn.execute("CREATE INDEX ix_chat ON messages(chat_id, ts)")
    rows = []
    for i, m in enumerate(sorted(messages, key=lambda m: (m.get("chat_id", ""), m["ts"]))):
        text = m.get("text") or ""
        rows.append((i, m["ts"], m.get("channel", ""), m.get("chat_id", ""),
                     m.get("correspondent", ""), m.get("speaker", ""), text,
                     key_text(text), m.get("media_ref", "")))
    conn.executemany("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)", rows)
    if fts:
        conn.execute("""CREATE VIRTUAL TABLE fts USING fts5(
            text, key, content='messages', content_rowid='id', tokenize='unicode61')""")
        conn.execute("INSERT INTO fts(fts) VALUES('rebuild')")
    conn.execute("CREATE TABLE meta(k TEXT, v TEXT)")
    conn.execute("INSERT INTO meta VALUES('fts', ?)", ("1" if fts else "0",))
    conn.commit()
    conn.close()
    return len(rows)


def _fts_query(query: str) -> str:
    words = [w for w in re.findall(r"\w+", query.lower()) if w]
    parts = []
    for w in words:
        k = key_text(w).strip() or w
        alts = {w, k}
        parts.append("(" + " OR ".join('{}:"{}"*'.format(col, a) for a in sorted(alts)
                                      for col in ("text", "key")) + ")")
    return " AND ".join(parts)


def _date(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


def search(db: str, query: str, who: Optional[str] = None, channel: Optional[str] = None,
           since: Optional[str] = None, until: Optional[str] = None,
           limit: int = 20) -> List[Dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    fts = conn.execute("SELECT v FROM meta WHERE k='fts'").fetchone()[0] == "1"
    where, args = [], []
    if who:
        where.append("lower(m.correspondent) LIKE ?")
        args.append("%" + who.lower() + "%")
    if channel:
        where.append("m.channel = ?")
        args.append(channel)
    if since:
        where.append("m.ts >= ?")
        args.append(int(datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()))
    if until:
        where.append("m.ts < ?")
        args.append(int(datetime.strptime(until, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) + 86400)
    if query.strip():
        if fts:
            sql = ("SELECT m.* FROM fts JOIN messages m ON m.id = fts.rowid WHERE fts MATCH ? "
                   + "".join(" AND " + w for w in where) + " ORDER BY m.ts DESC LIMIT ?")
            args = [_fts_query(query)] + args + [limit]
        else:
            words = re.findall(r"\w+", query.lower())
            for w in words:
                where.append("(lower(m.text) LIKE ? OR m.key LIKE ?)")
                args += ["%" + w + "%", "%" + (key_text(w).strip() or w) + "%"]
            sql = ("SELECT m.* FROM messages m" + (" WHERE " + " AND ".join(where) if where else "")
                   + " ORDER BY m.ts DESC LIMIT ?")
            args.append(limit)
    else:
        sql = ("SELECT m.* FROM messages m" + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY m.ts DESC LIMIT ?")
        args.append(limit)
    hits = [dict(r) for r in conn.execute(sql, args)]
    conn.close()
    return hits


def context(db: str, hit: Dict, n: int = 2) -> List[Dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM messages WHERE chat_id = ? AND id BETWEEN ? AND ? ORDER BY id",
        (hit["chat_id"], hit["id"] - n, hit["id"] + n)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def people(db: str) -> List[Dict]:
    conn = sqlite3.connect(db)
    rows = conn.execute("""SELECT correspondent, channel, COUNT(*) AS n, MIN(ts) AS first, MAX(ts) AS last
                           FROM messages GROUP BY correspondent, channel ORDER BY n DESC""").fetchall()
    conn.close()
    return [{"correspondent": r[0], "channel": r[1], "n": r[2], "first": r[3], "last": r[4]} for r in rows]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("query", nargs="?", default="", help="words to find (any spelling)")
    ap.add_argument("--person", required=True, help="the raw/<person> folder name")
    ap.add_argument("--root", default=DEFAULT_ROOT, help="data root (default ~/ipersona-data)")
    ap.add_argument("--who", help="only chats with this person (part of the name is enough)")
    ap.add_argument("--channel", choices=["whatsapp", "messenger", "sms", "imessage"])
    ap.add_argument("--since", help="YYYY-MM-DD")
    ap.add_argument("--until", help="YYYY-MM-DD")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--context", type=int, default=2, help="messages before/after each hit")
    ap.add_argument("--list-people", action="store_true", help="who you chatted with, and how much")
    args = ap.parse_args(argv)

    db = os.path.join(args.root, "out", args.person, "search.sqlite")
    if not os.path.exists(db):
        print("No index at {}. Run:  python3 ingest/run.py --person {}".format(db, args.person))
        return 2
    if args.list_people:
        for p in people(db):
            print("{:>7}  {:<10} {:<30} {} → {}".format(
                p["n"], p["channel"], p["correspondent"][:30], _date(p["first"])[:10], _date(p["last"])[:10]))
        return 0
    hits = search(db, args.query, args.who, args.channel, args.since, args.until, args.limit)
    if not hits:
        print("No matches.")
        return 0
    for h in hits:
        print("=" * 72)
        print("{}  [{}] chat with {}".format(_date(h["ts"]), h["channel"], h["correspondent"]))
        for c in context(db, h, args.context):
            mark = ">>" if c["id"] == h["id"] else "  "
            who = "me" if c["speaker"] == "subject" else c["correspondent"][:18]
            text = c["text"] or ("[media: {}]".format(c["media_ref"]) if c["media_ref"] else "")
            print("{} {} {:<18} {}".format(mark, _date(c["ts"])[11:], who + ":", text.replace("\n", " / ")))
    print("=" * 72)
    print("{} match(es) shown (newest first). Add --limit N for more.".format(len(hits)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
