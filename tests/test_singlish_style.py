"""Tests for the style profile and the --style-card hook in build_windows.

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
PIPELINE = os.path.join(IPERSONA, "pipeline")
sys.path.insert(0, SINGLISH)
sys.path.insert(0, PIPELINE)

import common  # noqa: E402
import build_windows  # noqa: E402
import style_profile  # noqa: E402


def msg(ts, speaker, text, correspondent="Kamani Silva"):
    return {
        "ts": ts, "channel": "whatsapp", "correspondent": correspondent,
        "speaker": speaker, "text": text, "media_ref": "",
        "chat_id": "chat1", "is_group": False,
    }


class TestStyleProfile(unittest.TestCase):
    def setUp(self):
        self.messages = [
            msg(1000, "subject", "machan kohedha?"),
            msg(1060, "subject", "ok"),
            msg(1120, "subject", "aaaahhhhh 🤩"),
            msg(5000, "other", "machan?"),
            msg(5060, "subject", "hahaha 😂"),
            msg(6940, "other", "?"),
            msg(7000, "subject", "party tonight?"),
        ]
        self.profile = style_profile.profile_speaker(self.messages, "subject")

    def test_the_message_count(self):
        self.assertEqual(self.profile["messages"], 5)

    def test_the_length_distribution(self):
        self.assertEqual(self.profile["length"]["words"]["count"], 5)
        self.assertEqual(self.profile["length"]["characters"]["count"], 5)

    def test_the_burst_size_is_measured(self):
        # The first three messages are 60 seconds apart: one burst of three,
        # then two single messages (5060 and 7000 are 1,940 s apart).
        self.assertEqual(self.profile["bursts"]["bursts"], 3)
        self.assertEqual(self.profile["bursts"]["largest"], 3)

    def test_the_reply_delay_is_measured(self):
        delays = self.profile["reply_delay_seconds"]
        self.assertEqual(delays["count"], 2)
        self.assertEqual(delays["median"], 60.0)

    def test_the_casing_is_measured(self):
        self.assertEqual(self.profile["casing"]["all_lowercase_share"], 1.0)

    def test_the_emoji_are_collected(self):
        self.assertEqual(sorted(self.profile["emoji"]["set"]),
                         sorted(["\U0001f929", "\U0001f602"]))

    def test_the_emoji_rate_is_measured(self):
        self.assertEqual(self.profile["emoji"]["messages_with_emoji_share"], 0.4)

    def test_the_laughter_forms_are_collected(self):
        self.assertIn("hahaha", self.profile["laughter"]["counts"])

    def test_the_elongation_rate_is_measured(self):
        self.assertGreater(self.profile["elongation"]["words_with_elongation_share"],
                           0.0)

    def test_the_openers_and_closers_are_collected(self):
        self.assertIn("machan", self.profile["openers"])

    def test_the_code_switch_rate_is_measured(self):
        switch = self.profile["code_switch"]
        self.assertGreater(switch["english_tokens"], 0)
        self.assertGreater(switch["singlish_tokens"], 0)
        self.assertAlmostEqual(
            switch["english_share_of_latin"]
            + switch["singlish_share_of_latin"], 1.0, places=2)

    def test_the_preferred_variants_need_a_lexicon(self):
        alias = {"kewada": "kawada"}
        profile = style_profile.profile_speaker(
            [msg(1, "subject", "kewada"), msg(2, "subject", "kawada"),
             msg(3, "subject", "kawada")], "subject", alias)
        self.assertIn("kawada", profile["preferred_variants"])
        self.assertEqual(profile["preferred_variants"]["kawada"]["preferred"],
                         "kawada")
        self.assertEqual(
            profile["preferred_variants"]["kawada"]["counts"]["kewada"], 1)


class TestStyleCard(unittest.TestCase):
    def setUp(self):
        self.messages = [
            msg(1000, "subject", "machan kohedha?"),
            msg(1060, "subject", "ok"),
            msg(5000, "other", "machan?"),
            msg(5060, "subject", "hahaha 😂"),
        ]
        self.profile = style_profile.profile_speaker(self.messages, "subject")
        self.card = style_profile.build_style_card(self.profile, "Nuwan Perera")

    def test_the_card_is_at_most_120_words(self):
        self.assertLessEqual(len(self.card.split()), 120)

    def test_the_card_names_the_subject(self):
        self.assertIn("Nuwan Perera", self.card)

    def test_the_card_is_not_empty(self):
        self.assertTrue(self.card.strip())

    def test_a_long_profile_still_produces_a_short_card(self):
        # A very chatty profile must still be cut to 120 words.
        many = [msg(1000 + i * 100, "subject",
                    "this is a much longer message with lots of words in it "
                    "and some emoji 🤩 and laughter hahaha") for i in range(50)]
        profile = style_profile.profile_speaker(many, "subject")
        card = style_profile.build_style_card(profile, "Nuwan Perera")
        self.assertLessEqual(len(card.split()), 120)


class TestStyleCardHook(unittest.TestCase):
    def test_the_system_card_is_unchanged_without_a_style_card(self):
        card = build_windows.system_card("Nuwan", "Kamani Silva", "partner",
                                         "whatsapp")
        self.assertIn("You are Nuwan", card)
        self.assertNotIn("Texts like", card)

    def test_the_style_card_is_appended_to_the_system_card(self):
        card = build_windows.system_card("Nuwan", "Kamani Silva", "partner",
                                         "whatsapp",
                                         "Texts like Nuwan: very short lines.")
        self.assertIn("You are Nuwan", card)
        self.assertIn("Texts like Nuwan: very short lines.", card)

    def test_the_window_carries_the_style_card(self):
        turns = build_windows.merge_bursts([
            msg(1000 + i * 60, "subject" if i % 2 else "other", "hi")
            for i in range(14)], 90)
        window = build_windows.build_window(turns, "Nuwan", "partner",
                                            "STYLE CARD HERE")
        self.assertIn("STYLE CARD HERE", window["messages"][0]["content"])
        self.assertIn("STYLE CARD HERE", window["prompt"])

    def test_the_command_line_takes_a_style_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = os.path.join(tmp, "in.jsonl")
            card = os.path.join(tmp, "card.txt")
            outdir = os.path.join(tmp, "out")
            common.write_messages([
                msg(1000 + i * 60, "subject" if i % 2 else "other",
                    "machan kohedha") for i in range(40)], corpus)
            with open(card, "w", encoding="utf-8") as f:
                f.write("MY STYLE CARD MARKER\n")
            result = subprocess.run(
                [sys.executable, os.path.join(PIPELINE, "build_windows.py"),
                 "--subject", "owner", "--consent-confirmed",
                 "--input", corpus, "--outdir", outdir, "--style-card", card,
                 "--holdout-days", "0"],
                capture_output=True, text=True, cwd=IPERSONA)
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = common.read_messages(os.path.join(outdir, "train.jsonl"))
            self.assertTrue(rows)
            for row in rows:
                self.assertIn("MY STYLE CARD MARKER",
                              row["messages"][0]["content"])

    def test_a_missing_style_card_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = os.path.join(tmp, "in.jsonl")
            common.write_messages([msg(1, "subject", "hi")], corpus)
            result = subprocess.run(
                [sys.executable, os.path.join(PIPELINE, "build_windows.py"),
                 "--subject", "owner", "--consent-confirmed",
                 "--input", corpus, "--outdir", os.path.join(tmp, "out"),
                 "--style-card", os.path.join(tmp, "nope.txt")],
                capture_output=True, text=True, cwd=IPERSONA)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("style card file not found", result.stderr)


class TestStyleProfileCommandLine(unittest.TestCase):
    def test_the_script_writes_a_profile_and_a_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = os.path.join(tmp, "in.jsonl")
            profile = os.path.join(tmp, "profile.json")
            card = os.path.join(tmp, "card.txt")
            common.write_messages([
                msg(1000 + i * 60, "subject" if i % 2 else "other",
                    "machan kohedha 😂") for i in range(40)], corpus)
            result = subprocess.run(
                [sys.executable, os.path.join(SINGLISH, "style_profile.py"),
                 "--subject", "owner", "--input", corpus,
                 "--output", profile, "--card", card],
                capture_output=True, text=True, cwd=IPERSONA)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.load(open(profile, encoding="utf-8"))
            self.assertIn("profiles", data)
            self.assertIn("subject", data["profiles"])
            self.assertIn("style_card", data)
            self.assertLessEqual(len(data["style_card"].split()), 120)
            self.assertTrue(os.path.isfile(card))
            card_text = open(card, encoding="utf-8").read().strip()
            self.assertEqual(card_text, data["style_card"])


if __name__ == "__main__":
    unittest.main()
