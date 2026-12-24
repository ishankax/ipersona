#!/usr/bin/env python3
"""Measure tokens per message for the candidate base models.

This answers the one question the tokenizer choice depends on: how many
tokens does one message cost under Llama-3.1-8B, Qwen3-8B and Mistral-Nemo?

The sandbox measurement (`docs/research-results/measure_tok.py` and
`tok-samples.txt`, 2026-11-12) already showed that on **Latin-script
Singlish** all 22 candidate tokenizers cost about the same (9.7–12.9 tokens
per message), so the tokenizer only matters if the corpus contains **Sinhala
script**. Run this script on your own messages to confirm which case you are
in.

Safety: only `tokenizer.json` is downloaded, from the Hugging Face CDN.
`trust_remote_code` is never used and no model weights are fetched. The
`tokenizers` library reads a plain JSON vocabulary file, so nothing in the
download can execute code.

Two sample sources:

  --samples   the invented sandbox samples (`tok-samples.txt`), the default
  --messages  your own JSONL, bucketed into Sinhala / romanized / English

Usage:
    python3 tokenizer_cost.py --output ../data/tokenizer_cost.md
    python3 tokenizer_cost.py --messages ../data/owner_filtered.jsonl \
        --output ../data/tokenizer_cost.md
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.join(os.path.dirname(HERE), "docs", "research-results")
MEASURE_TOK = os.path.join(RESEARCH, "measure_tok.py")
TOK_SAMPLES = os.path.join(RESEARCH, "tok-samples.txt")

LANGS = ("sinhala", "singlish", "english")

# The three base models the plan compares.
DEFAULT_REPOS = [
    ("Llama-3.1-8B", "NousResearch/Meta-Llama-3.1-8B-Instruct"),
    ("Qwen3-8B", "Qwen/Qwen3-8B"),
    ("Mistral-Nemo-12B", "mistralai/Mistral-Nemo-Instruct-2407"),
]

# A small marker list for spotting romanized Singlish in your own messages.
# Phase 3 replaces this with the own char-n-gram language tagger
# (`docs/research-synthesis.md`).
SINGLISH_MARKERS = frozenset("""
machan machi kohedha kiyala thorana ahanna yanawa inne hari godak ona
nangi balan api mata oyata giya ena wenna innei hodada lamayi keles
superi machan eka ekak dekama ahanna kiyala thama kiyanna
""".split())


def load_measure_tok():
    """Import `docs/research-results/measure_tok.py` so we reuse its code.

    It holds the download helper and the sample loader already used for the
    2026-11-12 sandbox run — no reason to write a second copy.
    """
    if not os.path.isfile(MEASURE_TOK):
        raise SystemExit(
            "ERROR: {} is missing. tokenizer_cost.py reuses it for the "
            "download helper and the sample loader.".format(MEASURE_TOK))
    spec = importlib.util.spec_from_file_location("measure_tok", MEASURE_TOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bucket_own_messages(path: str, max_per_lang: int = 1000) -> Dict[str, List[str]]:
    """Bucket your own messages into Sinhala / romanized / English.

    Sinhala script is detected exactly (any Sinhala character). Latin text is
    split by a marker list of common romanized-Sinhala words; whatever is left
    is treated as English. This is a rough split on purpose — Phase 3
    replaces it with a proper tagger.
    """
    messages = common.read_messages(path)
    buckets: Dict[str, List[str]] = {lang: [] for lang in LANGS}
    for m in messages:
        text = (m.get("text") or "").strip()
        if not text:
            continue
        if common.has_sinhala(text):
            lang = "sinhala"
        else:
            words = set(
                "".join(ch if ch.isalpha() else " " for ch in text.lower()).split())
            lang = "singlish" if words & SINGLISH_MARKERS else "english"
        if len(buckets[lang]) < max_per_lang:
            buckets[lang].append(text)
    return buckets


def measure(tokenizers_mod, repo: str, buckets: Dict[str, List[str]],
            local_file: Optional[str] = None) -> Optional[Dict[str, float]]:
    """Tokens per message and characters per token, per language.

    ``local_file`` points at a ``tokenizer.json`` already on disk; when it is
    given, nothing is downloaded.
    """
    try:
        if local_file:
            path = local_file
        else:
            path = measure_tok_module.fetch(repo, "tokenizer.json")
        tok = tokenizers_mod.Tokenizer.from_file(path)
    except Exception as e:
        common.eprint("[tokenizer_cost] SKIP {}: {}".format(repo, e))
        return None

    means: Dict[str, float] = {}
    cpts: Dict[str, float] = {}
    for lang in LANGS:
        msgs = buckets.get(lang) or []
        if not msgs:
            means[lang] = 0.0
            cpts[lang] = 0.0
            continue
        total = sum(len(tok.encode(m, add_special_tokens=False).ids) for m in msgs)
        chars = sum(len(m) for m in msgs)
        means[lang] = total / len(msgs)
        cpts[lang] = chars / total if total else 0.0
    return {"means": means, "cpts": cpts, "counts": {k: len(v) for k, v in buckets.items()}}


def render(results: List[Tuple[str, str, Dict[str, float]]],
           buckets: Dict[str, List[str]], source_label: str) -> str:
    """The markdown table."""
    lines: List[str] = []
    add = lines.append
    add("# Tokenizer cost per message")
    add("")
    add("Sample source: **{}**.".format(source_label))
    add("")
    add("Tokens per message (the content only, no special tokens). "
        "Only `tokenizer.json` files are read — no model weights are "
        "downloaded and `trust_remote_code` is never used.")
    add("")

    add("## Tokens per message")
    add("")
    add("| Tokenizer | Sinhala script | Romanized (Singlish) | English | Sinhala vs English |")
    add("|---|---:|---:|---:|---:|")
    for label, repo, data in results:
        m = data["means"]
        ratio = (m["sinhala"] / m["english"]) if m["english"] else 0.0
        add("| {} | {:.1f} | {:.1f} | {:.1f} | {:.2f}x |".format(
            label, m["sinhala"], m["singlish"], m["english"], ratio))
    add("")

    add("## Characters per token")
    add("")
    add("Higher means the tokenizer packs this language more efficiently.")
    add("")
    add("| Tokenizer | Sinhala script | Romanized (Singlish) | English |")
    add("|---|---:|---:|---:|")
    for label, repo, data in results:
        c = data["cpts"]
        add("| {} | {:.2f} | {:.2f} | {:.2f} |".format(
            label, c["sinhala"], c["singlish"], c["english"]))
    add("")

    add("## Samples used")
    add("")
    add("| Bucket | Messages |")
    add("|---|---:|")
    for lang in LANGS:
        add("| {} | {} |".format(lang, len(buckets.get(lang) or [])))
    add("")

    add("## How to read this")
    add("")
    add("- On **Latin-script Singlish** the candidates are within about three "
        "tokens of each other, so the tokenizer choice barely matters.")
    add("- On **Sinhala script** the spread is large. A ratio near 1 means the "
        "tokenizer handles the script natively; a ratio above 3 means every "
        "Sinhala character is being split into byte pieces.")
    add("- The measured 2026-11-12 sandbox numbers for the same candidates "
        "are in `docs/research-results/tok-results-2026-11-12.txt`.")
    add("")
    return "\n".join(lines) + "\n"


# Set by main() before measure() runs; measure_tok.py's fetch() is reused.
measure_tok_module = None


def main(argv=None) -> int:
    global measure_tok_module

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--output", required=True, help="markdown report to write")
    ap.add_argument("--messages", default=None,
                    help="your own JSONL of messages (default: the sandbox samples)")
    ap.add_argument("--samples", default=TOK_SAMPLES,
                    help="sample file (default: docs/research-results/tok-samples.txt)")
    ap.add_argument("--max-per-language", type=int, default=1000,
                    help="messages per language to measure (default: 1000)")
    ap.add_argument("--repos", default=None,
                    help="comma-separated label=repo pairs to measure")
    ap.add_argument("--tokenizer", default=None, action="append",
                    help="measure a local tokenizer.json: LABEL=PATH (repeatable). "
                         "Nothing is downloaded for these.")
    args = ap.parse_args(argv)

    try:
        import tokenizers as tokenizers_mod
    except ImportError:
        common.die(
            "The 'tokenizers' package is required to count tokens.\n"
            "Install it with:  pip install tokenizers\n"
            "(It is listed in pipeline/requirements.txt. It downloads no model "
            "weights and never runs code from the hub.)")
        return 2

    measure_tok_module = load_measure_tok()

    repos = DEFAULT_REPOS
    if args.repos is not None:
        # An explicit empty value means "do not download anything".
        repos = []
        for pair in args.repos.split(","):
            pair = pair.strip()
            if not pair:
                continue
            label, _, repo = pair.partition("=")
            if not repo:
                label, repo = pair, pair
            repos.append((label.strip(), repo.strip()))

    local_tokenizers: List[Tuple[str, str]] = []
    for pair in args.tokenizer or []:
        label, _, path = pair.partition("=")
        if not path:
            common.die("--tokenizer needs LABEL=PATH, got {!r}".format(pair))
        if not os.path.isfile(os.path.expanduser(path)):
            common.die("tokenizer file not found: {}".format(path))
        local_tokenizers.append((label.strip(), os.path.expanduser(path)))

    if args.messages:
        buckets = bucket_own_messages(args.messages, args.max_per_language)
        source_label = "your own messages (`{}`)".format(os.path.basename(args.messages))
    else:
        buckets = measure_tok_module.load_samples(args.samples)
        source_label = "the sandbox samples (`{}`)".format(
            os.path.basename(args.samples))

    results = []
    for label, repo in repos:
        data = measure(tokenizers_mod, repo, buckets)
        if data is not None:
            results.append((label, repo, data))
    for label, path in local_tokenizers:
        data = measure(tokenizers_mod, label, buckets, local_file=path)
        if data is not None:
            results.append((label, path, data))

    if not results:
        common.die("No tokenizer could be measured (all downloads failed).")
        return 2

    report = render(results, buckets, source_label)
    common.ensure_parent(args.output)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)

    print("Measured {} tokenizers over {} samples".format(
        len(results), sum(len(v) for v in buckets.values())))
    for label, repo, data in results:
        m = data["means"]
        print("  {:<20} sinhala {:.1f} | singlish {:.1f} | english {:.1f}".format(
            label, m["sinhala"], m["singlish"], m["english"]))
    print("Report -> {}".format(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
