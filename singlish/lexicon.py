#!/usr/bin/env python3
"""The Singlish variant lexicon: rules + a PMI-mined alias table.

Section B measured that orthographic rules alone collapse only **1 of 9**
invented variant sets (``docs/research-results/B-singlish-nlp.md`` §2). The
missing piece is an alias table **learned from the corpus**: two spellings of
the same word co-occur in the same message, and the pair that co-occurs
strongly *relative to how often each spelling occurs on its own* is the same
word. That ratio is the pointwise mutual information.

    pmi(a, b) = log( C(a, b) * N / (df(a) * df(b)) )

``C(a, b)`` is the number of messages holding both spellings, ``df`` the
number of messages holding each one, ``N`` the number of messages.

A pair is proposed as an alias when **all** of these hold:

* the two spellings share an orthographic key **or** a vowel-dropped
  skeleton (the rules nominate the candidates; the corpus decides);
* their edit distance is at most 2;
* they co-occur in at least ``--min-cooccur`` messages (default 3);
* they co-occur **strongly relative to how often each one is used**:
  either the pointwise mutual information is at least ``--pmi``
  (default 2.0) **or** the containment is at least ``--containment``
  (default 0.6);
* neither spelling is on the **hard guard list**.

Why both measures. PMI alone cannot rescue a **frequent** word: "machan"
appears in 302 of the fixture's messages and "machang" in 12, so
``pmi = log(12 * N / (302 * 12))`` falls to 1.21 and the pair is rejected
even though every single "machang" sits next to a "machan". That is exactly
the word that most needs a variant entry. Containment
(``C(a,b) / min(df(a), df(b))``) fixes it: a spelling variant of a word
co-occurs with its base form in nearly every message where it appears,
because a speaker alternates between the two spellings inside one
utterance. PMI and containment are therefore complementary, and a pair has
to satisfy one of them.

The hard guard list is never merged, whatever the numbers say. It holds the
subjects' and correspondents' names (from ``subjects.json``), the English
lookalikes (``me``, ``man``, ``one``, ``no``, ``are``), the ambiguous Sinhala
homographs (``mata`` මත vs මාත, ``api`` අපි vs අපිය, ``da``, ``ne``, ``ki``)
and every word named in ``overrides.csv``.

``overrides.csv`` is the manual fix file. Two columns, ``variant,head``:
the head is the spelling that wins, and a head may itself be a variant of
another cluster. A row whose variant is on the guard list is refused.

Usage:
    python3 singlish/lexicon.py --subject owner \
        --input data/owner_filtered.jsonl --output data/owner_lexicon.json
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import normalize  # noqa: E402

_PIPELINE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
if _PIPELINE not in sys.path:
    sys.path.insert(0, _PIPELINE)

import common  # noqa: E402

DEFAULT_PMI = 2.0
DEFAULT_MIN_COOCCUR = 3
DEFAULT_MAX_EDIT_DISTANCE = 2
DEFAULT_CONTAINMENT = 0.6

# --- the hard guard list ----------------------------------------------------

# English lookalikes. Section B §5b: the digraph rules do alter English
# words, so English must be detected before canonicalisation.
ENGLISH_LOOKALIKES = set("""
me man one no are so we he she it in on at to be do my or an if of up us
i you dad bad bat cab sum map sir mad pal path sand day way may can will
was were been has had did does but for from not out all any now new old
""".split())

# Ambiguous Sinhala homographs. They share an orthographic key but mean
# different things, and Section B §5a says they must never be merged.
# Only the words Section B actually names are here: "mata" (මත "of" vs මාත
# "mother"), "api" (අපි "we" vs අපිය "our"), "da" (ද vs දා), "ne" (නේ vs නැ)
# and "ki" (කි vs කියන්න).
AMBIGUOUS_SINHALA = set("""
mata api da ne ki
""".split())

# Frequent Singlish function words and pronouns: each is its own word, and on a
# real corpus (2026-11-16) the miner tried to merge "eka" into "akka", "eya"
# into "aiya", "is/as/os/s" together. Never merged.
SINGLISH_FUNCTION_WORDS = set("""
eka ekak ekata eke ekai mama mage oya oyage eya eyage api ape ow na naha ne
neda nam dan den as is os s see sis ane kara kare giya wage
""".split())

# Words that are never merged with anything, whatever the corpus says.
GUARD_ALWAYS = ENGLISH_LOOKALIKES | AMBIGUOUS_SINHALA | SINGLISH_FUNCTION_WORDS


# --- edit distance ----------------------------------------------------------

def edit_distance(a: str, b: str, max_distance: Optional[int] = None) -> int:
    """The Levenshtein distance between two strings.

    ``max_distance`` cuts the work off: once every cell in a row is over the
    limit the answer is over the limit too, so the caller can stop early.
    """
    if a == b:
        return 0
    if abs(len(a) - len(b)) > (max_distance if max_distance is not None
                              else max(len(a), len(b))):
        return max_distance + 1 if max_distance is not None else max(len(a), len(b))
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i] + [0] * len(b)
        best = current[0]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1,
                             previous[j - 1] + cost)
            best = min(best, current[j])
        if max_distance is not None and best > max_distance:
            return max_distance + 1
        previous = current
    return previous[-1]


# --- guard list -------------------------------------------------------------

def names_from_subjects(subjects: Dict[str, Any]) -> Set[str]:
    """Every name of every subject and correspondent, lowercased."""
    names: Set[str] = set()
    for record in (subjects.get("subjects") or {}).values():
        for channel, values in (record.get("names") or {}).items():
            if isinstance(values, str):
                values = [values]
            for value in values or []:
                if value:
                    names.add(value.casefold())
                    # A phone number's digits are a name too.
                    names.add(re.sub(r"\D", "", value))
        for value in record.get("aliases") or []:
            if value:
                names.add(value.casefold())
    for table in (subjects.get("correspondent_names") or {}).values():
        for key, value in (table or {}).items():
            names.add(str(key).casefold())
            names.add(str(value).casefold())
    return {n for n in names if n and len(n) > 1}


def load_overrides(path: str) -> List[Tuple[str, str]]:
    """Read the manual override file (``variant,head``)."""
    rows: List[Tuple[str, str]] = []
    if not path or not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        for lineno, row in enumerate(reader, 1):
            if not row:
                continue
            if lineno == 1 and row[0].strip().lower() in ("variant", "from"):
                continue  # the header row
            if len(row) < 2:
                continue
            variant = row[0].strip().casefold()
            head = row[1].strip().casefold()
            if variant and head:
                rows.append((variant, head))
    return rows


# --- the miner --------------------------------------------------------------

class LexiconBuilder:
    """Builds the alias table from a corpus of messages."""

    def __init__(self, pmi_threshold: float = DEFAULT_PMI,
                 min_cooccur: int = DEFAULT_MIN_COOCCUR,
                 max_edit_distance: int = DEFAULT_MAX_EDIT_DISTANCE,
                 containment_threshold: float = DEFAULT_CONTAINMENT) -> None:
        self.pmi_threshold = pmi_threshold
        self.min_cooccur = min_cooccur
        self.max_edit_distance = max_edit_distance
        self.containment_threshold = containment_threshold
        self.guard: Set[str] = set(GUARD_ALWAYS)
        self.overrides: List[Tuple[str, str]] = []
        # document frequency of every token
        self.df: Counter = Counter()
        # number of messages each token pair co-occurs in
        self.cooccur: Dict[Tuple[str, str], int] = Counter()
        # how often each speaker wrote each token
        self.per_speaker: Dict[str, Counter] = defaultdict(Counter)
        # the tokens of each message, kept so the pairs can be counted
        self.messages: List[List[str]] = []

    # -- corpus ------------------------------------------------------------

    def add_message(self, speaker: str, text: str) -> None:
        """Add one message to the corpus."""
        tokens = [t.casefold() for t in normalize.tokenize(text)]
        tokens = [t for t in tokens if t and not common.has_sinhala(t)]
        if not tokens:
            return
        unique = sorted(set(tokens))
        self.messages.append(unique)
        for token in unique:
            self.df[token] += 1
            self.per_speaker[speaker][token] += 1
        for i, a in enumerate(unique):
            for b in unique[i + 1:]:
                self.cooccur[(a, b)] += 1

    # -- candidates --------------------------------------------------------

    def _candidate_pairs(self) -> List[Tuple[str, str]]:
        """The pairs the rules nominate, with their distance."""
        by_key: Dict[str, List[str]] = defaultdict(list)
        by_skeleton: Dict[str, List[str]] = defaultdict(list)
        for token in self.df:
            by_key[normalize.key_token(token)].append(token)
            by_skeleton[normalize.skeleton_token(token)].append(token)

        pairs: Dict[Tuple[str, str], int] = {}

        def add_group(group: Iterable[str]) -> None:
            members = sorted(set(group))
            for i, a in enumerate(members):
                for b in members[i + 1:]:
                    if a in self.guard or b in self.guard:
                        continue
                    distance = edit_distance(a, b, self.max_edit_distance)
                    if distance <= self.max_edit_distance:
                        key = (a, b)
                        if key not in pairs or distance < pairs[key]:
                            pairs[key] = distance

        for group in by_key.values():
            if len(group) > 1:
                add_group(group)
        for group in by_skeleton.values():
            if len(group) > 1:
                add_group(group)
        return sorted(pairs.items())

    # -- mining ------------------------------------------------------------

    def mine(self) -> Dict[str, Any]:
        """Mine the alias table from the corpus."""
        n_messages = len(self.messages)
        pairs: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []
        for (a, b), distance in self._candidate_pairs():
            co = self.cooccur.get((a, b), 0)
            if co < self.min_cooccur:
                rejected.append({"a": a, "b": b, "cooccur": co,
                                 "reason": "not enough co-occurrences"})
                continue
            df_a = self.df[a]
            df_b = self.df[b]
            if not df_a or not df_b:
                continue
            pmi = math.log(co * n_messages / float(df_a * df_b))
            containment = co / float(min(df_a, df_b))
            if pmi < self.pmi_threshold and containment < self.containment_threshold:
                rejected.append({
                    "a": a, "b": b, "cooccur": co, "pmi": round(pmi, 4),
                    "containment": round(containment, 4),
                    "reason": "neither the PMI nor the containment is high enough",
                })
                continue
            pairs.append({
                "a": a, "b": b, "cooccur": co, "df_a": df_a, "df_b": df_b,
                "pmi": round(pmi, 4),
                "containment": round(containment, 4),
                "edit_distance": distance,
            })
        pairs.sort(key=lambda p: (-p["pmi"], -p["cooccur"]))

        clusters = self._union_find(pairs)
        # The head of a cluster is the spelling that occurs most often.
        # Ties are broken towards the shortest spelling, because the
        # shortest is the one a speaker is most likely to have typed
        # deliberately ("mokada" over "mokadha", "oyata" over "oyta").
        alias: Dict[str, str] = {}
        for members in clusters.values():
            head = min(members, key=lambda m: (-self.df[m], len(m), m))
            for member in members:
                if member != head:
                    alias[member] = head

        # The manual overrides are applied last and win over everything.
        applied_overrides, refused_overrides = self._apply_overrides(alias)

        return {
            "pairs": pairs,
            "rejected_pairs": rejected,
            "alias": alias,
            "clusters": {self._cluster_id(m): sorted(m)
                         for m in clusters.values()},
            "applied_overrides": applied_overrides,
            "refused_overrides": refused_overrides,
            "n_messages": n_messages,
            "vocabulary": len(self.df),
        }

    @staticmethod
    def _cluster_id(members: Sequence[str]) -> str:
        return sorted(members)[0]

    def _union_find(self, pairs: Sequence[Dict[str, Any]]) -> Dict[str, List[str]]:
        """Group the accepted pairs into clusters."""
        parent: Dict[str, str] = {}

        def find(x: str) -> str:
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for pair in pairs:
            union(pair["a"], pair["b"])
        groups: Dict[str, List[str]] = defaultdict(list)
        for token in self.df:
            groups[find(token)].append(token)
        return {k: v for k, v in groups.items() if len(v) > 1}

    def _apply_overrides(self, alias: Dict[str, str]
                         ) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
        """Apply the manual overrides; refuse the ones on the guard list."""
        applied: List[Dict[str, str]] = []
        refused: List[Dict[str, str]] = []
        for variant, head in self.overrides:
            if variant in self.guard or head in self.guard:
                refused.append({"variant": variant, "head": head,
                                "reason": "on the hard guard list"})
                continue
            alias[variant] = head
            applied.append({"variant": variant, "head": head})
        return applied, refused

    # -- output ------------------------------------------------------------

    def variant_counts(self, alias: Dict[str, str]) -> Dict[str, Any]:
        """How often each speaker wrote each spelling of a word."""
        heads = set(alias.values())
        out: Dict[str, Any] = {}
        for speaker, counter in self.per_speaker.items():
            per_word: Dict[str, Dict[str, int]] = defaultdict(dict)
            for token, count in counter.items():
                head = alias.get(token)
                if head is None:
                    # Only the words that have a variant are interesting.
                    if token not in heads:
                        continue
                    head = token
                per_word[head][token] = count
            if per_word:
                out[speaker] = {word: dict(sorted(counts.items()))
                                for word, counts in sorted(per_word.items())}
        return out


def canonical_map(alias: Dict[str, str]) -> Dict[str, str]:
    """The full canonical map: every spelling, including the heads.

    ``alias`` only holds the non-identity entries (a variant points at its
    head). The canonical map also holds the heads, pointing at themselves,
    so a lookup never falls back to the orthographic key for a word that
    the alias table already knows.

    Chains are resolved: a head may itself be a variant of another cluster
    (``nange`` -> ``nangi`` where ``nangi`` is also a variant), so every
    spelling is followed to its final canonical form.
    """
    canonical = dict(alias)
    for head in alias.values():
        canonical.setdefault(head, head)
    resolved: Dict[str, str] = {}
    for word in canonical:
        seen = {word}
        current = canonical[word]
        while current in alias and current not in seen:
            seen.add(current)
            current = alias[current]
        resolved[word] = current
    return resolved


def build_lexicon(messages: Sequence[Dict[str, Any]],
                  guard: Set[str],
                  overrides: Sequence[Tuple[str, str]],
                  pmi_threshold: float = DEFAULT_PMI,
                  min_cooccur: int = DEFAULT_MIN_COOCCUR,
                  max_edit_distance: int = DEFAULT_MAX_EDIT_DISTANCE,
                  containment_threshold: float = DEFAULT_CONTAINMENT
                  ) -> Dict[str, Any]:
    """Build the whole lexicon from a list of pipeline messages."""
    builder = LexiconBuilder(pmi_threshold, min_cooccur, max_edit_distance,
                              containment_threshold)
    builder.guard = set(guard)
    builder.overrides = list(overrides)
    for message in messages:
        builder.add_message(message.get("speaker", "?"),
                            message.get("text") or "")
    result = builder.mine()
    result["guard"] = sorted(builder.guard)
    result["per_speaker_variants"] = builder.variant_counts(result["alias"])
    result["thresholds"] = {
        "pmi": pmi_threshold,
        "min_cooccur": min_cooccur,
        "max_edit_distance": max_edit_distance,
        "containment": containment_threshold,
    }
    return result


# --- the guard list ---------------------------------------------------------

def default_guard(subjects: Dict[str, Any]) -> Set[str]:
    """The hard guard list: the names, the lookalikes and the ambiguities."""
    guard = set(GUARD_ALWAYS)
    guard |= names_from_subjects(subjects)
    return guard


# --- the CLI ----------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="pipeline JSONL")
    ap.add_argument("--output", required=True, help="the lexicon JSON")
    ap.add_argument("--overrides", default=None,
                    help="the manual override CSV "
                         "(default: singlish/overrides.csv)")
    ap.add_argument("--pmi", type=float, default=DEFAULT_PMI,
                    help="the PMI threshold (default: {})".format(DEFAULT_PMI))
    ap.add_argument("--min-cooccur", type=int, default=DEFAULT_MIN_COOCCUR,
                    help="the minimum number of co-occurrences "
                         "(default: {})".format(DEFAULT_MIN_COOCCUR))
    ap.add_argument("--max-edit-distance", type=int,
                    default=DEFAULT_MAX_EDIT_DISTANCE,
                    help="the largest edit distance between two spellings "
                         "(default: {})".format(DEFAULT_MAX_EDIT_DISTANCE))
    ap.add_argument("--containment", type=float, default=DEFAULT_CONTAINMENT,
                    help="the containment threshold: the share of the rarer "
                         "spelling's messages that also hold the commoner one "
                         "(default: {})".format(DEFAULT_CONTAINMENT))
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))

    subjects, _ = common.subject_context(args)
    guard = default_guard(subjects)
    overrides_path = args.overrides or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "overrides.csv")
    overrides = load_overrides(overrides_path)

    messages = common.read_messages(args.input)
    result = build_lexicon(messages, guard, overrides, args.pmi,
                           args.min_cooccur, args.max_edit_distance,
                           args.containment)
    result["source"] = os.path.basename(args.input)
    result["overrides_file"] = os.path.basename(overrides_path)
    common.write_json(args.output, result)

    print("{} message(s), {} distinct word(s)".format(
        result["n_messages"], result["vocabulary"]))
    print("{} alias pair(s) accepted (pmi >= {} OR containment >= {}, "
          "co-occurrence >= {}, edit distance <= {})".format(
              len(result["pairs"]), args.pmi, args.containment,
              args.min_cooccur, args.max_edit_distance))
    print("{} word(s) mapped to a canonical form".format(
        len(result["alias"])))
    if result["refused_overrides"]:
        print("{} override(s) refused because of the guard list: {}".format(
            len(result["refused_overrides"]),
            ", ".join("{}->{}".format(o["variant"], o["head"])
                      for o in result["refused_overrides"])))
    print("-> {}".format(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
