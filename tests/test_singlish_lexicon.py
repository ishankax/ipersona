"""Tests for the Singlish variant lexicon (rules + PMI-mined aliases).

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
SINGLISH = os.path.join(IPERSONA, "singlish")
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, SINGLISH)
sys.path.insert(0, os.path.join(IPERSONA, "pipeline"))

import common  # noqa: E402
import lexicon  # noqa: E402
import normalize  # noqa: E402
import variant_experiment  # noqa: E402

VARIANT_SETS = variant_experiment.VARIANT_SETS


def build_corpus():
    return variant_experiment.build_corpus()


class TestEditDistance(unittest.TestCase):
    def test_identical_words(self):
        self.assertEqual(lexicon.edit_distance("mata", "mata"), 0)

    def test_one_substitution(self):
        self.assertEqual(lexicon.edit_distance("kawada", "kewada"), 1)

    def test_one_insertion(self):
        self.assertEqual(lexicon.edit_distance("kawda", "kawada"), 1)

    def test_one_deletion(self):
        self.assertEqual(lexicon.edit_distance("kawada", "kawda"), 1)

    def test_the_cutoff_reports_over_the_limit(self):
        self.assertGreater(lexicon.edit_distance("kawada", "kwd", 2), 2)


class TestGuardList(unittest.TestCase):
    def setUp(self):
        self.subjects = common.load_subjects(
            os.path.join(IPERSONA, "pipeline", "subjects.json"))

    def test_the_names_of_the_subjects_are_guarded(self):
        guard = lexicon.default_guard(self.subjects)
        for name in ("nuwan perera", "kamani silva", "rohan fernando",
                     "chamara dissanayake", "nuwan", "kamani"):
            self.assertIn(name, guard)

    def test_the_english_lookalikes_are_guarded(self):
        guard = lexicon.default_guard(self.subjects)
        for word in ("me", "man", "one", "no", "are"):
            self.assertIn(word, guard)

    def test_the_ambiguous_sinhala_words_are_guarded(self):
        guard = lexicon.default_guard(self.subjects)
        for word in ("mata", "api", "da", "ne", "ki"):
            self.assertIn(word, guard)

    def test_a_guarded_word_is_never_merged(self):
        messages = [
            {"speaker": "subject", "text": "mata mata mata mata mata"},
            {"speaker": "subject", "text": "mata mata mata mata mata"},
            {"speaker": "subject", "text": "mata mata mata mata mata"},
        ]
        guard = {"mata"}
        result = lexicon.build_lexicon(messages, guard, [])
        self.assertNotIn("mata", result["alias"])

    def test_a_guarded_word_is_never_merged_even_with_a_strong_signal(self):
        # "me" and "men" co-occur in every message; the guard still wins.
        messages = [{"speaker": "subject", "text": "me men"} for _ in range(20)]
        result = lexicon.build_lexicon(messages, {"me"}, [])
        self.assertNotIn("me", result["alias"])
        self.assertNotIn("men", result["alias"])


class TestOverrides(unittest.TestCase):
    def test_the_override_file_parses(self):
        rows = lexicon.load_overrides(os.path.join(SINGLISH, "overrides.csv"))
        self.assertTrue(rows)
        for variant, head in rows:
            self.assertTrue(variant)
            self.assertTrue(head)

    def test_an_override_whose_variant_is_guarded_is_refused(self):
        messages = [{"speaker": "subject", "text": "mata me mata me"}] * 10
        result = lexicon.build_lexicon(messages, {"mata"},
                                       [("mata", "me")])
        self.assertTrue(result["refused_overrides"])
        self.assertEqual(result["refused_overrides"][0]["variant"], "mata")
        self.assertNotIn("mata", result["alias"])

    def test_an_override_is_applied_when_it_is_allowed(self):
        messages = [{"speaker": "subject", "text": "kawda kawada"}] * 10
        result = lexicon.build_lexicon(messages, set(), [("kawda", "kawada")])
        self.assertEqual(result["alias"].get("kawda"), "kawada")
        self.assertTrue(result["applied_overrides"])


class TestMining(unittest.TestCase):
    def setUp(self):
        self.messages = build_corpus()
        self.subjects = common.load_subjects(
            os.path.join(IPERSONA, "pipeline", "subjects.json"))

    def test_the_miner_finds_the_variant_pairs(self):
        guard = lexicon.default_guard(self.subjects)
        result = lexicon.build_lexicon(self.messages, guard, [])
        alias = result["alias"]
        self.assertEqual(alias.get("kewada"), "kawada")
        self.assertEqual(alias.get("kawda"), "kawada")
        self.assertEqual(alias.get("machang"), "machan")
        self.assertEqual(alias.get("mchn"), "machan")
        self.assertEqual(alias.get("oyaata"), "oyata")
        self.assertEqual(alias.get("mokadha"), "mokada")
        self.assertEqual(alias.get("nangee"), "nangi")
        self.assertEqual(alias.get("bunn"), "bn")

    def test_every_accepted_pair_says_why(self):
        guard = lexicon.default_guard(self.subjects)
        result = lexicon.build_lexicon(self.messages, guard, [])
        self.assertTrue(result["pairs"])
        for pair in result["pairs"]:
            self.assertGreaterEqual(pair["cooccur"], result["thresholds"]["min_cooccur"])
            self.assertLessEqual(pair["edit_distance"],
                                 result["thresholds"]["max_edit_distance"])
            self.assertTrue(pair["pmi"] >= result["thresholds"]["pmi"]
                            or pair["containment"]
                            >= result["thresholds"]["containment"])

    def test_the_mining_is_deterministic(self):
        guard = lexicon.default_guard(self.subjects)
        first = lexicon.build_lexicon(self.messages, guard, [])
        second = lexicon.build_lexicon(self.messages, guard, [])
        self.assertEqual(first["alias"], second["alias"])

    def test_the_per_speaker_variant_counts_are_recorded(self):
        guard = lexicon.default_guard(self.subjects)
        result = lexicon.build_lexicon(self.messages, guard, [])
        counts = result["per_speaker_variants"]
        self.assertIn("subject", counts)
        self.assertIn("other", counts)
        # "kawada" is written by both speakers in the fixture.
        self.assertIn("kawada", counts["subject"])
        self.assertIn("kawada", counts["other"])

    def test_the_canonical_map_resolves_the_heads_to_themselves(self):
        guard = lexicon.default_guard(self.subjects)
        result = lexicon.build_lexicon(self.messages, guard, [])
        canonical = lexicon.canonical_map(result["alias"])
        self.assertEqual(canonical["kawada"], "kawada")
        self.assertEqual(canonical["kewada"], "kawada")


class TestVariantSetCollapse(unittest.TestCase):
    """The measurement the task asks for: rules alone vs rules + aliases."""

    def setUp(self):
        self.messages = build_corpus()
        self.subjects = common.load_subjects(
            os.path.join(IPERSONA, "pipeline", "subjects.json"))
        self.outcome = variant_experiment.run(self.messages, self.subjects)

    def test_the_rules_alone_collapse_fewer_sets_than_the_aliases(self):
        self.assertLess(self.outcome["rules_collapsed"],
                        self.outcome["mined_collapsed"])

    def test_the_learned_aliases_collapse_most_of_the_sets(self):
        self.assertGreaterEqual(self.outcome["mined_collapsed"], 6)

    def test_the_overrides_collapse_every_set(self):
        self.assertEqual(self.outcome["final_collapsed"],
                         self.outcome["n_sets"])

    def test_every_set_is_reported(self):
        self.assertEqual(len(self.outcome["rows"]), 9)

    def test_the_results_file_exists_and_states_the_numbers(self):
        path = os.path.join(IPERSONA, "docs", "research-results",
                            "B2-singlish-lexicon-results.md")
        self.assertTrue(os.path.isfile(path))
        text = open(path, encoding="utf-8").read()
        self.assertIn("rules alone", text)
        self.assertIn("rules + learned aliases", text)
        self.assertIn("of 9", text)


class TestCommandLine(unittest.TestCase):
    def test_the_script_writes_a_lexicon(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = os.path.join(tmp, "corpus.jsonl")
            out = os.path.join(tmp, "lexicon.json")
            common.write_messages(build_corpus(), corpus)
            result = subprocess.run(
                [sys.executable, os.path.join(SINGLISH, "lexicon.py"),
                 "--subject", "owner", "--input", corpus, "--output", out],
                capture_output=True, text=True, cwd=IPERSONA)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.load(open(out, encoding="utf-8"))
            self.assertIn("alias", data)
            self.assertIn("guard", data)
            self.assertIn("per_speaker_variants", data)
            self.assertTrue(data["alias"])


if __name__ == "__main__":
    unittest.main()
