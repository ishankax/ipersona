#!/usr/bin/env python3
"""Build the training windows from redacted, filtered messages.

What it does:

1. Merges **bursts**: consecutive messages from the same speaker within
   ``--burst-seconds`` (default 90 s) become one turn joined with ``\\n``. The
   newline structure is what keeps the rhythm — at inference the reply is split
   on ``\\n`` again.
2. Cuts **windows** of the last 12–24 messages, at most ``--max-tokens``
   (default 2048) tokens. Without a tokenizer, a token is approximated as
   ``len(text) / 3.5`` characters.
3. Writes each window as a Llama-3.1 chat-template conversation: a system
   prompt card naming the subject, the correspondent, their relation and the
   channel, then the turns with the loss on the subject's turns only.
4. Splits the windows into ``train.jsonl``, ``val.jsonl``,
   ``holdout_latest_month.jsonl`` and ``holdout_correspondent.jsonl``.

The script **refuses to run without ``--consent-confirmed``**: the consent
record for the subject must exist before any of their messages are turned into
training data.

Usage:
    python3 build_windows.py --subject owner --consent-confirmed \
        --input ../data/owner_filtered.jsonl --outdir ../data/owner_dataset
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

DEFAULT_MIN_MESSAGES = 12
DEFAULT_MAX_MESSAGES = 24
DEFAULT_MAX_TOKENS = 2048
DEFAULT_BURST_SECONDS = 90
DEFAULT_HOLDOUT_DAYS = 0          # 0 = use DEFAULT_HOLDOUT_SHARE
DEFAULT_HOLDOUT_SHARE = 0.05
DEFAULT_STRIDE = 12
CHARS_PER_TOKEN = 3.5

# Llama-3.1 chat template markers. The training loader turns these into the
# real <|begin_of_text|> / <|start_header_id|> tokens.
LLAMA_TEMPLATE = {
    "bos": "<|begin_of_text|>",
    "user_header": "<|start_header_id|>user<|end_header_id|>\n\n",
    "assistant_header": "<|start_header_id|>assistant<|end_header_id|>\n\n",
    "eot": "<|eot|>",
}


def estimate_tokens(text: str) -> float:
    """Approximate token count without a tokenizer."""
    return len(text) / CHARS_PER_TOKEN


def merge_bursts(messages: List[Dict[str, Any]],
                 burst_seconds: int = DEFAULT_BURST_SECONDS) -> List[Dict[str, Any]]:
    """Merge same-speaker messages within `burst_seconds` into one turn.

    A burst keeps the timestamp of its first message (`ts`, when the turn
    started) and the timestamp of its last message (`end_ts`), plus the media
    references of all its parts.
    """
    merged: List[Dict[str, Any]] = []
    for m in messages:
        text = (m.get("text") or "").strip()
        media = m.get("media_ref") or ""
        if merged:
            last = merged[-1]
            same_speaker = last["speaker"] == m["speaker"]
            same_chat = last.get("chat_id") == m.get("chat_id")
            gap = m["ts"] - last["end_ts"]
            if same_speaker and same_chat and gap <= burst_seconds:
                if text:
                    last["text"] = (last["text"] + "\n" + text) if last["text"] else text
                if media and media not in last["media_ref"].split("\n"):
                    last["media_ref"] = (last["media_ref"] + "\n" + media
                                         if last["media_ref"] else media)
                last["end_ts"] = max(last["end_ts"], m["ts"])
                continue
        merged.append({
            "ts": m["ts"],
            "end_ts": m["ts"],
            "channel": m.get("channel", ""),
            "correspondent": m.get("correspondent", ""),
            "correspondent_raw": m.get("correspondent_raw", ""),
            "speaker": m.get("speaker", "other"),
            "text": text,
            "media_ref": media,
            "chat_id": m.get("chat_id", ""),
            "is_group": bool(m.get("is_group")),
        })
    return merged


def relation_for(subject: dict, message: Dict[str, Any]) -> str:
    """The relation label for a message's correspondent ("friend", …).

    `redact.py` may have replaced a correspondent that was a raw phone number
    with a placeholder, keeping the original in `correspondent_raw`. The lookup
    tries the redacted name first and then the original, so the relation label
    survives redaction.
    """
    candidates = [message.get("correspondent") or "",
                  message.get("correspondent_raw") or ""]
    for candidate in candidates:
        relation = common.relation_for(subject, candidate)
        if relation != "unknown":
            return relation
    return "unknown"


def system_card(subject_name: str, correspondent: str, relation: str,
                channel: str, style_card: str = "") -> str:
    """The short fixed system prompt card from the project plan.

    The correspondent is a display name. If it is still a raw phone number
    (the owner forgot to run `redact.py`, or the number was not redacted), it
    is replaced here so a phone number can never reach the training data.

    ``style_card`` is the optional text written by
    ``singlish/style_profile.py``. When it is given it is appended to the
    card, so the model is told how this person actually writes.
    """
    if re.fullmatch(r"[+\d\s().\-/]{6,}", correspondent or ""):
        correspondent = "the other person"
    card = (
        "You are {subject}, texting {correspondent} ({relation}) on {channel}.\n"
        "Reply the way {subject} really texts: short, casual messages, "
        "Singlish and English mixed, emoji and typos kept as they are. "
        "Never mention that you are an AI or a model."
    ).format(subject=subject_name, correspondent=correspondent,
             relation=relation, channel=channel)
    if style_card:
        card = card + "\n" + style_card.strip()
    return card


def build_window(turns: List[Dict[str, Any]], subject_name: str,
                 relation: str, style_card: str = "") -> Optional[Dict[str, Any]]:
    """Turn a list of merged turns into one training window.

    The window is a dict with the rendered prompt, the subject's messages
    (the training targets) and the metadata the trainer needs.
    """
    if not turns:
        return None
    channel = turns[0].get("channel", "")
    correspondent = turns[0].get("correspondent", "")
    card = system_card(subject_name, correspondent, relation, channel,
                       style_card)

    parts = [LLAMA_TEMPLATE["bos"], card]
    messages: List[Dict[str, str]] = [{"role": "system", "content": card}]
    subject_texts: List[str] = []
    for turn in turns:
        text = turn.get("text") or ""
        if turn["speaker"] == "subject":
            role = "assistant"
            subject_texts.append(text)
        else:
            role = "user"
        parts.append(LLAMA_TEMPLATE["assistant_header"]
                     if role == "assistant" else LLAMA_TEMPLATE["user_header"])
        parts.append(text)
        parts.append(LLAMA_TEMPLATE["eot"])
        messages.append({"role": role, "content": text})
    prompt = "".join(parts)

    return {
        "messages": messages,
        "prompt": prompt,
        "subject_messages": subject_texts,
        "correspondent": correspondent,
        "relation": relation,
        "channel": channel,
        "chat_id": turns[0].get("chat_id", ""),
        "start_ts": turns[0]["ts"],
        "end_ts": turns[-1].get("end_ts", turns[-1]["ts"]),
        "n_turns": len(turns),
        "n_subject_turns": len(subject_texts),
        "tokens": int(estimate_tokens(prompt)),
    }


def cut_windows(turns: List[Dict[str, Any]], subject_name: str,
                relation: str, min_messages: int = DEFAULT_MIN_MESSAGES,
                max_messages: int = DEFAULT_MAX_MESSAGES,
                max_tokens: int = DEFAULT_MAX_TOKENS,
                style_card: str = "", stride: int = DEFAULT_STRIDE) -> List[Dict[str, Any]]:
    """Slide a window over the turns and keep the ones that fit the limits.

    A window is the last ``min_messages``..``max_messages`` messages ending at
    every ``stride``-th message (default 12, so each message appears in about
    two windows; a stride of 1 would copy every message into up to 24 windows,
    which over-trains and makes train.jsonl 24x bigger). Each window must
    contain at least one subject turn (a window of only the other person's
    messages teaches nothing).
    """
    windows: List[Dict[str, Any]] = []
    n = len(turns)
    stride = max(1, stride)
    ends = list(range(min(n, min_messages), n + 1, stride))
    if ends and ends[-1] != n:
        ends.append(n)                       # the tail of the chat is never dropped
    for end in ends:
        start = max(0, end - max_messages)
        chunk = turns[start:end]
        if len(chunk) < min_messages:
            continue
        if not any(t["speaker"] == "subject" for t in chunk):
            continue
        window = build_window(chunk, subject_name, relation, style_card)
        if window is None:
            continue
        if window["tokens"] > max_tokens:
            continue
        windows.append(window)
    return windows


def split_dataset(windows: List[Dict[str, Any]], subject_name: str,
                  relation_for, holdout_days: int = DEFAULT_HOLDOUT_DAYS
                  ) -> Dict[str, List[Dict[str, Any]]]:
    """Split the windows into train / val / the two holdouts.

    - ``holdout_latest_month``: every window whose last message falls in the
      most recent ``holdout_days`` days of the data.
    - ``holdout_correspondent``: every window of one whole correspondent (the
      one with the most windows, so the holdout is worth something).
    - ``val``: a small random slice of the rest.
    """
    import random

    out: Dict[str, List[Dict[str, Any]]] = {
        "train": [], "val": [],
        "holdout_latest_month": [], "holdout_correspondent": [],
    }
    if not windows:
        return out

    latest_ts = max(w["end_ts"] for w in windows)
    if holdout_days and holdout_days > 0:
        cutoff = latest_ts - holdout_days * 24 * 3600
    else:
        # the latest HOLDOUT_SHARE of the windows by time (at least 5, at most 500):
        # robust to chats that end with a sparse tail or a dense final month
        ordered = sorted(w["end_ts"] for w in windows)
        k = max(5, min(500, int(len(ordered) * DEFAULT_HOLDOUT_SHARE)))
        k = min(k, max(0, len(ordered) - 10))     # keep at least 10 for training
        cutoff = ordered[-k] if k > 0 else latest_ts + 1

    # The correspondent with the most windows becomes the holdout. With only
    # one correspondent there is nobody else to generalise to, so holding that
    # one out would leave nothing to train on.
    by_correspondent: Dict[str, List[Dict[str, Any]]] = {}
    for w in windows:
        by_correspondent.setdefault(w["correspondent"], []).append(w)
    if len(by_correspondent) > 1:
        holdout_correspondent = max(by_correspondent,
                                    key=lambda k: len(by_correspondent[k]))
    else:
        holdout_correspondent = None

    remaining: List[Dict[str, Any]] = []
    for w in windows:
        # A window belongs to the latest-month holdout when it *starts* in
        # that period, so a window straddling the boundary is held out whole
        # rather than leaking its older half into training.
        if w["start_ts"] >= cutoff:
            out["holdout_latest_month"].append(w)
        elif holdout_correspondent is not None \
                and w["correspondent"] == holdout_correspondent:
            out["holdout_correspondent"].append(w)
        else:
            remaining.append(w)

    # Deterministic shuffle so a rerun gives the same split.
    rng = random.Random(20261116)
    rng.shuffle(remaining)
    n_val = max(1, int(len(remaining) * 0.05)) if remaining else 0
    out["val"] = remaining[:n_val]
    out["train"] = remaining[n_val:]
    return out


def warn_about_split(splits: Dict[str, List[Dict[str, Any]]],
                     n_windows: int,
                     holdout_days: int = DEFAULT_HOLDOUT_DAYS) -> None:
    """Warn when the split left nothing to train on.

    Both holdouts can eat the whole corpus when the export is short: a chat
    that covers less than a month lands entirely in the latest-month holdout,
    and with a single correspondent the correspondent holdout takes the rest.
    The owner has to hear this from the script, not from an empty
    ``train.jsonl`` three phases later.
    """
    if not n_windows:
        common.eprint(
            "[build_windows] WARNING: no windows were produced. There are "
            "not enough messages (need at least 12 in one chat).")
        return
    if not splits["train"]:
        common.eprint(
            "[build_windows] WARNING: train.jsonl is EMPTY. All {} window(s) "
            "went into the holdouts ({} latest-month, {} one-correspondent).\n"
            "  The corpus is probably shorter than the {}-day holdout "
            "window, or there is only one correspondent.\n"
            "  Fix: export more history, or re-run with a shorter holdout "
            "using --holdout-days (default {}).".format(
                n_windows, len(splits["holdout_latest_month"]),
                len(splits["holdout_correspondent"]), holdout_days,
                DEFAULT_HOLDOUT_DAYS))
    elif len(splits["train"]) < 10:
        common.eprint(
            "[build_windows] WARNING: only {} training window(s). That is "
            "very little to fine-tune on.".format(len(splits["train"])))


def write_dataset(splits: Dict[str, List[Dict[str, Any]]], outdir: str) -> None:
    os.makedirs(outdir, exist_ok=True)
    for name, windows in splits.items():
        path = os.path.join(outdir, name + ".jsonl")
        common.write_messages(windows, path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="redacted, filtered JSONL")
    ap.add_argument("--outdir", required=True, help="directory for the dataset")
    ap.add_argument("--consent-confirmed", action="store_true",
                    help="confirm that the subject's written consent is on file")
    ap.add_argument("--burst-seconds", type=int, default=DEFAULT_BURST_SECONDS,
                    help="merge same-speaker messages within this many seconds")
    ap.add_argument("--min-messages", type=int, default=DEFAULT_MIN_MESSAGES,
                    help="smallest window, in messages")
    ap.add_argument("--max-messages", type=int, default=DEFAULT_MAX_MESSAGES,
                    help="largest window, in messages")
    ap.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS,
                    help="largest window, in approximate tokens")
    ap.add_argument("--holdout-days", type=int, default=DEFAULT_HOLDOUT_DAYS,
                    help="hold out the newest N days; default 0 = hold out the newest "
                         "5 %% of windows (at least 5, at most 500)")
    ap.add_argument("--stride", type=int, default=DEFAULT_STRIDE,
                    help="messages between consecutive windows (default: 12; "
                         "1 = every position, 24x more data and over-training)")
    ap.add_argument("--style-card", default=None,
                    help="a text file with the subject's style card; it is "
                         "appended to every window's system prompt "
                         "(write it with singlish/style_profile.py --card)")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    if not args.consent_confirmed:
        common.die(
            "Refusing to build a training set without --consent-confirmed.\n"
            "The subject's written consent must be on file before their "
            "messages are turned into training data (see docs/CONSENT.md).")

    style_card = ""
    if args.style_card:
        if not os.path.isfile(args.style_card):
            common.die("style card file not found: {}".format(args.style_card))
        with open(args.style_card, encoding="utf-8") as f:
            style_card = f.read().strip()
        if not style_card:
            common.die("the style card file is empty: {}".format(
                args.style_card))

    subjects, subject = common.subject_context(args)
    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    messages = common.read_messages(args.input)
    messages.sort(key=lambda m: (m.get("chat_id", ""), m["ts"]))

    subject_name = common.display_name(subject)
    turns = merge_bursts(messages, args.burst_seconds)

    # One relation per correspondent; windows never mix correspondents.
    by_chat: Dict[str, List[Dict[str, Any]]] = {}
    for t in turns:
        by_chat.setdefault(t.get("chat_id", ""), []).append(t)

    windows: List[Dict[str, Any]] = []
    for chat_id, chat_turns in by_chat.items():
        relation = relation_for(subject, chat_turns[0])
        windows.extend(cut_windows(chat_turns, subject_name, relation,
                                   args.min_messages, args.max_messages,
                                   args.max_tokens, style_card, args.stride))

    splits = split_dataset(windows, subject_name,
                            lambda c: common.relation_for(subject, c),
                            holdout_days=args.holdout_days)
    write_dataset(splits, args.outdir)
    warn_about_split(splits, len(windows), args.holdout_days)

    print("Subject: {} ({})".format(subject_name, args.subject))
    print("{} messages -> {} merged turns -> {} windows".format(
        len(messages), len(turns), len(windows)))
    for name in ("train", "val", "holdout_latest_month", "holdout_correspondent"):
        path = os.path.join(args.outdir, name + ".jsonl")
        print("  {:<24} {:>5} window(s) -> {}".format(
            name, len(splits[name]), path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
