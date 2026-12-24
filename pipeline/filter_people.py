#!/usr/bin/env python3
"""Drop the people whose messages must not be used for training.

Two rules:

1. Any correspondent listed in ``exclude.txt`` is dropped entirely — put
   everyone under 18 and anyone who has not consented in that file.
2. Group chats (3 or more participants) are dropped, unless
   ``--include-groups`` is given.

A message is dropped when its *correspondent* is excluded. The subject's own
messages are always kept — they are the training target.

Usage:
    python3 filter_people.py --subject owner --input ../data/owner_all.redacted.jsonl \
        --output ../data/owner_filtered.jsonl
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List, Set

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402


def read_exclude(path: str) -> Set[str]:
    """Read the exclusion list: one name per line, '#' comments ignored."""
    excluded: Set[str] = set()
    if not os.path.isfile(path):
        return excluded
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            excluded.add(common.canon(line))
    return excluded


def is_excluded(correspondent: str, excluded: Set[str]) -> bool:
    """True when the correspondent is on the exclusion list.

    A group chat's correspondent is a comma-joined list of names, so each name
    is checked on its own.
    """
    if not correspondent:
        return False
    for name in str(correspondent).split(","):
        name = name.strip()
        if name and common.canon(name) in excluded:
            return True
    return False


def excluded_identities(message: Dict[str, Any]) -> List[str]:
    """Every identity the message could be excluded under.

    `redact.py` replaces a correspondent that is a raw phone number with a
    placeholder, keeping the original in `correspondent_raw`. Both are checked
    so an excluded person is still dropped after redaction.
    """
    identities = [message.get("correspondent") or ""]
    raw = message.get("correspondent_raw")
    if raw:
        identities.append(raw)
    return identities


def filter_messages(messages: List[Dict[str, Any]], excluded: Set[str],
                    include_groups: bool = False) -> "tuple[List[Dict[str, Any]], Dict[str, int]]":
    """Drop excluded correspondents and (by default) group chats."""
    kept: List[Dict[str, Any]] = []
    dropped_excluded = 0
    dropped_group = 0
    for m in messages:
        if any(is_excluded(identity, excluded)
               for identity in excluded_identities(m)):
            dropped_excluded += 1
            continue
        if not include_groups and m.get("is_group"):
            dropped_group += 1
            continue
        kept.append(m)
    return kept, {"excluded": dropped_excluded, "group": dropped_group}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="JSONL messages to filter")
    ap.add_argument("--output", required=True, help="filtered JSONL to write")
    ap.add_argument("--exclude", default=None,
                    help="exclusion list (default: pipeline/exclude.txt)")
    ap.add_argument("--include-groups", action="store_true",
                    help="keep group chats instead of dropping them")
    common.parse_args_subject(ap, required=False)
    args = ap.parse_args(argv)

    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    exclude_path = args.exclude or common.default_exclude_path()
    excluded = read_exclude(exclude_path)
    messages = common.read_messages(args.input)
    kept, counts = filter_messages(messages, excluded, args.include_groups)
    common.write_messages(kept, args.output)

    print("Kept {}/{} messages -> {}".format(len(kept), len(messages), args.output))
    print("  dropped {} message(s) from excluded people".format(counts["excluded"]))
    print("  dropped {} message(s) from group chats".format(counts["group"]))
    if not counts["group"] and not args.include_groups:
        print("  (no group chats in this file)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
