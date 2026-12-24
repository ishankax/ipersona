"""Catalogue (and optionally sort) the photos, videos and voice notes in an export.

The catalogue is a CSV the media library (Phase 7) and the bot read. Files are
**not** moved out of the raw folder by default — the catalogue points at them —
so the raw export stays intact. ``--copy-media DIR`` additionally copies them
into ``DIR/<person>/<photo|video|audio|document>/<chat>/``.

Columns: id, subject, channel, chat, kind, filename, path, bytes, mtime,
referenced (1 when a chat message points at the file), consent_level (empty —
the owner fills it in: 0 public, 1 private, 2 intimate), tags (empty).
"""
from __future__ import annotations

import csv
import hashlib
import os
import shutil
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Set

from detect import export_root, media_kind  # noqa: E402

FIELDS = ["id", "subject", "channel", "chat", "kind", "filename", "path", "bytes", "mtime",
          "referenced", "consent_level", "tags"]


def _channel_and_chat(path: str, person_dir: str, chat_dirs: Dict[str, str],
                      fb_roots: Iterable[str]) -> "tuple[str, str]":
    d = os.path.dirname(os.path.abspath(path))
    # WhatsApp: media sits next to the chat .txt
    for folder, chat in chat_dirs.items():
        if d == folder or d.startswith(folder + os.sep):
            return "whatsapp", chat
    for root in fb_roots:
        if path.startswith(root + os.sep):
            rel = os.path.relpath(d, root).split(os.sep)
            # messages/inbox/<thread>/photos/...  -> thread
            if "inbox" in rel:
                i = rel.index("inbox")
                return "messenger", rel[i + 1] if len(rel) > i + 1 else ""
            if rel and rel[0] in ("posts", "photos_and_videos", "your_facebook_activity"):
                return "facebook", rel[-1]
            return "facebook", rel[0] if rel and rel[0] != "." else ""
    return "other", os.path.basename(export_root(path, person_dir))


def build_catalog(person: str, person_dir: str, media_files: List[str],
                  chat_dirs: Dict[str, str], fb_roots: Iterable[str],
                  referenced_names: Set[str], copy_to: str = "") -> List[dict]:
    rows: List[dict] = []
    for path in media_files:
        try:
            st = os.stat(path)
        except OSError:
            continue
        kind = media_kind(path) or "document"
        channel, chat = _channel_and_chat(path, person_dir, chat_dirs, fb_roots)
        fname = os.path.basename(path)
        ident = hashlib.sha1("{}|{}|{}".format(person, os.path.relpath(path, person_dir),
                                                st.st_size).encode()).hexdigest()[:12]
        final_path = path
        if copy_to:
            dest_dir = os.path.join(copy_to, person, kind, chat or "unsorted")
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, fname)
            if not os.path.exists(dest) or os.path.getsize(dest) != st.st_size:
                shutil.copy2(path, dest)
            final_path = dest
        rows.append({
            "id": ident, "subject": person, "channel": channel, "chat": chat, "kind": kind,
            "filename": fname, "path": final_path, "bytes": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "referenced": 1 if fname in referenced_names else 0,
            "consent_level": "", "tags": "",
        })
    rows.sort(key=lambda r: (r["channel"], r["chat"], r["kind"], r["filename"]))
    return rows


def write_catalog(rows: List[dict], path: str) -> None:
    """Write the catalogue, keeping consent_level/tags the owner already filled in."""
    previous: Dict[str, dict] = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                previous[r.get("id", "")] = r
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            old = previous.get(r["id"])
            if old:
                r["consent_level"] = old.get("consent_level", "") or r["consent_level"]
                r["tags"] = old.get("tags", "") or r["tags"]
            w.writerow(r)


def summary(rows: List[dict]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        out[r["kind"]] = out.get(r["kind"], 0) + 1
    return out
