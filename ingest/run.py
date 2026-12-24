#!/usr/bin/env python3
"""One command that imports everything you dropped into ``~/ipersona-data/raw/``.

    python3 ingest/run.py                       # every person folder
    python3 ingest/run.py --person nuwan      # one person
    python3 ingest/run.py --consent-confirmed   # also build the training set

For every folder ``raw/<person>/`` it: unpacks zips, recognises each export
(WhatsApp, SMS Backup & Restore, iMazing, Facebook JSON/HTML, profile), parses
it, merges and de-duplicates, redacts phone numbers / NICs / codes, drops
excluded people and group chats, measures the data (Sinhala share → base model),
catalogues photos/videos, extracts profile facts, builds the search index and
writes ``out/<person>/STATUS.md``. Nothing in ``raw/`` is modified.

It is safe to run again and again: unchanged files are not re-parsed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sys
import time
import unicodedata
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "pipeline"))

import common                 # noqa: E402
import parse_whatsapp         # noqa: E402
import parse_messenger        # noqa: E402
import parse_sms              # noqa: E402
import redact                 # noqa: E402
import filter_people          # noqa: E402
import stats as stats_mod     # noqa: E402
import build_windows          # noqa: E402

import detect                 # noqa: E402
import media as media_mod     # noqa: E402
import parse_imazing          # noqa: E402
import parse_messenger_html   # noqa: E402
import parse_smsexporter      # noqa: E402
import profile_facts          # noqa: E402
import search as search_mod   # noqa: E402

DEFAULT_ROOT = os.path.expanduser("~/ipersona-data")
KIND_LABEL = {
    "whatsapp": "WhatsApp chat", "sms_xml": "SMS Backup & Restore", "imazing_csv": "iMazing CSV",
    "imazing_txt": "iMazing TXT", "smsexporter_csv": "SMS Exporter CSV", "smsexporter_txt": "SMS Exporter TXT",
    "fb_json": "Facebook JSON", "fb_html": "Facebook HTML",
    "fb_profile": "Facebook profile",
}


# --- small helpers -----------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _date(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _fingerprint(path: str) -> str:
    """Cheap identity of a file or folder: sizes + mtimes of everything in it."""
    h = hashlib.sha1()
    if os.path.isdir(path):
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames.sort()
            for f in sorted(filenames):
                p = os.path.join(dirpath, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                h.update("{}|{}|{}\n".format(os.path.relpath(p, path), st.st_size, int(st.st_mtime)).encode())
    else:
        st = os.stat(path)
        h.update("{}|{}".format(st.st_size, int(st.st_mtime)).encode())
    return h.hexdigest()[:16]


def _read_lines(path: str) -> List[str]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]


def _read_csv_pairs(path: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            if len(row) >= 2 and row[0].strip() and not row[0].startswith("#"):
                out[row[0].strip()] = row[1].strip()
    return out


class Capture:
    """Run a parser, catching its stderr and a `common.die` exit."""

    def __init__(self) -> None:
        self.err = io.StringIO()
        self.out = io.StringIO()
        self.failed: Optional[str] = None

    def run(self, fn, *args):
        try:
            with redirect_stderr(self.err), redirect_stdout(self.out):
                return fn(*args)
        except SystemExit as e:
            self.failed = (self.err.getvalue().strip() or "exit {}".format(e.code))
        except Exception as e:  # noqa: BLE001 — one bad export must not stop the rest
            self.failed = "{}: {}".format(type(e).__name__, e)
        return None

    @property
    def notes(self) -> List[str]:
        return [l for l in self.err.getvalue().splitlines() if l.strip()]


# --- identity: who is "me" in this folder -------------------------------------

def guess_me(buckets: Dict[str, List[str]], person_dir: str) -> Tuple[List[str], List[str]]:
    """Guess the person's display names from the exports themselves.

    WhatsApp: the sender that appears in the most chat files. Messenger: the
    participant present in every thread of an export. Returns (names, notes).
    """
    names: List[str] = []
    notes: List[str] = []
    files_per_sender: Counter = Counter()
    for path in buckets.get("whatsapp", []):
        senders = set()
        for line in detect._head_lines(path, 400):
            hit = parse_whatsapp._match_line(line)
            if hit:
                senders.add(hit[1])
        for s in senders:
            files_per_sender[s] += 1
    if files_per_sender:
        best, n = files_per_sender.most_common(1)[0]
        if len(buckets.get("whatsapp", [])) == 1 or n > 1:
            names.append(best)
            notes.append("WhatsApp: guessed you are {!r} (in {} of {} chat files)".format(
                best, n, len(buckets.get("whatsapp", []))))
        else:
            notes.append("WhatsApp: could not tell which sender is you (no sender is in more than one chat)")
    for root in detect.facebook_roots(buckets.get("fb_json", []), person_dir):
        per_thread: Counter = Counter()
        threads = 0
        for dirpath, _, filenames in os.walk(root):
            parts = [f for f in filenames if detect._FB_JSON.match(f)]
            if not parts:
                continue
            threads += 1
            try:
                with open(os.path.join(dirpath, parts[0]), encoding="utf-8") as f:
                    data = json.load(f)
                for p in data.get("participants", []) or []:
                    name = p.get("name") if isinstance(p, dict) else p
                    if isinstance(name, str):
                        per_thread[parse_messenger.fix_mojibake(name)] += 1
            except (OSError, ValueError):
                continue
        if per_thread:
            best, n = per_thread.most_common(1)[0]
            if n == threads or threads == 1:
                if best not in names:
                    names.append(best)
                notes.append("Messenger ({}): guessed you are {!r} (in {} of {} threads)".format(
                    os.path.basename(root), best, n, threads))
    return names, notes


def whatsapp_senders(path: str, limit: int = 100000) -> Counter:
    c: Counter = Counter()
    for i, line in enumerate(detect._head_lines(path, limit)):
        hit = parse_whatsapp._match_line(line)
        if hit:
            c[hit[1]] += 1
    return c


def detect_owner(raw: str) -> List[str]:
    """The owner texts with everybody: a sender present in >= 3 person folders (or in all of them)."""
    owner_path = os.path.join(raw, "owner.txt")
    names = _read_lines(owner_path)
    if names:
        return names
    folders = [d for d in sorted(os.listdir(raw)) if os.path.isdir(os.path.join(raw, d)) and not d.startswith((".", "_"))]
    per_folder: Counter = Counter()
    for d in folders:
        seen = set()
        for dirpath, _, files in os.walk(os.path.join(raw, d)):
            for f in files:
                p = os.path.join(dirpath, f)
                if detect.classify(p) == "whatsapp":
                    seen |= set(whatsapp_senders(p, 5000))
        for s in seen:
            per_folder[s] += 1
    # needs at least three person folders to be sure; with fewer, me.txt must say who is who
    names = [n for n, k in per_folder.most_common() if k >= 3]
    if names:
        with open(owner_path, "w", encoding="utf-8") as f:
            f.write("# iPersona: the owner's own names as the exports write them (detected: present in several folders).\n"
                    "# These are never treated as a persona's name. Edit if wrong.\n" + "\n".join(names) + "\n")
    return names


def load_identity(person: str, person_dir: str, buckets: Dict[str, List[str]], owner_names: Optional[List[str]] = None,
                  explicit_names: Optional[List[str]] = None) -> Tuple[Dict[str, Any], List[str], bool]:
    """Build the subjects.json record for this person from me.txt (or a guess)."""
    me_path = os.path.join(person_dir, "me.txt")
    names = list(explicit_names or []) or _read_lines(me_path)
    guessed = False
    notes: List[str] = []
    if explicit_names:
        owner_names = []          # the owner IS the subject here
    owner_c = {common.canon(n) for n in (owner_names or [])}
    if not names and owner_c:
        # every sender in this folder that is not the owner is the person
        senders: Counter = Counter()
        for p in buckets.get("whatsapp", []):
            senders.update(whatsapp_senders(p))
        for p in buckets.get("smsexporter_csv", []) + buckets.get("smsexporter_txt", []):
            try:
                with open(p, encoding="utf-8-sig", errors="replace") as f:
                    head = f.read(4000)
                m = re.search(r"Conversation with (.+?)(?: \(([^)]*)\))?\n", head)
                if m:
                    senders[m.group(1).strip()] += 1
                    if m.group(2):
                        senders[m.group(2).strip()] += 1
                else:
                    import csv as _csv
                    with open(p, encoding="utf-8-sig", errors="replace", newline="") as f2:
                        rows = [r for r in _csv.reader(f2) if len(r) >= 4][:50]
                    hi = next((i for i, r in enumerate(rows) if r[0].strip() == "DateTime"), None)
                    for r in (rows[hi + 1:] if hi is not None else []):
                        senders[r[2].strip()] += 1
                        senders[r[3].strip()] += 1
            except OSError:
                pass
        names = [n for n, _ in senders.most_common() if n and common.canon(n) not in owner_c]
        if names:
            notes.append("names taken from the exports (everyone who is not the owner): {}".format(", ".join(repr(n) for n in names)))
            guessed = True
    if not names:
        names, notes = guess_me(buckets, person_dir)
        guessed = True
    if guessed and not explicit_names:
        with open(me_path, "w", encoding="utf-8") as f:
            f.write("# iPersona: every name and phone number {} uses, one per line.\n"
                    "# These were GUESSED from the exports — check them, fix them, then run again.\n"
                    "# WhatsApp shows the name exactly as in the export; SMS/iMessage want the phone\n"
                    "# number(s) of this person's own phone(s) (07xxxxxxxx or +947xxxxxxxx).\n".format(person))
            for n in names:
                f.write(n + "\n")
    contacts = _read_csv_pairs(os.path.join(person_dir, "contacts.csv"))
    relations = _read_csv_pairs(os.path.join(person_dir, "relations.csv"))
    # The persona's name is the folder name — the owner chose it. Export labels are phone-contact
    # names ("Bimali Sex", "Amma office") and would otherwise end up in every training card.
    display = unicodedata.normalize("NFKC", person).strip() or \
        next((n for n in names if not common.canon(n).startswith("tel:")), person)
    # The owner appears as a correspondent in every persona's chats: give them one plain name
    # (the export may write it in a fancy Unicode font) and a default relation.
    owner_display = ""
    for n in owner_names or []:
        plain = unicodedata.normalize("NFKC", n).strip()
        if not common.canon(plain).startswith("tel:"):
            owner_display = owner_display or plain
            contacts.setdefault(n, owner_display)
            contacts.setdefault(plain, owner_display)
    if owner_display:
        relations.setdefault(owner_display, relations.get("owner", "close friend"))
    record = {
        "display_name": display,
        "aliases": names,
        "names": {"whatsapp": names, "messenger": names, "sms": names, "imessage": names},
        "relations": relations,
    }
    subjects = {
        "subjects": {person: record},
        "correspondent_names": {"sms": contacts, "whatsapp": contacts, "messenger": contacts, "imessage": contacts},
        "owner_name": owner_display or (owner_names[0] if owner_names else ""),
    }
    return subjects, notes, guessed


# --- the per-person run ------------------------------------------------------

def process_person(person: str, root: str, args, state_all: Dict[str, Any], person_dir: Optional[str] = None,
                   explicit_names: Optional[List[str]] = None) -> Dict[str, Any]:
    person_dir = person_dir or os.path.join(root, "raw", person)
    out_dir = os.path.join(root, "out", person)
    parsed_dir = os.path.join(out_dir, "parsed")
    os.makedirs(parsed_dir, exist_ok=True)
    state = state_all.setdefault(person, {})
    log: List[str] = []
    report: Dict[str, Any] = {"person": person, "exports": [], "warnings": [], "unknown": [],
                              "log": log, "out_dir": out_dir}

    detect.unpack_zips(person_dir, state, log)
    buckets = detect.scan(person_dir)
    subjects, id_notes, guessed = load_identity(person, person_dir, buckets, args.owner_names, explicit_names)
    subject = subjects["subjects"][person]
    common.write_json(os.path.join(out_dir, "subjects.json"), subjects)
    if guessed:
        report["warnings"].append(
            "me.txt did not exist, so your names were GUESSED: {}. Open {} and fix it, then run again."
            .format(", ".join(repr(n) for n in subject["aliases"]) or "(nothing found)",
                    os.path.join(person_dir, "me.txt")))
        report["warnings"].extend(id_notes)
    if not subject["aliases"]:
        report["warnings"].append("No names for this person: every message will count as the other side.")

    # ---- jobs: one per export unit -------------------------------------------
    jobs: List[Tuple[str, str, str]] = []            # (kind, path, label)
    for p in buckets.get("whatsapp", []):
        jobs.append(("whatsapp", p, os.path.relpath(p, person_dir)))
    for p in buckets.get("sms_xml", []):
        jobs.append(("sms_xml", p, os.path.relpath(p, person_dir)))
    for p in buckets.get("imazing_csv", []):
        jobs.append(("imazing_csv", p, os.path.relpath(p, person_dir)))
    for p in buckets.get("imazing_txt", []):
        jobs.append(("imazing_txt", p, os.path.relpath(p, person_dir)))
    for kind in ("smsexporter_csv", "smsexporter_txt"):
        for p in buckets.get(kind, []):
            jobs.append((kind, p, os.path.relpath(p, person_dir)))
    fb_json_roots = detect.facebook_roots(buckets.get("fb_json", []), person_dir)
    for r in fb_json_roots:
        jobs.append(("fb_json", r, os.path.relpath(r, person_dir) + "/"))
    fb_html_roots = detect.facebook_roots(buckets.get("fb_html", []), person_dir)
    for r in fb_html_roots:
        jobs.append(("fb_html", r, os.path.relpath(r, person_dir) + "/"))

    identity_fp = hashlib.sha1(json.dumps(subjects, sort_keys=True).encode()).hexdigest()[:8]
    all_messages: List[dict] = []
    for kind, path, label in jobs:
        key = "job:" + label
        fp = _fingerprint(path) + ":" + identity_fp
        cache = os.path.join(parsed_dir, hashlib.sha1(label.encode()).hexdigest()[:12] + ".jsonl")
        entry = {"kind": KIND_LABEL[kind], "file": label, "messages": 0, "subject_messages": 0,
                 "status": "", "notes": []}
        if not args.rebuild and state.get(key, {}).get("fp") == fp and os.path.exists(cache):
            msgs = common.read_messages(cache)
            entry["notes"] = state[key].get("notes", [])
            entry["status"] = "unchanged"
        else:
            cap = Capture()
            notes: List[str] = []
            if kind == "whatsapp":
                msgs = cap.run(parse_whatsapp.parse_whatsapp, path, subject, subjects)
            elif kind == "sms_xml":
                msgs = cap.run(parse_sms.parse_sms, path, subject, subjects)
            elif kind == "imazing_csv":
                res = cap.run(parse_imazing.parse_csv, path, subject, subjects)
                msgs, notes = (res if res else (None, []))
            elif kind == "imazing_txt":
                res = cap.run(parse_imazing.parse_txt, path, subject, subjects)
                msgs, notes = (res if res else (None, []))
            elif kind == "smsexporter_csv":
                res = cap.run(parse_smsexporter.parse_csv, path, subject, subjects)
                msgs, notes = (res if res else (None, []))
            elif kind == "smsexporter_txt":
                res = cap.run(parse_smsexporter.parse_txt, path, subject, subjects)
                msgs, notes = (res if res else (None, []))
            elif kind == "fb_json":
                msgs = cap.run(parse_messenger.parse_messenger, path, subject, subjects)
            else:
                res = cap.run(parse_messenger_html.parse_messenger_html, path, subject, subjects)
                msgs, notes = (res if res else (None, []))
            notes = list(notes) + cap.notes
            if cap.failed or msgs is None:
                entry["status"] = "ERROR"
                entry["notes"] = notes + [cap.failed or "no result"]
                report["exports"].append(entry)
                continue
            common.write_messages(msgs, cache)
            state[key] = {"fp": fp, "notes": notes}
            entry["notes"] = notes
            entry["status"] = "ok"
        for m in msgs:   # one label per correspondent across channels (contacts map, plain Unicode)
            raw_c = m.get("correspondent") or ""
            m["correspondent"] = common.correspondent_label(raw_c, m.get("channel", ""), subjects) or unicodedata.normalize("NFKC", raw_c).strip()
        entry["messages"] = len(msgs)
        entry["subject_messages"] = sum(1 for m in msgs if m["speaker"] == "subject")
        if msgs:
            entry["from"], entry["to"] = _date(min(m["ts"] for m in msgs)), _date(max(m["ts"] for m in msgs))
            if entry["subject_messages"] == 0 and kind != "sms_xml":
                entry["notes"].append("none of the messages are yours — is your name in me.txt exactly "
                                      "as this export writes it?")
        else:
            entry["notes"].append("0 messages recognised")
        report["exports"].append(entry)
        all_messages.extend(msgs)

    # ---- merge + de-duplicate ------------------------------------------------
    seen: Set[Tuple] = set()
    merged: List[dict] = []
    for m in all_messages:
        k = (m["channel"], m.get("chat_id", ""), m["ts"], m["speaker"], m["text"], m.get("media_ref", ""))
        if k in seen:
            continue
        seen.add(k)
        merged.append(m)
    merged.sort(key=lambda m: (m.get("chat_id", ""), m["ts"]))
    common.write_messages(merged, os.path.join(out_dir, "all.jsonl"))
    report["duplicates"] = len(all_messages) - len(merged)
    report["total"] = len(merged)

    # ---- redact -----------------------------------------------------------------
    redacted, review = redact.redact_messages(merged, (redact.PRECISION_HIGH, redact.PRECISION_STANDARD))
    common.write_messages(redacted, os.path.join(out_dir, "all.redacted.jsonl"))
    common.write_messages(review, os.path.join(out_dir, "review.jsonl"))
    report["redactions"] = Counter(r["category"] for r in review)

    # ---- exclude list + filter ------------------------------------------------
    excluded: Set[str] = set()
    for p in (os.path.join(root, "raw", "exclude.txt"), os.path.join(person_dir, "exclude.txt")):
        if os.path.exists(p):
            excluded |= filter_people.read_exclude(p)
    with open(os.path.join(out_dir, "exclude.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(excluded)) + ("\n" if excluded else ""))
    filtered, drops = filter_people.filter_messages(redacted, excluded, args.include_groups)
    common.write_messages(filtered, os.path.join(out_dir, "filtered.jsonl"))
    for_search, _ = filter_people.filter_messages(redacted, excluded, True)
    report["dropped"] = drops
    report["filtered"] = len(filtered)

    # ---- stats -------------------------------------------------------------------
    subject_name = common.display_name(subject)
    if filtered:
        st = stats_mod.collect(filtered, subject_name)
        with open(os.path.join(out_dir, "stats.md"), "w", encoding="utf-8") as f:
            f.write(stats_mod.render(st, subject_name, person))
        model, why = stats_mod.decide_base_model(st["subject_sinhala_share"])
        report["sinhala_share"] = st["subject_sinhala_share"]
        report["subject_total"] = st["subject_total"]
        report["base_model"] = model
        report["base_model_why"] = why
        report["per_channel"] = Counter(m["channel"] for m in filtered)
        report["years"] = sorted({_date(m["ts"])[:4] for m in filtered})

    # ---- profile facts ---------------------------------------------------------
    facts: List[dict] = []
    for p in buckets.get("fb_profile", []):
        try:
            got, skipped = profile_facts.facts_from_file(p, person)
            facts.extend(got)
            report["exports"].append({"kind": "Facebook profile", "file": os.path.relpath(p, person_dir),
                                      "messages": len(got), "subject_messages": 0, "status": "ok",
                                      "notes": ["{} fact(s); ignored fields: {}".format(
                                          len(got), ", ".join(skipped) or "none")]})
        except (OSError, ValueError) as e:
            report["exports"].append({"kind": "Facebook profile", "file": os.path.relpath(p, person_dir),
                                      "messages": 0, "subject_messages": 0, "status": "ERROR", "notes": [str(e)]})
    common.write_messages(facts, os.path.join(out_dir, "facts.jsonl"))
    report["facts"] = len(facts)

    # ---- media catalogue ------------------------------------------------------
    chat_dirs = {os.path.dirname(os.path.abspath(p)): os.path.splitext(os.path.basename(p))[0]
                 for p in buckets.get("whatsapp", [])}
    referenced = {os.path.basename(m["media_ref"]) for m in merged if m.get("media_ref")}
    rows = media_mod.build_catalog(person, person_dir, buckets.get("media", []), chat_dirs,
                                   fb_json_roots + fb_html_roots, referenced, args.copy_media)
    media_mod.write_catalog(rows, os.path.join(out_dir, "media_catalog.csv"))
    report["media"] = media_mod.summary(rows)
    report["media_referenced"] = sum(1 for r in rows if r["referenced"])

    # ---- search index -----------------------------------------------------------
    report["indexed"] = search_mod.build_index(for_search, os.path.join(out_dir, "search.sqlite"))

    # ---- training set (only with consent) ------------------------------------
    report["dataset"] = None
    if args.consent_confirmed and filtered:
        cap = Capture()
        ds_dir = os.path.join(out_dir, "dataset")
        bw_args = ["--subject", person, "--subjects", os.path.join(out_dir, "subjects.json"),
                   "--input", os.path.join(out_dir, "filtered.jsonl"), "--outdir", ds_dir,
                   "--consent-confirmed", "--holdout-days", str(args.holdout_days), "--stride", str(args.stride)]
        card_path = os.path.join(out_dir, "style_card.txt")
        if os.path.isfile(card_path) and os.path.getsize(card_path) > 0:
            bw_args += ["--style-card", card_path]      # written by singlish/style_profile.py
        rc = cap.run(build_windows.main, bw_args)
        if cap.failed or rc not in (0, None):
            report["warnings"].append("training set NOT built: " + (cap.failed or cap.out.getvalue()))
        else:
            counts = {}
            for name in ("train", "val", "holdout_latest_month", "holdout_correspondent"):
                p = os.path.join(ds_dir, name + ".jsonl")
                counts[name] = sum(1 for _ in open(p, encoding="utf-8")) if os.path.exists(p) else 0
            report["dataset"] = {"dir": ds_dir, "counts": counts, "style_card": "--style-card" in bw_args}
            report["warnings"].extend(l for l in cap.notes if "WARNING" in l)

    report["unknown"] = [os.path.relpath(p, person_dir) for p in buckets.get("unknown", [])]
    return report


# --- status ------------------------------------------------------------------------

def render_status(r: Dict[str, Any], root: str) -> str:
    L: List[str] = []
    add = L.append
    add("# iPersona import status — {}".format(r["person"]))
    add("")
    add("Run: {}   Output folder: `{}`".format(_now(), r["out_dir"]))
    add("")
    if r["warnings"]:
        add("## ⚠️ Needs your attention")
        for w in r["warnings"]:
            add("- " + w)
        add("")
    add("## Exports found")
    add("")
    add("| Export | Type | Messages | Yours | Period | Status |")
    add("|---|---|---:|---:|---|---|")
    for e in r["exports"]:
        period = "{} → {}".format(e["from"], e["to"]) if e.get("from") else ""
        add("| `{}` | {} | {} | {} | {} | {} |".format(
            e["file"], e["kind"], e["messages"], e["subject_messages"], period, e["status"]))
    for e in r["exports"]:
        for n in e.get("notes", []):
            add("- `{}`: {}".format(e["file"], n))
    if not r["exports"]:
        add("- nothing recognised. Put exports in `{}`.".format(os.path.join(root, "raw", r["person"])))
    add("")
    add("## Totals")
    add("")
    add("- {} messages after de-duplication ({} duplicates removed)".format(r["total"], r.get("duplicates", 0)))
    if r.get("per_channel"):
        add("- per channel: " + ", ".join("{} {}".format(k, v) for k, v in sorted(r["per_channel"].items())))
        add("- years: {}".format(", ".join(r["years"])))
    add("- {} kept after removing excluded people ({}) and group chats ({})".format(
        r["filtered"], r["dropped"]["excluded"], r["dropped"]["group"]))
    if "sinhala_share" in r:
        add("- **{} of your {} messages contain Sinhala script → base model: `{}`**".format(
            "{:.1%}".format(r["sinhala_share"]), r["subject_total"], r["base_model"]))
    add("- redactions: " + (", ".join("{} {}".format(k, v) for k, v in sorted(r["redactions"].items())) or "none")
        + " — **read `review.jsonl`**, every line")
    add("- profile facts: {}".format(r["facts"]))
    add("- media: " + (", ".join("{} {}".format(v, k) for k, v in sorted(r["media"].items())) or "none")
        + " ({} referenced by a message) → `media_catalog.csv`".format(r["media_referenced"]))
    add("- search index: {} messages → `search.sqlite`".format(r["indexed"]))
    if r.get("dataset"):
        c = r["dataset"]["counts"]
        add("- training set: train {train}, val {val}, holdout month {holdout_latest_month}, "
            "holdout person {holdout_correspondent} → `dataset/`{sc}".format(
                sc=" (with style card)" if r["dataset"].get("style_card") else " (no style card yet — run singlish/style_profile.py, then import again)", **c))
    else:
        add("- training set: not built (add `--consent-confirmed` once the consent form is signed)")
    add("")
    if r["unknown"]:
        add("## Files I did not recognise (ignored)")
        add("")
        for u in r["unknown"][:50]:
            add("- `{}`".format(u))
        if len(r["unknown"]) > 50:
            add("- … and {} more".format(len(r["unknown"]) - 50))
        add("")
    add("## Next")
    add("")
    add("1. Fix anything under *Needs your attention*, then run `python3 ingest/run.py --person {}` again.".format(r["person"]))
    add("2. Open `review.jsonl` and check the redactions.")
    add("3. Search: `python3 ingest/search.py --person {} \"some words\"`".format(r["person"]))
    add("4. Fill `consent_level` in `media_catalog.csv` for anything the bot may send.")
    add("")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=DEFAULT_ROOT, help="data root (default ~/ipersona-data)")
    ap.add_argument("--person", help="only this raw/<person> folder")
    ap.add_argument("--consent-confirmed", action="store_true",
                    help="also build the training set (consent form must be on file)")
    ap.add_argument("--include-groups", action="store_true", help="keep group chats in the training set")
    ap.add_argument("--copy-media", default="", metavar="DIR",
                    help="also copy photos/videos into DIR/<person>/<kind>/<chat>/")
    ap.add_argument("--holdout-days", type=int, default=0, help="0 = hold out the latest 5 %% of windows instead of N days")
    ap.add_argument("--stride", type=int, default=12, help="messages between training windows (build_windows --stride)")
    ap.add_argument("--rebuild", action="store_true", help="re-parse everything, ignore the cache")
    ap.add_argument("--owner-persona", default=None, metavar="NAME",
                    help="also build a persona of YOU (the owner) from every folder's exports, under out/NAME")
    args = ap.parse_args(argv)

    root = os.path.abspath(os.path.expanduser(args.root))
    raw = os.path.join(root, "raw")
    os.makedirs(raw, exist_ok=True)
    people = sorted(d for d in os.listdir(raw)
                    if os.path.isdir(os.path.join(raw, d)) and not d.startswith((".", "_")))
    if args.person:
        if args.person not in people:
            common.die("no folder {} — create it and put the exports inside".format(os.path.join(raw, args.person)))
        people = [args.person]
    if not people:
        print("Nothing to do. Make a folder per person, e.g. {}/<name>/ and drop the exports in it.".format(raw))
        return 1

    args.owner_names = detect_owner(raw)
    if args.owner_names:
        print("owner (you) in the exports: {}".format(", ".join(args.owner_names)))
    state_path = os.path.join(root, "out", "state.json")
    state_all: Dict[str, Any] = {}
    if os.path.exists(state_path) and not args.rebuild:
        try:
            state_all = common.read_json(state_path)
        except ValueError:
            state_all = {}

    summary_lines = ["# iPersona import — all people", "", "Run: {}".format(_now()), ""]
    for person in people:
        t0 = time.time()
        print("== {} ==".format(person))
        r = process_person(person, root, args, state_all)
        status = render_status(r, root)
        with open(os.path.join(r["out_dir"], "STATUS.md"), "w", encoding="utf-8") as f:
            f.write(status)
        common.write_json(state_path, state_all)
        print(status)
        print("({:.1f}s)".format(time.time() - t0))
        summary_lines.append("- **{}**: {} messages, {} exports, {} warning(s) → `{}`".format(
            person, r["total"], len(r["exports"]), len(r["warnings"]),
            os.path.join(r["out_dir"], "STATUS.md")))
    if args.owner_persona:
        if not args.owner_names:
            print("--owner-persona: no owner names detected (raw/owner.txt is empty)")
        else:
            t0 = time.time()
            print("== {} (owner persona, all folders) ==".format(args.owner_persona))
            r = process_person(args.owner_persona, root, args, state_all, person_dir=raw, explicit_names=args.owner_names)
            status = render_status(r, root)
            with open(os.path.join(r["out_dir"], "STATUS.md"), "w", encoding="utf-8") as f:
                f.write(status)
            common.write_json(state_path, state_all)
            print(status)
            print("({:.1f}s)".format(time.time() - t0))
            summary_lines.append("- **{}** (owner persona): {} messages, {} exports, {} warning(s) → `{}`".format(
                args.owner_persona, r["total"], len(r["exports"]), len(r["warnings"]), os.path.join(r["out_dir"], "STATUS.md")))
    with open(os.path.join(root, "out", "STATUS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
