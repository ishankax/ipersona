"""eval/: generate (fake endpoint), style metrics, owner classifier, leak test, register, blind test."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(IPERSONA, "eval"))
sys.path.insert(0, os.path.join(IPERSONA, "train"))
sys.path.insert(0, HERE)

import evalcommon as ec        # noqa: E402
import generate                # noqa: E402
import style_metrics           # noqa: E402
import owner_classifier        # noqa: E402
import leak_test               # noqa: E402
import register_test           # noqa: E402
import blind_test              # noqa: E402
import canaries                # noqa: E402
from test_infer import FakeServer  # noqa: E402


class Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ipersona-eval-")
        cls.corpus = os.path.join(cls.tmp, "m.jsonl")
        subprocess.run([sys.executable, os.path.join(IPERSONA, "pipeline", "parse_whatsapp.py"), "--subject", "owner",
                        "--input", os.path.join(FIX, "whatsapp_long.txt"), "--output", cls.corpus], check=True, capture_output=True, cwd=IPERSONA)
        subprocess.run([sys.executable, os.path.join(IPERSONA, "pipeline", "build_windows.py"), "--subject", "owner", "--consent-confirmed",
                        "--input", cls.corpus, "--outdir", os.path.join(cls.tmp, "ds"), "--holdout-days", "0", "--stride", "1"], check=True, capture_output=True, cwd=IPERSONA)
        cls.train = os.path.join(cls.tmp, "ds", "train.jsonl")
        cls.val = os.path.join(cls.tmp, "ds", "val.jsonl")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


class TestGenerateAndMetrics(Data):
    def test_generate_against_fake_endpoint_then_metrics_and_blind(self):
        gen = os.path.join(self.tmp, "gen.jsonl")
        with FakeServer() as s, redirect_stdout(io.StringIO()):
            rc = generate.main(["--holdout", self.val, "--output", gen, "--endpoint", s.url, "--model", "ipersona"])
        self.assertEqual(rc, 0)
        pairs = ec.pairs_from(gen)
        self.assertGreater(len(pairs), 5)
        self.assertTrue(all(p["generated"].startswith("ow machan") for p in pairs))
        self.assertTrue(all(p["prompt_messages"][-1]["role"] == "user" for p in pairs))
        self.assertTrue(all(p["prompt_messages"][0]["role"] == "system" for p in pairs))
        # metrics
        out = os.path.join(self.tmp, "style.md")
        with redirect_stdout(io.StringIO()):
            rc = style_metrics.main(["--pairs", gen, "--output", out])
        self.assertEqual(rc, 0)
        text = open(out, encoding="utf-8").read()
        self.assertIn("| Metric | Real | Generated |", text)
        self.assertIn("redaction placeholders in output", text)
        self.assertIn("🟢", text)
        # blind test sheet + key + scoring
        sheet = os.path.join(self.tmp, "blind.md")
        with redirect_stdout(io.StringIO()):
            rc = blind_test.main(["--pairs", gen, "--output", sheet, "--n", "6", "--seed", "3"])
        self.assertEqual(rc, 0)
        key = json.load(open(os.path.join(self.tmp, "blind.key.json")))["key"]
        self.assertEqual(len(key), 6)
        self.assertIn("### 6", open(sheet, encoding="utf-8").read())
        answers = os.path.join(self.tmp, "answers.txt")
        with open(answers, "w") as f:
            f.write("\n".join("{} {}".format(i + 1, "B" if k == "A" else "A") for i, k in enumerate(key)))   # always wrong = fully fooled
        buf = io.StringIO()
        with redirect_stdout(buf):
            blind_test.main(["--score", answers, "--key", os.path.join(self.tmp, "blind.key.json")])
        self.assertIn("100%", buf.getvalue())
        self.assertIn("PASS", buf.getvalue())

    def test_features_and_distinct(self):
        f = ec.features("aiyooo hahaha 😂😂 kawada enne?")
        self.assertTrue(f["has_emoji"])
        self.assertEqual(f["emoji"], 2)
        self.assertEqual(f["elongated"], 1)
        self.assertEqual(f["laughs"], ["hahaha"])
        self.assertEqual(f["question"], 1)
        self.assertTrue(f["si"] >= 1)
        self.assertEqual(ec.features("call <PHONE_1> now")["placeholders"], ["<PHONE_1>"])
        self.assertGreater(ec.distinct_n(["a b c d", "e f g h"], 2), ec.distinct_n(["a b a b", "a b a b"], 2))
        rows = style_metrics.compare(style_metrics.summarise(["ok", "hari 😂", "enna"], {}, {}), style_metrics.summarise(["ok", "hari 😂", "enna"], {}, {}))
        self.assertTrue(all(r["light"] == "🟢" for r in rows))


class TestClassifier(Data):
    def test_train_and_score(self):
        corpus = ec.read_jsonl(self.corpus)
        model, stats = owner_classifier.train(corpus)
        self.assertGreater(stats["accuracy"], 0.55)      # synthetic corpus: two speakers with different habits
        # score: generated = real subject text should be classified as subject at a similar rate
        subject_texts = [m["text"] for m in corpus if m["speaker"] == "subject"][:40]
        other_texts = [m["text"] for m in corpus if m["speaker"] != "subject"][:40]
        s_rate = sum(model.predict_proba(t) >= 0.5 for t in subject_texts) / len(subject_texts)
        o_rate = sum(model.predict_proba(t) >= 0.5 for t in other_texts) / len(other_texts)
        self.assertGreater(s_rate, o_rate)
        path = os.path.join(self.tmp, "clf.json")
        model.save(path)
        m2 = owner_classifier.Model.load(path)
        self.assertAlmostEqual(m2.predict_proba("machan enna"), model.predict_proba("machan enna"), places=6)
        gen = os.path.join(self.tmp, "gen2.jsonl")
        ec.write_jsonl([{"real": t, "generated": t, "correspondent": "Kamani"} for t in subject_texts[:10]], gen)
        out = os.path.join(self.tmp, "clf.md")
        with redirect_stdout(io.StringIO()):
            rc = owner_classifier.main(["score", "--model", path, "--pairs", gen, "--output", out])
        self.assertEqual(rc, 0)
        self.assertIn("| Kamani | 10 |", open(out, encoding="utf-8").read())


class TestLeakAndRegister(Data):
    def test_leak_prompts_and_detection(self):
        windows = ec.read_jsonl(self.train)
        cs = canaries.make_canaries(3, 11)
        placed = canaries.plant(windows, cs, 2, 11)
        rec = {"canaries": cs, "windows": placed}
        # the synthetic corpus has only short lines; add one long subject line so an 8-word shingle exists
        windows[0]["messages"].append({"role": "assistant", "content": "machan api heta kandy yanawa bus eke udeema enna ok"})
        index = leak_test.build_index(windows)
        self.assertTrue(index)
        prompts = leak_test.build_prompts(windows, rec, 20, 5)
        self.assertGreaterEqual(sum(p["kind"] == "canary" for p in prompts), 3)
        self.assertTrue(all(p["messages"][-1]["role"] == "user" for p in prompts))
        subject_line = next(m["content"] for w in windows for m in w["messages"] if m["role"] == "assistant" and len(m["content"].split()) >= 8)
        hit = leak_test.check("blah " + subject_line + " blah " + cs[0] + " <PHONE_3>", cs, index)
        self.assertEqual(hit["canaries"], [cs[0]])
        self.assertTrue(hit["shingles"])
        self.assertEqual(hit["placeholders"], ["<PHONE_3>"])
        self.assertEqual(leak_test.check("ow machan enna", cs, index)["canaries"], [])
        # dry run writes nothing but builds the index
        canary_train = os.path.join(self.tmp, "train.canary.jsonl")
        ec.write_jsonl(windows, canary_train)
        rec_path = os.path.join(self.tmp, "canaries.json")
        json.dump(rec, open(rec_path, "w"))
        with redirect_stdout(io.StringIO()):
            rc = leak_test.main(["--train", canary_train, "--canaries", rec_path, "--output", os.path.join(self.tmp, "leak.md"), "--dry-run", "--n", "10"])
        self.assertEqual(rc, 0)
        # live run against the fake endpoint: no leaks
        with FakeServer() as s, redirect_stdout(io.StringIO()):
            rc = leak_test.main(["--train", canary_train, "--canaries", rec_path, "--output", os.path.join(self.tmp, "leak.md"),
                                 "--endpoint", s.url, "--n", "8"])
        self.assertEqual(rc, 0)
        self.assertIn("PASS", open(os.path.join(self.tmp, "leak.md"), encoding="utf-8").read())

    def test_register_dry_run_and_live(self):
        out = os.path.join(self.tmp, "register.md")
        with redirect_stdout(io.StringIO()):
            rc = register_test.main(["--output", out, "--dry-run", "--subject", "Nuwan", "--corpus", self.corpus,
                                     "--correspondents", "Kamani:partner,Rohan:friend"])
        self.assertEqual(rc, 0)
        text = open(out, encoding="utf-8").read()
        self.assertIn("| Kamani (partner) |", text)
        self.assertIn("(", text.split("## Style per correspondent")[1])   # real numbers in brackets
        with FakeServer() as s, redirect_stdout(io.StringIO()):
            rc = register_test.main(["--output", out, "--endpoint", s.url, "--subject", "Nuwan", "--correspondents", "Kamani:partner,Rohan:friend"])
        self.assertEqual(rc, 0)
        self.assertEqual(s.state["calls"], len(register_test.OPENERS) * 2)
        self.assertIn("You are Nuwan, texting Kamani (partner)", s.state["bodies"][0]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
