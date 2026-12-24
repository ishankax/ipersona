"""Shared helpers for the iPersona data pipeline.

Standard library only (Python 3.10+). Every script in this directory imports
from here so the JSONL contract, the subject resolution and the name matching
behave identically everywhere.

Message contract (one JSON object per line):

    ts           int    unix seconds
    channel      str    "whatsapp" | "messenger" | "sms"
    correspondent str   the person (or people) on the other side of the chat
    speaker      str    "subject" | "other"
    text         str    the message body ("" for a pure media message)
    media_ref    str    reference to the media file, "" when there is none
    chat_id      str    stable id of the conversation (extra: grouping)
    is_group     bool   True when the chat has 3+ participants (extra: filter)

The first six keys are the fixed contract; `chat_id` and `is_group` are
additions the later stages need (group filtering, per-correspondent holdout).
"""
from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, Iterable, List, Optional

CHANNELS = ("whatsapp", "messenger", "sms")
SPEAKERS = ("subject", "other")

REQUIRED_FIELDS = ("ts", "channel", "correspondent", "speaker", "text", "media_ref")
EXTRA_FIELDS = ("chat_id", "is_group")
ALL_FIELDS = REQUIRED_FIELDS + EXTRA_FIELDS

# Sinhala block: U+0D80–U+0DFF (Sinhala Unicode block).
SINHALA_RE = re.compile(r"[඀-෿]")

# Emoji-ish blocks: pictographs, dingbats, arrows, regional indicators.
_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
    (0x1F1E6, 0x1F1FF),
    (0x2190, 0x21FF),
    (0x2049, 0x2049),
    (0x203C, 0x203C),
    (0x20E3, 0x20E3),
)


def has_sinhala(text: str) -> bool:
    """True when the text contains at least one Sinhala-script character."""
    return bool(text) and bool(SINHALA_RE.search(text))


def has_emoji(text: str) -> bool:
    """True when the text contains at least one emoji / pictograph."""
    for ch in text or "":
        cp = ord(ch)
        for low, high in _EMOJI_RANGES:
            if low <= cp <= high:
                return True
    return False


# --- paths ------------------------------------------------------------------

def script_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def default_subjects_path() -> str:
    return os.path.join(script_dir(), "subjects.json")


def default_exclude_path() -> str:
    return os.path.join(script_dir(), "exclude.txt")


def repo_root() -> str:
    """The `ipersona/` directory (parent of `pipeline/`)."""
    return os.path.dirname(script_dir())


# --- io ---------------------------------------------------------------------

def read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str, obj: Any) -> None:
    ensure_parent(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def ensure_parent(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def write_messages(messages: Iterable[Dict[str, Any]], path: str,
                   append: bool = False) -> int:
    """Write messages as JSONL. Returns the number of lines written."""
    ensure_parent(path)
    count = 0
    with open(path, "a" if append else "w", encoding="utf-8") as f:
        for m in messages:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
            count += 1
    return count


def read_messages(path: str) -> List[Dict[str, Any]]:
    """Read a JSONL file of messages. Raises ValueError with file:line on bad JSON."""
    out: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError as e:
                raise ValueError(f"{path}:{lineno}: not valid JSON ({e})") from e
    return out


# --- names ------------------------------------------------------------------

def canon(name: Optional[str]) -> str:
    """Canonical form of a display name, for comparing names across exports.

    Phone-like names are reduced to digits (``+94 77 123 4567`` and
    ``0771234567`` both become ``tel:0771234567``); everything else is
    NFKC-normalised, whitespace-collapsed and case-folded.
    """
    if name is None:
        return ""
    s = unicodedata.normalize("NFKC", str(name)).strip()
    s = re.sub(r"\s+", " ", s)
    if not s:
        return ""
    if re.fullmatch(r"[+\d\s().\-/]+", s):
        digits = re.sub(r"\D", "", s)
        if digits:
            if digits.startswith("94") and len(digits) == 11:
                digits = "0" + digits[2:]
            return "tel:" + digits
    return s.casefold()


def load_subjects(path: Optional[str] = None) -> Dict[str, Any]:
    path = path or default_subjects_path()
    data = read_json(path)
    if not isinstance(data, dict) or "subjects" not in data:
        raise ValueError(
            f"{path}: expected a top-level 'subjects' object, e.g. "
            '{"subjects": {"owner": {"display_name": ..., "names": {...}}}}'
        )
    return data


def get_subject(subjects: Dict[str, Any], name: str) -> Dict[str, Any]:
    """Return one subject's record, or raise a readable error."""
    subs = subjects.get("subjects") or {}
    if name not in subs:
        known = ", ".join(sorted(subs)) or "(none defined)"
        raise ValueError(f"Unknown subject {name!r}. Subjects in subjects.json: {known}")
    return subs[name]


def subject_names(subject: Dict[str, Any]) -> List[str]:
    """Every display name this subject goes by, across all channels."""
    names: List[str] = []
    by_channel = subject.get("names") or {}
    if isinstance(by_channel, dict):
        for values in by_channel.values():
            if isinstance(values, str):
                values = [values]
            for v in values or []:
                if v and v not in names:
                    names.append(v)
    for v in subject.get("aliases") or []:
        if v and v not in names:
            names.append(v)
    return names


def is_subject_name(name: Optional[str], subject: Dict[str, Any]) -> bool:
    """True when `name` is one of the subject's display names."""
    target = canon(name)
    if not target:
        return False
    return any(canon(n) == target for n in subject_names(subject))


def display_name(subject: Dict[str, Any], fallback: str = "the subject") -> str:
    return subject.get("display_name") or fallback


def correspondent_label(raw: Optional[str], channel: str,
                        subjects: Dict[str, Any]) -> str:
    """Map a raw correspondent (often an SMS address) to a friendly name."""
    if not raw:
        return ""
    table = (subjects.get("correspondent_names") or {}).get(channel) or {}
    target = canon(raw)
    for key, value in table.items():
        if canon(key) == target:
            return value
    return str(raw)


def relation_for(subject: Dict[str, Any], correspondent: str) -> str:
    """The relation label for a correspondent ("friend", "partner", …)."""
    relations = subject.get("relations") or {}
    if correspondent in relations:
        return relations[correspondent]
    target = canon(correspondent)
    for key, value in relations.items():
        if canon(key) == target:
            return value
    return "unknown"


# --- misc -------------------------------------------------------------------

def eprint(*args: Any) -> None:
    print(*args, file=sys.stderr)


def die(message: str, code: int = 2) -> NoReturn:
    eprint("ERROR: " + message)
    raise SystemExit(code)


def parse_args_subject(parser, required: bool = True) -> None:
    """Add the `--subject` flag every pipeline script shares."""
    parser.add_argument(
        "--subject",
        required=required,
        help="which subject this run is for (the key in subjects.json)",
    )
    parser.add_argument(
        "--subjects",
        default=None,
        help="path to subjects.json (default: pipeline/subjects.json)",
    )


def subject_context(args) -> "tuple[Dict[str, Any], Dict[str, Any]]":
    """Load subjects.json and return (subjects, subject_record)."""
    subjects = load_subjects(getattr(args, "subjects", None))
    subject = get_subject(subjects, args.subject)
    return subjects, subject
