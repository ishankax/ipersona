#!/usr/bin/env python3
"""Parse a Facebook Messenger export into the pipeline's JSONL message format.

Two export shapes are understood:

1. *Download Your Information* (JSON) — one folder per conversation, long
   threads split across ``message_1.json``, ``message_2.json``, …::

       {"participants": [{"name": "Alice"}, {"name": "You"}],
        "messages": [{"sender_name": "Alice", "timestamp_ms": 1700000000000,
                      "content": "hi", "type": "Generic"}, ...]}

2. *Download secure storage data* (E2EE chats) — one flat file per
   conversation, with ``senderName`` / ``text`` / ``timestamp`` keys.

Meta writes UTF-8 bytes as if each byte were a Latin-1 character, so text
arrives mojibaked ("ðŸ˜€" for "👍"). This parser repairs that.

Non-text events (reactions, "sent an attachment", calls, group notices) are
dropped; photo entries are kept with a ``media_ref`` and an empty text.

Usage:
    python3 parse_messenger.py --subject owner --input /path/to/messages \
        --output ../data/owner_messenger.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import List, Optional, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

CHANNEL = "messenger"

_DYI_FILE = re.compile(r"^message_\d+\.json$")

# Folders that hold no conversation JSON.
_SKIP_DIRS = {"message_requests", "filtered_threads", "media", "photos", "videos",
              "audio", "gifs", "files", "stickers_used"}

# Meta's "type" values that never carry text.
_SYSTEM_TYPES = {"Call", "Subscribe", "Unsubscribe"}

# Content Meta generates for non-text events.
_SYSTEM_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^liked a message\.?$",
        r"^reacted .{1,8} to (your|a) message\.?$",
        r"^(?P<who>.+) reacted .{1,8} to (your|a) message\.?$",
        r"^(?P<who>.+) liked a message\.?$",
        r"^(?P<who>.+) sent an attachment\.$",
        r"^sent an attachment\.$",
        r"^(?P<who>.+) sent a (photo|video|voice message|gif|sticker|link)\.$",
        r"^(?P<who>.+) shared a (story|post|reel|link)\.$",
        r"^(?P<who>.+) unsent a message\.$",
        r"^(?P<who>.+) (started|ended|missed) (a|an|the|your) (audio |video )?(call|chat)\.$",
        r"^(started|ended|missed) an? (audio |video )?(call|chat)$",
        r"^(audio|video) (call|chat) ended$",
        r"^the (audio|video) (call|chat) ended\.$",
        r"^you called (?P<target>.+)\.$",
        r"^(?P<who>.+) called you\.$",
        r"^(?P<who>.+) missed your (audio |video )?call\.$",
        r"^you missed an? (audio |video )?call from (?P<target>.+)\.$",
        r"^(?P<who>.+) (created|named) the group\b.*$",
        r"^(?P<who>.+) (added|removed) (?P<target>.+) (to|from) the group\.$",
        r"^(?P<who>.+) left the (group|chat|conversation)\.$",
        r"^(?P<who>.+) changed the group (name|photo)\b.*$",
        r"^mentioned you in (their|a) story\.?$",
    )
]


def _build_cp1252_reverse() -> "dict[str, int]":
    """Map every character Windows-1252 can produce back to its byte.

    Bytes 0x81, 0x8D, 0x8F, 0x90 and 0x9D are undefined in Windows-1252; a
    round trip through it turns them into the matching C1 control character.
    That gives one table that inverts both spellings of Meta's mojibake: the
    Windows-1252 one ('”' = byte 0x94) and the plain Latin-1 one (byte 0x94
    kept as '”' is not Latin-1, so it arrives as the control char 0x94).
    """
    reverse: "dict[str, int]" = {}
    for b in range(0x80, 0x100):
        try:
            ch = bytes([b]).decode("cp1252")
        except UnicodeDecodeError:
            ch = chr(b)
        reverse.setdefault(ch, b)
    return reverse


_CP1252_REVERSE = _build_cp1252_reverse()


def _mojibake_to_bytes(value: str) -> "Optional[bytes]":
    """Turn a mojibake string back into the bytes it came from."""
    out = bytearray()
    for ch in value:
        byte = _CP1252_REVERSE.get(ch)
        if byte is None:
            code = ord(ch)
            if code > 0xFF:
                return None
            byte = code
        out.append(byte)
    return bytes(out)


def fix_mojibake(value: str) -> str:
    """Undo Meta's UTF-8-read-as-Latin-1 encoding of a string.

    Meta writes UTF-8 bytes as if each byte were a single character. Those
    bytes reach the export either as Windows-1252 characters (the usual case,
    since Meta's export tool runs on Windows) or as raw Latin-1/C1 control
    characters. One reverse table inverts both.

    A string that is already correct (pure ASCII, or not valid UTF-8 once
    decoded) is returned unchanged.
    """
    if not value or value.isascii():
        return value
    raw = _mojibake_to_bytes(value)
    if raw is None:
        return value
    try:
        fixed = raw.decode("utf-8")
    except UnicodeDecodeError:
        return value
    if "�" in fixed:
        return value
    return fixed


def _is_system(text: str, names: Set[str]) -> bool:
    """Whether the text is a Meta-generated event notice."""
    for p in _SYSTEM_PATTERNS:
        m = p.match(text)
        if not m:
            continue
        people = [v for k, v in m.groupdict().items() if v is not None]
        if all(v.strip().lower() in names or v.strip().lower() == "you"
               for v in people):
            return True
    return False


def _read_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _is_e2ee(data) -> bool:
    return (isinstance(data, dict)
            and isinstance(data.get("messages"), list)
            and isinstance(data.get("participants"), list)
            and all(isinstance(p, str) for p in data["participants"]))


def find_threads(path: str, cache=None) -> "dict[str, list[str]]":
    """Map a thread id to the JSON file(s) holding that conversation."""
    if os.path.isfile(path):
        if _DYI_FILE.match(os.path.basename(path)):
            return {os.path.basename(os.path.dirname(os.path.abspath(path))):
                    [path]}
        return {os.path.splitext(os.path.basename(path))[0]: [path]}
    if not os.path.isdir(path):
        raise FileNotFoundError(
            "{!r} not found. Point --input at the unzipped export folder "
            "(or a thread .json file inside it).".format(path))

    root = os.path.abspath(path)
    threads: "dict[str, list[str]]" = {}
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        dyi = sorted(f for f in filenames if _DYI_FILE.match(f))
        if dyi:
            threads.setdefault(os.path.basename(dirpath), []).extend(
                os.path.join(dirpath, f) for f in dyi)
            continue
        if os.path.basename(dirpath) != "messages" and os.path.abspath(dirpath) != root:
            continue
        for f in sorted(filenames):
            if not f.endswith(".json"):
                continue
            full = os.path.join(dirpath, f)
            try:
                data = _read_json(full)
            except (OSError, ValueError):
                continue
            if _is_e2ee(data):
                if cache is not None:
                    cache[full] = data
                threads.setdefault(os.path.splitext(f)[0], []).append(full)
    return threads


def _part_number(file: str) -> int:
    m = re.search(r"(\d+)", os.path.basename(file))
    return int(m.group(1)) if m else 0


def _normalize(m) -> Optional[Tuple[str, int, str, bool, str, str]]:
    """Turn one raw message into (sender, ts_ms, text, unsent, kind, media_ref)."""
    if not isinstance(m, dict):
        return None
    sender = m.get("sender_name") or m.get("senderName")
    ts = m.get("timestamp_ms", m.get("timestamp"))
    if not sender or not isinstance(ts, (int, float)):
        return None
    text = m.get("content") if "content" in m else m.get("text")
    media_ref = ""
    photos = m.get("photos") or []
    if photos and isinstance(photos, list) and isinstance(photos[0], dict):
        media_ref = photos[0].get("uri") or photos[0].get("uri", "")
    if not media_ref:
        media = m.get("media") or {}
        if isinstance(media, dict) and media.get("uri"):
            media_ref = media["uri"]
    return (
        fix_mojibake(sender),
        int(ts),
        fix_mojibake(text or "").strip(),
        bool(m.get("is_unsent") or m.get("isUnsent")),
        m.get("type") or "",
        media_ref,
    )


def _load_thread(files: List[str], cache=None):
    """Return (participants, messages oldest-first, unrecognised count)."""
    participants: Set[str] = set()
    raw = []
    for file in sorted(files, key=_part_number):
        try:
            data = cache.pop(file) if cache and file in cache else _read_json(file)
        except (OSError, ValueError) as e:
            common.eprint("[messenger] Skipping unreadable file {!r}: {}".format(file, e))
            continue
        if not isinstance(data, dict):
            continue
        for p in data.get("participants", []) or []:
            name = p.get("name") if isinstance(p, dict) else p
            if isinstance(name, str) and name:
                participants.add(fix_mojibake(name))
        raw.extend(data.get("messages", []) or [])

    msgs = []
    bad = 0
    for m in raw:
        n = _normalize(m)
        if n is None:
            bad += 1
        else:
            msgs.append(n)
    # Meta writes the newest messages first; a stable sort restores
    # chronological order and keeps same-millisecond order.
    msgs.sort(key=lambda m: m[1])
    return participants, msgs, bad


def _resolve_self(subject: dict, subjects: dict, senders: Set[str]) -> Optional[str]:
    """Which sender is the subject? The subject's names from subjects.json win."""
    for name in common.subject_names(subject):
        if name in senders:
            return name
    return None


def parse_messenger(path: str, subject: dict, subjects: dict) -> List[dict]:
    """Parse a Messenger export folder (or single thread file) into messages."""
    cache: dict = {}
    threads = find_threads(path, cache)
    if not threads:
        common.die(
            "No conversation files found under {!r}. Make sure the export was "
            "requested in JSON format (not HTML) and is unzipped.".format(path))

    loaded = []
    skipped = 0
    for chat_id, files in sorted(threads.items()):
        participants, msgs, bad = _load_thread(files, cache)
        skipped += bad
        loaded.append((chat_id, participants, msgs))

    senders = {m[0] for _, _, msgs in loaded for m in msgs}
    me = _resolve_self(subject, subjects, senders)
    if me is None:
        common.die(
            "Couldn't tell which sender is the subject in this Messenger export. "
            "Add the subject's display name for the 'messenger' channel to "
            "subjects.json. Senders found: {}.".format(
                ", ".join(repr(s) for s in sorted(senders))))

    messages = []
    seen: Set[Tuple[str, int, str]] = set()
    duplicates = 0
    for chat_id, participants, msgs in loaded:
        names = {n.lower() for n in participants} | {m[0].lower() for m in msgs}
        is_group = len(participants) > 2 or len({m[0] for m in msgs}) > 2
        # The correspondent is the one person who is not the subject.
        others = sorted({m[0] for m in msgs if m[0] != me})
        correspondent = others[0] if len(others) == 1 else (
            ", ".join(others) if others else "")
        for m in msgs:
            sender, ts_ms, text, unsent, kind, media_ref = m
            if unsent or kind in _SYSTEM_TYPES:
                continue
            if not text and not media_ref:
                continue
            if text and _is_system(text, names):
                continue
            key = (sender, ts_ms, text)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            messages.append({
                "ts": ts_ms // 1000,
                "channel": CHANNEL,
                "correspondent": correspondent,
                "speaker": "subject" if sender == me else "other",
                "text": text,
                "media_ref": media_ref,
                "chat_id": chat_id,
                "is_group": is_group,
            })
    if skipped:
        common.eprint("[messenger] Skipped {} entries in an unrecognised shape.".format(skipped))
    if duplicates:
        common.eprint("[messenger] Dropped {} messages found in both downloads.".format(duplicates))
    return messages


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True,
                    help="unzipped Messenger export folder (or a thread .json file)")
    ap.add_argument("--output", required=True, help="JSONL file to write")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    subjects, subject = common.subject_context(args)
    if not os.path.exists(args.input):
        common.die("input not found: {}".format(args.input))

    messages = parse_messenger(args.input, subject, subjects)
    common.write_messages(messages, args.output)
    subject_msgs = sum(1 for m in messages if m["speaker"] == "subject")
    print("Parsed {} messages from Messenger ({} from the subject) -> {}".format(
        len(messages), subject_msgs, args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
