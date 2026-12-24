"""Tests for redaction and people filtering, on synthetic fixtures only.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), "pipeline")
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, PIPELINE)

import common  # noqa: E402
import redact  # noqa: E402
import filter_people  # noqa: E402


class TestRedact(unittest.TestCase):
    def redact(self, text, precisions=("high", "standard")):
        counter = {}
        return redact.redact_text(text, precisions, counter)

    def test_local_phone_redacted(self):
        out, reps = self.redact("call me on 0771234567")
        self.assertNotIn("0771234567", out)
        self.assertIn("<PHONE_", out)
        self.assertEqual(reps[0]["category"], "PHONE")

    def test_international_phone_redacted(self):
        out, _ = self.redact("call me on +94 77 123 4567")
        self.assertNotIn("771234567", out)

    def test_nic_9_digits_with_v_redacted(self):
        out, _ = self.redact("my NIC is 123456789V")
        self.assertNotIn("123456789", out)
        self.assertIn("<NIC_", out)

    def test_nic_12_digits_redacted(self):
        out, _ = self.redact("my NIC is 199003150678")
        self.assertNotIn("199003150678", out)
        self.assertIn("<NIC_", out)

    def test_invalid_nic_date_not_redacted(self):
        # 199013150678 is not a real date, so the 12-digit NIC is left alone.
        out, reps = self.redact("number 199013150678")
        self.assertIn("199013150678", out)
        self.assertEqual(reps, [])

    def test_otp_near_code_redacted(self):
        out, reps = self.redact("your code is 482913")
        self.assertNotIn("482913", out)
        self.assertEqual(reps[0]["category"], "OTP")

    def test_bare_otp_redacted(self):
        out, _ = self.redact("482913")
        self.assertNotIn("482913", out)

    def test_bank_account_redacted(self):
        out, _ = self.redact("account no 01123456789")
        self.assertNotIn("01123456789", out)
        self.assertIn("<ACCOUNT_", out)

    def test_email_redacted(self):
        out, _ = self.redact("mail me at nuwan.perera@example.com")
        self.assertNotIn("nuwan.perera@example.com", out)
        self.assertIn("<EMAIL_", out)

    def test_url_redacted(self):
        out, _ = self.redact("invoice https://example.com/invoice/4821")
        self.assertNotIn("example.com", out)
        self.assertIn("<URL_", out)

    def test_address_redacted(self):
        out, _ = self.redact("I live at No 42, Temple Lane, Colombo 05")
        self.assertNotIn("Temple Lane", out)
        self.assertIn("<ADDRESS_", out)

    def test_placeholders_are_stable(self):
        """The same value must always get the same placeholder."""
        counter = {}
        out1, _ = redact.redact_text("call 0771234567", ("high", "standard"), counter)
        out2, _ = redact.redact_text("call 0771234567", ("high", "standard"), counter)
        self.assertEqual(out1, out2)
        self.assertEqual(out1, "call <PHONE_1>")

    def test_different_values_get_different_placeholders(self):
        counter = {}
        out, _ = redact.redact_text("0771234567 and 0779988776",
                                    ("high", "standard"), counter)
        self.assertIn("<PHONE_1>", out)
        self.assertIn("<PHONE_2>", out)

    def test_precision_tiers_selectable(self):
        text = "call 0771234567 and code 482913"
        high_only, _ = self.redact(text, ("high",))
        self.assertNotIn("482913", high_only)
        self.assertIn("0771234567", high_only)

    def test_ordinary_text_untouched(self):
        text = "machan kohedha? මම දෙන්නම් ඕන"
        out, reps = self.redact(text)
        self.assertEqual(out, text)
        self.assertEqual(reps, [])

    def test_sinhala_text_untouched(self):
        text = "ඔයාගේ නම් කියන්නම්"
        out, _ = self.redact(text)
        self.assertEqual(out, text)

    def test_review_file_written(self):
        import tempfile
        messages = [
            {"ts": 1, "channel": "sms", "correspondent": "X", "speaker": "other",
             "text": "call 0771234567", "media_ref": ""},
            {"ts": 2, "channel": "sms", "correspondent": "X", "speaker": "other",
             "text": "nothing here", "media_ref": ""},
        ]
        out, review = redact.redact_messages(messages, ("high", "standard"))
        self.assertEqual(len(review), 1)
        self.assertEqual(review[0]["category"], "PHONE")
        self.assertEqual(review[0]["value"], "0771234567")
        self.assertEqual(review[0]["channel"], "sms")
        self.assertIn("value_id", review[0])
        self.assertNotIn("0771234567", out[0]["text"])

    def test_redaction_does_not_touch_other_fields(self):
        messages = [
            {"ts": 1, "channel": "sms", "correspondent": "X", "speaker": "other",
             "text": "call 0771234567", "media_ref": "a.jpg"},
        ]
        out, _ = redact.redact_messages(messages, ("high", "standard"))
        self.assertEqual(out[0]["media_ref"], "a.jpg")
        self.assertEqual(out[0]["ts"], 1)


class TestFilterPeople(unittest.TestCase):
    def setUp(self):
        self.excluded = filter_people.read_exclude(
            os.path.join(PIPELINE, "exclude.txt"))

    def test_exclude_file_read(self):
        self.assertIn(common.canon("Unknown Minor"), self.excluded)
        self.assertIn(common.canon("0771112223"), self.excluded)

    def test_excluded_correspondent_dropped(self):
        messages = [
            {"ts": 1, "correspondent": "Unknown Minor", "speaker": "other",
             "text": "hi", "is_group": False},
            {"ts": 2, "correspondent": "Kamani Silva", "speaker": "other",
             "text": "hi", "is_group": False},
        ]
        kept, counts = filter_people.filter_messages(messages, self.excluded)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["correspondent"], "Kamani Silva")
        self.assertEqual(counts["excluded"], 1)

    def test_group_chats_dropped_by_default(self):
        messages = [
            {"ts": 1, "correspondent": "Group A", "speaker": "other",
             "text": "hi", "is_group": True},
            {"ts": 2, "correspondent": "Kamani Silva", "speaker": "other",
             "text": "hi", "is_group": False},
        ]
        kept, counts = filter_people.filter_messages(messages, self.excluded)
        self.assertEqual(len(kept), 1)
        self.assertEqual(counts["group"], 1)

    def test_group_chats_kept_with_flag(self):
        messages = [
            {"ts": 1, "correspondent": "Group A", "speaker": "other",
             "text": "hi", "is_group": True},
        ]
        kept, counts = filter_people.filter_messages(messages, self.excluded,
                                                      include_groups=True)
        self.assertEqual(len(kept), 1)
        self.assertEqual(counts["group"], 0)

    def test_exclusion_by_phone_number(self):
        messages = [
            {"ts": 1, "correspondent": "0771112223", "speaker": "other",
             "text": "hi", "is_group": False},
        ]
        kept, counts = filter_people.filter_messages(messages, self.excluded)
        self.assertEqual(len(kept), 0)

    def test_exclusion_inside_group_correspondent_list(self):
        messages = [
            {"ts": 1, "correspondent": "Kamani Silva, Unknown Minor",
             "speaker": "other", "text": "hi", "is_group": True},
        ]
        kept, counts = filter_people.filter_messages(messages, self.excluded)
        self.assertEqual(len(kept), 0)
        self.assertEqual(counts["excluded"], 1)

    def test_case_and_space_insensitive(self):
        messages = [
            {"ts": 1, "correspondent": "  unknown minor ", "speaker": "other",
             "text": "hi", "is_group": False},
        ]
        kept, _ = filter_people.filter_messages(messages, self.excluded)
        self.assertEqual(len(kept), 0)

    def test_missing_exclude_file_is_empty(self):
        excluded = filter_people.read_exclude("/nonexistent/exclude.txt")
        self.assertEqual(excluded, set())


if __name__ == "__main__":
    unittest.main()
