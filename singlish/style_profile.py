#!/usr/bin/env python3
"""The per-speaker style profile: how a person actually texts.

Everything here is measured on the **raw** text. The style is the point of
the clone — the elongation, the lowercase typing, the burst of three short
messages — so the profile must be read off the original spelling, never off
a search key.

For each speaker the profile records:

* **length** — the character and word length distribution;
* **burst size** — how many messages go out back to back;
* **reply delay** — how long the speaker takes to answer;
* **casing** — the share of messages that are entirely lowercase;
* **punctuation** — the marks the speaker uses and how often;
* **emoji** — the set and the rate;
* **laughter** — the forms ("hahaha", "lol", "hmm");
* **elongation** — how often a letter is repeated;
* **abbreviations** — the shortened forms the speaker uses;
* **variants** — the preferred spelling per word cluster, from the lexicon;
* **openers and closers** — the words that open and close a message;
* **code-switch rate** — the share of tokens that are English.

The **style card** is the same information in at most 120 words, written for
a system prompt. ``build_windows.py --style-card <file>`` drops it into the
system card of every window.

Usage:
    python3 singlish/style_profile.py --subject owner \
        --input data/owner_filtered.jsonl \
        --output data/owner_style.json --card data/owner_style_card.txt
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import langid  # noqa: E402
import normalize  # noqa: E402

_PIPELINE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
if _PIPELINE not in sys.path:
    sys.path.insert(0, _PIPELINE)

import common  # noqa: E402

MAX_CARD_WORDS = 120

# A burst: consecutive same-speaker messages within this many seconds.
BURST_SECONDS = 90

# Laughter, in the forms a Sinhala speaker types them.
LAUGHTER_RE = re.compile(
    r"(?:(?:ha){2,}|(?:he){2,}|(?:ho){2,}|l+o+l+|lmao|lol+|x{2,}|eh{2,})",
    re.IGNORECASE)

# An elongation: the same letter three or more times in a row.
ELONGATION_RE = re.compile(r"(.)\1{2,}")

# An abbreviation: a word cut short with an apostrophe or a trailing vowel.
ABBREVIATION_RE = re.compile(r"^[a-z]{2,}(?:'|)$")

_PUNCT_CLASS = {
    "!": "exclamation", "?": "question", ".": "full stop",
    ",": "comma", "-": "dash", "…": "ellipsis", ":": "colon",
    ";": "semicolon", '"': "quote", "'": "apostrophe", "(": "bracket",
    ")": "bracket", "/": "slash",
}


def _percentile(values: Sequence[float], fraction: float) -> float:
    """The value at ``fraction`` through the sorted values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(round(fraction * (len(ordered) - 1)))
    return ordered[max(0, min(index, len(ordered) - 1))]


def _distribution(values: Sequence[float]) -> Dict[str, float]:
    """The mean, median and the 10th/90th percentiles of a distribution."""
    if not values:
        return {"count": 0, "mean": 0.0, "median": 0.0,
                "p10": 0.0, "p90": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "mean": round(sum(values) / len(values), 2),
        "median": round(_percentile(values, 0.5), 2),
        "p10": round(_percentile(values, 0.1), 2),
        "p90": round(_percentile(values, 0.9), 2),
        "max": max(values),
    }


def _burst_sizes(messages: Sequence[Dict[str, Any]], speaker: str) -> List[int]:
    """How many messages the speaker sends back to back."""
    own = [m for m in messages if m.get("speaker") == speaker]
    own.sort(key=lambda m: m.get("ts", 0))
    sizes: List[int] = []
    current = 0
    previous_ts: Optional[int] = None
    for message in own:
        ts = message.get("ts", 0)
        if previous_ts is not None and ts - previous_ts <= BURST_SECONDS:
            current += 1
        else:
            if current:
                sizes.append(current)
            current = 1
        previous_ts = ts
    if current:
        sizes.append(current)
    return sizes


def _reply_delays(messages: Sequence[Dict[str, Any]], speaker: str
                  ) -> List[int]:
    """How long the speaker takes to answer the other person."""
    ordered = sorted(messages, key=lambda m: m.get("ts", 0))
    delays: List[int] = []
    waiting_for_other = False
    for message in ordered:
        if message.get("speaker") == speaker:
            if waiting_for_other:
                delays.append(int(message.get("ts", 0)) - last_other_ts)
                waiting_for_other = False
        else:
            last_other_ts = int(message.get("ts", 0))
            waiting_for_other = True
    return delays


def _tokens(text: str) -> List[str]:
    """The word tokens of a text, lowercased."""
    return [t.casefold() for t in normalize.tokenize(text)]


def profile_speaker(messages: Sequence[Dict[str, Any]], speaker: str,
                    alias: Optional[Dict[str, str]] = None
                    ) -> Dict[str, Any]:
    """The style profile of one speaker."""
    alias = alias or {}
    own = [m for m in messages if m.get("speaker") == speaker]
    texts = [m.get("text") or "" for m in own]
    lengths = [len(t) for t in texts]
    word_counts = [len(_tokens(t)) for t in texts]

    # -- casing -----------------------------------------------------------
    lower_only = 0
    has_upper = 0
    for text in texts:
        letters = [c for c in text if c.isalpha()]
        if not letters:
            continue
        if all(c.islower() for c in letters):
            lower_only += 1
        if any(c.isupper() for c in letters):
            has_upper += 1
    with_words = lower_only + has_upper

    # -- punctuation and emoji ---------------------------------------------
    punctuation: Counter = Counter()
    emoji: Counter = Counter()
    for text in texts:
        cleaned, found_emoji, found_punct = normalize.strip_decorations(text)
        for char in found_punct:
            punctuation[char] += 1
        for char in found_emoji:
            emoji[char] += 1

    # -- laughter, elongation, abbreviations ------------------------------
    laughter: Counter = Counter()
    elongated = 0
    words_with_elongation = 0
    abbreviations: Counter = Counter()
    total_words = 0
    for text in texts:
        for match in LAUGHTER_RE.findall(text):
            laughter[match.casefold()] += 1
        for word in _tokens(text):
            total_words += 1
            if ABBREVIATION_RE.match(word):
                abbreviations[word] += 1
            if ELONGATION_RE.search(word):
                words_with_elongation += 1
                elongated += 1

    # -- openers and closers ----------------------------------------------
    openers: Counter = Counter()
    closers: Counter = Counter()
    for text in texts:
        tokens = _tokens(text)
        if tokens:
            openers[tokens[0]] += 1
            closers[tokens[-1]] += 1

    # -- code-switching ----------------------------------------------------
    tagger = langid.LangID()
    english_tokens = 0
    singlish_tokens = 0
    script_tokens = 0
    for text in texts:
        for token in re.findall(r"[A-Za-z0-9']+", text):
            label = tagger.classify(token)
            if label == "en":
                english_tokens += 1
            elif label == "si-latin":
                singlish_tokens += 1
            elif label == "si-script":
                script_tokens += 1
    latin_total = english_tokens + singlish_tokens
    switchable = english_tokens + singlish_tokens + script_tokens

    # -- the preferred spelling per variant cluster ------------------------
    preferred: Dict[str, Dict[str, Any]] = {}
    if alias:
        by_cluster: Dict[str, Counter] = {}
        for text in texts:
            for word in _tokens(text):
                head = alias.get(word, word)
                by_cluster.setdefault(head, Counter())[word] += 1
        for head, counter in by_cluster.items():
            if len(counter) < 2:
                continue
            best, count = counter.most_common(1)[0]
            total = sum(counter.values())
            preferred[head] = {
                "preferred": best,
                "counts": dict(sorted(counter.items())),
                "share": round(count / total, 3),
                "total": total,
            }

    # -- very short replies ------------------------------------------------
    short_replies = sum(1 for n in word_counts if n <= 2)
    one_liners = sum(1 for n in word_counts if n == 1)

    n = len(own) or 1
    return {
        "speaker": speaker,
        "messages": len(own),
        "length": {
            "characters": _distribution([float(x) for x in lengths]),
            "words": _distribution([float(x) for x in word_counts]),
        },
        "bursts": {
            "bursts": len(_burst_sizes(messages, speaker)),
            "mean_size": round(
                sum(_burst_sizes(messages, speaker))
                / max(1, len(_burst_sizes(messages, speaker))), 2),
            "largest": max(_burst_sizes(messages, speaker) or [0]),
        },
        "reply_delay_seconds": _distribution(
            [float(d) for d in _reply_delays(messages, speaker)]),
        "casing": {
            "all_lowercase_share": round(lower_only / with_words, 3)
            if with_words else 0.0,
            "has_capital_share": round(has_upper / with_words, 3)
            if with_words else 0.0,
        },
        "punctuation": {
            "counts": dict(punctuation.most_common()),
            "marks_per_message": round(sum(punctuation.values()) / n, 3),
            "exclamation_share": round(
                punctuation.get("!", 0) / n, 3),
            "question_share": round(punctuation.get("?", 0) / n, 3),
        },
        "emoji": {
            "counts": dict(emoji.most_common()),
            "set": sorted(emoji),
            "messages_with_emoji_share": round(
                sum(1 for t in texts if common.has_emoji(t)) / n, 3),
            "per_message": round(sum(emoji.values()) / n, 3),
        },
        "laughter": {
            "counts": dict(laughter.most_common()),
            "forms": sorted(laughter),
            "messages_with_laughter_share": round(
                sum(1 for t in texts if LAUGHTER_RE.search(t)) / n, 3),
        },
        "elongation": {
            "elongated_words": elongated,
            "words_with_elongation_share": round(
                words_with_elongation / total_words, 3) if total_words else 0.0,
        },
        "abbreviations": {
            "counts": dict(abbreviations.most_common(20)),
        },
        "openers": dict(openers.most_common(10)),
        "closers": dict(closers.most_common(10)),
        "code_switch": {
            "english_tokens": english_tokens,
            "singlish_tokens": singlish_tokens,
            "sinhala_script_tokens": script_tokens,
            "english_share_of_latin": round(
                english_tokens / latin_total, 3) if latin_total else 0.0,
            "singlish_share_of_latin": round(
                singlish_tokens / latin_total, 3) if latin_total else 0.0,
            "sinhala_script_share": round(
                script_tokens / switchable, 3) if switchable else 0.0,
        },
        "preferred_variants": preferred,
        "short_replies": {
            "one_or_two_words_share": round(short_replies / n, 3),
            "single_word_share": round(one_liners / n, 3),
        },
    }


# --- the style card ---------------------------------------------------------

def _top(counter: Dict[str, Any], n: int = 3) -> List[str]:
    """The n most common keys of a counter, in order."""
    return [key for key, _ in
            sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def build_style_card(profile: Dict[str, Any],
                     subject_name: str = "the subject") -> str:
    """The style card: at most 120 words, for a system prompt."""
    parts: List[str] = []
    length = profile["length"]
    parts.append(
        "Texts like {name}: {med} characters and {words} words per message, "
        "usually one short line.".format(
            name=subject_name,
            med=length["characters"]["median"],
            words=length["words"]["median"]))

    casing = profile["casing"]
    if casing["all_lowercase_share"] >= 0.8:
        parts.append("Always types in lowercase; never uses capitals.")
    elif casing["all_lowercase_share"] >= 0.5:
        parts.append("Types mostly in lowercase.")
    else:
        parts.append("Uses normal capital letters.")

    bursts = profile["bursts"]
    if bursts["mean_size"] >= 2.2:
        parts.append("Sends runs of {n} messages at once instead of one long "
                     "message.".format(n=bursts["mean_size"]))
    elif bursts["mean_size"] >= 1.4:
        parts.append("Often sends two messages in a row.")

    delay = profile["reply_delay_seconds"]
    if delay["median"]:
        if delay["median"] < 120:
            parts.append("Answers quickly, usually within a minute or two.")
        elif delay["median"] < 3600:
            parts.append("Takes a few minutes to answer.")
        else:
            parts.append("Takes hours to answer.")

    punct = profile["punctuation"]
    marks = punct["counts"]
    if punct["exclamation_share"] >= 0.3:
        parts.append("Uses a lot of exclamation marks.")
    elif punct["question_share"] >= 0.3:
        parts.append("Asks a lot of questions.")
    if marks.get("...") or marks.get("…"):
        parts.append("Uses ellipses when the mood trails off.")

    emoji = profile["emoji"]
    emoji_top = [e for e, _ in sorted(emoji["counts"].items(), key=lambda kv: (-kv[1], kv[0]))]
    if emoji_top:
        parts.append("Uses these emoji: {}. ".format(
            " ".join(emoji_top[:6])))

    laughter = profile["laughter"]
    if laughter["forms"]:
        parts.append("Laughs like {}. ".format(
            ", ".join(laughter["forms"][:4])))

    elongation = profile["elongation"]
    if elongation["words_with_elongation_share"] >= 0.08:
        parts.append("Stretches words out ({} of the words). ".format(
            _share(elongation["words_with_elongation_share"])))
    elif elongation["words_with_elongation_share"] >= 0.02:
        parts.append("Sometimes stretches words out. ")

    switch = profile["code_switch"]
    if switch["english_share_of_latin"] >= 0.5:
        parts.append("Writes mostly in English.")
    elif switch["english_share_of_latin"] >= 0.25:
        parts.append("Mixes English and Singlish about evenly.")
    else:
        parts.append("Writes mostly in Singlish, with English words mixed in.")
    if switch["sinhala_script_share"] >= 0.15:
        parts.append("Also writes Sinhala script {} of the time.".format(
            _share(switch["sinhala_script_share"])))

    openers = profile["openers"]
    if openers:
        parts.append("Often starts a message with {}. ".format(
            ", ".join(_top(openers, 3))))
    closers = profile["closers"]
    if closers:
        parts.append("Often ends a message with {}. ".format(
            ", ".join(_top(closers, 3))))

    abbreviations = profile["abbreviations"]["counts"]
    if abbreviations:
        parts.append("Shortens words like {}. ".format(
            ", ".join(_top(abbreviations, 3))))

    preferred = profile["preferred_variants"]
    if preferred:
        examples = []
        for head, info in sorted(preferred.items()):
            if info["preferred"] != head:
                examples.append("{} (writes {})".format(
                    head, info["preferred"]))
            if len(examples) >= 3:
                break
        if examples:
            parts.append("Spells some words its own way: {}. ".format(
                "; ".join(examples)))

    card = " ".join(part.strip() for part in parts if part.strip())
    words = card.split()
    if len(words) > MAX_CARD_WORDS:
        card = " ".join(words[:MAX_CARD_WORDS]).rstrip(",;:") + "."
    return card


def _share(value: float) -> str:
    """A share as a readable fraction."""
    return "{:.0%}".format(value)


# --- the CLI ----------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="pipeline JSONL")
    ap.add_argument("--output", required=True, help="the profile JSON")
    ap.add_argument("--card", default=None,
                    help="where to write the style card text")
    ap.add_argument("--lexicon", default=None,
                    help="a lexicon JSON, for the preferred-variant counts")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    subjects, subject = common.subject_context(args)
    messages = common.read_messages(args.input)

    alias: Dict[str, str] = {}
    if args.lexicon:
        if not os.path.isfile(args.lexicon):
            common.die("lexicon file not found: {}".format(args.lexicon))
        data = common.read_json(args.lexicon)
        alias = data.get("alias") or {}

    profiles = {}
    for speaker in sorted({m.get("speaker", "other") for m in messages}):
        profiles[speaker] = profile_speaker(messages, speaker, alias)

    subject_name = common.display_name(subject)
    out = {
        "subject": args.subject,
        "subject_display_name": subject_name,
        "source": os.path.basename(args.input),
        "messages": len(messages),
        "profiles": profiles,
        "style_card": build_style_card(
            profiles.get("subject", profile_speaker(messages, "subject", alias)),
            subject_name),
    }
    common.write_json(args.output, out)

    if args.card:
        common.ensure_parent(args.card)
        with open(args.card, "w", encoding="utf-8") as f:
            f.write(out["style_card"] + "\n")
        print("style card ({} words) -> {}".format(
            len(out["style_card"].split()), args.card))

    print("Profiled {} speaker(s) over {} message(s) -> {}".format(
        len(profiles), len(messages), args.output))
    for speaker, profile in sorted(profiles.items()):
        print("  {:<8} {} message(s), median {} characters, {} emoji".format(
            speaker, profile["messages"],
            profile["length"]["characters"]["median"],
            ", ".join(profile["emoji"]["set"][:5]) or "none"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
