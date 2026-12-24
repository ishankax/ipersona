#!/usr/bin/env python3
"""Cut a person's history into short conversation pieces for meaning search (bot table `chunks`).

    python3 scripts/make_chunks.py <persona-id> "<Display Name>" <filtered.jsonl> <out.sql>

A piece = consecutive messages of one chat, at most 8 messages / ~700 characters, never across a
30-minute gap. Lines read "HH:MM Name: text" so the embedding sees who said what.
"""
import json, sys, time
from collections import defaultdict

MAX_MSGS, MAX_CHARS, GAP = 8, 700, 1800
TZ = 19800   # Asia/Colombo, UTC+5:30

def q(s):
    return "'" + str(s).replace("'", "''") + "'"

def main():
    persona, name, src, out = sys.argv[1:5]
    by_chat = defaultdict(list)
    for line in open(src, encoding="utf-8"):
        if not line.strip():
            continue
        m = json.loads(line)
        if m.get("is_group"):
            continue
        by_chat[m.get("chat_id", "")].append(m)
    stmts, n_chunks = [], 0
    for chat, msgs in by_chat.items():
        msgs.sort(key=lambda m: m["ts"])
        cur, chars = [], 0
        def flush():
            nonlocal cur, chars, n_chunks
            if not cur:
                return
            lines = []
            for m in cur:
                who = name if m.get("speaker") == "subject" else (m.get("correspondent") or "me")
                t = time.strftime("%H:%M", time.gmtime(int(m["ts"]) + TZ))   # Sri Lanka time
                lines.append(f"{t} {who}: {' '.join(str(m.get('text', '')).split())[:300]}")
            stmts.append("INSERT INTO chunks (persona, chat_id, start_ts, end_ts, n, text) VALUES (%s, %s, %d, %d, %d, %s);" % (
                q(persona), q(chat), int(cur[0]["ts"]), int(cur[-1]["ts"]), len(cur), q("\n".join(lines))))
            n_chunks += 1
            cur, chars = [], 0
        for m in msgs:
            text = str(m.get("text", "")).strip()
            if not text:
                continue
            if cur and (int(m["ts"]) - int(cur[-1]["ts"]) > GAP or len(cur) >= MAX_MSGS or chars + len(text) > MAX_CHARS):
                flush()
            cur.append(m); chars += len(text)
        flush()
    open(out, "w", encoding="utf-8").write("\n".join(stmts) + "\n")
    print(f"{persona}: {n_chunks} chunks")

if __name__ == "__main__":
    main()
