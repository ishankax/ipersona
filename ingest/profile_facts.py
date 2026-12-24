"""Turn a Facebook profile export into one-line facts for the bot's memory.

Reads ``profile_information.json`` (any depth in the export). Writes facts such
as "Lives in Colombo", "Studied at …", "Birthday: 14 March" as
``{subject, text, source, ts, confidence}``. Contact details (emails, phone
numbers) are deliberately **not** turned into facts.

Facebook changes the key names every year; this reads the common shapes and
keeps anything it does not understand out, listed under ``skipped`` so you can
see what it ignored. Facts go to memory only — never to training.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict, List, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
from parse_messenger import fix_mojibake  # noqa: E402

_SKIP_KEYS = {"emails", "email", "phone_numbers", "phone", "phones", "username", "registration_timestamp",
              "previous_names", "other_names", "screen_names", "address", "addresses"}

_LABELS = {
    "name": "Name", "current_city": "Lives in", "hometown": "Hometown", "gender": "Gender",
    "birthday": "Birthday", "relationship": "Relationship", "religious_views": "Religion",
    "political_views": "Politics", "languages": "Speaks", "interested_in": "Interested in",
    "blood_info": "Blood", "about_me": "About", "favorite_quotes": "Favourite quote",
    "name_pronunciation": "Name pronounced", "website": "Website", "websites": "Websites",
}


def _scalar(v: Any) -> str:
    if isinstance(v, str):
        return fix_mojibake(v).strip()
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, dict):
        if "full_name" in v:
            return fix_mojibake(v["full_name"])
        if "name" in v and isinstance(v["name"], str):
            return fix_mojibake(v["name"])
        if {"year", "month", "day"} <= set(v):
            return "{}-{:02d}-{:02d}".format(v["year"], int(v["month"]), int(v["day"]))
        if "status" in v:
            return fix_mojibake(str(v["status"]))
        parts = [_scalar(x) for k, x in v.items() if k not in ("timestamp",)]
        return ", ".join(p for p in parts if p)
    if isinstance(v, list):
        return ", ".join(p for p in (_scalar(x) for x in v) if p)
    return ""


def extract(data: Dict[str, Any], subject: str, source: str) -> Tuple[List[dict], List[str]]:
    facts: List[dict] = []
    skipped: List[str] = []
    profile = data
    for key in ("profile_v2", "profile", "profile_information"):
        if isinstance(profile.get(key), dict):
            profile = profile[key]
    now = int(time.time())

    def add(text: str, conf: float = 0.9) -> None:
        if text and len(text) < 300:
            facts.append({"subject": subject, "text": text, "source": source,
                          "ts": now, "confidence": conf})

    for key, value in profile.items():
        if key in _SKIP_KEYS:
            skipped.append(key)
            continue
        if key in ("education_experiences", "education"):
            for e in value or []:
                name = _scalar(e.get("name") if isinstance(e, dict) else e)
                kind = (e.get("school_type") or "") if isinstance(e, dict) else ""
                if name:
                    add("Studied at {}{}".format(name, " ({})".format(kind) if kind else ""))
            continue
        if key in ("work_experiences", "work"):
            for e in value or []:
                if not isinstance(e, dict):
                    continue
                employer = _scalar(e.get("employer"))
                title = _scalar(e.get("title"))
                if employer or title:
                    add("Worked at {}{}".format(employer or "?", " as {}".format(title) if title else ""))
            continue
        if key == "places_lived":
            for e in value or []:
                place = _scalar(e.get("place") if isinstance(e, dict) else e)
                if place:
                    add("Lived in {}".format(place), 0.8)
            continue
        if key == "family_members":
            for e in value or []:
                if isinstance(e, dict):
                    name, rel = _scalar(e.get("name")), _scalar(e.get("relation"))
                    if name:
                        add("Family: {} ({})".format(name, rel or "relative"))
            continue
        label = _LABELS.get(key)
        if label is None:
            skipped.append(key)
            continue
        text = _scalar(value)
        if text:
            add("{}: {}".format(label, text))
    return facts, skipped


def facts_from_file(path: str, subject: str) -> Tuple[List[dict], List[str]]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return [], ["unexpected top-level shape"]
    return extract(data, subject, os.path.basename(path))
