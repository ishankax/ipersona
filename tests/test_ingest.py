"""End-to-end test of ingest/run.py on a synthetic ~/ipersona-data tree.

Builds a temporary data root from the existing synthetic fixtures (WhatsApp in
a zip, SMS XML, a Facebook JSON export in a zip with a profile, an iMazing CSV
and TXT, a Facebook HTML thread), runs the importer twice, and checks the
outputs, the status report, the cache and the search index. No real data.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
ROOT_DIR = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT_DIR, "ingest"))
sys.path.insert(0, os.path.join(ROOT_DIR, "pipeline"))

import run as ingest_run          # noqa: E402
import search as ingest_search    # noqa: E402
import detect                     # noqa: E402
import parse_imazing              # noqa: E402
import parse_messenger_html       # noqa: E402
import profile_facts              # noqa: E402
import common                     # noqa: E402


def _jsonl(path):
    return common.read_messages(path)


class IngestTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ipersona-ingest-")
        cls.root = os.path.join(cls.tmp, "ipersona-data")
        person = os.path.join(cls.root, "raw", "nuwan")
        os.makedirs(os.path.join(person, "whatsapp"))
        os.makedirs(os.path.join(person, "sms"))
        os.makedirs(os.path.join(person, "imazing"))
        # me.txt: the WhatsApp/Messenger name and the phone number
        with open(os.path.join(person, "me.txt"), "w", encoding="utf-8") as f:
            f.write("# names\nNuwan Perera\n0771234567\n")
        with open(os.path.join(person, "contacts.csv"), "w", encoding="utf-8") as f:
            f.write("0779988776,Kamani Silva\n0775566778,Rohan Fernando\n")
        with open(os.path.join(person, "relations.csv"), "w", encoding="utf-8") as f:
            f.write("Kamani Silva,partner\nRohan Fernando,friend\n")
        # a plain WhatsApp export (iOS shape) + a zipped one with media (Android shape)
        shutil.copy(os.path.join(FIX, "whatsapp_ios.txt"),
                    os.path.join(person, "whatsapp", "WhatsApp Chat with Kamani Silva.txt"))
        with zipfile.ZipFile(os.path.join(person, "whatsapp", "WhatsApp Chat - Rohan.zip"), "w") as z:
            z.write(os.path.join(FIX, "whatsapp_android.txt"), "WhatsApp Chat with Rohan Fernando.txt")
            z.writestr("IMG-20241231-WA0001.jpg", b"\xff\xd8\xff\xe0fake")
            z.writestr("PTT-20241231-WA0002.opus", b"OggS fake")
        shutil.copy(os.path.join(FIX, "sms", "sms-20241231.xml"), os.path.join(person, "sms"))
        # Facebook JSON export as a zip (messages + profile + a photo)
        with zipfile.ZipFile(os.path.join(person, "facebook-nuwanperera.zip"), "w") as z:
            z.write(os.path.join(FIX, "messenger", "message_1.json"),
                    "your_facebook_activity/messages/inbox/kamanisilva_1a2b/message_1.json")
            z.writestr("your_facebook_activity/messages/inbox/kamanisilva_1a2b/photos/9_n.jpg", b"\xff\xd8fake")
            z.write(os.path.join(FIX, "ingest", "profile_information.json"),
                    "personal_information/profile_information/profile_information.json")
            z.writestr("personal_information/other.json", "{}")
        # iMazing exports
        shutil.copy(os.path.join(FIX, "ingest", "imazing_kamani.csv"), os.path.join(person, "imazing"))
        shutil.copy(os.path.join(FIX, "ingest", "imazing_rohan.txt"), os.path.join(person, "imazing"))
        # SMS Exporter (Android app) CSV + TXT
        os.makedirs(os.path.join(person, "smsexporter"))
        shutil.copy(os.path.join(FIX, "ingest", "smsexporter_kavindi.csv"), os.path.join(person, "smsexporter"))
        shutil.copy(os.path.join(FIX, "ingest", "smsexporter_kamani.txt"), os.path.join(person, "smsexporter"))
        # Facebook HTML export (unzipped folder)
        shutil.copytree(os.path.join(FIX, "ingest", "fb_html"), os.path.join(person, "fb_html"))
        # something unknown
        with open(os.path.join(person, "notes-from-phone.rtf"), "w") as f:
            f.write("{\\rtf1 nothing}")
        # a second person with no me.txt, to exercise the guess
        other = os.path.join(cls.root, "raw", "kamani")
        os.makedirs(other)
        shutil.copy(os.path.join(FIX, "whatsapp_ios.txt"), os.path.join(other, "chat1.txt"))
        shutil.copy(os.path.join(FIX, "whatsapp_long.txt"), os.path.join(other, "chat2.txt"))

        out = io.StringIO()
        with redirect_stdout(out):
            cls.rc = ingest_run.main(["--root", cls.root, "--consent-confirmed", "--holdout-days", "0", "--stride", "1"])
        cls.stdout = out.getvalue()
        cls.out = os.path.join(cls.root, "out", "nuwan")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_run_succeeds_and_writes_status(self):
        self.assertEqual(self.rc, 0, self.stdout)
        status = open(os.path.join(self.out, "STATUS.md"), encoding="utf-8").read()
        self.assertIn("## Exports found", status)
        self.assertIn("WhatsApp chat", status)
        self.assertIn("SMS Backup & Restore", status)
        self.assertIn("Facebook JSON", status)
        self.assertIn("Facebook HTML", status)
        self.assertIn("iMazing CSV", status)
        self.assertIn("iMazing TXT", status)
        self.assertIn("SMS Exporter CSV", status)
        self.assertIn("SMS Exporter TXT", status)
        self.assertIn("Facebook profile", status)
        self.assertIn("notes-from-phone.rtf", status)        # unknown file is listed
        self.assertIn("base model", status)
        self.assertTrue(os.path.exists(os.path.join(self.root, "out", "STATUS.md")))

    def test_zips_were_unpacked_not_modified(self):
        person = os.path.join(self.root, "raw", "nuwan")
        self.assertTrue(os.path.exists(os.path.join(person, "whatsapp", "WhatsApp Chat - Rohan.zip")))
        self.assertTrue(os.path.exists(os.path.join(
            person, "_unpacked", "whatsapp", "WhatsApp Chat - Rohan", "WhatsApp Chat with Rohan Fernando.txt")))
        self.assertTrue(os.path.exists(os.path.join(
            person, "_unpacked", "facebook-nuwanperera", "personal_information",
            "profile_information", "profile_information.json")))

    def test_all_channels_merged_with_subject_turns(self):
        msgs = _jsonl(os.path.join(self.out, "all.jsonl"))
        channels = {m["channel"] for m in msgs}
        self.assertEqual(channels, {"whatsapp", "sms", "messenger", "imessage"})
        for ch in channels:
            mine = [m for m in msgs if m["channel"] == ch and m["speaker"] == "subject"]
            self.assertTrue(mine, "no subject turns on " + ch)
        # the two Facebook exports (JSON + HTML) are different threads, both present
        chats = {m["chat_id"] for m in msgs if m["channel"] == "messenger"}
        self.assertIn("kamanisilva_1a2b", chats)
        self.assertIn("rohanfernando_7f3a", chats)
        # iMazing TXT multi-line message was joined
        txt = [m for m in msgs if m["channel"] == "imessage" and "second line" in m["text"]]
        self.assertEqual(len(txt), 1)
        self.assertTrue(txt[0]["text"].startswith("naa mata wada\n"))
        # SMS numbers were mapped to names through contacts.csv
        sms_corr = {m["correspondent"] for m in msgs if m["channel"] == "sms"}
        self.assertIn("Kamani Silva", sms_corr)

    def test_redaction_and_review(self):
        red = _jsonl(os.path.join(self.out, "all.redacted.jsonl"))
        review = _jsonl(os.path.join(self.out, "review.jsonl"))
        self.assertTrue(review)
        self.assertFalse(any("482913" in m["text"] for m in red))
        self.assertTrue(any(r["value"] == "482913" for r in review))

    def test_dataset_built_with_consent_only(self):
        ds = os.path.join(self.out, "dataset")
        self.assertTrue(os.path.exists(os.path.join(ds, "train.jsonl")))
        self.assertGreater(sum(1 for _ in open(os.path.join(ds, "train.jsonl"))), 0)
        # without the flag nothing is built for a fresh root
        tmp2 = tempfile.mkdtemp(prefix="ipersona-noconsent-")
        try:
            p = os.path.join(tmp2, "raw", "x")
            os.makedirs(p)
            shutil.copy(os.path.join(FIX, "whatsapp_ios.txt"), p)
            with open(os.path.join(p, "me.txt"), "w") as f:
                f.write("Nuwan Perera\n")
            with redirect_stdout(io.StringIO()):
                ingest_run.main(["--root", tmp2])
            self.assertFalse(os.path.exists(os.path.join(tmp2, "out", "x", "dataset")))
            self.assertTrue(os.path.exists(os.path.join(tmp2, "out", "x", "all.jsonl")))
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)

    def test_facts_from_profile_skip_contact_details(self):
        facts = _jsonl(os.path.join(self.out, "facts.jsonl"))
        texts = "\n".join(f["text"] for f in facts)
        self.assertIn("Lives in: Colombo", texts)
        self.assertIn("Studied at Ananda College", texts)
        self.assertIn("Worked at Example Tech", texts)
        self.assertIn("නිතර", texts)                 # mojibake repaired
        self.assertNotIn("example.com", texts)
        self.assertNotIn("771234567", texts)

    def test_media_catalog(self):
        rows = list(__import__("csv").DictReader(open(os.path.join(self.out, "media_catalog.csv"), encoding="utf-8")))
        names = {r["filename"]: r for r in rows}
        self.assertIn("IMG-20241231-WA0001.jpg", names)
        self.assertEqual(names["IMG-20241231-WA0001.jpg"]["channel"], "whatsapp")
        self.assertEqual(names["IMG-20241231-WA0001.jpg"]["kind"], "photo")
        self.assertEqual(names["PTT-20241231-WA0002.opus"]["kind"], "audio")
        self.assertEqual(names["9_n.jpg"]["channel"], "messenger")
        self.assertEqual(names["9_n.jpg"]["chat"], "kamanisilva_1a2b")
        # raw files were not moved
        self.assertTrue(os.path.exists(names["9_n.jpg"]["path"]))

    def test_search_index_finds_variant_spellings(self):
        db = os.path.join(self.out, "search.sqlite")
        hits = ingest_search.search(db, "kandy")
        self.assertTrue(hits)
        self.assertTrue(any("kandy" in h["text"].lower() for h in hits))
        hits = ingest_search.search(db, "machan", who="rohan")
        self.assertTrue(all("rohan" in h["correspondent"].lower() for h in hits))
        self.assertTrue(ingest_search.people(db))
        ctx = ingest_search.context(db, hits[0], 1)
        self.assertGreaterEqual(len(ctx), 1)

    def test_second_run_uses_cache(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = ingest_run.main(["--root", self.root, "--person", "nuwan"])
        self.assertEqual(rc, 0)
        status = open(os.path.join(self.out, "STATUS.md"), encoding="utf-8").read()
        self.assertIn("unchanged", status)

    def test_me_txt_is_guessed_when_missing(self):
        me = os.path.join(self.root, "raw", "kamani", "me.txt")
        self.assertTrue(os.path.exists(me))
        status = open(os.path.join(self.root, "out", "kamani", "STATUS.md"), encoding="utf-8").read()
        self.assertIn("GUESSED", status)
        names = [l for l in open(me, encoding="utf-8") if l.strip() and not l.startswith("#")]
        self.assertTrue(names)


class Units(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(detect.classify(os.path.join(FIX, "whatsapp_ios.txt")), "whatsapp")
        self.assertEqual(detect.classify(os.path.join(FIX, "whatsapp_android.txt")), "whatsapp")
        self.assertEqual(detect.classify(os.path.join(FIX, "sms", "sms-20241231.xml")), "sms_xml")
        self.assertEqual(detect.classify(os.path.join(FIX, "ingest", "imazing_kamani.csv")), "imazing_csv")
        self.assertEqual(detect.classify(os.path.join(FIX, "ingest", "imazing_rohan.txt")), "imazing_txt")
        self.assertEqual(detect.classify(os.path.join(FIX, "messenger", "message_1.json")), "fb_json")
        self.assertEqual(detect.classify("x/photos/IMG_1.HEIC"), "media")
        self.assertEqual(detect.classify("x/.DS_Store"), "ignore")

    def test_smsexporter(self):
        import parse_smsexporter
        subject_contact = {"display_name": "Kamani Silva", "aliases": ["Kamani Silva"], "names": {"sms": ["Kamani Silva"]}}
        subject_owner = {"display_name": "Nuwan", "aliases": ["Nuwan Perera"], "names": {"sms": ["0771234567"]}}
        csv_path = os.path.join(FIX, "ingest", "smsexporter_kavindi.csv")
        txt_path = os.path.join(FIX, "ingest", "smsexporter_kamani.txt")
        self.assertEqual(detect.classify(csv_path), "smsexporter_csv")
        self.assertEqual(detect.classify(txt_path), "smsexporter_txt")
        msgs, notes = parse_smsexporter.parse_csv(csv_path, subject_contact, {"subjects": {}})
        self.assertEqual(len(msgs), 4)
        self.assertEqual([m["speaker"] for m in msgs], ["subject", "other", "other", "subject"])   # Received = the contact
        self.assertEqual(msgs[0]["correspondent"], "owner")   # the subject is the contact → the other side is the owner
        self.assertEqual(msgs[0]["channel"], "sms")
        self.assertEqual(notes, [])
        msgs2, notes2 = parse_smsexporter.parse_csv(csv_path, subject_owner, {"subjects": {}})
        self.assertEqual([m["speaker"] for m in msgs2], ["other", "subject", "subject", "other"])  # Sent = the owner
        self.assertEqual(msgs2[0]["correspondent"], "Kamani Silva")                                 # …and the contact is the other side
        self.assertTrue(notes2)
        t, _ = parse_smsexporter.parse_txt(txt_path, subject_contact, {"subjects": {}})
        self.assertEqual(len(t), 3)
        self.assertEqual(t[0]["text"], "ayubowan machan\nkohedha dan?")
        self.assertEqual([m["speaker"] for m in t], ["subject", "other", "subject"])
        self.assertIn("හරි", t[2]["text"])
        self.assertEqual(t[1]["ts"], 1618061820)   # 2021-04-10 13:37 UTC

    def test_imazing_dates(self):
        self.assertIsNotNone(parse_imazing.parse_date("2024-11-02 08:15:03"))
        self.assertIsNotNone(parse_imazing.parse_date("02/11/2024 08:15:03"))
        self.assertIsNotNone(parse_imazing.parse_date("11/02/2024 8:15:03 AM"))
        self.assertIsNotNone(parse_imazing.parse_date("2024-11-02T08:15:03+05:30"))
        self.assertIsNone(parse_imazing.parse_date("yesterday"))

    def test_fb_html_dates(self):
        self.assertIsNotNone(parse_messenger_html.parse_fb_date("Nov 05, 2024 9:15:03 PM"))
        self.assertIsNotNone(parse_messenger_html.parse_fb_date("Tuesday, November 5, 2024 at 9:15 PM UTC+05:30"))
        self.assertIsNotNone(parse_messenger_html.parse_fb_date("Nov 05, 2024, 9:15 PM"))

    def test_fb_html_thread(self):
        subject = {"display_name": "Nuwan Perera", "aliases": ["Nuwan Perera"],
                   "names": {"messenger": ["Nuwan Perera"]}}
        msgs, notes = parse_messenger_html.parse_messenger_html(
            os.path.join(FIX, "ingest", "fb_html"), subject, {"subjects": {}})
        self.assertEqual(len(msgs), 4)
        self.assertEqual(sum(1 for m in msgs if m["speaker"] == "subject"), 2)
        self.assertEqual(msgs[0]["correspondent"], "Rohan Fernando")
        self.assertTrue(any(m["media_ref"].endswith("1234_n.jpg") for m in msgs))
        self.assertIn("භාර", msgs[-1]["text"])          # mojibake repaired
        self.assertEqual(notes, [])

    def test_profile_facts_unit(self):
        facts, skipped = profile_facts.facts_from_file(
            os.path.join(FIX, "ingest", "profile_information.json"), "nuwan")
        self.assertIn("emails", skipped)
        self.assertIn("phone_numbers", skipped)
        self.assertTrue(any(f["text"] == "Birthday: 1990-03-15" for f in facts))


if __name__ == "__main__":
    unittest.main()
