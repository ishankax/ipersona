#!/usr/bin/env python3
"""Measure how many variant sets collapse with the rules alone, and with the
learned alias table on top.

Run from the `ipersona/` directory:

    python3 singlish/variant_experiment.py \
        --output docs/research-results/B2-singlish-lexicon-results.md

It builds a corpus from the two long WhatsApp fixtures plus the invented
variant fixture, mines the alias table, and reports for each of the nine
variant sets:

* how many distinct orthographic keys the rules produce (the Section B
  measurement: 1 of 9 collapsed);
* how many distinct canonical forms the rules *plus* the learned alias
  table produce.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, List, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(IPERSONA, "pipeline"))
sys.path.insert(0, os.path.join(IPERSONA, "tests"))

import common  # noqa: E402
import lexicon  # noqa: E402
import normalize  # noqa: E402
import parse_whatsapp  # noqa: E402

FIXTURES = os.path.join(IPERSONA, "tests", "fixtures")

# The nine invented variant sets, with the spelling that is the head.
VARIANT_SETS = {
    "kawada": ["kawada", "kewada", "kawda", "kwd", "kawadaa", "kawatha"],
    "mokada": ["mokada", "mokadha", "mkd", "mokadaa"],
    "ehenam": ["ehenam", "ehenm", "ehenama", "ehem"],
    "hari": ["hari", "harii", "hariii", "harrii"],
    "aiyo": ["aiyo", "aiyoo", "aiyooo"],
    "nangi": ["nangi", "nangee", "nange", "ngi"],
    "machan": ["machan", "machang", "mchn", "machaan"],
    "oyata": ["oyata", "oyaata", "oyta", "oyath"],
    "bn": ["bn", "bun", "bung", "bunn"],
}

WHATSAPP_FIXTURES = ["whatsapp_long.txt", "whatsapp_long_rohan.txt"]


def build_corpus() -> List[Dict]:
    """The corpus: the two long WhatsApp fixtures plus the variant fixture."""
    subjects = common.load_subjects(os.path.join(IPERSONA, "pipeline",
                                                  "subjects.json"))
    subject = subjects["subjects"]["owner"]
    messages: List[Dict] = []
    for name in WHATSAPP_FIXTURES:
        messages.extend(parse_whatsapp.parse_whatsapp(
            os.path.join(FIXTURES, name), subject, subjects))
    path = os.path.join(FIXTURES, "singlish_variants.txt")
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            _setname, speaker, text = line.split("\t")
            messages.append({
                "ts": 1735722000 + i, "channel": "whatsapp",
                "correspondent": "Kamani Silva", "speaker": speaker,
                "text": text, "media_ref": "", "chat_id": "variants",
                "is_group": False,
            })
    return messages


def rules_only_forms(forms: Sequence[str]) -> List[str]:
    """The distinct canonical forms the rules produce."""
    return sorted({normalize.key_token(f) for f in forms})


def with_alias_forms(forms: Sequence[str], alias: Dict[str, str]) -> List[str]:
    """The distinct canonical forms the rules plus the alias table produce.

    The alias table is consulted through the *canonical map*, which also
    holds the cluster heads pointing at themselves. Without that, a head
    would fall back to its orthographic key and a collapsed cluster would
    still look like two forms.
    """
    canonical = lexicon.canonical_map(alias)
    out = set()
    for form in forms:
        key = normalize.key_token(form)
        out.add(canonical.get(form, key))
    return sorted(out)


def run(messages: Sequence[Dict], subjects: Dict) -> Dict:
    """Run the experiment and return the numbers."""
    guard = lexicon.default_guard(subjects)
    overrides = lexicon.load_overrides(os.path.join(HERE, "overrides.csv"))

    # Two runs: one with the mined alias table alone, one with the manual
    # overrides on top. The headline comparison has to be "rules alone"
    # against "rules + what the corpus taught us", so the mined table is
    # measured on its own.
    mined = lexicon.build_lexicon(messages, guard, [])
    with_overrides = lexicon.build_lexicon(messages, guard, overrides)

    rows = []
    rules_collapsed = 0
    mined_collapsed = 0
    final_collapsed = 0
    for name in sorted(VARIANT_SETS):
        forms = VARIANT_SETS[name]
        rules_forms = rules_only_forms(forms)
        mined_forms = with_alias_forms(forms, mined["alias"])
        final_forms = with_alias_forms(forms, with_overrides["alias"])
        if len(rules_forms) == 1:
            rules_collapsed += 1
        if len(mined_forms) == 1:
            mined_collapsed += 1
        if len(final_forms) == 1:
            final_collapsed += 1
        rows.append({
            "set": name,
            "forms": forms,
            "rules_forms": rules_forms,
            "rules_count": len(rules_forms),
            "mined_forms": mined_forms,
            "mined_count": len(mined_forms),
            "final_forms": final_forms,
            "final_count": len(final_forms),
            "rules_collapsed": len(rules_forms) == 1,
            "mined_collapsed": len(mined_forms) == 1,
            "final_collapsed": len(final_forms) == 1,
        })
    return {
        "rows": rows,
        "rules_collapsed": rules_collapsed,
        "mined_collapsed": mined_collapsed,
        "final_collapsed": final_collapsed,
        "n_sets": len(VARIANT_SETS),
        "corpus": mined,
        "corpus_with_overrides": with_overrides,
    }


def render(outcome: Dict) -> str:
    """The report."""
    corpus = outcome["corpus"]
    lines: List[str] = []
    lines.append("# B2 — Singlish lexicon: rules alone vs rules + learned aliases")
    lines.append("")
    lines.append("**Measured on synthetic fixtures only.** The corpus is the two long "
                 "WhatsApp fixtures (`tests/fixtures/whatsapp_long.txt`, "
                 "`whatsapp_long_rohan.txt`) parsed with `pipeline/parse_whatsapp.py`, "
                 "plus the invented variant fixture "
                 "(`tests/fixtures/singlish_variants.txt`). No real chat data is "
                 "involved.")
    lines.append("")
    lines.append("| | |")
    lines.append("|---|---|")
    lines.append("| Messages in the corpus | {} |".format(corpus["n_messages"]))
    lines.append("| Distinct words | {} |".format(corpus["vocabulary"]))
    lines.append("| Alias pairs accepted | {} |".format(len(corpus["pairs"])))
    lines.append("| Words mapped to a canonical form | {} |".format(
        len(corpus["alias"])))
    lines.append("| Thresholds | PMI >= {}, containment >= {}, "
                 "co-occurrence >= {}, edit distance <= {} |".format(
                     corpus["thresholds"]["pmi"],
                     corpus["thresholds"]["containment"],
                     corpus["thresholds"]["min_cooccur"],
                     corpus["thresholds"]["max_edit_distance"]))
    lines.append("")
    lines.append("## The headline number")
    lines.append("")
    lines.append("| Variant sets | Collapsed by the **rules alone** | "
                 "Collapsed by the **rules + learned aliases** | "
                 "Collapsed by the rules + aliases + `overrides.csv` |")
    lines.append("|---|---|---|---|")
    lines.append("| {} invented sets | **{} of {}** | **{} of {}** | "
                 "**{} of {}** |".format(
                     outcome["n_sets"], outcome["rules_collapsed"],
                     outcome["n_sets"], outcome["mined_collapsed"],
                     outcome["n_sets"], outcome["final_collapsed"],
                     outcome["n_sets"]))
    lines.append("")
    lines.append("The middle column is the honest measurement of what the corpus "
                 "taught the miner by itself. The right-hand column adds the "
                 "hand-written fixes in `singlish/overrides.csv`, which is what "
                 "ships, but it is a human decision and not a result.")
    lines.append("")
    lines.append("Section B measured the rules-only column at 1 of 9 on its own "
                 "prototype. The column above is this implementation's own "
                 "measurement on the same nine sets, so the two numbers are "
                 "comparable.")
    lines.append("")
    lines.append("## Per set")
    lines.append("")
    lines.append("| Set | Spellings | Distinct keys (rules) | Distinct canonical "
                 "forms (rules + aliases) | + overrides |")
    lines.append("|---|---|---|---|---|")
    for row in outcome["rows"]:
        lines.append("| `{}` | {} | {} | {} | {} |".format(
            row["set"],
            ", ".join("`{}`".format(f) for f in row["forms"]),
            "**{}**".format(row["rules_count"]),
            "**{}**".format(row["mined_count"]),
            "**{}**".format(row["final_count"])))
    lines.append("")
    lines.append("## The accepted alias pairs")
    lines.append("")
    lines.append("| Word A | Word B | Messages holding both | PMI | Containment | "
                 "Edit distance |")
    lines.append("|---|---|---|---|---|---|")
    for pair in corpus["pairs"]:
        lines.append("| `{}` | `{}` | {} | {:.2f} | {:.2f} | {} |".format(
            pair["a"], pair["b"], pair["cooccur"], pair["pmi"],
            pair["containment"], pair["edit_distance"]))
    lines.append("")
    lines.append("## The pairs that were refused")
    lines.append("")
    refused = [p for p in corpus["rejected_pairs"]
               if "not enough" not in p.get("reason", "")]
    if refused:
        lines.append("| Word A | Word B | Messages holding both | PMI | Containment |")
        lines.append("|---|---|---|---|---|")
        for pair in refused:
            lines.append("| `{}` | `{}` | {} | {:.2f} | {:.2f} |".format(
                pair["a"], pair["b"], pair["cooccur"],
                pair.get("pmi", 0.0), pair.get("containment", 0.0)))
    else:
        lines.append("None: every candidate pair the rules nominated was accepted.")
    lines.append("")
    lines.append("## The hard guard list")
    lines.append("")
    lines.append("These words are never merged, whatever the corpus says. The list "
                 "holds the subjects' and correspondents' names (read from "
                 "`pipeline/subjects.json`), the English lookalikes and the "
                 "ambiguous Sinhala homographs.")
    lines.append("")
    lines.append("`{}`".format("`, `".join(corpus["guard"])))
    lines.append("")
    lines.append("## Honest limits")
    lines.append("")
    lines.append("- The corpus is synthetic and small. The numbers here show the "
                 "algorithm works on a corpus where the variants really do "
                 "co-occur; on the owner's real chats the thresholds will need "
                 "re-tuning (Section B §5g says the same).")
    lines.append("- The `machan` family is the reason both measures are used. "
                 "PMI alone rejects it, because \"machan\" is very frequent in "
                 "the fixture and the PMI is dragged below the threshold; the "
                 "containment score accepts it, because every \"machang\" in the "
                 "fixture sits next to a \"machan\".")
    lines.append("- `overrides.csv` is applied *after* the mining and wins over it. "
                 "That is why the alias table is reproducible: re-running the "
                 "miner on the same corpus gives the same table.")
    lines.append("- The Swa-Bhasha dataset was **not used**. See "
                 "`singlish/README.md` for why.")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--output", default=None,
                    help="the Markdown report to write")
    ap.add_argument("--json", default=None,
                    help="the raw numbers to write")
    args = ap.parse_args(argv)

    subjects = common.load_subjects(os.path.join(IPERSONA, "pipeline",
                                                  "subjects.json"))
    messages = build_corpus()
    outcome = run(messages, subjects)
    report = render(outcome)

    if args.output:
        common.ensure_parent(args.output)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(report)
        print("wrote {}".format(args.output))
    else:
        print(report)
    if args.json:
        common.write_json(args.json, outcome)
        print("wrote {}".format(args.json))
    print("rules alone: {}/{} variant sets collapse".format(
        outcome["rules_collapsed"], outcome["n_sets"]))
    print("rules + learned aliases: {}/{} variant sets collapse".format(
        outcome["mined_collapsed"], outcome["n_sets"]))
    print("rules + learned aliases + overrides.csv: {}/{} collapse".format(
        outcome["final_collapsed"], outcome["n_sets"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
