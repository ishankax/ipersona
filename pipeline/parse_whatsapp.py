#!/usr/bin/env python3
"""Parse a WhatsApp chat export (.txt) into the pipeline's JSONL message format.

Handles both export shapes:

  Android:  ``12/31/24, 9:15 PM - Name: text``
  iOS:      ``[31/12/24, 21:15:03] Name: text``

Also handles multi-line messages (a body continues on the lines that carry no
timestamp prefix), ``<Media omitted>`` placeholders (kept as a media_ref, with
an empty text) and system lines ("Messages and calls are end-to-end
encrypted.") which are skipped.

Usage:
    python3 parse_whatsapp.py --subject owner --input "WhatsApp Chat with Kamani.txt" \
        --output ../data/owner_whatsapp.jsonl
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timezone
from typing import List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

CHANNEL = "whatsapp"

# Timestamp chunk: 1-4 digit year, 1-2 digit month/day, 1-2 digit hours.
_TS_BARE = (r"\d{1,4}[.\-/]\d{1,2}[.\-/]\d{1,4}"
            r"(?:,\s*|\s+)\d{1,2}[:.]\d{2}(?:[:.]\d{2})?"
            r"\s*(?:[APap]\.?[Mm]\.?)?")
_TS = r"(?P<ts>" + _TS_BARE + r")"

# The two prefix shapes. The sender is anything without a colon, up to 100 chars.
# The space after the colon is optional: some exports omit it, and since the
# sender cannot contain a colon, the first colon is always the separator.
_LINE_PATTERNS = [
    re.compile(r"^\[\s*" + _TS + r"\s*\]\s+(?P<sender>[^:]{1,100}?):\s*(?P<text>.*)$"),
    re.compile(r"^" + _TS + r"\s+-\s+(?P<sender>[^:]{1,100}?):\s*(?P<text>.*)$"),
]

# A line that carries a whole timestamp prefix (and its separator) but no
# sender is a system notice, not a continuation of the previous message.
_HAS_PREFIX = re.compile(
    r"^(?:\[\s*" + _TS_BARE + r"\s*\]\s|" + _TS_BARE + r"\s+-\s)")

_TIME_FORMATS = ["%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p"]


def _build_formats(date_fmts):
    return ["{}, {}".format(d, t) for d in date_fmts for t in _TIME_FORMATS]


_FORMATS_DAYFIRST = _build_formats(["%d/%m/%Y", "%d/%m/%y"])
_FORMATS_MONTHFIRST = _build_formats(["%m/%d/%Y", "%m/%d/%y"])

# Placeholders WhatsApp writes for stripped media / deleted messages.
_MEDIA_PLACEHOLDERS = {
    "<media omitted>",
    "image omitted", "video omitted", "audio omitted", "sticker omitted",
    "gif omitted", "document omitted", "contact card omitted",
    "this message was deleted", "you deleted this message",
}

# A with-media export writes the real file name: `<attached: 00000042-PHOTO.jpg>`.
_ATTACHED = re.compile(r"^<attached:\s*(?P<name>[^>]+)>$")

_ODD_SPACES = re.compile(r"[   ]")
_INVISIBLE = re.compile("[‎‏‪-‮]")


def _normalize_ts(raw: str) -> Optional[Tuple[str, str]]:
    """Split a raw timestamp chunk into normalized (date, time) strings."""
    s = re.sub(r"\s+", " ", _ODD_SPACES.sub(" ", raw).strip())
    m = re.match(
        r"^(?P<date>\d{1,4}[.\-/]\d{1,2}[.\-/]\d{1,4})(?:,\s*|\s+)(?P<rest>.+)$", s)
    if not m:
        return None
    date = m.group("date").replace(".", "/").replace("-", "/")
    rest = m.group("rest")
    rest = re.sub(r"(\d{1,2})\.(\d{2})", r"\1:\2", rest)
    rest = re.sub(r"([APap])\.?\s?[Mm]\.?",
                  lambda mm: mm.group(1).upper() + "M", rest)
    return date, re.sub(r"\s+", " ", rest).strip()


def _parse_timestamp(raw: str, dayfirst: bool) -> Optional[int]:
    """Parse a timestamp chunk into unix seconds, or None if unparseable."""
    parts = _normalize_ts(raw)
    if parts is None:
        return None
    s = "{}, {}".format(parts[0], parts[1])
    formats = _FORMATS_DAYFIRST if dayfirst else _FORMATS_MONTHFIRST
    for fmt in formats:
        try:
            return int(datetime.strptime(s, fmt).replace(
                tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


def _detect_dayfirst(raw_timestamps) -> Optional[bool]:
    """Resolve the date-field order for a whole file.

    A first field > 12 can only be a day (day-first); a second field > 12 can
    only be a day (month-first). Returns None when every date is ambiguous.
    """
    for raw in raw_timestamps:
        parts = _normalize_ts(raw)
        if parts is None:
            continue
        fields = parts[0].split("/")
        if len(fields) != 3:
            continue
        try:
            first, second = int(fields[0]), int(fields[1])
        except ValueError:
            continue
        if first > 12:
            return True
        if second > 12:
            return False
    return None


def _clean_text(text: str) -> Tuple[str, str]:
    """Return (text, media_ref) for one message body.

    A with-media export writes `<attached: FILE.jpg>` — the real file name,
    which is what the media library needs, so it becomes the media_ref. The
    without-media export writes `<Media omitted>`, which names no file: the
    message then has neither text nor media and is dropped.
    """
    t = _INVISIBLE.sub("", _ODD_SPACES.sub(" ", text)).strip()
    m = _ATTACHED.match(t)
    if m:
        return "", m.group("name").strip()
    if t.lower() in _MEDIA_PLACEHOLDERS:
        return "", ""
    return t, ""


def _match_line(line: str):
    for pat in _LINE_PATTERNS:
        m = pat.match(line)
        if m:
            return m.group("ts"), m.group("sender").strip(), m.group("text")
    return None


def parse_whatsapp(path: str, subject: dict, subjects: dict) -> List[dict]:
    """Parse one WhatsApp export file into a list of message dicts."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    message_ts = [hit[0] for hit in (_match_line(l) for l in lines) if hit]
    dayfirst = _detect_dayfirst(message_ts)
    if dayfirst is None:
        dayfirst = True
        if message_ts:
            common.eprint(
                "[whatsapp] Date order is ambiguous (all dates <= 12/12); "
                "assuming day/month/year. If your export is month/day, "
                "timestamps may be wrong.")

    # Reconstruct logical messages: a message continues on the lines that
    # carry no timestamp prefix at all.
    entries = []
    cur: Optional[list] = None
    for line in lines:
        hit = _match_line(line)
        if hit:
            ts_raw, sender, text = hit
            ts = _parse_timestamp(ts_raw, dayfirst=dayfirst)
            if ts is None:
                if cur is not None:
                    cur[2].append(line)
                continue
            if cur is not None:
                entries.append((cur[0], cur[1], "\n".join(cur[2])))
            cur = [ts, sender, [text]]
        elif cur is not None and not _HAS_PREFIX.match(line):
            cur[2].append(line)
        # else: a prefixed line without a sender is a system notice -> skip it.
    if cur is not None:
        entries.append((cur[0], cur[1], "\n".join(cur[2])))

    chat_id = os.path.splitext(os.path.basename(path))[0] or "whatsapp"
    senders = sorted({s for _, s, _ in entries})
    is_group = len(senders) > 2

    # The correspondent is the person on the *other* side of the chat. In a
    # one-to-one chat that is the single non-subject sender; in a group chat
    # there is no single correspondent, so the chat id stands in for it.
    others = [s for s in senders if not common.is_subject_name(s, subject)]
    if is_group or len(others) != 1:
        correspondent = chat_id
    else:
        correspondent = others[0]

    messages = []
    for ts, sender, text in entries:
        body, media_ref = _clean_text(text)
        if not body and not media_ref:
            continue
        messages.append({
            "ts": ts,
            "channel": CHANNEL,
            "correspondent": correspondent,
            "speaker": "subject" if common.is_subject_name(sender, subject) else "other",
            "text": body,
            "media_ref": media_ref,
            "chat_id": chat_id,
            "is_group": is_group,
        })
    return messages


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="WhatsApp .txt export")
    ap.add_argument("--output", required=True, help="JSONL file to write")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    subjects, subject = common.subject_context(args)
    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    messages = parse_whatsapp(args.input, subject, subjects)
    common.write_messages(messages, args.output)
    subject_msgs = sum(1 for m in messages if m["speaker"] == "subject")
    print("Parsed {} messages from {} ({} from the subject) -> {}".format(
        len(messages), os.path.basename(args.input), subject_msgs, args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
