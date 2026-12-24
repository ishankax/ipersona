"""augment.py: other-party turns get respelled, subject turns are byte-identical."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(IPERSONA, "singlish"))
sys.path.insert(0, os.path.join(IPERSONA, "pipeline"))

import augment    # noqa: E402
import common     # noqa: E402

ALIAS = {"kewada": "kawada", "kawda": "kawada", "kawada": "kawada",
         "mokadha": "mokada", "mkd": "mokada", "mokada": "mokada"}


def msg(ts, speaker, text):
    return {"ts": ts, "channel": "whatsapp", "correspondent": "Kamani Silva",
            "speaker": speaker, "text": text, "media_ref": "", "chat_id": "c", "is_group": False}


class TestAugment(unittest.TestCase):
    def setUp(self):
        self.messages = [msg(i, "subject" if i % 2 else "other",
                             "Kawada enne? mokada karanne 😂 kewada") for i in range(200)]

    def test_subject_turns_are_byte_identical(self):
        out, changed = augment.augment(self.messages, ALIAS, rate=1.0, seed=3)
        for before, after in zip(self.messages, out):
            if before["speaker"] == "subject":
                self.assertEqual(json.dumps(before, ensure_ascii=False, sort_keys=True),
                                 json.dumps(after, ensure_ascii=False, sort_keys=True))
                self.assertNotIn("augmented", after)
        self.assertGreater(changed, 0)

    def test_other_turns_change_with_rate_one_and_keep_case(self):
        out, changed = augment.augment(self.messages, ALIAS, rate=1.0, seed=3)
        others = [m for m in out if m["speaker"] == "other"]
        self.assertEqual(changed, len(others))
        for m in others:
            self.assertNotEqual(m["text"], "Kawada enne? mokada karanne 😂 kewada")
            self.assertTrue(m["augmented"])
            first = m["text"].split()[0]
            self.assertTrue(first[0].isupper(), first)          # case kept
            self.assertIn("😂", m["text"])                       # emoji kept
            self.assertIn("enne?", m["text"])                    # unknown words kept

    def test_rate_zero_changes_nothing(self):
        out, changed = augment.augment(self.messages, ALIAS, rate=0.0, seed=3)
        self.assertEqual(changed, 0)
        self.assertEqual([m["text"] for m in out], [m["text"] for m in self.messages])

    def test_seed_is_reproducible(self):
        a, _ = augment.augment(self.messages, ALIAS, rate=0.5, seed=7)
        b, _ = augment.augment(self.messages, ALIAS, rate=0.5, seed=7)
        self.assertEqual([m["text"] for m in a], [m["text"] for m in b])

    def test_clusters(self):
        groups = augment.clusters(ALIAS)
        self.assertEqual(groups["kawada"], ["kawada", "kawda", "kewada"])

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = os.path.join(tmp, "in.jsonl")
            lex = os.path.join(tmp, "lexicon.json")
            out = os.path.join(tmp, "out.jsonl")
            common.write_messages(self.messages, corpus)
            with open(lex, "w", encoding="utf-8") as f:
                json.dump({"alias": ALIAS, "per_speaker_variants": {}}, f)
            r = subprocess.run([sys.executable, os.path.join(IPERSONA, "singlish", "augment.py"),
                                "--input", corpus, "--lexicon", lex, "--output", out,
                                "--rate", "1", "--seed", "1"],
                               capture_output=True, text=True, cwd=IPERSONA)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("subject messages untouched", r.stdout)
            rows = common.read_messages(out)
            self.assertEqual(len(rows), 200)


if __name__ == "__main__":
    unittest.main()
