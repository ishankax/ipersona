#!/usr/bin/env python3
"""Make Telegram-sized COPIES of large files (originals are never touched).

    python3 media/compress.py --person nuwan

Photos over 10 MB → a JPEG copy at most 2048 px on the long side (macOS `sips`, built in).
Videos over 50 MB → an H.264 copy at 720p / ~2.5 Mbit/s (needs ffmpeg: `brew install ffmpeg`);
if the copy is still too big it is cut into clips of --clip-seconds.

Copies go to ~/ipersona-data/media/telegram/<person>/ and are added to the catalogue as new
rows (same metadata, same allowed/explicit/consent_ref, notes "telegram copy of <id>"), so the
rules apply to them exactly as to the original. The original row keeps serving the web app.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402


def run(cmd: list, dry: bool) -> bool:
    print("$ " + " ".join(cmd))
    if dry:
        return True
    return subprocess.run(cmd, capture_output=True).returncode == 0


def photo_copy(src: str, dst: str, dry: bool) -> bool:
    return run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "85", "-Z", "2048", src, "--out", dst], dry)


def video_copy(src: str, dst: str, dry: bool) -> bool:
    if not shutil.which("ffmpeg") and not dry:
        print("ffmpeg not found: brew install ffmpeg")
        return False
    return run(["ffmpeg", "-y", "-i", src, "-vf", "scale=-2:720", "-c:v", "libx264", "-preset", "medium", "-b:v", "2500k",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", dst], dry)


def clips(src: str, dst_pattern: str, seconds: int, dry: bool) -> bool:
    return run(["ffmpeg", "-y", "-i", src, "-c", "copy", "-map", "0", "-segment_time", str(seconds), "-f", "segment",
                "-reset_timestamps", "1", dst_pattern], dry)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--person", required=True)
    ap.add_argument("--root", default=cat.DEFAULT_ROOT)
    ap.add_argument("--clip-seconds", type=int, default=90)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(os.path.expanduser(args.root))
    path = cat.catalog_path(root, args.person)
    rows = cat.read_catalog(path)
    out_dir = os.path.join(root, "media", "telegram", args.person)
    os.makedirs(out_dir, exist_ok=True)
    existing = {r.get("notes", "") for r in rows}
    made = 0
    for r in list(rows):
        if r["kind"] not in ("photo", "video") or int(r.get("bytes") or 0) <= cat.TELEGRAM_LIMIT[r["kind"]]:
            continue
        note = "telegram copy of {}".format(r["id"])
        if note in existing:
            continue
        stem = os.path.join(out_dir, r["id"])
        ok = False
        outputs = []
        if r["kind"] == "photo":
            dst = stem + ".jpg"
            ok = photo_copy(r["file"], dst, args.dry_run)
            outputs = [dst]
        else:
            dst = stem + ".mp4"
            ok = video_copy(r["file"], dst, args.dry_run)
            outputs = [dst]
            if ok and not args.dry_run and os.path.getsize(dst) > cat.TELEGRAM_LIMIT["video"]:
                pattern = stem + "-part%02d.mp4"
                ok = clips(dst, pattern, args.clip_seconds, args.dry_run)
                os.remove(dst)
                outputs = sorted(p for p in (os.path.join(out_dir, f) for f in os.listdir(out_dir)) if p.startswith(stem + "-part"))
        if not ok:
            print("failed: {}".format(r["file"]))
            continue
        for i, o in enumerate(outputs):
            if args.dry_run:
                continue
            new = dict(r)
            new.update({"id": hashlib.sha1((r["id"] + o).encode()).hexdigest()[:12], "file": o, "sha256": cat.sha256(o),
                        "bytes": str(os.path.getsize(o)), "notes": note + (" part {}".format(i + 1) if len(outputs) > 1 else "")})
            rows.append(new)
            made += 1
    if not args.dry_run:
        cat.write_catalog(path, rows)
    print("{} Telegram-sized copies added to {}".format(made, path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
