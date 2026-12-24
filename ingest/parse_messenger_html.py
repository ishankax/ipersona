"""Parse a Facebook "Download Your Information" export in **HTML** format.

JSON is the better choice (see ``pipeline/parse_messenger.py``); this exists so an
HTML download is not wasted. **Format status: unverified** — written against the
class names Meta used in 2019–2024 exports (``_a6-h`` sender, ``_a6-p`` content,
``_a6-o`` date, and the older ``_2lek``/``_2let``/``_2lem``). If a thread yields
zero messages, STATUS.md says so; send one small ``message_1.html`` (names
changed) and the class map can be extended.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
import common  # noqa: E402
from parse_messenger import fix_mojibake  # noqa: E402

CHANNEL = "messenger"
_FILE = re.compile(r"^message_\d+\.html$")

ROLE_CLASSES = {
    "sender": {"_a6-h", "_2lek", "_2lel", "_3-96 _2pio"},
    "content": {"_a6-p", "_2let"},
    "date": {"_a6-o", "_2lem"},
}

_DATE_FORMATS = [
    "%b %d, %Y %I:%M:%S %p", "%b %d, %Y %I:%M %p", "%B %d, %Y %I:%M:%S %p", "%B %d, %Y %I:%M %p",
    "%b %d, %Y, %I:%M %p", "%B %d, %Y, %I:%M %p", "%b %d, %Y at %I:%M %p", "%B %d, %Y at %I:%M %p",
    "%d %b %Y %H:%M:%S", "%d %B %Y %H:%M", "%Y-%m-%d %H:%M:%S",
]


def parse_fb_date(raw: str) -> Optional[int]:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    s = re.sub(r"^(Mon|Tues|Tue|Wednes|Wed|Thurs|Thu|Fri|Satur|Sat|Sun)day,?\s*", "", s)
    s = re.sub(r"\s*UTC[+-]\d{1,2}(?::\d{2})?$", "", s)
    s = s.replace(" ", " ").replace("\xa0", " ")
    for fmt in _DATE_FORMATS:
        try:
            return int(datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


class _Blocks(HTMLParser):
    """Collect (role, text, attachments) blocks in document order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: List[Tuple[str, str, List[str]]] = []
        self.title = ""
        self._stack: List[Tuple[str, Optional[str]]] = []   # (tag, role)
        self._open: List[dict] = []                          # active role blocks
        self._in_title = False

    @staticmethod
    def _role(classes: str) -> Optional[str]:
        tokens = set(classes.split())
        for role, names in ROLE_CLASSES.items():
            for n in names:
                if set(n.split()) <= tokens:
                    return role
        return None

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        a = dict(attrs)
        role = self._role(a.get("class", "")) if tag == "div" else None
        if role:
            self._open.append({"role": role, "depth": len(self._stack), "text": [], "att": []})
        if tag in ("img", "video", "audio", "a") and self._open:
            src = a.get("src") or a.get("href") or ""
            if src and not src.startswith(("http://", "https://", "#")):
                self._open[-1]["att"].append(src)
        if tag == "br" and self._open:
            self._open[-1]["text"].append("\n")
        if tag not in ("br", "img", "meta", "link", "input", "hr"):
            self._stack.append((tag, role))

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        # pop to the matching start tag
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break
        while self._open and self._open[-1]["depth"] >= len(self._stack):
            b = self._open.pop()
            text = re.sub(r"[ \t]+", " ", "".join(b["text"])).strip()
            self.blocks.append((b["role"], text, b["att"]))

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._open:
            self._open[-1]["text"].append(data)


def parse_thread_file(path: str) -> Tuple[str, List[Tuple[str, int, str, str]]]:
    """Return (title, [(sender, ts, text, media_ref)]) for one HTML part."""
    with open(path, encoding="utf-8", errors="replace") as f:
        p = _Blocks()
        p.feed(f.read())
    msgs: List[Tuple[str, int, str, str]] = []
    cur: Optional[dict] = None
    for role, text, att in p.blocks:
        if role == "sender":
            if cur and cur.get("ts") is not None:
                msgs.append((cur["sender"], cur["ts"], cur["text"], cur["media"]))
            cur = {"sender": fix_mojibake(text), "text": "", "media": "", "ts": None}
        elif cur is None:
            continue
        elif role == "content":
            if text and not cur["text"]:
                cur["text"] = fix_mojibake(text)
            if att and not cur["media"]:
                cur["media"] = att[0]
        elif role == "date":
            cur["ts"] = parse_fb_date(text)
    if cur and cur.get("ts") is not None:
        msgs.append((cur["sender"], cur["ts"], cur["text"], cur["media"]))
    msgs.sort(key=lambda m: m[1])
    return fix_mojibake(p.title.strip()), msgs


def find_threads(root: str) -> Dict[str, List[str]]:
    threads: Dict[str, List[str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        parts = sorted((f for f in filenames if _FILE.match(f)),
                       key=lambda f: int(re.search(r"\d+", f).group()))
        if parts:
            threads[os.path.basename(dirpath)] = [os.path.join(dirpath, f) for f in parts]
    return threads


def parse_messenger_html(root: str, subject: dict, subjects: dict) -> Tuple[List[dict], List[str]]:
    notes: List[str] = []
    threads = find_threads(root)
    if not threads:
        return [], ["no message_N.html files under {}".format(root)]
    loaded = []
    all_senders: Set[str] = set()
    for chat_id, files in sorted(threads.items()):
        msgs: List[Tuple[str, int, str, str]] = []
        title = ""
        for f in files:
            t, m = parse_thread_file(f)
            title = title or t
            msgs.extend(m)
        if not msgs:
            notes.append("thread {!r}: no messages recognised (class map may need updating)".format(chat_id))
            continue
        loaded.append((chat_id, title, msgs))
        all_senders |= {m[0] for m in msgs}
    me = next((n for n in common.subject_names(subject)
               if any(common.canon(n) == common.canon(s) for s in all_senders)), None)
    if me is None:
        notes.append("none of the senders matched me.txt; senders: {}".format(
            ", ".join(sorted(all_senders))))
    me_c = common.canon(me) if me else ""
    out: List[dict] = []
    for chat_id, title, msgs in loaded:
        senders = sorted({m[0] for m in msgs})
        others = [s for s in senders if common.canon(s) != me_c]
        is_group = len(senders) > 2
        correspondent = others[0] if len(others) == 1 else (title or chat_id)
        for sender, ts, text, media in msgs:
            if not text and not media:
                continue
            out.append({
                "ts": ts, "channel": CHANNEL, "correspondent": correspondent,
                "speaker": "subject" if common.canon(sender) == me_c else "other",
                "text": text, "media_ref": media, "chat_id": chat_id, "is_group": is_group,
            })
    return out, notes
