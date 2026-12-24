#!/usr/bin/env python3
"""Produce the three fields the bot indexes: raw, key-string, skeleton-string.

The memory layer (Phase 5) indexes every stored turn three times: once on the
raw text, once on the orthographic key and once on the vowel-dropped
skeleton. The raw field is what a human sees; the key and the skeleton are
what make ``kawda`` find ``kawada``.

This script reads the pipeline's JSONL and writes JSONL with one object per
message holding the three fields, ready to be handed to a BM25 index or an
embedding model.

Usage:
    python3 singlish/index_text.py --subject owner \
        --input data/owner_filtered.jsonl --output data/owner_index.jsonl
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import normalize  # noqa: E402

_PIPELINE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
if _PIPELINE not in sys.path:
    sys.path.insert(0, _PIPELINE)

import common  # noqa: E402


def index_message(message: dict) -> dict:
    """The three indexed fields of one message."""
    text = message.get("text") or ""
    norm = normalize.normalize(text)
    return {
        "ts": message.get("ts"),
        "channel": message.get("channel", ""),
        "correspondent": message.get("correspondent", ""),
        "speaker": message.get("speaker", ""),
        "media_ref": message.get("media_ref", ""),
        "raw": norm["raw"],
        "key": norm["key"],
        "skeleton": norm["skeleton"],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="pipeline JSONL")
    ap.add_argument("--output", required=True, help="JSONL with raw/key/skeleton")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))
    messages = common.read_messages(args.input)
    rows = [index_message(m) for m in messages]
    common.write_messages(rows, args.output)
    print("Indexed {} message(s) -> {}".format(len(rows), args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
