"""False-positive and false-negative checks for the redaction tiers.

A redaction pass that eats ordinary messages makes the model worse (it learns
the placeholder instead of the person's writing). A pass that misses a real
identifier leaks it. Both directions are checked here.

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


class TestNoFalsePositives(unittest.TestCase):
    """Ordinary messages must come through untouched."""

    ORDINARY = [
        "wow that was amazing",
        "I am 25 years old",
        "the meeting is at 3pm",
        "order number 12345 was delivered",
        "I paid 5000 rupees",
        "see you at 7:30",
        "my room number is 405",
        "call me tomorrow",
        "machan මේක ගොඩක් ලස්සනයි",
        "2025-01-15 was the deadline",
        "version 1.2.3 released",
        "I have 2 cats and 3 dogs",
        "I scored 85 percent in the exam",
        "the code is ABCDEF",
        "transfer 100000 to my account",
        "I ate 2 burgers and 3 pizzas",
        "send me 10 rupees",
        "my laptop has 16GB RAM",
        "tomorrow at 9.30 am",
    ]

    def test_ordinary_messages_untouched(self):
        counter = {}
        for text in self.ORDINARY:
            out, reps = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text, "false positive on {!r}".format(text))
            self.assertEqual(reps, [], "false positive on {!r}".format(text))

    def test_sinhala_messages_untouched(self):
        counter = {}
        for text in ("මම දැන් ගෙදර යනවා", "ඔයා කොහොමද", "මට තනිකම් ගන්න ඕන"):
            out, _ = redact.redact_text(text, ("high", "standard"), counter)
            self.assertEqual(out, text)


class TestCatchesRealIdentifiers(unittest.TestCase):
    """Real identifiers must be caught."""

    def check(self, text, category=None):
        counter = {}
        out, reps = redact.redact_text(text, ("high", "standard"), counter)
        self.assertNotEqual(out, text, "missed {!r}".format(text))
        if category:
            self.assertIn(category, [r["category"] for r in reps], text)
        return out

    def test_phone_with_spaces(self):
        self.check("call 077 123 4567 now", "PHONE")

    def test_phone_with_dashes(self):
        self.check("call 077-123-4567 now", "PHONE")

    def test_international_phone(self):
        self.check("sms +94 77 123 4567", "PHONE")

    def test_url_with_path(self):
        self.check("visit https://fb.me/xyz now", "URL")

    def test_url_www(self):
        self.check("see www.google.com for info", "URL")

    def test_nic_old_format(self):
        self.check("my NIC is 123456789V", "NIC")

    def test_bank_account(self):
        self.check("bank account 01123456789", "ACCOUNT")

    def test_bare_pin(self):
        self.check("pin 123456", "OTP")

    def test_transfer_amount_not_redacted_as_account(self):
        """A plain transfer amount is not an account number."""
        counter = {}
        out, reps = redact.redact_text("transfer 100000 to my account",
                                       ("high", "standard"), counter)
        self.assertNotIn("ACCOUNT", [r["category"] for r in reps])


if __name__ == "__main__":
    unittest.main()
