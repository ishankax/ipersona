"""Parse exports of the Android app "SMS Exporter" (smartpositive.com) — CSV and TXT.

Verified on real files (2026-11-16). Both start with a line
``Exported on <date> with SMS Exporter android app …``.

CSV: a blank line, then ``DateTime,Direction,Contact,Phone,Content,Type`` and one row per
message; ``Direction`` is ``Sent`` (from the phone owner) or ``Received``; ``DateTime`` is
``YYYY-MM-DD HH:MM:SS``.

TXT: a header block (``Conversation with <name> (<phone>)``, ``N messages``), then per message
``Received from <name> on YYYY-MM-DD HH:MM`` / ``Sent to <name> on …``, a blank line, the text
(one or more lines), a blank line and a dashed separator.

The export comes from the **owner's** phone. When the subject (me.txt) is the contact, the
``Received`` messages are the subject's; when the subject is the owner, the ``Sent`` ones are.
Channel ``sms``.
"""
from __future__ import annotations

import csv
import os
import re
import sys
from datetime import datetime, timezone
from typing import List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
import common  # noqa: E402

CHANNEL = "sms"
SIGNATURE = "SMS Exporter"
_HDR = re.compile(r"^(?P<dir>Received from|Sent to) (?P<name>.+?) on (?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?)\s*$")
_CONV = re.compile(r"^Conversation with (?P<name>.+?)(?: \((?P<phone>[^)]*)\))?\s*$")
_SEP = re.compile(r"^[-=_]{5,}\s*$")


def is_smsexporter(path: str) -> bool:
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return SIGNATURE in f.readline()
    except OSError:
        return False


def _ts(raw: str) -> Optional[int]:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return int(datetime.strptime(raw.strip(), fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


def _subject_is_contact(subject: dict, names: List[str]) -> bool:
    return any(common.is_subject_name(n, subject) for n in names if n)


def _owner_label(subjects: dict) -> str:
    """How the phone owner is named as a correspondent (set by the importer; falls back to 'owner')."""
    return (subjects.get("owner_name") or "owner") if isinstance(subjects, dict) else "owner"


def _message(ts: int, sent: bool, subject_is_contact: bool, correspondent: str, text: str, chat_id: str) -> dict:
    from_subject = (not sent) if subject_is_contact else sent
    return {"ts": ts, "channel": CHANNEL, "correspondent": correspondent, "speaker": "subject" if from_subject else "other",
            "text": text, "media_ref": "", "chat_id": chat_id, "is_group": False}


def parse_csv(path: str, subject: dict, subjects: dict) -> Tuple[List[dict], List[str]]:
    notes: List[str] = []
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        rows = list(csv.reader(f))
    hi = next((i for i, r in enumerate(rows) if r and r[0].strip() == "DateTime"), None)
    if hi is None:
        return [], ["no 'DateTime,Direction,Contact,Phone,Content,Type' header found"]
    header = [c.strip() for c in rows[hi]]
    col = {name: header.index(name) for name in ("DateTime", "Direction", "Contact", "Phone", "Content") if name in header}
    if len(col) < 5:
        return [], ["header is missing one of DateTime/Direction/Contact/Phone/Content: {}".format(header)]
    chat_id = os.path.splitext(os.path.basename(path))[0]
    data = [r for r in rows[hi + 1:] if len(r) > max(col.values()) and r[col["DateTime"]].strip()]
    contacts = sorted({r[col["Contact"]].strip() for r in data} | {r[col["Phone"]].strip() for r in data})
    subject_is_contact = _subject_is_contact(subject, contacts)
    if not subject_is_contact:
        notes.append("subject not matched as the contact; treating 'Sent' as the subject (owner). Contacts: {}".format(", ".join(contacts)))
    messages: List[dict] = []
    bad = 0
    for r in data:
        ts = _ts(r[col["DateTime"]])
        if ts is None:
            bad += 1
            continue
        text = r[col["Content"]].strip()
        if not text:
            continue
        sent = r[col["Direction"]].strip().lower().startswith("sent")
        contact = r[col["Contact"]].strip() or r[col["Phone"]].strip()
        correspondent = _owner_label(subjects) if subject_is_contact else (common.correspondent_label(contact, CHANNEL, subjects) or contact)
        messages.append(_message(ts, sent, subject_is_contact, correspondent, text, chat_id))
    if bad:
        notes.append("{} rows with an unreadable date skipped".format(bad))
    return messages, notes


def parse_txt(path: str, subject: dict, subjects: dict) -> Tuple[List[dict], List[str]]:
    notes: List[str] = []
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = f.read().split("\n")
    chat_id = os.path.splitext(os.path.basename(path))[0]
    conv_name = conv_phone = ""
    for l in lines[:12]:
        m = _CONV.match(l.strip())
        if m:
            conv_name, conv_phone = m.group("name").strip(), (m.group("phone") or "").strip()
            break
    entries: List[Tuple[int, bool, str, List[str]]] = []
    cur: Optional[Tuple[int, bool, str, List[str]]] = None
    for l in lines:
        m = _HDR.match(l)
        if m:
            if cur:
                entries.append(cur)
            ts = _ts(m.group("ts"))
            cur = (ts if ts is not None else 0, m.group("dir") == "Sent to", m.group("name").strip(), [])
            continue
        if cur is None:
            continue
        if _SEP.match(l):
            entries.append(cur)
            cur = None
            continue
        if l.strip():
            cur[3].append(l.rstrip())
    if cur:
        entries.append(cur)
    names = sorted({e[2] for e in entries} | {conv_name, conv_phone})
    subject_is_contact = _subject_is_contact(subject, names)
    if not subject_is_contact:
        notes.append("subject not matched as the contact; treating 'Sent to' as the subject (owner). Contact: {}".format(", ".join(n for n in names if n)))
    messages: List[dict] = []
    for ts, sent, name, body in entries:
        text = "\n".join(body).strip()
        if not ts or not text:
            continue
        contact = name or conv_name or conv_phone
        correspondent = _owner_label(subjects) if subject_is_contact else (common.correspondent_label(contact, CHANNEL, subjects) or contact)
        messages.append(_message(ts, sent, subject_is_contact, correspondent, text, chat_id))
    return messages, notes
