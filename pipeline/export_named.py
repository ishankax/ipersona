#!/usr/bin/env python3
"""Export a persona's messages keeping contact names and phone numbers.

Everything else redact.py catches (card, account, ID, OTP, address, email, URL)
stays masked. For private machines only; never commit the output.

    python3 pipeline/export_named.py <filtered.jsonl> <out.jsonl>
"""
import json
import os
import sys

import redact

_find = redact.find_matches


def _no_phones(text, precisions):
    return [h for h in _find(text, precisions) if h[0]["placeholder"] != "PHONE"]


def mask(text, counter):
    redact.find_matches = _no_phones
    try:
        return redact.redact_text(text, ("high", "standard"), counter)[0]
    finally:
        redact.find_matches = _find


def main(src, dst):
    assert mask("call 0771234567 or a@b.com", {}) == "call 0771234567 or <EMAIL_1>"
    counter, n = {}, 0
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with open(src, encoding="utf-8") as f, open(dst, "w", encoding="utf-8") as out:
        for line in f:
            m = json.loads(line)
            m["text"] = mask(m.get("text") or "", counter)
            out.write(json.dumps(m, ensure_ascii=False) + "\n")
            n += 1
    print("wrote", n, "messages to", dst)


if __name__ == "__main__":
    main(*sys.argv[1:3])
