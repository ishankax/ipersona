#!/usr/bin/env python3
"""Report statistics about a subject's messages.

The number that matters most is the **share of the subject's own messages
that contain Sinhala script**: it decides the base model (over 15 % → Gemma 4,
otherwise Dolphin 3.0 Llama 3.1 8B). See `docs/phase0-answers.md` #3.

The report also covers message counts per source, correspondent and year; the
subject's share of the traffic; burst statistics; the emoji rate; the script
mix (Sinhala / Latin / digits); and the share of very short replies.

Usage:
    python3 stats.py --subject owner --input ../data/owner_filtered.jsonl \
        --output ../data/owner_stats.md
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

# The threshold from docs/phase0-answers.md.
SINHALA_THRESHOLD = 0.15
# A "very short reply": at most this many characters (emoji-only messages
# included).
SHORT_REPLY_CHARS = 10
# A burst: consecutive same-speaker messages within this many seconds.
BURST_SECONDS = 90

_DIGIT_RE = re.compile(r"\d")
_LATIN_RE = re.compile(r"[A-Za-z]")
_SINHALA_RE = common.SINHALA_RE


def script_mix(text: str) -> Dict[str, int]:
    """Count Latin, Sinhala and digit characters in a text."""
    return {
        "latin": len(_LATIN_RE.findall(text)),
        "sinhala": len(_SINHALA_RE.findall(text)),
        "digit": len(_DIGIT_RE.findall(text)),
    }


def burst_stats(messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """How the subject's messages cluster into bursts."""
    by_chat: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for m in messages:
        by_chat[m.get("chat_id", "")].append(m)
    for chat in by_chat.values():
        chat.sort(key=lambda m: m["ts"])

    bursts = 0
    burst_messages = 0
    sizes = []
    for chat in by_chat.values():
        run = 1
        for prev, cur in zip(chat, chat[1:]):
            if (prev["speaker"] == cur["speaker"]
                    and cur["ts"] - prev["ts"] <= BURST_SECONDS):
                run += 1
            else:
                sizes.append(run)
                run = 1
        sizes.append(run)
    bursts = len(sizes)
    burst_messages = sum(sizes)
    multi = [s for s in sizes if s > 1]
    return {
        "bursts": bursts,
        "messages_in_bursts": burst_messages,
        "mean_burst_size": burst_messages / bursts if bursts else 0.0,
        "multi_message_bursts": len(multi),
        "largest_burst": max(sizes) if sizes else 0,
    }


def collect(messages: List[Dict[str, Any]], subject_name: str) -> Dict[str, Any]:
    """Gather every statistic the report prints."""
    total = len(messages)
    subject_msgs = [m for m in messages if m["speaker"] == "subject"]
    other_msgs = [m for m in messages if m["speaker"] != "subject"]

    per_source = Counter(m.get("channel", "") for m in messages)
    per_correspondent = Counter(m.get("correspondent", "") for m in messages)
    per_year = Counter(
        datetime.fromtimestamp(m["ts"], timezone.utc).year for m in messages)
    per_year_subject = Counter(
        datetime.fromtimestamp(m["ts"], timezone.utc).year
        for m in subject_msgs)

    # The number that decides the base model.
    subject_with_sinhala = sum(
        1 for m in subject_msgs if common.has_sinhala(m.get("text", "")))
    other_with_sinhala = sum(
        1 for m in other_msgs if common.has_sinhala(m.get("text", "")))
    all_with_sinhala = subject_with_sinhala + other_with_sinhala

    def share(n, d):
        return (n / d) if d else 0.0

    # Script mix over the subject's messages only.
    mix = {"latin": 0, "sinhala": 0, "digit": 0}
    for m in subject_msgs:
        counts = script_mix(m.get("text", ""))
        for key in mix:
            mix[key] += counts[key]
    mix_total = sum(mix.values()) or 1

    emoji_msgs = sum(1 for m in subject_msgs if common.has_emoji(m.get("text", "")))
    short_msgs = sum(
        1 for m in subject_msgs
        if len((m.get("text") or "").strip()) <= SHORT_REPLY_CHARS)
    lengths = [len(m.get("text") or "") for m in subject_msgs]
    empty = sum(1 for m in subject_msgs if not (m.get("text") or "").strip())

    return {
        "total": total,
        "subject_total": len(subject_msgs),
        "other_total": len(other_msgs),
        "subject_share": share(len(subject_msgs), total),
        "per_source": dict(per_source),
        "per_correspondent": dict(per_correspondent),
        "per_year": dict(sorted(per_year.items())),
        "per_year_subject": dict(sorted(per_year_subject.items())),
        "subject_with_sinhala": subject_with_sinhala,
        "other_with_sinhala": other_with_sinhala,
        "subject_sinhala_share": share(subject_with_sinhala, len(subject_msgs)),
        "all_sinhala_share": share(all_with_sinhala, total),
        "script_mix": {k: share(v, mix_total) for k, v in mix.items()},
        "script_mix_counts": mix,
        "emoji_rate": share(emoji_msgs, len(subject_msgs)),
        "short_reply_share": share(short_msgs, len(subject_msgs)),
        "mean_length": (sum(lengths) / len(lengths)) if lengths else 0.0,
        "empty_text": empty,
        "bursts": burst_stats(messages),
    }


def decide_base_model(sinhala_share: float) -> "tuple[str, str]":
    """The base-model decision from the measured script share."""
    if sinhala_share > SINHALA_THRESHOLD:
        return ("gemma-4",
                "Gemma 4 (E4B or 12B) base checkpoint — the script share is "
                "above {:.0%}, and Gemma 4 is the only family with native "
                "Sinhala vocabulary.".format(SINHALA_THRESHOLD))
    return ("dolphin3.0-llama3.1-8b",
            "Dolphin3.0-Llama3.1-8B — the script share is at or below "
            "{:.0%}, and on Latin-script Singlish every modern tokenizer "
            "costs about the same.".format(SINHALA_THRESHOLD))


def render(stats: Dict[str, Any], subject_name: str, subject_key: str) -> str:
    """Render the markdown report."""
    model, why = decide_base_model(stats["subject_sinhala_share"])
    lines: List[str] = []
    add = lines.append

    add("# Data statistics — {}".format(subject_name))
    add("")
    add("Subject key: `{}`. Generated by `pipeline/stats.py`.".format(subject_key))
    add("")
    add("## The number that decides the base model")
    add("")
    add("**{} of the subject's own messages contain Sinhala script — {:.1%}.**".format(
        stats["subject_with_sinhala"], stats["subject_sinhala_share"]))
    add("")
    add("Threshold is {:.0%} (`docs/phase0-answers.md` #3).".format(SINHALA_THRESHOLD))
    add("")
    add("- **Base model: `{}`**".format(model))
    add("- {}".format(why))
    add("")
    add("> The rule measures the **subject's** messages, not all messages: the "
        "model imitates one person's writing, so that is what counts.")
    add("")

    add("## Message counts")
    add("")
    add("| Measure | Count | Share |")
    add("|---|---:|---:|")
    add("| All messages | {} | 100% |".format(stats["total"]))
    add("| Subject's messages | {} | {:.1%} |".format(
        stats["subject_total"], stats["subject_share"]))
    add("| Other people's messages | {} | {:.1%} |".format(
        stats["other_total"], 1 - stats["subject_share"]))
    add("")

    add("### Per source")
    add("")
    add("| Source | Messages |")
    add("|---|---:|")
    for key, value in sorted(stats["per_source"].items(),
                             key=lambda kv: -kv[1]):
        add("| {} | {} |".format(key or "(none)", value))
    add("")

    add("### Per correspondent")
    add("")
    add("| Correspondent | Messages |")
    add("|---|---:|")
    for key, value in sorted(stats["per_correspondent"].items(),
                             key=lambda kv: -kv[1]):
        add("| {} | {} |".format(key or "(none)", value))
    add("")

    add("### Per year")
    add("")
    add("| Year | All messages | Subject's messages |")
    add("|---|---:|---:|")
    for year in sorted(stats["per_year"]):
        add("| {} | {} | {} |".format(
            year, stats["per_year"][year],
            stats["per_year_subject"].get(year, 0)))
    add("")

    add("## Style")
    add("")
    add("| Measure | Value |")
    add("|---|---:|")
    add("| Mean message length | {:.1f} characters |".format(stats["mean_length"]))
    add("| Emoji rate (subject) | {:.1%} |".format(stats["emoji_rate"]))
    add("| Very short replies (subject, <= {} chars) | {:.1%} |".format(
        SHORT_REPLY_CHARS, stats["short_reply_share"]))
    add("| Messages with no text (media only) | {} |".format(stats["empty_text"]))
    add("")

    add("### Script mix (subject's messages, by character)")
    add("")
    add("| Script | Characters | Share |")
    add("|---|---:|---:|")
    for key in ("sinhala", "latin", "digit"):
        add("| {} | {} | {:.1%} |".format(
            key.capitalize(), stats["script_mix_counts"][key],
            stats["script_mix"][key]))
    add("")

    add("### Bursts")
    add("")
    add("| Measure | Value |")
    add("|---|---:|")
    add("| Bursts (same speaker, <= {} s apart) | {} |".format(
        BURST_SECONDS, stats["bursts"]["bursts"]))
    add("| Mean burst size | {:.2f} messages |".format(
        stats["bursts"]["mean_burst_size"]))
    add("| Bursts of more than one message | {} |".format(
        stats["bursts"]["multi_message_bursts"]))
    add("| Largest burst | {} messages |".format(stats["bursts"]["largest_burst"]))
    add("")

    add("## How to read this")
    add("")
    add("- The **script share** decides the base model. Everything else here is "
        "a sanity check on the data you exported.")
    add("- A **very short reply share** much above 30% means the corpus is "
        "mostly one-liners; `docs/research-synthesis.md` suggests capping that.")
    add("- An **emoji rate** around 10–25% is normal for real texting. Near "
        "zero means the export lost the emoji.")
    add("")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="JSONL messages to analyse")
    ap.add_argument("--output", required=True, help="markdown report to write")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    subjects, subject = common.subject_context(args)
    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    messages = common.read_messages(args.input)
    subject_name = common.display_name(subject)
    stats = collect(messages, subject_name)
    report = render(stats, subject_name, args.subject)

    common.ensure_parent(args.output)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)

    model, _ = decide_base_model(stats["subject_sinhala_share"])
    print("{} messages ({} from the subject)".format(
        stats["total"], stats["subject_total"]))
    print("Sinhala-script share of the subject's messages: {:.1%}".format(
        stats["subject_sinhala_share"]))
    print("Suggested base model: {}".format(model))
    print("Report -> {}".format(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
