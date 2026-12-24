"""Tests for stats.py and tokenizer_cost.py, on synthetic fixtures only.

Run from the `ipersona/` directory:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(os.path.dirname(HERE), "pipeline")
RESEARCH = os.path.join(os.path.dirname(HERE), "docs", "research-results")
sys.path.insert(0, PIPELINE)

import common  # noqa: E402
import stats  # noqa: E402
import tokenizer_cost  # noqa: E402


def msg(ts, speaker, text, channel="whatsapp", correspondent="Kamani Silva",
        chat_id="c1"):
    return {
        "ts": ts, "channel": channel, "correspondent": correspondent,
        "speaker": speaker, "text": text, "media_ref": "",
        "chat_id": chat_id, "is_group": False,
    }


class TestStats(unittest.TestCase):
    def test_counts_split_by_speaker(self):
        messages = [
            msg(1000, "subject", "මම එන්නම්"),
            msg(1060, "other", "එන්න"),
            msg(1120, "subject", "machan"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertEqual(s["total"], 3)
        self.assertEqual(s["subject_total"], 2)
        self.assertEqual(s["other_total"], 1)

    def test_sinhala_share_of_subject_messages(self):
        messages = [
            msg(1000, "subject", "මම එන්නම්"),
            msg(1060, "subject", "machan"),
            msg(1120, "other", "එන්න"),
        ]
        s = stats.collect(messages, "Nuwan")
        # 1 of the subject's 2 messages has Sinhala script.
        self.assertAlmostEqual(s["subject_sinhala_share"], 0.5)

    def test_sinhala_share_ignores_other_peoples_sinhala(self):
        messages = [
            msg(1000, "subject", "machan"),
            msg(1060, "other", "එන්නම්"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertEqual(s["subject_sinhala_share"], 0.0)
        self.assertEqual(s["other_with_sinhala"], 1)

    def test_base_model_decision_below_threshold(self):
        model, _ = stats.decide_base_model(0.10)
        self.assertEqual(model, "dolphin3.0-llama3.1-8b")

    def test_base_model_decision_above_threshold(self):
        model, _ = stats.decide_base_model(0.20)
        self.assertEqual(model, "gemma-4")

    def test_base_model_decision_at_threshold(self):
        # Exactly 15% is not "above" 15%, so the Llama base wins.
        model, _ = stats.decide_base_model(0.15)
        self.assertEqual(model, "dolphin3.0-llama3.1-8b")

    def test_per_source_counts(self):
        messages = [
            msg(1000, "subject", "a", channel="whatsapp"),
            msg(1060, "subject", "b", channel="sms"),
            msg(1120, "subject", "c", channel="sms"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertEqual(s["per_source"]["whatsapp"], 1)
        self.assertEqual(s["per_source"]["sms"], 2)

    def test_per_year_counts(self):
        messages = [
            msg(1000000000, "subject", "a"),
            msg(1700000000, "subject", "b"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertEqual(sum(s["per_year"].values()), 2)
        self.assertEqual(sum(s["per_year_subject"].values()), 2)

    def test_emoji_rate(self):
        messages = [
            msg(1000, "subject", "machan 😀"),
            msg(1060, "subject", "plain"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertAlmostEqual(s["emoji_rate"], 0.5)

    def test_short_reply_share(self):
        messages = [
            msg(1000, "subject", "ow"),
            msg(1060, "subject", "this is a much longer message than ten"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertAlmostEqual(s["short_reply_share"], 0.5)

    def test_script_mix_counts(self):
        messages = [msg(1000, "subject", "abc අම්මා 123")]
        s = stats.collect(messages, "Nuwan")
        self.assertEqual(s["script_mix_counts"]["latin"], 3)
        self.assertEqual(s["script_mix_counts"]["digit"], 3)
        self.assertGreater(s["script_mix_counts"]["sinhala"], 0)

    def test_burst_stats(self):
        messages = [
            msg(1000, "subject", "one"),
            msg(1030, "subject", "two"),
            msg(1060, "subject", "three"),
            msg(5000, "other", "later"),
        ]
        s = stats.collect(messages, "Nuwan")
        self.assertEqual(s["bursts"]["bursts"], 2)
        self.assertEqual(s["bursts"]["multi_message_bursts"], 1)
        self.assertEqual(s["bursts"]["largest_burst"], 3)

    def test_report_contains_the_decision(self):
        messages = [msg(1000 + i * 60, "subject", "මම එන්නම්")
                    for i in range(10)]
        s = stats.collect(messages, "Nuwan")
        report = stats.render(s, "Nuwan", "owner")
        self.assertIn("Sinhala script", report)
        self.assertIn("gemma-4", report)
        self.assertIn("Nuwan", report)

    def test_empty_corpus_does_not_crash(self):
        s = stats.collect([], "Nuwan")
        self.assertEqual(s["total"], 0)
        report = stats.render(s, "Nuwan", "owner")
        self.assertIn("Sinhala script", report)


class TestTokenizerCost(unittest.TestCase):
    def test_samples_file_loads(self):
        self.assertTrue(os.path.isfile(tokenizer_cost.TOK_SAMPLES),
                        "tok-samples.txt should exist")
        measure_tok = tokenizer_cost.load_measure_tok()
        buckets = measure_tok.load_samples(tokenizer_cost.TOK_SAMPLES)
        for lang in tokenizer_cost.LANGS:
            self.assertGreater(len(buckets[lang]), 0, lang)

    def test_measure_tok_is_reused_not_copied(self):
        """The script must import the sandbox's helper, not reimplement it."""
        module = tokenizer_cost.load_measure_tok()
        self.assertTrue(hasattr(module, "fetch"))
        self.assertTrue(hasattr(module, "load_samples"))

    def test_own_messages_bucketed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.jsonl")
            common.write_messages([
                msg(1000, "subject", "මම එන්නම්"),
                msg(1060, "subject", "machan kohedha"),
                msg(1120, "subject", "good morning everyone"),
            ], path)
            buckets = tokenizer_cost.bucket_own_messages(path)
            self.assertEqual(len(buckets["sinhala"]), 1)
            self.assertEqual(len(buckets["singlish"]), 1)
            self.assertEqual(len(buckets["english"]), 1)

    def test_no_model_weights_downloaded(self):
        """Only tokenizer.json is fetched — never a weight file."""
        import ast
        with open(MEASURE_TOK_SOURCE, encoding="utf-8") as f:
            tree = ast.parse(f.read())

        # Docstrings are string literals too, but they only *describe* the
        # behaviour; the check is about what the code can actually fetch.
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                body = getattr(node, "body", [])
                if body and isinstance(body[0], ast.Expr) and \
                        isinstance(body[0].value, ast.Constant) and \
                        isinstance(body[0].value.value, str):
                    docstrings.add(id(body[0].value))

        literals = [node.value for node in ast.walk(tree)
                    if isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in docstrings]
        code = " ".join(literals)
        self.assertNotIn("trust_remote_code", code)
        for forbidden in (".safetensors", ".bin", "pytorch_model", "config.json"):
            self.assertNotIn(forbidden, code)
        # The only file it fetches is the tokenizer vocabulary.
        self.assertIn("tokenizer.json", code)


MEASURE_TOK_SOURCE = os.path.join(RESEARCH, "measure_tok.py")


class TestRequirements(unittest.TestCase):
    def test_requirements_lists_tokenizers_with_reason(self):
        path = os.path.join(PIPELINE, "requirements.txt")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("tokenizers", text)
        self.assertIn("#", text)  # a one-line reason is present


if __name__ == "__main__":
    unittest.main()
