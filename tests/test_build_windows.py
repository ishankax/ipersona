"""Tests for window building, on synthetic fixtures only.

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
PIPELINE = os.path.join(os.path.dirname(HERE), "pipeline")
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, PIPELINE)

import common  # noqa: E402
import build_windows  # noqa: E402
import parse_whatsapp  # noqa: E402


def msg(ts, speaker, text, chat_id="chat1", correspondent="Kamani Silva"):
    return {
        "ts": ts, "channel": "whatsapp", "correspondent": correspondent,
        "speaker": speaker, "text": text, "media_ref": "",
        "chat_id": chat_id, "is_group": False,
    }


class TestBurstMerge(unittest.TestCase):
    def test_same_speaker_within_window_merged(self):
        turns = build_windows.merge_bursts(
            [msg(100, "subject", "one"), msg(120, "subject", "two")], 90)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["text"], "one\ntwo")

    def test_same_speaker_outside_window_not_merged(self):
        turns = build_windows.merge_bursts(
            [msg(100, "subject", "one"), msg(300, "subject", "two")], 90)
        self.assertEqual(len(turns), 2)

    def test_exactly_at_boundary_merged(self):
        turns = build_windows.merge_bursts(
            [msg(100, "subject", "one"), msg(190, "subject", "two")], 90)
        self.assertEqual(len(turns), 1)

    def test_different_speaker_not_merged(self):
        turns = build_windows.merge_bursts(
            [msg(100, "subject", "one"), msg(110, "other", "two")], 90)
        self.assertEqual(len(turns), 2)

    def test_different_chat_not_merged(self):
        turns = build_windows.merge_bursts(
            [msg(100, "subject", "one", chat_id="a"),
             msg(110, "subject", "two", chat_id="b")], 90)
        self.assertEqual(len(turns), 2)

    def test_media_refs_collected(self):
        m1 = msg(100, "other", "")
        m1["media_ref"] = "a.jpg"
        m2 = msg(110, "other", "")
        m2["media_ref"] = "b.jpg"
        turns = build_windows.merge_bursts([m1, m2], 90)
        self.assertEqual(len(turns), 1)
        self.assertIn("a.jpg", turns[0]["media_ref"])
        self.assertIn("b.jpg", turns[0]["media_ref"])

    def test_burst_keeps_first_timestamp_and_tracks_end(self):
        turns = build_windows.merge_bursts(
            [msg(100, "subject", "one"), msg(120, "subject", "two")], 90)
        self.assertEqual(turns[0]["ts"], 100)
        self.assertEqual(turns[0]["end_ts"], 120)


class TestWindows(unittest.TestCase):
    def make_turns(self, n=30):
        return [
            msg(1000 + i * 60, "subject" if i % 2 == 0 else "other",
                "msg {}".format(i))
            for i in range(n)
        ]

    def test_window_size_between_12_and_24(self):
        windows = build_windows.cut_windows(self.make_turns(40), "Nuwan",
                                            "partner")
        self.assertGreater(len(windows), 0)
        for w in windows:
            self.assertGreaterEqual(w["n_turns"], 12)
            self.assertLessEqual(w["n_turns"], 24)

    def test_token_limit_respected(self):
        windows = build_windows.cut_windows(self.make_turns(40), "Nuwan",
                                            "partner", max_tokens=200)
        for w in windows:
            self.assertLessEqual(w["tokens"], 200)

    def test_windows_contain_a_subject_turn(self):
        turns = [msg(1000 + i * 60, "other", "msg {}".format(i))
                 for i in range(30)]
        windows = build_windows.cut_windows(turns, "Nuwan", "partner")
        self.assertEqual(windows, [])

    def test_system_card_names_everything(self):
        windows = build_windows.cut_windows(self.make_turns(30), "Nuwan Perera",
                                            "partner")
        card = windows[0]["messages"][0]["content"]
        self.assertIn("Nuwan Perera", card)
        self.assertIn("Kamani Silva", card)
        self.assertIn("partner", card)
        self.assertIn("whatsapp", card)

    def test_prompt_uses_llama_template(self):
        windows = build_windows.cut_windows(self.make_turns(30), "Nuwan",
                                            "partner")
        prompt = windows[0]["prompt"]
        self.assertTrue(prompt.startswith("<|begin_of_text|>"))
        self.assertIn("<|start_header_id|>assistant<|end_header_id|>", prompt)
        self.assertIn("<|start_header_id|>user<|end_header_id|>", prompt)
        self.assertIn("<|eot|>", prompt)

    def test_subject_messages_are_the_training_targets(self):
        windows = build_windows.cut_windows(self.make_turns(30), "Nuwan",
                                            "partner")
        w = windows[0]
        self.assertGreater(len(w["subject_messages"]), 0)
        for text in w["subject_messages"]:
            self.assertTrue(text.startswith("msg"))

    def test_roles_alternate_correctly(self):
        windows = build_windows.cut_windows(self.make_turns(30), "Nuwan",
                                            "partner")
        roles = [m["role"] for m in windows[0]["messages"]]
        self.assertEqual(roles[0], "system")
        for a, b in zip(roles[1:], roles[2:]):
            self.assertNotEqual(a, b)


class TestSplit(unittest.TestCase):
    def windows(self):
        out = []
        for i in range(40):
            out.append({
                "correspondent": "A" if i < 20 else "B",
                "end_ts": 1735660000 - i * 86400 * 5,
                "start_ts": 1735660000 - i * 86400 * 5,
                "prompt": "x", "messages": [], "subject_messages": [],
                "relation": "friend", "channel": "whatsapp", "chat_id": "c",
                "n_turns": 12, "n_subject_turns": 6, "tokens": 100,
            })
        return out

    def test_all_four_splits_written(self):
        splits = build_windows.split_dataset(self.windows(), "Nuwan", lambda c: "friend")
        for name in ("train", "val", "holdout_latest_month",
                     "holdout_correspondent"):
            self.assertIn(name, splits)

    def test_latest_month_holdout_is_the_newest(self):
        splits = build_windows.split_dataset(self.windows(), "Nuwan", lambda c: "friend")
        self.assertGreater(len(splits["holdout_latest_month"]), 0)
        newest = max(x["end_ts"] for x in self.windows())
        for w in splits["holdout_latest_month"]:
            self.assertGreaterEqual(w["start_ts"], newest - 30 * 86400)

    def test_correspondent_holdout_is_one_whole_correspondent(self):
        splits = build_windows.split_dataset(self.windows(), "Nuwan", lambda c: "friend")
        holders = {w["correspondent"] for w in splits["holdout_correspondent"]}
        self.assertEqual(len(holders), 1)

    def test_train_and_val_are_disjoint(self):
        splits = build_windows.split_dataset(self.windows(), "Nuwan", lambda c: "friend")
        train_ids = {id(w) for w in splits["train"]}
        val_ids = {id(w) for w in splits["val"]}
        self.assertEqual(train_ids & val_ids, set())

    def test_split_is_deterministic(self):
        a = build_windows.split_dataset(self.windows(), "Nuwan", lambda c: "friend")
        b = build_windows.split_dataset(self.windows(), "Nuwan", lambda c: "friend")
        self.assertEqual([w["prompt"] for w in a["train"]],
                         [w["prompt"] for w in b["train"]])


class TestConsentGate(unittest.TestCase):
    """The script must refuse to build without --consent-confirmed."""

    def run_script(self, extra_args):
        return subprocess.run(
            [sys.executable, os.path.join(PIPELINE, "build_windows.py")]
            + extra_args,
            capture_output=True, text=True)

    def test_refuses_without_consent_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.jsonl")
            common.write_messages([msg(1, "subject", "hi")], src)
            result = self.run_script([
                "--subject", "owner", "--input", src,
                "--outdir", os.path.join(tmp, "out")])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("consent", (result.stderr + result.stdout).lower())
            self.assertFalse(os.path.exists(os.path.join(tmp, "out", "train.jsonl")))

    def test_runs_with_consent_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "in.jsonl")
            msgs = [msg(1000 + i * 60, "subject" if i % 2 == 0 else "other",
                        "msg {}".format(i)) for i in range(30)]
            common.write_messages(msgs, src)
            result = self.run_script([
                "--subject", "owner", "--consent-confirmed", "--input", src,
                "--outdir", os.path.join(tmp, "out")])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(os.path.exists(os.path.join(tmp, "out", "train.jsonl")))


class TestEndToEnd(unittest.TestCase):
    """Parse -> redact -> filter -> build, on the long fixture."""

    def test_full_pipeline_produces_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            parsed = os.path.join(tmp, "parsed.jsonl")
            r = subprocess.run(
                [sys.executable, os.path.join(PIPELINE, "parse_whatsapp.py"),
                 "--subject", "owner",
                 "--input", os.path.join(FIXTURES, "whatsapp_long.txt"),
                 "--output", parsed],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

            redacted = os.path.join(tmp, "red.jsonl")
            r = subprocess.run(
                [sys.executable, os.path.join(PIPELINE, "redact.py"),
                 "--input", parsed, "--output", redacted,
                 "--review", os.path.join(tmp, "review.jsonl")],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

            filtered = os.path.join(tmp, "filtered.jsonl")
            r = subprocess.run(
                [sys.executable, os.path.join(PIPELINE, "filter_people.py"),
                 "--input", redacted, "--output", filtered],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

            outdir = os.path.join(tmp, "ds")
            r = subprocess.run(
                [sys.executable, os.path.join(PIPELINE, "build_windows.py"),
                 "--subject", "owner", "--consent-confirmed",
                 "--input", filtered, "--outdir", outdir],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            for name in ("train", "val", "holdout_latest_month",
                         "holdout_correspondent"):
                path = os.path.join(outdir, name + ".jsonl")
                self.assertTrue(os.path.exists(path), name)
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        window = json.loads(line)
                        self.assertIn("prompt", window)
                        self.assertIn("messages", window)


if __name__ == "__main__":
    unittest.main()
