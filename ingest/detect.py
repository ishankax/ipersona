"""Unpack zips and work out what every file in a person's raw folder is.

Kinds returned by :func:`classify`:

    whatsapp        WhatsApp chat export (.txt, Android or iOS shape)
    sms_xml         SMS Backup & Restore (.xml, root <smses>)
    smsexporter_csv Android "SMS Exporter" app (.csv)           (verified on real files)
    smsexporter_txt Android "SMS Exporter" app (.txt)           (verified on real files)
    imazing_csv     iMazing Messages export (.csv)              (unverified format)
    imazing_txt     iMazing Messages export (.txt, ISO dates)   (unverified format)
    fb_json         Facebook "Download Your Information", JSON  (one per export root)
    fb_html         Facebook "Download Your Information", HTML  (one per export root)
    fb_profile      profile_information.json inside a Facebook export
    media           photo / video / audio / document
    ignore          zips (already unpacked), hidden files, our own control files
    unknown         anything else (listed in STATUS.md so nothing is silently skipped)
"""
from __future__ import annotations

import os
import re
import sys
import zipfile
from typing import Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
import parse_whatsapp  # noqa: E402

UNPACK_DIR = "_unpacked"
CONTROL_FILES = {"me.txt", "contacts.csv", "relations.csv", "exclude.txt", "README.txt", "notes.txt"}

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".3gp", ".m4v", ".mkv", ".avi", ".webm"}
AUDIO_EXT = {".opus", ".m4a", ".aac", ".mp3", ".ogg", ".wav", ".amr", ".caf"}
DOC_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".vcf"}
MEDIA_EXT = PHOTO_EXT | VIDEO_EXT | AUDIO_EXT | DOC_EXT

_ISO_LINE = re.compile(r"^\[?\s*\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}")
_FB_JSON = re.compile(r"^message_\d+\.json$")
_FB_HTML = re.compile(r"^message_\d+\.html$")


def media_kind(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in PHOTO_EXT:
        return "photo"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in DOC_EXT:
        return "document"
    return ""


def _safe_members(zf: zipfile.ZipFile) -> List[zipfile.ZipInfo]:
    """Zip members that cannot escape the target folder."""
    out = []
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/") or ":" in name.split("/")[0]:
            continue
        out.append(info)
    return out


def unpack_zips(person_dir: str, state: Dict[str, dict], log: List[str],
                max_rounds: int = 3) -> List[str]:
    """Extract every .zip under ``person_dir`` into ``_unpacked/<zip name>/``.

    Runs a few rounds so a zip inside a zip (Facebook media parts) is reached.
    A zip that was unpacked before, with the same size and mtime, is skipped.
    Returns the list of folders that were (re)unpacked this run.
    """
    done: List[str] = []
    for _ in range(max_rounds):
        found = False
        for dirpath, dirnames, filenames in os.walk(person_dir):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for f in filenames:
                if not f.lower().endswith(".zip"):
                    continue
                full = os.path.join(dirpath, f)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                key = "zip:" + os.path.relpath(full, person_dir)
                fp = {"size": st.st_size, "mtime": int(st.st_mtime)}
                rel_parent = os.path.relpath(dirpath, person_dir)
                target = os.path.join(person_dir, UNPACK_DIR,
                                      "" if rel_parent == "." else rel_parent,
                                      os.path.splitext(f)[0])
                if state.get(key) == fp and os.path.isdir(target):
                    continue
                try:
                    with zipfile.ZipFile(full) as zf:
                        members = _safe_members(zf)
                        os.makedirs(target, exist_ok=True)
                        zf.extractall(target, members=members)
                except (zipfile.BadZipFile, OSError) as e:
                    log.append("ERROR unpacking {}: {}".format(full, e))
                    continue
                state[key] = fp
                done.append(target)
                log.append("unpacked {} -> {} ({} files)".format(
                    os.path.relpath(full, person_dir), os.path.relpath(target, person_dir),
                    len(members)))
                found = True
        if not found:
            break
    return done


def _head_lines(path: str, n: int = 60) -> List[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            out = []
            for line in f:
                line = line.rstrip("\n")
                if line.strip():
                    out.append(line)
                if len(out) >= n:
                    break
            return out
    except OSError:
        return []


def _looks_whatsapp(lines: List[str]) -> bool:
    hits = sum(1 for l in lines if parse_whatsapp._match_line(l))
    return hits >= 2 and hits >= len(lines) // 4


def _looks_imazing_txt(lines: List[str]) -> bool:
    hits = sum(1 for l in lines if _ISO_LINE.match(l))
    return hits >= 2


def _looks_sms_xml(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(4096).decode("utf-8", "replace")
    except OSError:
        return False
    return "<smses" in head


def _looks_smsexporter(path: str) -> bool:
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return "SMS Exporter" in f.readline()
    except OSError:
        return False


def _looks_imazing_csv(path: str) -> bool:
    lines = _head_lines(path, 2)
    if not lines:
        return False
    header = lines[0].lower()
    return ("date" in header) and any(k in header for k in ("text", "message", "body"))


def classify(path: str) -> str:
    base = os.path.basename(path)
    if base.startswith("."):
        return "ignore"
    if base in CONTROL_FILES:
        return "ignore"
    ext = os.path.splitext(base)[1].lower()
    if ext == ".zip":
        return "ignore"           # unpacked by unpack_zips
    if _FB_JSON.match(base):
        return "fb_json"
    if _FB_HTML.match(base):
        return "fb_html"
    if base == "profile_information.json":
        return "fb_profile"
    if ext in MEDIA_EXT:
        return "media"
    if ext == ".xml":
        return "sms_xml" if _looks_sms_xml(path) else "unknown"
    if ext in (".csv", ".txt") and _looks_smsexporter(path):
        return "smsexporter_csv" if ext == ".csv" else "smsexporter_txt"
    if ext == ".csv":
        return "imazing_csv" if _looks_imazing_csv(path) else "unknown"
    if ext == ".txt":
        lines = _head_lines(path)
        # ISO dates (2024-10-20 21:15) are iMazing's shape; WhatsApp writes
        # day/month/year, and its parser cannot read ISO dates anyway.
        if _looks_imazing_txt(lines):
            return "imazing_txt"
        if _looks_whatsapp(lines):
            return "whatsapp"
        return "unknown"
    if ext in (".json", ".html", ".htm", ".js", ".css"):
        return "ignore"           # other parts of a Facebook export
    return "unknown"


def export_root(path: str, person_dir: str) -> str:
    """The top folder of the export a file belongs to.

    That is the direct child of the person folder (or of ``_unpacked``) that
    contains the file. Two Facebook accounts in two zips give two roots, so
    each one resolves "which sender is me" on its own.
    """
    person_dir = os.path.abspath(person_dir)
    unpacked = os.path.join(person_dir, UNPACK_DIR)
    cur = os.path.abspath(path)
    while True:
        parent = os.path.dirname(cur)
        if parent in (person_dir, unpacked):
            return cur
        if parent == cur or not parent.startswith(person_dir):
            return cur
        cur = parent


def scan(person_dir: str) -> Dict[str, List[str]]:
    """Walk the person folder and bucket every file by kind."""
    buckets: Dict[str, List[str]] = {}
    for dirpath, dirnames, filenames in os.walk(person_dir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for f in sorted(filenames):
            full = os.path.join(dirpath, f)
            buckets.setdefault(classify(full), []).append(full)
    return buckets


def facebook_roots(files: Iterable[str], person_dir: str) -> List[str]:
    roots = sorted({export_root(f, person_dir) for f in files})
    # Keep only the outermost roots (one root never contains another).
    out: List[str] = []
    for r in roots:
        if not any(r != o and r.startswith(o + os.sep) for o in roots):
            out.append(r)
    return out
