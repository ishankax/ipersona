#!/usr/bin/env python3
"""The media catalogue: the single source of truth for what the bot may send.

    python3 media/catalog.py init  --person nuwan            # build/extend media/catalog-nuwan.csv from the importer's list
    python3 media/catalog.py check --person nuwan            # validate the rules, sizes, hashes
    python3 media/catalog.py stats --person nuwan
    python3 media/catalog.py export --person nuwan --out ~/ipersona-data/out/nuwan/media-export

Columns (one row per file):
  id, file, sha256, kind (photo|video|audio), bytes, people, setting, mood, clothing,
  explicit (0-3), place, taken_on, caption_style, tags, allowed (yes|no), consent_ref, notes

Hard rules, enforced here and again in the Worker:
  * only rows with allowed=yes are ever exported or sent;
  * explicit >= 2 needs a non-empty consent_ref (the signed consent record), else the row is skipped;
  * the file's sha256 must match the catalogue (no edited or swapped files);
  * nothing is generated or edited, ever — this tool only lists and copies.

The catalogue lives OUTSIDE the repo: ~/ipersona-data/media/catalog-<person>.csv.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shlex
import sys
from datetime import datetime, timezone
from typing import Dict, List, Tuple

DEFAULT_ROOT = os.path.expanduser("~/ipersona-data")
FIELDS = ["id", "file", "sha256", "kind", "bytes", "people", "setting", "mood", "clothing", "explicit",
          "place", "taken_on", "caption_style", "tags", "allowed", "consent_ref", "notes"]
TELEGRAM_LIMIT = {"photo": 10 * 1024 * 1024, "video": 50 * 1024 * 1024, "audio": 50 * 1024 * 1024}
MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
        ".heic": "image/heic", ".mp4": "video/mp4", ".mov": "video/quicktime", ".3gp": "video/3gpp", ".webm": "video/webm",
        ".opus": "audio/ogg", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".aac": "audio/aac"}


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def catalog_path(root: str, person: str) -> str:
    return os.path.join(root, "media", "catalog-{}.csv".format(person))


def read_catalog(path: str) -> List[Dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in FIELDS:
            r.setdefault(k, "")
    return rows


def write_catalog(path: str, rows: List[Dict[str, str]]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


# ---- rules -------------------------------------------------------------------------

def row_problems(r: Dict[str, str], check_hash: bool = True) -> List[str]:
    """Why this row may NOT be sent. Empty list = sendable."""
    p: List[str] = []
    if (r.get("allowed") or "").strip().lower() != "yes":
        p.append("allowed is not 'yes'")
    kind = (r.get("kind") or "").strip()
    if kind not in TELEGRAM_LIMIT:
        p.append("kind must be photo, video or audio")
    try:
        explicit = int(r.get("explicit") or "0")
    except ValueError:
        explicit = -1
    if not 0 <= explicit <= 3:
        p.append("explicit must be 0-3")
    if explicit >= 2 and not (r.get("consent_ref") or "").strip():
        p.append("explicit >= 2 without consent_ref")
    path = r.get("file") or ""
    if not os.path.isfile(path):
        p.append("file missing: {}".format(path))
    elif check_hash:
        if (r.get("sha256") or "") != sha256(path):
            p.append("sha256 does not match the file (edited or swapped?)")
    return p


def sendable(rows: List[Dict[str, str]], check_hash: bool = True) -> Tuple[List[Dict[str, str]], Dict[str, List[str]]]:
    ok: List[Dict[str, str]] = []
    bad: Dict[str, List[str]] = {}
    for r in rows:
        probs = row_problems(r, check_hash)
        if probs:
            bad[r.get("id") or r.get("file") or "?"] = probs
        else:
            ok.append(r)
    return ok, bad


# ---- commands -------------------------------------------------------------------------

def cmd_init(args) -> int:
    path = catalog_path(args.root, args.person)
    rows = read_catalog(path)
    known = {r["file"] for r in rows}
    src = os.path.join(args.root, "out", args.person, "media_catalog.csv")
    added = 0
    if os.path.exists(src):
        with open(src, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("kind") not in TELEGRAM_LIMIT or r["path"] in known:
                    continue
                if not os.path.isfile(r["path"]):
                    continue
                rows.append({
                    "id": r["id"], "file": r["path"], "sha256": sha256(r["path"]), "kind": r["kind"],
                    "bytes": str(os.path.getsize(r["path"])), "tags": r.get("tags", ""), "explicit": "0",
                    "allowed": "no", "taken_on": (r.get("mtime") or "")[:10], "notes": "from {} / {}".format(r.get("channel", ""), r.get("chat", "")),
                })
                known.add(r["path"])
                added += 1
    for extra in args.add or []:
        for dirpath, _, files in os.walk(extra) if os.path.isdir(extra) else [(os.path.dirname(extra), [], [os.path.basename(extra)])]:
            for fn in files:
                p = os.path.join(dirpath, fn)
                ext = os.path.splitext(fn)[1].lower()
                kind = "photo" if MIME.get(ext, "").startswith("image") else "video" if MIME.get(ext, "").startswith("video") else "audio" if MIME.get(ext, "").startswith("audio") else ""
                if not kind or p in known:
                    continue
                rows.append({"id": hashlib.sha1(p.encode()).hexdigest()[:12], "file": p, "sha256": sha256(p), "kind": kind,
                             "bytes": str(os.path.getsize(p)), "explicit": "0", "allowed": "no",
                             "taken_on": datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).strftime("%Y-%m-%d")})
                known.add(p)
                added += 1
    write_catalog(path, rows)
    print("{}: {} rows ({} added). Every new row has allowed=no — open the file and fill people/setting/mood/"
          "explicit/tags, set allowed=yes for what the bot may send, consent_ref for explicit>=2.".format(path, len(rows), added))
    return 0


def cmd_check(args) -> int:
    path = catalog_path(args.root, args.person)
    rows = read_catalog(path)
    if not rows:
        print("no catalogue at {} — run: python3 media/catalog.py init --person {}".format(path, args.person))
        return 1
    ok, bad = sendable(rows, check_hash=not args.no_hash)
    too_big = [r for r in ok if int(r.get("bytes") or 0) > TELEGRAM_LIMIT[r["kind"]]]
    print("{} rows: {} sendable, {} not".format(len(rows), len(ok), len(bad)))
    for rid, probs in sorted(bad.items()):
        allowed_no = probs == ["allowed is not 'yes'"]
        if allowed_no and not args.verbose:
            continue
        print("  {}: {}".format(rid, "; ".join(probs)))
    hidden = sum(1 for p in bad.values() if p == ["allowed is not 'yes'"])
    if hidden and not args.verbose:
        print("  ({} rows simply have allowed=no; --verbose lists them)".format(hidden))
    if too_big:
        print("{} sendable file(s) exceed Telegram's limit and will be web-app only (run media/compress.py):".format(len(too_big)))
        for r in too_big:
            print("  {} {} {:.1f} MB".format(r["id"], os.path.basename(r["file"]), int(r["bytes"]) / 1e6))
    return 0 if not any(p for p in bad.values() if p != ["allowed is not 'yes'"]) else 2


def cmd_stats(args) -> int:
    rows = read_catalog(catalog_path(args.root, args.person))
    ok, _ = sendable(rows, check_hash=False)
    by = lambda key, rs: sorted({(r.get(key) or "-") for r in rs})  # noqa: E731
    print("rows {} | sendable {} | photos {} | videos {} | audio {}".format(
        len(rows), len(ok), sum(r["kind"] == "photo" for r in ok), sum(r["kind"] == "video" for r in ok), sum(r["kind"] == "audio" for r in ok)))
    print("explicit levels (sendable): " + ", ".join("{}: {}".format(l, sum((r.get("explicit") or "0") == l for r in ok)) for l in "0123"))
    print("moods: " + ", ".join(by("mood", ok)))
    print("settings: " + ", ".join(by("setting", ok)))
    tags = {}
    for r in ok:
        for t in (r.get("tags") or "").replace(";", ",").split(","):
            t = t.strip().lower()
            if t:
                tags[t] = tags.get(t, 0) + 1
    print("tags: " + ", ".join("{} ({})".format(k, v) for k, v in sorted(tags.items(), key=lambda kv: -kv[1])[:30]))
    return 0


def cmd_export(args) -> int:
    rows = read_catalog(catalog_path(args.root, args.person))
    ok, bad = sendable(rows, check_hash=not args.no_hash)
    os.makedirs(args.out, exist_ok=True)
    sh = ["#!/usr/bin/env bash", "set -euo pipefail", "# run from ipersona/bot"]
    sql: List[str] = []
    cat: List[Dict] = []
    q = lambda s: "'" + str(s or "").replace("'", "''") + "'"  # noqa: E731
    for r in ok:
        ext = os.path.splitext(r["file"])[1].lower()
        key = "{}/{}/{}{}".format(args.person, r["kind"], r["id"], ext)
        sh.append("npx wrangler r2 object put {} --file={} --content-type {} --remote".format(
            shlex.quote("{}/{}".format(args.bucket, key)), shlex.quote(r["file"]), MIME.get(ext, "application/octet-stream")))
        tags = ",".join(t.strip().lower() for t in (r.get("tags") or "").replace(";", ",").split(",") if t.strip())
        sql.append("INSERT OR REPLACE INTO media (id, persona, kind, r2_key, filename, consent_level, tags, bytes, people, setting, mood, clothing, place, taken_on, caption_style, allowed, consent_ref, sha256) VALUES ({});".format(
            ", ".join([q(r["id"]), q(args.person), q(r["kind"]), q(key), q(os.path.basename(r["file"])), str(int(r.get("explicit") or 0)), q(tags),
                       str(int(r.get("bytes") or 0)), q(r.get("people")), q(r.get("setting")), q(r.get("mood")), q(r.get("clothing")), q(r.get("place")),
                       q(r.get("taken_on")), q(r.get("caption_style")), "1", q(r.get("consent_ref")), q(r.get("sha256"))])))
        cat.append({k: r.get(k, "") for k in FIELDS if k != "file"} | {"r2_key": key})
    with open(os.path.join(args.out, "upload.sh"), "w", encoding="utf-8") as f:
        f.write("\n".join(sh) + "\n")
    with open(os.path.join(args.out, "media.sql"), "w", encoding="utf-8") as f:
        f.write("\n".join(sql) + "\n")
    with open(os.path.join(args.out, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"person": args.person, "exported": datetime.now(timezone.utc).isoformat(), "files": cat}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.out, "RUN.md"), "w", encoding="utf-8") as f:
        f.write("# Media export for {}\n\n{} sendable files ({} skipped — see `check`). From `ipersona/bot`:\n\n```bash\nbash {}/upload.sh\n```\n```bash\nnpx wrangler d1 execute ipersona --remote --file={}/media.sql\n```\n".format(
            args.person, len(ok), len(bad), args.out, args.out))
    print("{} files → {}/upload.sh, media.sql, catalog.json ({} rows skipped). Next: {}/RUN.md".format(len(ok), args.out, len(bad), args.out))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["init", "check", "stats", "export"])
    ap.add_argument("--person", required=True)
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--add", action="append", help="extra folder or file to add (init)")
    ap.add_argument("--out", default=None, help="export folder (default ROOT/out/<person>/media-export)")
    ap.add_argument("--bucket", default="ipersona-media")
    ap.add_argument("--no-hash", action="store_true", help="skip the sha256 check (fast)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    args.root = os.path.abspath(os.path.expanduser(args.root))
    args.out = os.path.abspath(os.path.expanduser(args.out or os.path.join(args.root, "out", args.person, "media-export")))
    return {"init": cmd_init, "check": cmd_check, "stats": cmd_stats, "export": cmd_export}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
