"""Tests for the word-level language tagger.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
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
import langid  # noqa: E402

LABELS_FILE = os.path.join(FIXTURES, "langid_labels.tsv")


class TestLabelClasses(unittest.TestCase):
    def setUp(self):
        self.tagger = langid.LangID()

    def test_sinhala_script(self):
        for tok in ("මම", "එන්න", "කොහොමද"):
            self.assertEqual(self.tagger.classify(tok), "si-script")

    def test_emoji(self):
        for tok in ("😀", "👍", "🙏"):
            self.assertEqual(self.tagger.classify(tok), "emoji")

    def test_numbers(self):
        for tok in ("0771234567", "3.5", "42", "100", "2026"):
            self.assertEqual(self.tagger.classify(tok), "num")

    def test_number_words_are_numbers_not_english(self):
        # "one" is Sinhala ("එක") in this corpus, so it is not a number
        # word here; but "seven" is not a Sinhala homograph.
        self.assertEqual(self.tagger.classify("seven"), "num")

    def test_other(self):
        for tok in ("hello_world", "@nuwan", "www.example.com", "A1B2C3"):
            self.assertEqual(self.tagger.classify(tok), "other")

    def test_english(self):
        for tok in ("the", "is", "you", "tomorrow", "party", "money"):
            self.assertEqual(self.tagger.classify(tok), "en")

    def test_singlish_latin(self):
        for tok in ("machan", "kohedha", "thorana", "balanawa", "ahanna"):
            self.assertEqual(self.tagger.classify(tok), "si-latin")

    def test_the_sinhala_frequent_list_beats_the_english_wordlist(self):
        # These are English words, but they are Sinhala words in this
        # corpus. Section B §5b names them explicitly.
        for tok in ("me", "man", "one", "no", "ne", "eka", "mama"):
            self.assertEqual(self.tagger.classify(tok), "si-latin")

    def test_every_label_is_one_of_the_six(self):
        rows = langid.read_labels(LABELS_FILE)
        for labels in [self.tagger.tag_sequence([t for t, _ in rows])]:
            for lab in labels:
                self.assertIn(lab, langid.LABELS)


class TestBigramContext(unittest.TestCase):
    def setUp(self):
        self.tagger = langid.LangID()

    def test_an_english_sentence_stays_english(self):
        labels = self.tagger.tag_sequence(["the", "party", "is", "tomorrow"])
        self.assertEqual(labels, ["en", "en", "en", "en"])

    def test_a_singlish_sentence_stays_singlish(self):
        labels = self.tagger.tag_sequence(
            ["machan", "kohedha", "mata", "kawa"])
        self.assertEqual(labels, ["si-latin"] * 4)

    def test_a_mixed_sentence_keeps_each_word_right(self):
        labels = self.tagger.tag_sequence(["machan", "party", "kohedha"])
        self.assertEqual(labels, ["si-latin", "en", "si-latin"])


class TestAccuracyOnTheFixture(unittest.TestCase):
    """The accuracy measured on the 200-token hand-labelled fixture."""

    def test_the_fixture_has_200_labelled_tokens(self):
        rows = langid.read_labels(LABELS_FILE)
        self.assertEqual(len(rows), 200)

    def test_the_fixture_covers_all_six_labels(self):
        rows = langid.read_labels(LABELS_FILE)
        seen = {label for _, label in rows}
        self.assertEqual(seen, set(langid.LABELS))

    def test_accuracy_is_at_least_90_percent(self):
        rows = langid.read_labels(LABELS_FILE)
        tagger = langid.LangID()
        accuracy, wrong = langid.evaluate(tagger, rows)
        self.assertGreaterEqual(
            accuracy, 0.90,
            "langid accuracy is {:.1%}; the failing tokens were: {}".format(
                accuracy, wrong))

    def test_the_failing_tokens_are_listed_when_the_accuracy_is_low(self):
        # The script must be honest: if it ever drops below the target it
        # has to name the tokens that failed.
        rows = langid.read_labels(LABELS_FILE)
        tagger = langid.LangID()
        accuracy, wrong = langid.evaluate(tagger, rows)
        if accuracy < 0.90:
            self.assertTrue(wrong, "a low accuracy must list the failures")

    def test_the_accuracy_is_measured_on_unseen_words_too(self):
        # The seed wordlists and the fixture share an author, so the overall
        # number is optimistic. The subset of tokens the tagger has never
        # seen is the honest one.
        rows = langid.read_labels(LABELS_FILE)
        tagger = langid.LangID()
        known = set(langid.ENGLISH_CORE) | set(langid.SINGLISH_CORE) \
            | set(langid.ENGLISH_FUNCTION)
        unseen = [(t, l) for t, l in rows if t.lower() not in known]
        self.assertGreater(len(unseen), 20)
        accuracy, wrong = langid.evaluate(tagger, unseen)
        self.assertGreaterEqual(
            accuracy, 0.90,
            "accuracy on unseen vocabulary is only {:.1%}; failures: {}".format(
                accuracy, wrong))


class TestNoFastText(unittest.TestCase):
    """Section B verified fastText has no `sin_Latn` label. It must not be used."""

    def test_the_module_does_not_import_fasttext(self):
        source = open(os.path.join(SINGLISH, "langid.py"),
                      encoding="utf-8").read()
        self.assertNotIn("import fasttext", source)
        self.assertNotIn("fasttext.load_model", source)

    def test_the_module_only_needs_the_standard_library(self):
        source = open(os.path.join(SINGLISH, "langid.py"),
                      encoding="utf-8").read()
        for banned in ("import numpy", "import sklearn", "import torch",
                       "import transformers"):
            self.assertNotIn(banned, source)


class TestCommandLine(unittest.TestCase):
    def test_the_script_prints_the_accuracy(self):
        result = subprocess.run(
            [sys.executable, os.path.join(SINGLISH, "langid.py"),
             "--labels", LABELS_FILE],
            capture_output=True, text=True, cwd=IPERSONA)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("langid accuracy", result.stdout)
        self.assertIn("200", result.stdout)

    def test_the_script_tags_a_jsonl_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.jsonl")
            dst = os.path.join(tmp, "out.jsonl")
            with open(src, "w", encoding="utf-8") as f:
                f.write('{"ts":1,"channel":"whatsapp","correspondent":"X",'
                        '"speaker":"subject","text":"machan kohedha",'
                        '"media_ref":""}\n')
            result = subprocess.run(
                [sys.executable, os.path.join(SINGLISH, "langid.py"),
                 "--subject", "owner", "--input", src, "--output", dst],
                capture_output=True, text=True, cwd=IPERSONA)
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = common.read_messages(dst)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["langid"], ["si-latin", "si-latin"])
            self.assertEqual(rows[0]["text"], "machan kohedha")


if __name__ == "__main__":
    unittest.main()
