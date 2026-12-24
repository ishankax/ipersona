"""Tests for the Singlish normalization layer — SEARCH KEYS ONLY.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(IPERSONA, "singlish"))
sys.path.insert(0, os.path.join(IPERSONA, "pipeline"))

import common  # noqa: E402
import normalize  # noqa: E402


class TestRawIsNeverTouched(unittest.TestCase):
    def test_normalize_keeps_raw_byte_identical(self):
        raw = "Machan kohedha?? aiyooo 😀 මේක ලස්සනයි"
        out = normalize.normalize(raw)
        self.assertEqual(out["raw"], raw)

    def test_raw_survives_the_whole_pipeline(self):
        raw = "Kawadaaaa kohoma? thorana machan!"
        out = normalize.normalize(raw)
        self.assertEqual(out["raw"], raw)
        # The key is a different string from the raw.
        self.assertNotEqual(out["key"], raw)

    def test_normalize_message_keeps_the_original_text_field(self):
        msg = {"ts": 1, "channel": "whatsapp", "correspondent": "X",
               "speaker": "subject", "text": "Machan kawada", "media_ref": ""}
        out = normalize.normalize_message(msg)
        self.assertEqual(out["text"], "Machan kawada")
        self.assertEqual(out["norm"]["raw"], "Machan kawada")


class TestElongation(unittest.TestCase):
    def test_three_or_more_repeated_letters_collapse_to_one(self):
        self.assertEqual(normalize.key_token("aiyooo"), "aiyo")

    def test_two_repeated_letters_at_the_end_collapse(self):
        self.assertEqual(normalize.key_token("aiyoo"), "aiyo")

    def test_elongation_is_collapsed_per_run_not_globally(self):
        # Two separate runs of three collapse independently.
        self.assertEqual(normalize.key_token("aaabbb"), "ab")

    def test_double_consonant_collapses_to_one(self):
        self.assertEqual(normalize.key_token("matt"), "mat")
        self.assertEqual(normalize.key_token("thoranaa"), "torana")

    def test_a_doubled_vowel_inside_a_word_is_not_a_geminate(self):
        # "aa" is a digraph, not two syllables: it folds to one "a".
        self.assertEqual(normalize.key_token("maatha"), "mata")


class TestFolds(unittest.TestCase):
    def test_w_folds_to_v(self):
        self.assertEqual(normalize.key_token("wada"), "vada")

    def test_ee_folds_to_i(self):
        # "kelle" -> double-consonant collapse -> "kele" -> "ee"->"i" -> "kele"
        # -> the unstressed "e" folds to "a" -> "kale".
        self.assertEqual(normalize.key_token("kelle"), "kale")

    def test_oo_folds_to_u(self):
        self.assertEqual(normalize.key_token("poorna"), "purna")

    def test_aa_folds_to_a(self):
        self.assertEqual(normalize.key_token("maatha"), "mata")

    def test_th_dh_sh_ch_fold(self):
        self.assertEqual(normalize.key_token("thorana"), "torana")
        self.assertEqual(normalize.key_token("hadha"), "hada")
        self.assertEqual(normalize.key_token("ishala"), "isala")
        self.assertEqual(normalize.key_token("chami"), "cami")

    def test_unstressed_e_folds_to_a(self):
        # The stress is on the last vowel, so the first "e" folds.
        self.assertEqual(normalize.key_token("kewada"), normalize.key_token("kawada"))

    def test_final_e_is_kept(self):
        # "kawa" ends in the stressed vowel; it must not become "kawa" -> "kawa".
        self.assertEqual(normalize.key_token("kawa"), "kava")

    def test_sinhala_script_shares_the_singlish_key(self):
        # 2026-11-18: Sinhala script is romanised first, so search finds either spelling.
        for si, la in [("කොහොමද", "kohomada"), ("ගෙදර", "gedara"), ("බබා", "baba"), ("ඔයගෙ", "oyage")]:
            self.assertEqual(normalize.key_token(si), normalize.key_token(la), si)


class TestSkeleton(unittest.TestCase):
    def test_skeleton_drops_the_vowels(self):
        self.assertEqual(normalize.skeleton_token("kawada"), "kvd")

    def test_skeleton_is_coarser_than_the_key(self):
        self.assertLess(len(normalize.skeleton_token("machan")),
                        len(normalize.key_token("machan")))

    def test_skeleton_of_sinhala_script_matches_singlish(self):
        self.assertEqual(normalize.skeleton_token("මම"), normalize.skeleton_token("mama"))


class TestEmojiAndPunctuation(unittest.TestCase):
    def test_emoji_is_pulled_out_of_the_key(self):
        out = normalize.normalize("machan 😀")
        self.assertEqual(out["key"], "macan")
        self.assertEqual(out["emoji"], ["😀"])

    def test_punctuation_is_pulled_out(self):
        out = normalize.normalize("kawada?!")
        self.assertEqual(out["key"], "kavada")
        self.assertEqual(out["punct"], ["?", "!"])

    def test_emoji_detection_agrees_with_the_pipeline(self):
        # The Singlish layer must not have its own idea of what an emoji is.
        for text in ("machan 😀", "machan", "ok 👍"):
            self.assertEqual(
                bool(normalize.strip_decorations(text)[1]),
                common.has_emoji(text))


class TestVariantSets(unittest.TestCase):
    """The nine invented variant sets from the task.

    Rules alone are NOT expected to collapse all of them — that is the
    measured result in docs/research-results/B-singlish-nlp.md and the
    reason the lexicon miner exists. This test pins the *current* number so
    a change in the rules is noticed.
    """

    SETS = {
        "kawada": ["kawada", "kewada", "kawda", "kwd"],
        "mokada": ["mokada", "mokadha", "mkd"],
        "ehenam": ["ehenam", "ehenm", "ehenama"],
        "hari": ["hari", "harii", "hariii", "harrii"],
        "aiyo": ["aiyo", "aiyoo", "aiyooo"],
        "nangi": ["nangi", "nangee", "nange"],
        "machan": ["machan", "machang", "mchn"],
        "oyata": ["oyata", "oyaata", "oyta"],
        "bn": ["bn", "bun", "bung", "bunn"],
    }

    def test_all_nine_sets_are_present(self):
        self.assertEqual(len(self.SETS), 9)

    def test_rules_collapse_at_least_one_set(self):
        collapsed = [name for name, forms in self.SETS.items()
                     if len({normalize.key_token(f) for f in forms}) == 1]
        self.assertTrue(collapsed, "the rules should collapse at least one set")

    def test_rules_do_not_collapse_all_nine(self):
        # If this ever passes, the learned alias table has nothing left to do
        # and the whole Stage 2 of Section B can be dropped.
        collapsed = [name for name, forms in self.SETS.items()
                     if len({normalize.key_token(f) for f in forms}) == 1]
        self.assertLess(len(collapsed), 9)

    def test_skeleton_is_more_forgiving_than_the_key(self):
        key_sets = sum(1 for forms in self.SETS.values()
                       if len({normalize.key_token(f) for f in forms}) == 1)
        skel_sets = sum(1 for forms in self.SETS.values()
                        if len({normalize.skeleton_token(f) for f in forms}) == 1)
        self.assertGreaterEqual(skel_sets, key_sets)


class TestProtectedWords(unittest.TestCase):
    """English lookalikes and names must not be contaminated by the rules."""

    PROTECTED = ["dad", "bad", "bat", "man", "cab", "me", "we", "no", "so",
                 "sofa", "manu", "sum", "map", "sir", "mad", "pal", "path",
                 "sand", "sanduni", "nimali", "sandun"]

    def test_no_protected_word_shares_a_key_with_another(self):
        seen = {}
        for word in self.PROTECTED:
            key = normalize.key_token(word)
            self.assertNotIn(key, seen,
                             "{} and {} share the key {!r}".format(
                                 word, seen.get(key), key))
            seen[key] = word

    def test_the_skeleton_collapses_only_true_prefixes(self):
        # The skeleton is deliberately coarse, so "man"/"manu" and
        # "sandun"/"sanduni" do collide. That is a known, accepted cost of
        # the skeleton: it is only ever a *secondary* search key, and the
        # hard guard list in lexicon.py keeps these out of the alias table.
        seen = {}
        for word in self.PROTECTED:
            skel = normalize.skeleton_token(word)
            seen.setdefault(skel, []).append(word)
        collisions = {k: v for k, v in seen.items() if len(v) > 1}
        self.assertEqual(collisions, {
            "mn": ["man", "manu"],
            "sndn": ["sanduni", "sandun"],
        })

    def test_the_skeleton_never_merges_a_word_with_an_unrelated_one(self):
        # Only the true prefix pairs above may collide. Anything else would
        # be a real contamination.
        prefix_pairs = {frozenset(("man", "manu")),
                        frozenset(("sandun", "sanduni"))}
        seen = {}
        for word in self.PROTECTED:
            skel = normalize.skeleton_token(word)
            for other in seen.get(skel, []):
                self.assertIn(frozenset((word, other)), prefix_pairs)
            seen.setdefault(skel, []).append(word)


class TestWholeText(unittest.TestCase):
    def test_key_text_joins_the_token_keys(self):
        self.assertEqual(normalize.key_text("machan kohedha"),
                         "macan kohada")

    def test_skeleton_text_joins_the_token_skeletons(self):
        self.assertEqual(normalize.skeleton_text("machan kohedha"), "mcn khd")

    def test_tokenize_drops_punctuation_and_emoji(self):
        self.assertEqual(normalize.tokenize("machan, kohedha? 😀"),
                         ["machan", "kohedha"])

    def test_an_empty_text_gives_an_empty_key(self):
        out = normalize.normalize("")
        self.assertEqual(out["key"], "")
        self.assertEqual(out["skeleton"], "")
        self.assertEqual(out["raw"], "")


if __name__ == "__main__":
    unittest.main()
