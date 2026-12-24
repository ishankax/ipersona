#!/usr/bin/env python3
"""Redact sensitive data from the pipeline's JSONL messages.

Every sensitive value is replaced by a **stable** placeholder — the same phone
number always becomes ``<PHONE_1>``, so the model still sees that two mentions
of one number are the same number, but never sees the number itself.

Tiers (each detector declares its precision, so you can review the noisy ones
first):

    high      numbers and addresses with a distinctive structure or a
              checksum: NIC, bank account, OTP, credit card, IBAN, email, URL
    standard  format-only patterns that can also match ordinary numbers:
              local phone numbers, street addresses

Every replacement is written to a review file (one JSON object per line) so
the owner can check each hit before the data is used.

Usage:
    python3 redact.py --subject owner --input ../data/owner_all.jsonl \
        --output ../data/owner_all.redacted.jsonl --review ../data/owner_review.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

PRECISION_HIGH = "high"
PRECISION_STANDARD = "standard"

# A detector: name, placeholder prefix, severity, precision, regex, optional
# validator. The validator takes the matched text and returns True when the
# match is real (a checksum, a real date, ...).
Detector = Dict[str, Any]


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _nic_date_ok(value: str) -> bool:
    """A 12-digit NIC starts with the birth date as YYYYMMDD.

    The digits may be grouped with dashes or spaces, so they are stripped
    before the date is read.
    """
    digits = re.sub(r"[\s.-]", "", value)
    if len(digits) != 12 or not digits.isdigit():
        return False
    year, month, day = int(digits[0:4]), int(digits[4:6]), int(digits[6:8])
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        return False
    import calendar
    return day <= calendar.monthrange(year, month)[1]


# --- the detector set -------------------------------------------------------

DETECTORS: List[Detector] = [
    {
        "name": "email",
        "placeholder": "EMAIL",
        "precision": PRECISION_HIGH,
        "regex": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    },
    {
        "name": "url",
        "placeholder": "URL",
        "precision": PRECISION_HIGH,
        "regex": r"\b(?:https?://|www\.)[^\s<>\"']+",
    },
    {
        "name": "nic_12",
        "placeholder": "NIC",
        "precision": PRECISION_HIGH,
        # The 12 digits may be grouped with dashes or spaces
        # ("1990-03-15-0678"), which still leaves the birth date readable.
        "regex": r"\b\d{4}[\s.-]?\d{2}[\s.-]?\d{2}[\s.-]?\d{4}\b",
        "validator": _nic_date_ok,
    },
    {
        "name": "nic_9",
        "placeholder": "NIC",
        "precision": PRECISION_HIGH,
        # 9 digits followed by V or X (old NIC), or 9 digits + V/X anywhere.
        "regex": r"\b\d{9}[VXvx]\b",
    },
    {
        "name": "credit_card",
        "placeholder": "CARD",
        "precision": PRECISION_HIGH,
        "regex": r"\b(?:\d[ -]?){13,19}\b",
        "validator": lambda v: _luhn_ok(re.sub(r"\D", "", v)),
    },
    {
        "name": "iban",
        "placeholder": "IBAN",
        "precision": PRECISION_HIGH,
        "regex": r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b",
    },
    {
        "name": "otp_near_code",
        "placeholder": "OTP",
        "precision": PRECISION_HIGH,
        # A 6-digit number next to the word code / OTP / pin / verify, with up
        # to two filler words between ("code eka 482913", "code is: 482913",
        # "otp number 482913" — Singlish puts "eka"/"ekak" after the noun).
        "regex": r"(?i)\b(?:code|otp|pin|verify|verification|password|passcode)\b"
                 r"(?:\s+(?:is|eka|ekak|ek|number|no|nmbr|num|me|mage|oyage|the|your|my)){0,2}"
                 r"\s*(?:is|:|-)?\s*(\d{4,8})\b",
        "group": 1,
    },
    {
        "name": "otp_before_code",
        "placeholder": "OTP",
        "precision": PRECISION_HIGH,
        # The same, with the number first: "482913 is your verification code",
        # "use 482913 as your code".
        "regex": r"(?i)(\d{4,8})\s+(?:(?:is|as|are)\s+)?"
                 r"(?:(?:your|the|a|an|my|verification|confirm(?:ation)?|"
                 r"one[-\s]?time|security|2fa|two[-\s]?factor|login|access)"
                 r"\s+)*"
                 r"(?:code|otp|pin)\b",
        "group": 1,
    },
    {
        "name": "otp_bare",
        "placeholder": "OTP",
        "precision": PRECISION_HIGH,
        # A 6-digit number standing alone (a message that is only the code).
        "regex": r"(?m)^\s*(\d{6})\s*$",
        "group": 1,
    },
    {
        "name": "otp_enter",
        "placeholder": "OTP",
        "precision": PRECISION_HIGH,
        # An imperative with the code straight after it: "enter 482913".
        # Only verbs that are OTP-specific are listed -- "use" and "send" are
        # left out, because "send 100000" is an ordinary message.
        "regex": r"(?i)\b(?:enter|input|type)\b\s+(?:the\s+)?(\d{6})\b",
        "group": 1,
    },
    {
        "name": "otp_verify_tail",
        "placeholder": "OTP",
        "precision": PRECISION_HIGH,
        # A code followed by the word "verify": "482913 to verify". Only
        # "verify" is accepted here — "to confirm" is far more often a
        # booking than a code, and would catch ordinary amounts.
        "regex": r"(?i)\b(\d{6})\s+(?:to\s+)?verify\b",
        "group": 1,
    },
    {
        "name": "bank_account",
        "placeholder": "ACCOUNT",
        "precision": PRECISION_HIGH,
        # A long account number next to a banking word. Banks print the number
        # in groups ("0112 3456 789"), so a grouped form is accepted too.
        "regex": r"(?i)\b(?:account|acct|a/c|ac\.?\s*no|acc\.?\s*no|"
                 r"account\s*no|balance|transfer|remit|deposit|sending)\b\s*"
                 r"(?:no\.?|:|is|number|#|to|at|from|money|funds|rs\.?)?\s*"
                 r"(\d{2,4}(?:[\s.-]\d{3,4}){1,3}|\d{8,20})\b",
        "group": 1,
    },
    {
        "name": "passport",
        "placeholder": "PASSPORT",
        "precision": PRECISION_HIGH,
        # A passport number, named explicitly. The keyword keeps this precise:
        # a bare 9-digit number is far too common to redact on its own.
        "regex": r"(?i)\bpassport\s*(?:no\.?|number|#|is|:)?\s*"
                 r"([A-Z]{0,2}\d{6,9})\b",
        "group": 1,
    },
    {
        "name": "phone_international",
        "placeholder": "PHONE",
        "precision": PRECISION_HIGH,
        # The country code may be written "+94", "+94 " or "(+94)", and the
        # "(0)" is often kept in front of the local number. A Sri Lankan
        # number starts with 7 (mobile) or 1 (landline).
        "regex": r"(?<![\d+])\(?\+94\)?[\s.-]?\(?0?\)?[\s.-]?[17]\d[\s.-]?\d{3}"
                 r"[\s.-]?\d{4}\b",
    },
    {
        "name": "phone_landline",
        "placeholder": "PHONE",
        "precision": PRECISION_STANDARD,
        # A Sri Lankan landline: 011-2345678 (Colombo), 021-… (Kandy),
        # 033-… (Gampaha). Like a mobile it is ten digits, but the area code
        # is never 07 -- that prefix is the mobile range, which the mobile
        # detector above owns.
        "regex": r"(?<![\d/-])0(?:1[1-9]|[2-68]\d)[\s.-]?\d{3}[\s.-]?\d{4}\b",
    },
    {
        "name": "phone_local",
        "placeholder": "PHONE",
        "precision": PRECISION_STANDARD,
        # Sri Lankan mobile: 07X-XXXXXX, with optional spaces, dashes or dots
        # between the groups. The leading zero is required, so an ordinary
        # 9-digit number that happens to start with 77 is left alone. A "/"
        # does not block a second number ("0771234567/0777654321" holds two).
        "regex": r"(?<![\d-])(?:\(0|0)7\d\)?[\s.-]?\d{3}[\s.-]?\d{4}\b",
    },
    {
        "name": "phone_slash_separated",
        "placeholder": "PHONE",
        "precision": PRECISION_STANDARD,
        # One number written in groups: "077/123/4567".
        "regex": r"(?<![\d/-])07\d/[\d]{3}/[\d]{4}\b",
    },
    {
        "name": "account_after_transfer_to",
        "placeholder": "ACCOUNT",
        "precision": PRECISION_HIGH,
        # "transfer 5000 to 01123456789" — the amount sits between the verb
        # and the number, so the word bank alone never reaches it.
        "regex": r"(?i)\b(?:transfer|remit|deposit|send|sending|credit|"
                 r"withdraw|pay|payment)\b"
                 r"[^.\n]{0,30}?\b(?:to|into|from)\b\s*(\d(?:[\s.-]?\d){7,19})\b",
        "group": 1,
    },
    {
        "name": "address",
        "placeholder": "ADDRESS",
        "precision": PRECISION_STANDARD,
        # Best effort: a house number (optionally behind "No" / "Flat") plus a
        # street word, then whatever follows on that line.
        "regex": r"(?i)\b(?:"
                 r"(?:no\.?|house|flat|apt\.?|apartment|room)\s*\d{1,4}[A-Za-z]?,?\s*"
                 r"|\d{1,4}[A-Za-z]?\s+"
                 r")[\w'.-]+\s+"
                 r"(?:lane|street|road|rd\.?|avenue|ave\.?|boulevard|blvd\.?|drive|"
                 r"dr\.?|place|terrace|walk|crescent|gardens?|circle|"
                 r"colombo|negombo|kandy|gampaha)\b[^\n;]{0,40}",
    },
    {
        "name": "street_name",
        "placeholder": "ADDRESS",
        "precision": PRECISION_STANDARD,
        # A street name with no house number: "Kandawala Road, Negombo".
        # The name must look like a proper noun, so the common words that
        # start an ordinary sentence are ruled out.
        "regex": r"(?i)\b(?!(?:the|my|our|this|that|a|an|is|on|in|to|at|from|"
                 r"down|via|and|or|but|if|are|was|were|be|been|go|going|walk|"
                 r"head|cross|turn|left|right|up|about|around|near|next|main|"
                 r"old|new|back|every|each|same|other)\s)"
                 r"[A-Z][\w'.-]+\s+"
                 r"(?:road|street|lane|avenue|boulevard|crescent|terrace|drive|"
                 r"gardens|grove|way)\b",
    },
]


def _compiled(det: Detector) -> "re.Pattern":
    return re.compile(det["regex"], re.MULTILINE)


def find_matches(text: str, precisions: Tuple[str, ...]) -> List[Tuple[Detector, int, int, str]]:
    """All sensitive spans in a text, as (detector, start, end, value)."""
    hits: List[Tuple[Detector, int, int, str]] = []
    for det in DETECTORS:
        if det["precision"] not in precisions:
            continue
        for m in _compiled(det).finditer(text):
            group = det.get("group", 0)
            start, end = m.span(group)
            if start == -1:
                continue
            value = m.group(group)
            validator = det.get("validator")
            if validator and not validator(value):
                continue
            hits.append((det, start, end, value))
    return hits


def redact_text(text: str, precisions: Tuple[str, ...],
                counter: Dict[str, int]) -> Tuple[str, List[Dict[str, Any]]]:
    """Replace every sensitive span with a stable placeholder.

    Returns the redacted text and the list of replacements made.
    """
    if not text:
        return text, []
    hits = find_matches(text, precisions)
    if not hits:
        return text, []

    # Drop hits that overlap an earlier, longer hit so a phone number inside a
    # longer address is not redacted twice.
    hits.sort(key=lambda h: (h[1], -(h[2] - h[1])))
    kept: List[Tuple[Detector, int, int, str]] = []
    last_end = -1
    for hit in hits:
        if hit[1] < last_end:
            continue
        kept.append(hit)
        last_end = hit[2]

    # Apply from the end so the offsets stay valid.
    out = text
    replacements: List[Dict[str, Any]] = []
    for det, start, end, value in reversed(kept):
        prefix = det["placeholder"]
        key = "{}:{}".format(prefix, value.strip().lower())
        if key not in counter:
            counter[key] = len([k for k in counter if k.startswith(prefix + ":")]) + 1
        placeholder = "<{}_{}>".format(prefix, counter[key])
        out = out[:start] + placeholder + out[end:]
        replacements.append({
            "placeholder": placeholder,
            "category": prefix,
            "detector": det["name"],
            "precision": det["precision"],
            "value": value,
        })
    replacements.reverse()
    return out, replacements


def _stable_id(value: str) -> str:
    """A short, stable fingerprint of a redacted value (for the review file)."""
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:12]


def redact_messages(messages: List[Dict[str, Any]],
                    precisions: Tuple[str, ...]) -> Tuple[List[Dict[str, Any]],
                                                         List[Dict[str, Any]]]:
    """Redact every message. Returns (redacted messages, review records)."""
    counter: Dict[str, int] = {}
    review: List[Dict[str, Any]] = []
    out_messages: List[Dict[str, Any]] = []
    for m in messages:
        new = dict(m)
        text, replacements = redact_text(m.get("text", ""), precisions, counter)
        new["text"] = text
        replacements = [dict(r, field="text") for r in replacements]

        # The correspondent can be a raw phone number (an SMS address) and it
        # ends up in the system prompt of every window, so it is redacted too.
        # The original is kept under `correspondent_raw` so the exclusion list
        # and the relation lookup still work on the real identity; that field
        # never reaches the training set.
        correspondent = m.get("correspondent") or ""
        if correspondent:
            safe, c_reps = redact_text(correspondent, precisions, counter)
            if safe != correspondent:
                new["correspondent"] = safe
                new["correspondent_raw"] = correspondent
                replacements.extend(dict(r, field="correspondent")
                                    for r in c_reps)

        out_messages.append(new)
        for rep in replacements:
            record = {
                "ts": m.get("ts"),
                "channel": m.get("channel"),
                "correspondent": m.get("correspondent"),
                "speaker": m.get("speaker"),
                "value_id": _stable_id(rep["value"]),
                "value": rep["value"],
            }
            record.update(rep)
            review.append(record)
    return out_messages, review


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="JSONL messages to redact")
    ap.add_argument("--output", required=True, help="redacted JSONL to write")
    ap.add_argument("--review", required=True, help="review file (JSONL) to write")
    ap.add_argument("--precision", default="high,standard",
                    help="which detector tiers to run: high, standard, or both")
    common.parse_args_subject(ap, required=False)
    args = ap.parse_args(argv)

    precisions = tuple(p.strip() for p in args.precision.split(",") if p.strip())
    for p in precisions:
        if p not in (PRECISION_HIGH, PRECISION_STANDARD):
            common.die("unknown precision tier {!r}; use high and/or standard".format(p))

    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    messages = common.read_messages(args.input)
    redacted, review = redact_messages(messages, precisions)
    common.write_messages(redacted, args.output)
    common.write_messages(review, args.review)

    print("Redacted {} messages -> {} ({} replacements)".format(
        len(redacted), args.output, len(review)))
    print("Review file: {}".format(args.review))
    by_cat: Dict[str, int] = {}
    for r in review:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    for cat in sorted(by_cat):
        print("  {:<9} {}".format(cat, by_cat[cat]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
