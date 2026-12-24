"""Parse iMazing "Messages" exports (iPhone SMS / iMessage) into pipeline messages.

**Format status: unverified.** This parser was written against iMazing's documented
column names and a synthetic sample, not a real export. It is deliberately
tolerant: it finds the columns by name fragments (date / sender / text / type /
chat / attachment) and tries several date layouts. When a real export does not
parse, ``STATUS.md`` lists the header it saw; send that header (no messages) and
the parser can be fixed in minutes.

CSV: one row per message. TXT: one message per line, ISO timestamp first, e.g.
``[2024-12-31 21:15:03] Kamani Silva: text`` or ``2024-12-31 21:15:03 - Kamani: text``.
Lines without a timestamp continue the previous message.

Channel is ``"imessage"`` (covers both SMS and iMessage on the phone).
"""
from __future__ import annotations

import csv
import os
import re
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
import common  # noqa: E402

CHANNEL = "imessage"

_DATE_FORMATS = [
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M",
    "%Y-%m-%d %I:%M:%S %p", "%Y-%m-%d %I:%M %p",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %I:%M %p",
    "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p",
    "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M",
    "%d %b %Y %H:%M:%S", "%d %b %Y %H:%M", "%b %d, %Y %I:%M:%S %p", "%b %d, %Y %I:%M %p",
]

_OUTGOING = {"outgoing", "sent", "me", "from me", "out", "2"}
_INCOMING = {"incoming", "received", "in", "1"}

_TXT_LINE = re.compile(
    r"^\[?\s*(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap][Mm])?)\s*\]?"
    r"\s*[-–:]?\s*(?P<sender>[^:]{1,100}?):\s*(?P<text>.*)$")


def parse_date(raw: str) -> Optional[int]:
    s = re.sub(r"\s+", " ", (raw or "").strip().replace("T", " ").replace(",", ""))
    s = re.sub(r"\.\d+$", "", s)                     # fractional seconds
    s = re.sub(r"\s*(UTC|GMT)?[+-]\d{2}:?\d{2}$", "", s)  # trailing offset
    for fmt in _DATE_FORMATS:
        try:
            return int(datetime.strptime(s, fmt.replace(",", "")).replace(
                tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


def _find_col(header: List[str], *fragments: str) -> Optional[int]:
    low = [h.strip().lower() for h in header]
    for frag in fragments:
        for i, h in enumerate(low):
            if h == frag:
                return i
    for frag in fragments:
        for i, h in enumerate(low):
            if frag in h:
                return i
    return None


def columns(header: List[str]) -> Dict[str, Optional[int]]:
    return {
        "date": _find_col(header, "message date", "date", "time"),
        "type": _find_col(header, "type", "direction", "status"),
        "sender": _find_col(header, "sender name", "sender", "from", "name"),
        "sender_id": _find_col(header, "sender id", "handle", "number", "phone"),
        "chat": _find_col(header, "chat session", "chat", "conversation", "thread"),
        "text": _find_col(header, "text", "message", "body", "content"),
        "attachment": _find_col(header, "attachment", "file", "media"),
    }


def _speaker(row_type: str, sender: str, subject: dict) -> Optional[str]:
    t = (row_type or "").strip().lower()
    if t in _OUTGOING:
        return "subject"
    if t in _INCOMING:
        return "other"
    if common.is_subject_name(sender, subject):
        return "subject"
    return None


def parse_csv(path: str, subject: dict, subjects: dict) -> Tuple[List[dict], List[str]]:
    """Return (messages, notes). Notes explain anything the parser had to guess."""
    notes: List[str] = []
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        sample = f.read(8192)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(f, dialect)
        rows = list(reader)
    if not rows:
        return [], ["empty file"]
    header = rows[0]
    cols = columns(header)
    if cols["date"] is None or cols["text"] is None:
        notes.append("could not find a date and a text column in header: {}".format(header))
        return [], notes

    chat_id = os.path.splitext(os.path.basename(path))[0]
    messages: List[dict] = []
    unparsed_dates = 0
    unknown_speaker = 0
    for row in rows[1:]:
        if not row or all(not c.strip() for c in row):
            continue

        def cell(name: str) -> str:
            i = cols.get(name)
            return row[i].strip() if i is not None and i < len(row) else ""

        ts = parse_date(cell("date"))
        if ts is None:
            unparsed_dates += 1
            continue
        text = cell("text")
        media_ref = cell("attachment")
        if not text and not media_ref:
            continue
        sender = cell("sender") or cell("sender_id")
        speaker = _speaker(cell("type"), sender, subject)
        if speaker is None:
            unknown_speaker += 1
            speaker = "other"
        chat = cell("chat") or chat_id
        correspondent = common.correspondent_label(chat, "sms", subjects) or chat
        if speaker == "other" and sender and not chat:
            correspondent = common.correspondent_label(sender, "sms", subjects) or sender
        messages.append({
            "ts": ts, "channel": CHANNEL, "correspondent": correspondent,
            "speaker": speaker, "text": text, "media_ref": media_ref,
            "chat_id": chat, "is_group": False,
        })
    if unparsed_dates:
        notes.append("{} row(s) had a date in a layout I do not know (first date cell: {!r})".format(
            unparsed_dates, rows[1][cols["date"]] if len(rows) > 1 and cols["date"] < len(rows[1]) else ""))
    if unknown_speaker:
        notes.append("{} row(s) had no direction column and a sender not in me.txt; "
                     "they were marked as the other person".format(unknown_speaker))
    return messages, notes


def parse_txt(path: str, subject: dict, subjects: dict) -> Tuple[List[dict], List[str]]:
    notes: List[str] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    chat_id = os.path.splitext(os.path.basename(path))[0]
    entries: List[list] = []
    for line in lines:
        m = _TXT_LINE.match(line)
        if m:
            ts = parse_date(m.group("ts"))
            if ts is None:
                continue
            entries.append([ts, m.group("sender").strip(), [m.group("text")]])
        elif entries and line.strip():
            entries[-1][2].append(line)
    senders = sorted({e[1] for e in entries})
    others = [s for s in senders if not common.is_subject_name(s, subject)]
    if len(others) == len(senders) and senders:
        notes.append("none of the senders matched me.txt: {}".format(", ".join(senders)))
    correspondent = others[0] if len(others) == 1 else chat_id
    messages = []
    for ts, sender, parts in entries:
        text = "\n".join(parts).strip()
        if not text:
            continue
        messages.append({
            "ts": ts, "channel": CHANNEL, "correspondent": correspondent,
            "speaker": "subject" if common.is_subject_name(sender, subject) else "other",
            "text": text, "media_ref": "", "chat_id": chat_id,
            "is_group": len(senders) > 2,
        })
    return messages, notes
