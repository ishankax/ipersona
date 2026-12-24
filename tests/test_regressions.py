"""Regression tests for the gaps found when auditing the first release.

Each test here covers a case the earlier test files missed:

1. A one-time code written *before* the word "code" ("482913 is your code").
2. A bank account written after "transfer to" / "from".
3. A street name with no house number ("Kandawala Road").
4. A correspondent that is a raw phone number -- it reaches the system prompt
   of every window, so it must never reach the training data.
5. An empty training split when the corpus is shorter than the holdout.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), "pipeline")
sys.path.insert(0, PIPELINE)

import common  # noqa: E402
import redact  # noqa: E402
import filter_people  # noqa: E402
import build_windows  # noqa: E402


class TestOtpWordOrder(unittest.TestCase):
    """A one-time code is caught whichever side of the word it sits on."""

    def redact(self, text):
        return redact.redact_text(text, ("high", "standard"), {})

    def test_code_before_the_keyword(self):
        out, reps = self.redact("482913 is your verification code")
        self.assertNotIn("482913", out)
        self.assertIn("<OTP_", out)
        self.assertEqual(reps[0]["category"], "OTP")

    def test_number_then_bare_otp(self):
        out, _ = self.redact("482913 is the OTP")
        self.assertNotIn("482913", out)

    def test_keyword_after_the_number_still_caught(self):
        out, _ = self.redact("use 482913 as your code")
        self.assertNotIn("482913", out)


class TestBankAccountAfterPreposition(unittest.TestCase):
    """An account number after "transfer to" is still an account number."""

    def test_transfer_to_account_number(self):
        out, reps = redact.redact_text("transfer to 01123456789",
                                       ("high", "standard"), {})
        self.assertNotIn("01123456789", out)
        self.assertIn("ACCOUNT", [r["category"] for r in reps])

    def test_transfer_amount_still_not_an_account(self):
        counter = {}
        out, reps = redact.redact_text("transfer 100000 to my account",
                                       ("high", "standard"), counter)
        self.assertNotIn("ACCOUNT", [r["category"] for r in reps])


class TestStreetNameWithoutHouseNumber(unittest.TestCase):
    """A street name on its own is a place, and places are redacted."""

    def test_street_name_redacted(self):
        out, _ = redact.redact_text("Kandawala Road, Negombo",
                                    ("high", "standard"), {})
        self.assertNotIn("Kandawala Road", out)
        self.assertIn("<ADDRESS_", out)

    def test_ordinary_sentences_mentioning_a_road_are_kept(self):
        counter = {}
        for text in ("We drove down the road",
                     "head to the street",
                     "walk to my place",
                     "the main road was closed"):
            out, reps = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text, "false positive on {!r}".format(text))


class TestCorrespondentIsRedacted(unittest.TestCase):
    """A correspondent that is a phone number must not reach the training set.

    The correspondent ends up in the system prompt of every window, so a raw
    number there would put a phone number into the training data.
    """

    def test_phone_correspondent_is_redacted(self):
        messages = [
            {"ts": 1, "channel": "sms", "correspondent": "0779988776",
             "speaker": "other", "text": "hi", "media_ref": ""},
        ]
        out, review = redact.redact_messages(messages, ("high", "standard"))
        self.assertNotIn("0779988776", out[0]["correspondent"])
        self.assertIn("<PHONE_", out[0]["correspondent"])
        self.assertEqual(out[0]["correspondent_raw"], "0779988776")
        self.assertEqual(len(review), 1)
        self.assertEqual(review[0]["field"], "correspondent")

    def test_named_correspondent_is_left_alone(self):
        messages = [
            {"ts": 1, "channel": "sms", "correspondent": "Kamani Silva",
             "speaker": "other", "text": "hi", "media_ref": ""},
        ]
        out, review = redact.redact_messages(messages, ("high", "standard"))
        self.assertEqual(out[0]["correspondent"], "Kamani Silva")
        self.assertEqual(review, [])

    def test_exclusion_still_matches_after_redaction(self):
        excluded = filter_people.read_exclude(
            os.path.join(PIPELINE, "exclude.txt"))
        messages = [
            {"ts": 1, "channel": "sms", "correspondent": "<PHONE_1>",
             "correspondent_raw": "0771112223", "speaker": "other",
             "text": "hi", "is_group": False},
        ]
        kept, counts = filter_people.filter_messages(messages, excluded)
        self.assertEqual(len(kept), 0)
        self.assertEqual(counts["excluded"], 1)

    def test_system_card_never_shows_a_phone_number(self):
        card = build_windows.system_card("Nuwan Perera", "0779988776",
                                         "unknown", "sms")
        self.assertNotIn("0779988776", card)

    def test_relation_is_found_through_the_redacted_name(self):
        subjects = common.load_subjects(os.path.join(PIPELINE, "subjects.json"))
        subject = common.get_subject(subjects, "owner")
        message = {"correspondent": "<PHONE_1>", "correspondent_raw": "0779988776"}
        self.assertEqual(build_windows.relation_for(subject, message), "bank")


class TestPassportAndAccountWordOrder(unittest.TestCase):
    """"ac no" and an explicitly named passport number are identifiers."""

    def test_ac_no_account_is_redacted(self):
        out, reps = redact.redact_text("bank ac no 01123456789",
                                       ("high", "standard"), {})
        self.assertNotIn("01123456789", out)
        self.assertIn("ACCOUNT", [r["category"] for r in reps])

    def test_passport_number_is_redacted(self):
        for text in ("my passport is 123456789",
                     "passport number N1234567",
                     "passport no 123456789"):
            out, _ = redact.redact_text(text, ("high", "standard"), {})
            self.assertIn("<PASSPORT_", out, text)

    def test_a_bare_number_is_not_a_passport(self):
        counter = {}
        for text in ("no 123456789012",
                     "license no 1234567890",
                     "room no 405"):
            out, _ = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text, "false positive on {!r}".format(text))

    def test_talking_about_a_passport_is_not_an_identifier(self):
        counter = {}
        for text in ("my passport is at the embassy",
                     "I need a passport photo"):
            out, _ = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text, "false positive on {!r}".format(text))

    def test_the_widened_account_words_do_not_over_match(self):
        counter = {}
        for text in ("a/c power cut today",
                     "a/c is fine",
                     "transfer the money tomorrow",
                     "balance the books",
                     "account for the difference",
                     "remit the money"):
            out, _ = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text, "false positive on {!r}".format(text))

    def test_every_account_word_form_is_caught(self):
        for text in ("a/c no 12345678", "ac no 12345678",
                     "acc no 12345678", "account number 12345678"):
            out, reps = redact.redact_text(text, ("high", "standard"), {})
            self.assertIn("ACCOUNT", [r["category"] for r in reps], text)


class TestSplitLeavesSomethingToTrainOn(unittest.TestCase):
    """A short corpus must not silently produce an empty training file."""

    def windows(self, n=30, base=None, step=30 * 86400):
        # Spread the windows over several months so they are not all inside
        # the 30-day holdout window.
        if base is None:
            base = int(time.time()) - 365 * 86400
        return [
            {"correspondent": "Kamani Silva", "start_ts": base + i * step,
             "end_ts": base + i * step + 60, "prompt": "p{}".format(i),
             "messages": [], "relation": "partner", "channel": "whatsapp",
             "chat_id": "c1", "n_turns": 12, "n_subject_turns": 6,
             "tokens": 100, "subject_messages": []}
            for i in range(n)
        ]

    def test_a_single_correspondent_is_not_held_out(self):
        splits = build_windows.split_dataset(self.windows(), "Nuwan",
                                             lambda c: "friend")
        self.assertEqual(len(splits["holdout_correspondent"]), 0)
        self.assertGreater(len(splits["train"]), 0)

    def test_two_correspondents_still_produce_a_correspondent_holdout(self):
        base = int(time.time()) - 365 * 86400
        windows = self.windows() + [
            dict(w, correspondent="Rohan Fernando", prompt="r" + w["prompt"])
            for w in self.windows()
        ]
        splits = build_windows.split_dataset(windows, "Nuwan",
                                             lambda c: "friend")
        holders = {w["correspondent"] for w in splits["holdout_correspondent"]}
        self.assertEqual(len(holders), 1)
        self.assertGreater(len(splits["train"]), 0)

    def test_warning_is_printed_when_train_is_empty(self):
        splits = build_windows.split_dataset([], "Nuwan", lambda c: "friend")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "warn.txt")
            import contextlib
            with open(out, "w", encoding="utf-8") as f:
                with contextlib.redirect_stderr(f):
                    build_windows.warn_about_split(splits, 0)
            with open(out, encoding="utf-8") as f:
                self.assertIn("WARNING", f.read())

    def test_warning_is_printed_when_everything_is_held_out(self):
        # A corpus that covers less than a month: every window is inside the
        # 30-day holdout, so nothing is left to train on.
        base = int(time.time()) - 20 * 86400
        splits = build_windows.split_dataset(self.windows(30, base, step=3600),
                                             "Nuwan", lambda c: "friend", holdout_days=30)
        self.assertEqual(len(splits["train"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "warn.txt")
            import contextlib
            with open(out, "w", encoding="utf-8") as f:
                with contextlib.redirect_stderr(f):
                    build_windows.warn_about_split(splits, 30)
            with open(out, encoding="utf-8") as f:
                self.assertIn("EMPTY", f.read())


if __name__ == "__main__":
    unittest.main()
