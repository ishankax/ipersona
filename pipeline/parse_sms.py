#!/usr/bin/env python3
"""Parse an SMS Backup & Restore XML export into the pipeline's JSONL format.

The Android app "SMS Backup & Restore" writes::

    <?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
    <smses count="10">
      <sms date="1735661100000" type="1" body="hello" address="0771234567" read="1" />
      <sms date="1735661120000" type="2" body="hi back" address="0771234567" read="1" />
    </smses>

``type`` 1 = received, 2 = sent, so type 1 is the other person and type 2 is
the subject. MMS messages appear as ``mms`` elements with a ``<parts>`` child;
those are kept as a media reference when they carry no text.

Usage:
    python3 parse_sms.py --subject owner --input ~/ipersona-data/raw/sms/sms-20241231.xml \
        --output ../data/owner_sms.jsonl
"""
from __future__ import annotations

import argparse
import os
import sys
import xml.etree.ElementTree as ET
from typing import List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

CHANNEL = "sms"


def _text_of(elem: ET.Element) -> str:
    """The text body of an <sms> or <mms>.

    An <sms> normally carries the body in the ``body`` attribute; some exports
    put it in the element text or in a nested <p> element. An <mms> carries it
    in a ``<part ct="text/plain" text="...">`` child.
    """
    body_attr = elem.get("body")
    if body_attr and body_attr.strip():
        return body_attr.strip()
    parts: List[str] = []
    if elem.text and elem.text.strip():
        parts.append(elem.text.strip())
    for child in elem:
        if child.tag in ("p", "body", "div"):
            if child.text and child.text.strip():
                parts.append(child.text.strip())
        elif child.tag == "parts":
            for part in child:
                if part.tag != "part":
                    continue
                content_type = (part.get("ct") or "").lower()
                if content_type.startswith("text/"):
                    value = (part.get("text") or "").strip()
                    if value:
                        parts.append(value)
    return "\n".join(parts)


def _mms_media_ref(elem: ET.Element) -> str:
    """The file name of an MMS attachment, if the element carries one."""
    for part in elem.iter():
        if part.tag != "part":
            continue
        for attr in ("filename", "name", "ContentName"):
            value = part.get(attr)
            if value and "." in value:
                return value
    return ""


def parse_sms(path: str, subject: dict, subjects: dict) -> List[dict]:
    """Parse one SMS Backup & Restore XML file into message dicts."""
    try:
        tree = ET.parse(path)
    except ET.ParseError as e:
        common.die("{} is not valid XML: {}".format(path, e))
    root = tree.getroot()

    chat_id = os.path.splitext(os.path.basename(path))[0] or "sms"
    messages: List[dict] = []
    for elem in root:
        if elem.tag not in ("sms", "mms"):
            continue
        date_raw = elem.get("date")
        if not date_raw:
            continue
        try:
            ts_ms = int(date_raw)
        except ValueError:
            continue

        body = _text_of(elem)
        media_ref = ""
        if elem.tag == "mms":
            media_ref = _mms_media_ref(elem)
        if not body and not media_ref:
            continue

        # type 1 = received (the other person), type 2 = sent (the subject).
        # A subject whose phone also *received* from itself would be type 1.
        msg_type = (elem.get("type") or "1").strip()
        is_from_subject = msg_type == "2"

        address = elem.get("address") or ""
        correspondent = common.correspondent_label(address, CHANNEL, subjects)
        if not correspondent:
            correspondent = address

        messages.append({
            "ts": ts_ms // 1000,
            "channel": CHANNEL,
            "correspondent": correspondent,
            "speaker": "subject" if is_from_subject else "other",
            "text": body,
            "media_ref": media_ref,
            "chat_id": chat_id,
            "is_group": False,
        })
    return messages


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="SMS Backup & Restore .xml file")
    ap.add_argument("--output", required=True, help="JSONL file to write")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    subjects, subject = common.subject_context(args)
    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    messages = parse_sms(args.input, subject, subjects)
    common.write_messages(messages, args.output)
    subject_msgs = sum(1 for m in messages if m["speaker"] == "subject")
    print("Parsed {} messages from SMS ({} from the subject) -> {}".format(
        len(messages), subject_msgs, args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
