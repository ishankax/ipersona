#!/usr/bin/env python3
"""Measure tokens/message for Sinhala script, Singlish (romanized Sinhala) and English
across candidate base-model tokenizers, for iPersona Section A.

Fetches ONLY tokenizer.json from the HuggingFace CDN. No model weights are downloaded.
No trust_remote_code. Uses the `tokenizers` Rust library (pip install tokenizers).

Usage:
    python3 measure_tok.py [--samples tok-samples.txt]

Results (2026-11-12, 30 messages per language) are recorded in A-base-models.md.

NOTE ON SPECIAL TOKENS: counts are computed with add_special_tokens=False so that the
comparison isolates the *content* vocabulary. Models with a BOS prepended (gemma, llama,
mistral) therefore show one fewer token per message here than a naive
`tokenizer.encode(text)` call would. Chat-template overhead is measured separately.
"""
import argparse
import os
import sys
import urllib.error
import urllib.request

from tokenizers import Tokenizer

CACHE = os.path.expanduser("~/scratch/tokcache")

# (label, repo). Only anonymously-downloadable repos; gated ones are listed in A-base-models.md.
REPOS = [
    ("gemma-3-4b-it", "unsloth/gemma-3-4b-it"),
    ("gemma-2-9b-it", "unsloth/gemma-2-9b-it"),
    ("Qwen3-8B", "Qwen/Qwen3-8B"),
    ("Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-7B-Instruct"),
    ("Llama-3.1-8B-Instruct", "NousResearch/Meta-Llama-3.1-8B-Instruct"),
    ("Llama-3.2-3B-Instruct", "unsloth/Llama-3.2-3B-Instruct"),
    ("Mistral-7B-v0.3", "mistralai/Mistral-7B-v0.3"),
    ("Mistral-7B-v0.1", "mistralai/Mistral-7B-v0.1"),
    ("Mistral-Nemo-Instruct-2407", "mistralai/Mistral-Nemo-Instruct-2407"),
    ("Mistral-Small-24B-Instruct-2501", "mistralai/Mistral-Small-24B-Instruct-2501"),
    ("Qwen2.5-Math-7B-Instruct", "Qwen/Qwen2.5-Math-7B-Instruct"),
    # --- second pass (2026-11-12): newer candidates ---
    ("gemma-4-E4B-it", "google/gemma-4-E4B-it"),
    ("gemma-4-E2B-it", "google/gemma-4-E2B-it"),
    ("gemma-4-12B-it", "google/gemma-4-12B-it"),
    ("gpt-oss-20b", "openai/gpt-oss-20b"),
    ("Ministral-3-8B-Instruct-2512", "mistralai/Ministral-3-8B-Instruct-2512"),
    ("Ministral-3-14B-Instruct-2512", "mistralai/Ministral-3-14B-Instruct-2512"),
    ("OLMo-2-7B-Instruct", "allenai/OLMo-2-1124-7B-Instruct"),
    ("Qwen3.5-9B", "Qwen/Qwen3.5-9B"),
    ("Qwen3.5-4B", "Qwen/Qwen3.5-4B"),
    ("Qwen3-14B", "Qwen/Qwen3-14B"),
    ("Qwen3-4B-Instruct-2507", "Qwen/Qwen3-4B-Instruct-2507"),
]

LANGS = ("sinhala", "singlish", "english")


def fetch(repo, filename):
    """Download a single file into the local cache; return its path."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, repo.replace("/", "__") + "__" + filename)
    if os.path.exists(path):
        return path
    url = "https://huggingface.co/{}/resolve/main/{}".format(repo, filename)
    req = urllib.request.Request(url, headers={"User-Agent": "ipersona-research/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP {} for {}".format(e.code, url))
    with open(path, "wb") as f:
        f.write(data)
    return path


def load_samples(path):
    buckets = {lang: [] for lang in LANGS}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            lang, _, text = line.partition("|")
            buckets[lang.strip()].append(text)
    return buckets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                      "tok-samples.txt"))
    args = ap.parse_args()

    buckets = load_samples(args.samples)
    for lang, msgs in buckets.items():
        print("samples[{}] = {}".format(lang, len(msgs)), file=sys.stderr)

    print("%-30s %8s %8s %8s | %7s %7s %7s | %7s" % (
        "tokenizer", "sinhala", "singlish", "english",
        "sin_cpt", "sing_cpt", "eng_cpt", "sin_x_eng"))
    print("-" * 100)
    for label, repo in REPOS:
        try:
            tok = Tokenizer.from_file(fetch(repo, "tokenizer.json"))
        except Exception as e:  # gated / missing repo
            print("SKIP {:<30} {}".format(label, e), file=sys.stderr)
            continue
        means, cpts = {}, {}
        for lang in LANGS:
            msgs = buckets[lang]
            total = sum(len(tok.encode(m, add_special_tokens=False).ids) for m in msgs)
            chars = sum(len(m) for m in msgs)
            means[lang] = total / len(msgs)
            cpts[lang] = chars / total
        print("%-30s %8.2f %8.2f %8.2f | %7.2f %7.2f %7.2f | %7.2f" % (
            label, means["sinhala"], means["singlish"], means["english"],
            cpts["sinhala"], cpts["singlish"], cpts["english"],
            means["sinhala"] / means["english"]))


if __name__ == "__main__":
    main()
