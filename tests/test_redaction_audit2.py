"""Regression tests for the second redaction audit (2026-11-16).

The first audit found six leaks. This file covers the eight more that a second
adversarial pass found, one per detector gap:

1. A country code in brackets: "(+94) 77 123 4567".
2. A local number in brackets: "(077) 123 4567".
3. A number written in slash groups: "077/123/4567".
4. An account number in spaced groups: "account no 0112 3456 789".
5. An account number in dashed groups: "account no 0112-3456-789".
6. An amount between the verb and the account: "transfer 5000 to 01123456789".
7. An account after "deposit money to" / "sending".
8. A code in an imperative: "enter 482913 to verify".

Each fix must catch the case *and* leave ordinary messages alone, so both
directions are asserted here.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), "pipeline")
sys.path.insert(0, PIPELINE)

import redact  # noqa: E402


class TestPhoneFormats(unittest.TestCase):
    """A Sri Lankan number is caught however it is written."""

    def redacted(self, text):
        counter = {}
        out, reps = redact.redact_text(text, ("high", "standard"), counter)
        return out, reps

    def check_phone(self, text):
        out, reps = self.redacted(text)
        self.assertNotEqual(out, text, "missed {!r}".format(text))
        self.assertIn("PHONE", [r["category"] for r in reps], text)

    def test_country_code_in_brackets(self):
        self.check_phone("(+94) 77 123 4567")

    def test_country_code_with_zero_kept(self):
        self.check_phone("+94 (0) 77 123 4567")

    def test_local_number_in_brackets(self):
        self.check_phone("(077) 123 4567")

    def test_number_in_slash_groups(self):
        self.check_phone("077/123/4567")

    def test_number_with_dots(self):
        self.check_phone("077.123.4567")

    def test_plain_number_still_caught(self):
        self.check_phone("0771234567")

    def test_landline_caught(self):
        self.check_phone("011 234 5678")

    def test_kandy_landline_caught(self):
        self.check_phone("021 222 3333")


class TestAccountNumberGroups(unittest.TestCase):
    """Banks print account numbers in groups; all of them are caught."""

    def check_account(self, text):
        counter = {}
        out, reps = redact.redact_text(text, ("high", "standard"), counter)
        self.assertNotIn("01123456789", out.replace(" ", "").replace("-", ""),
                         "missed {!r}".format(text))
        self.assertIn("ACCOUNT", [r["category"] for r in reps], text)

    def test_account_in_spaced_groups(self):
        self.check_account("account no 0112 3456 789")

    def test_account_in_dashed_groups(self):
        self.check_account("account no 0112-3456-789")

    def test_account_after_transfer_with_amount(self):
        self.check_account("transfer 5000 to 01123456789")

    def test_account_after_deposit_money(self):
        self.check_account("deposit money to 01123456789")

    def test_account_after_sending(self):
        self.check_account("sending 01123456789")

    def test_plain_account_still_caught(self):
        self.check_account("account no 01123456789")


class TestImperativeCode(unittest.TestCase):
    """A code in an imperative is caught."""

    def check_otp(self, text):
        counter = {}
        out, reps = redact.redact_text(text, ("high", "standard"), counter)
        self.assertNotIn("482913", out, "missed {!r}".format(text))
        self.assertIn("OTP", [r["category"] for r in reps], text)

    def test_enter_code_to_verify(self):
        self.check_otp("enter 482913 to verify")

    def test_type_code(self):
        self.check_otp("type 482913")

    def test_input_code(self):
        self.check_otp("input 482913")


class TestNicWithSeparators(unittest.TestCase):
    """A NIC written with dashes or spaces is caught."""

    def check_nic(self, text):
        counter = {}
        out, reps = redact.redact_text(text, ("high", "standard"), counter)
        self.assertIn("<NIC_", out, "missed {!r}".format(text))

    def test_nic_with_dashes(self):
        self.check_nic("1990-03-15-0678")

    def test_nic_with_spaces(self):
        self.check_nic("1990 0315 0678")

    def test_plain_nic_still_caught(self):
        self.check_nic("199003150678")

    def test_old_nic_still_caught(self):
        self.check_nic("199003150V")


class TestNoNewFalsePositives(unittest.TestCase):
    """The widened patterns must not eat ordinary messages."""

    ORDINARY = [
        "transfer 5000 rupees to my account",
        "she sent 5000 to me",
        "send me 10 rupees",
        "I paid 5000 rupees",
        "transfer 100000 to my account",
        "transfer the money tomorrow",
        "balance the books",
        "account for the difference",
        "remit the money",
        "a/c is fine",
        "a/c power cut today",
        "I sent 3 messages",
        "my passcode is locked",
        "enter your room number",
        "meeting at 9",
        "I have 2 cats and 3 dogs",
        "version 1.2.3 released",
        "my laptop has 16GB RAM",
        "order number 12345 was delivered",
        "2025-01-15 was the deadline",
    ]

    def test_ordinary_messages_untouched(self):
        counter = {}
        for text in self.ORDINARY:
            out, reps = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text, "false positive on {!r}".format(text))
            self.assertEqual(reps, [], "false positive on {!r}".format(text))


if __name__ == "__main__":
    unittest.main()
