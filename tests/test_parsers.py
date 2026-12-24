"""Tests for the three export parsers, on synthetic fixtures only.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), "pipeline")
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, PIPELINE)

import common  # noqa: E402
import parse_whatsapp  # noqa: E402
import parse_messenger  # noqa: E402
import parse_sms  # noqa: E402


def load_subjects():
    return common.load_subjects(os.path.join(PIPELINE, "subjects.json"))


class ParserTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.subjects = load_subjects()
        cls.subject = cls.subjects["subjects"]["owner"]


class TestWhatsApp(ParserTestBase):
    def parse(self, name):
        return parse_whatsapp.parse_whatsapp(
            os.path.join(FIXTURES, name), self.subject, self.subjects)

    def test_android_format_parsed(self):
        msgs = self.parse("whatsapp_android.txt")
        self.assertGreater(len(msgs), 0)
        first = msgs[0]
        self.assertEqual(first["channel"], "whatsapp")
        self.assertEqual(first["speaker"], "subject")
        self.assertEqual(first["text"], "Kamani kohedha? mama yanawa")

    def test_ios_format_parsed(self):
        msgs = self.parse("whatsapp_ios.txt")
        self.assertEqual(msgs[0]["text"], "ayubowan")
        self.assertEqual(msgs[0]["speaker"], "other")

    def test_both_formats_use_same_schema(self):
        for name in ("whatsapp_android.txt", "whatsapp_ios.txt"):
            for m in self.parse(name):
                for field in common.ALL_FIELDS:
                    self.assertIn(field, m, "{} missing {}".format(name, field))
                self.assertIn(m["speaker"], common.SPEAKERS)
                self.assertIsInstance(m["ts"], int)

    def test_month_first_and_day_first_detected(self):
        # 12/31/24 can only be month-first; 31/12/24 can only be day-first.
        android = self.parse("whatsapp_android.txt")
        ios = self.parse("whatsapp_ios.txt")
        # Both land on the same wall-clock moment for the "ayubowan"/"good
        # morning" style entries, so compare the calendar date instead.
        from datetime import datetime, timezone
        android_dt = datetime.fromtimestamp(android[0]["ts"], timezone.utc)
        ios_dt = datetime.fromtimestamp(ios[0]["ts"], timezone.utc)
        self.assertEqual((android_dt.year, android_dt.month, android_dt.day),
                         (2024, 12, 31))
        self.assertEqual((ios_dt.year, ios_dt.month, ios_dt.day),
                         (2024, 12, 31))

    def test_multiline_message_joined(self):
        msgs = self.parse("whatsapp_android.txt")
        joined = [m for m in msgs if "no timestamp prefix" in m["text"]]
        self.assertEqual(len(joined), 1)
        self.assertIn("one more line", joined[0]["text"])
        self.assertIn("\n", joined[0]["text"])

    def test_system_lines_dropped(self):
        msgs = self.parse("whatsapp_android.txt")
        for m in msgs:
            self.assertNotIn("end-to-end encrypted", m["text"])
            self.assertNotIn("created group", m["text"])

    def test_media_omitted_not_text(self):
        msgs = self.parse("whatsapp_android.txt")
        for m in msgs:
            self.assertNotIn("<Media omitted>", m["text"])
            self.assertNotIn("media omitted", m["text"].lower())

    def test_group_chat_flagged(self):
        msgs = self.parse("whatsapp_group.txt")
        self.assertTrue(all(m["is_group"] for m in msgs))
        self.assertGreater(len({m["speaker"] for m in msgs}), 1)

    def test_one_to_one_is_not_group(self):
        msgs = self.parse("whatsapp_android.txt")
        self.assertTrue(all(not m["is_group"] for m in msgs))

    def test_sinhala_and_emoji_survive(self):
        msgs = self.parse("whatsapp_android.txt")
        texts = [m["text"] for m in msgs]
        self.assertTrue(any(common.has_sinhala(t) for t in texts))
        self.assertTrue(any(common.has_emoji(t) for t in texts))

    def test_other_subject_is_other_speaker(self):
        msgs = self.parse("whatsapp_android.txt")
        others = [m for m in msgs if m["speaker"] == "other"]
        self.assertTrue(all(m["correspondent"] == "Kamani Silva" for m in others))

    def test_correspondent_is_not_the_subject(self):
        """The correspondent is the other person, never the subject."""
        for name in ("whatsapp_android.txt", "whatsapp_ios.txt"):
            for m in self.parse(name):
                self.assertNotEqual(m["correspondent"], "Nuwan Perera", name)
                self.assertNotEqual(m["correspondent"], "Nuwan", name)

    def test_timestamp_format_variants(self):
        """Different WhatsApp locales and 24h/12h clocks all parse."""
        from datetime import datetime, timezone
        variants = [
            "31/12/24, 21:15 - Nuwan Perera: hi",       # 24h, day-first
            "31/12/24, 9:15 PM - Nuwan Perera: hi",      # 12h, day-first
            "31/12/2024, 21:15 - Nuwan Perera: hi",      # 4-digit year
            "31.12.24, 21.15 - Nuwan Perera: hi",        # dot separators
            "[31/12/24, 21:15:03] Nuwan Perera: hi",     # iOS with seconds
            "[31/12/24, 21:15] Nuwan Perera: hi",        # iOS without seconds
        ]
        for line in variants:
            hit = parse_whatsapp._match_line(line)
            self.assertIsNotNone(hit, line)
            ts = parse_whatsapp._parse_timestamp(hit[0], True)
            self.assertIsNotNone(ts, line)
            dt = datetime.fromtimestamp(ts, timezone.utc)
            self.assertEqual((dt.year, dt.month, dt.day), (2024, 12, 31), line)
            self.assertEqual(dt.hour, 21, line)

    def test_body_without_space_after_colon(self):
        hit = parse_whatsapp._match_line("31/12/24, 21:15 - Nuwan Perera:hi")
        self.assertIsNotNone(hit)
        self.assertEqual(hit[2], "hi")

    def test_body_containing_a_colon(self):
        hit = parse_whatsapp._match_line(
            "31/12/24, 21:15 - Nuwan Perera: note: bring milk")
        self.assertIsNotNone(hit)
        self.assertEqual(hit[2], "note: bring milk")

    def test_attached_file_becomes_media_ref(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "chat.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("31/12/24, 21:15 - Nuwan Perera: "
                        "<attached: 00000042-PHOTO.jpg>\n")
            msgs = parse_whatsapp.parse_whatsapp(path, self.subject, self.subjects)
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["media_ref"], "00000042-PHOTO.jpg")
            self.assertEqual(msgs[0]["text"], "")


class TestMessenger(ParserTestBase):
    def parse(self, name):
        return parse_messenger.parse_messenger(
            os.path.join(FIXTURES, name), self.subject, self.subjects)

    def test_dyi_json_parsed(self):
        msgs = self.parse("messenger/message_1.json")
        self.assertGreater(len(msgs), 0)
        self.assertEqual(msgs[0]["text"], "hi kamani")
        self.assertEqual(msgs[0]["speaker"], "subject")

    def test_messages_in_chronological_order(self):
        msgs = self.parse("messenger/message_1.json")
        timestamps = [m["ts"] for m in msgs]
        self.assertEqual(timestamps, sorted(timestamps))

    def test_mojibake_repaired(self):
        msgs = self.parse("messenger/message_1.json")
        texts = [m["text"] for m in msgs]
        # The raw fixture is mojibake; after the fix the Sinhala must be real.
        self.assertTrue(any(common.has_sinhala(t) for t in texts))
        for t in texts:
            self.assertNotIn("Ã", t)
            self.assertNotIn("â€", t)

    def test_emoji_survives_mojibake_fix(self):
        msgs = self.parse("messenger/message_1.json")
        self.assertTrue(any("👍" in m["text"] for m in msgs))

    def test_reaction_events_dropped(self):
        msgs = self.parse("messenger/message_1.json")
        for m in msgs:
            self.assertNotIn("reacted", m["text"])

    def test_photo_entry_kept_as_media_ref(self):
        msgs = self.parse("messenger/message_1.json")
        photos = [m for m in msgs if m["media_ref"]]
        self.assertEqual(len(photos), 1)
        self.assertEqual(photos[0]["media_ref"], "photos/1700000001.jpg")
        self.assertEqual(photos[0]["text"], "")

    def test_e2ee_shape_parsed(self):
        msgs = self.parse("messenger_e2ee.json")
        self.assertEqual(len(msgs), 3)
        self.assertEqual(msgs[0]["speaker"], "subject")
        self.assertTrue(common.has_sinhala(msgs[0]["text"]))

    def test_ascii_text_unchanged(self):
        msgs = self.parse("messenger/message_1.json")
        ascii_msgs = [m for m in msgs if "call me on" in m["text"]]
        self.assertEqual(len(ascii_msgs), 1)
        self.assertEqual(ascii_msgs[0]["text"], "call me on 0771234567")

    def test_unknown_subject_raises(self):
        subjects = load_subjects()
        other = {"subjects": {"nobody": {"display_name": "Nobody",
                                          "names": {"messenger": ["Nobody"]}}}}
        with self.assertRaises(SystemExit):
            parse_messenger.parse_messenger(
                os.path.join(FIXTURES, "messenger/message_1.json"),
                other["subjects"]["nobody"], subjects)

    def test_thread_split_across_message_files(self):
        """A long thread is split across message_1.json, message_2.json, …"""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            thread_dir = os.path.join(tmp, "inbox", "kamani_123")
            os.makedirs(thread_dir)
            participants = [{"name": "Kamani Silva"}, {"name": "Nuwan Perera"}]
            # message_1.json holds the NEWEST block.
            with open(os.path.join(thread_dir, "message_1.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"participants": participants, "messages": [
                    {"sender_name": "Nuwan Perera", "timestamp_ms": 1735660940000,
                     "content": "newest message", "type": "Generic"}]}, f)
            with open(os.path.join(thread_dir, "message_2.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"participants": participants, "messages": [
                    {"sender_name": "Kamani Silva", "timestamp_ms": 1735660700000,
                     "content": "oldest message", "type": "Generic"}]}, f)
            msgs = parse_messenger.parse_messenger(tmp, self.subject, self.subjects)
            self.assertEqual(len(msgs), 2)
            # Chronological order, whatever order the files were in.
            self.assertEqual(msgs[0]["text"], "oldest message")
            self.assertEqual(msgs[1]["text"], "newest message")


class TestSms(ParserTestBase):
    def parse(self, name="sms/sms-20241231.xml"):
        return parse_sms.parse_sms(
            os.path.join(FIXTURES, name), self.subject, self.subjects)

    def test_sms_parsed(self):
        msgs = self.parse()
        self.assertEqual(len(msgs), 10)
        self.assertEqual(msgs[0]["channel"], "sms")

    def test_type_1_is_other_type_2_is_subject(self):
        msgs = self.parse()
        self.assertEqual(msgs[0]["speaker"], "other")
        self.assertEqual(msgs[1]["speaker"], "subject")
        self.assertEqual(msgs[2]["speaker"], "subject")

    def test_phone_number_mapped_to_name(self):
        msgs = self.parse()
        self.assertTrue(all(m["correspondent"] == "Kamani Silva" for m in msgs))

    def test_timestamps_are_seconds(self):
        msgs = self.parse()
        self.assertEqual(msgs[0]["ts"], 1735661100)

    def test_sinhala_survives(self):
        msgs = self.parse()
        self.assertTrue(any(common.has_sinhala(m["text"]) for m in msgs))

    def test_mms_media_and_text(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mms.xml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(
                    "<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>\n"
                    "<smses count=\"1\">\n"
                    "  <mms date=\"1735661300000\" address=\"0779988776\" type=\"1\">\n"
                    "    <parts>\n"
                    "      <part seq=\"0\" ct=\"image/jpeg\" name=\"IMG_1.jpg\" "
                    "filename=\"IMG_1.jpg\" />\n"
                    "      <part seq=\"1\" ct=\"text/plain\" text=\"look at this\" />\n"
                    "    </parts>\n"
                    "  </mms>\n"
                    "</smses>\n")
            msgs = parse_sms.parse_sms(path, self.subject, self.subjects)
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["media_ref"], "IMG_1.jpg")
            self.assertEqual(msgs[0]["text"], "look at this")
            self.assertEqual(msgs[0]["speaker"], "other")


class TestCommon(ParserTestBase):
    def test_canon_normalises_phone_numbers(self):
        self.assertEqual(common.canon("+94 77 123 4567"),
                         common.canon("0771234567"))

    def test_canon_case_and_space_insensitive(self):
        self.assertEqual(common.canon("  Kamani   Silva "),
                         common.canon("kamani silva"))

    def test_subject_name_matching(self):
        self.assertTrue(common.is_subject_name("Nuwan Perera", self.subject))
        self.assertTrue(common.is_subject_name("nuwan perera", self.subject))
        self.assertFalse(common.is_subject_name("Kamani Silva", self.subject))

    def test_unknown_subject_raises(self):
        with self.assertRaises(ValueError):
            common.get_subject(self.subjects, "not-a-subject")

    def test_has_sinhala(self):
        self.assertTrue(common.has_sinhala("මේක කොහොමද"))
        self.assertFalse(common.has_sinhala("maha kohedha"))
        self.assertFalse(common.has_sinhala(""))

    def test_has_emoji(self):
        self.assertTrue(common.has_emoji("machan 😀"))
        self.assertTrue(common.has_emoji("👍"))
        self.assertFalse(common.has_emoji("machan"))


if __name__ == "__main__":
    unittest.main()
