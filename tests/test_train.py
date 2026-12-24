"""GPU-free tests of train/: data prep, plan, canaries, export commands, smoke payloads, notebook."""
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
sys.path.insert(0, os.path.join(IPERSONA, "train"))
sys.path.insert(0, os.path.join(IPERSONA, "pipeline"))

import config          # noqa: E402
import data            # noqa: E402
import canaries        # noqa: E402
import merge_export    # noqa: E402
import smoke_chat      # noqa: E402
import unsloth_qlora   # noqa: E402
import queue_persona   # noqa: E402


class Dataset(unittest.TestCase):
    """A real dataset built from the synthetic WhatsApp fixture, once for all tests."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ipersona-train-")
        msgs = os.path.join(cls.tmp, "m.jsonl")
        subprocess.run([sys.executable, os.path.join(IPERSONA, "pipeline", "parse_whatsapp.py"),
                        "--subject", "owner", "--input", os.path.join(FIX, "whatsapp_long.txt"),
                        "--output", msgs], check=True, capture_output=True, cwd=IPERSONA)
        subprocess.run([sys.executable, os.path.join(IPERSONA, "pipeline", "build_windows.py"),
                        "--subject", "owner", "--consent-confirmed", "--input", msgs,
                        "--outdir", os.path.join(cls.tmp, "ds"), "--holdout-days", "0", "--stride", "1"],
                       check=True, capture_output=True, cwd=IPERSONA)
        cls.train = os.path.join(cls.tmp, "ds", "train.jsonl")
        cls.val = os.path.join(cls.tmp, "ds", "val.jsonl")
        cls.windows = data.read_windows(cls.train)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


class TestData(Dataset):
    def test_windows_validate(self):
        self.assertGreater(len(self.windows), 50)
        self.assertEqual(data.validate(self.windows), [])

    def test_validate_catches_bad_windows(self):
        bad = [{"messages": []},
               {"messages": [{"role": "user", "content": "hi"}]},
               {"messages": [{"role": "user", "content": "hi"}, {"role": "system", "content": "x"},
                             {"role": "assistant", "content": "y"}]}]
        problems = data.validate(bad)
        self.assertEqual(len(problems), 3)

    def test_prepare_trims_trailing_other_and_merges_runs(self):
        msgs = [{"role": "system", "content": "card"},
                {"role": "user", "content": "a"}, {"role": "user", "content": "b"},
                {"role": "assistant", "content": "c"}, {"role": "user", "content": "d"}]
        out = data.prepare([{"messages": msgs}], supports_system=True)[0]["messages"]
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant"])
        self.assertEqual(out[1]["content"], "a\nb")

    def test_prepare_folds_system_for_gemma(self):
        msgs = [{"role": "system", "content": "CARD"}, {"role": "user", "content": "a"},
                {"role": "assistant", "content": "c"}]
        out = data.prepare([{"messages": msgs}], supports_system=False)[0]["messages"]
        self.assertEqual([m["role"] for m in out], ["user", "assistant"])
        self.assertTrue(out[0]["content"].startswith("CARD\n\na"))

    def test_prepare_user_first_for_gemma(self):
        msgs = [{"role": "system", "content": "card"}, {"role": "assistant", "content": "hi"},
                {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
        out = data.prepare([{"messages": msgs}], supports_system=True, user_first=True)[0]["messages"]
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant"])
        same = data.prepare([{"messages": msgs}], supports_system=True)[0]["messages"]      # ChatML keeps it
        self.assertEqual(same[1]["role"], "assistant")
        only_subject = [{"role": "system", "content": "c"}, {"role": "assistant", "content": "x"}]
        self.assertEqual(data.prepare([{"messages": only_subject}], True, user_first=True), [])
        self.assertTrue(config.TEMPLATES["gemma-4"]["user_first"])
        self.assertFalse(config.TEMPLATES["chatml"].get("user_first", False))

    def test_stats_and_steps(self):
        st = data.stats(self.windows)
        self.assertEqual(st["windows"], len(self.windows))
        self.assertGreater(st["subject_turns"], 0)
        self.assertEqual(data.estimate_steps(400, 1, 2, 8), 25)
        self.assertEqual(data.estimate_steps(10, 2, 2, 8), 2)

    def test_plain_text_skips_system(self):
        text = data.plain_text(self.windows)
        self.assertNotIn("You are", text)
        self.assertTrue(text)


class TestConfig(unittest.TestCase):
    def test_every_base_has_a_known_template(self):
        for key, b in config.BASES.items():
            self.assertIn(b["template"], config.TEMPLATES, key)
            self.assertIn("repo", b)
        self.assertIn(config.DEFAULT_BASE, config.BASES)

    def test_resolve_ad_hoc_repo(self):
        self.assertEqual(config.resolve_base("google/gemma-4-E2B")["template"], "gemma-4")   # <|turn> tokens
        self.assertTrue(config.resolve_base("google/gemma-4-E2B")["multimodal"])
        self.assertEqual(config.resolve_base("google/gemma-3-4b-it")["template"], "gemma")
        self.assertEqual(config.BASES["gemma-4-e4b"]["template"], "gemma-4")
        self.assertEqual(config.TEMPLATES["gemma-4"]["response_part"], "<|turn>model\n")
        self.assertTrue(config.TEMPLATES["gemma-4"]["supports_system"])
        self.assertEqual(config.resolve_base("Qwen/Qwen3-8B")["template"], "chatml")
        self.assertEqual(config.resolve_base("mistralai/Mistral-Nemo-Base-2407")["template"], "mistral")
        self.assertEqual(config.resolve_base("dolphin-llama3.1-8b")["repo"], "dphn/Dolphin3.0-Llama3.1-8B")
        self.assertEqual(config.resolve_base("dolphin-llama3.1-8b")["template"], "chatml")   # model card: ChatML

    def test_profiles(self):
        self.assertEqual(config.PROFILES["first"]["r"], 32)
        self.assertEqual(config.PROFILES["second"]["epochs"], 2)


class TestPlan(Dataset):
    def test_dry_run_writes_plan_without_gpu_libs(self):
        out = os.path.join(self.tmp, "out")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = unsloth_qlora.main(["--train", self.train, "--val", self.val, "--outdir", out,
                                     "--base", "gemma-4-e4b", "--profile", "second", "--dry-run"])
        self.assertEqual(rc, 0, buf.getvalue())
        plan = json.load(open(os.path.join(out, "run_config.json"), encoding="utf-8"))
        self.assertEqual(plan["template"], "gemma-4")
        self.assertEqual(plan["profile"]["r"], 16)
        self.assertEqual(plan["problems"], [])
        self.assertGreater(plan["estimated_steps"], 0)
        self.assertIn("Base model", buf.getvalue())

    def test_overrides_and_missing_file(self):
        out = os.path.join(self.tmp, "out2")
        with redirect_stdout(io.StringIO()):
            rc = unsloth_qlora.main(["--train", self.train, "--outdir", out, "--dry-run",
                                     "--epochs", "3", "--r", "8", "--limit", "20"])
        self.assertEqual(rc, 0)
        plan = json.load(open(os.path.join(out, "run_config.json"), encoding="utf-8"))
        self.assertEqual(plan["profile"]["epochs"], 3.0)
        self.assertEqual(plan["profile"]["r"], 8)
        self.assertEqual(plan["train_stats"]["windows"], 20)
        self.assertEqual(unsloth_qlora.main(["--train", "/nope.jsonl", "--outdir", out, "--dry-run"]), 2)


class TestCanaries(Dataset):
    def test_canaries_are_unique_and_planted_in_subject_turns_only(self):
        cs = canaries.make_canaries(5, 11)
        self.assertEqual(len(set(cs)), 5)
        self.assertEqual(cs, canaries.make_canaries(5, 11))          # deterministic
        windows = data.read_windows(self.train)
        before = [[m["content"] for m in w["messages"] if m["role"] != "assistant"] for w in windows]
        placed = canaries.plant(windows, cs, 3, 11)
        after = [[m["content"] for m in w["messages"] if m["role"] != "assistant"] for w in windows]
        self.assertEqual(before, after)                                # other turns untouched
        for c in cs:
            self.assertEqual(len(placed[c]), 3)
            hits = sum(1 for w in windows for m in w["messages"]
                       if m["role"] == "assistant" and c in m["content"])
            self.assertEqual(hits, 3)
        self.assertEqual(data.validate(windows), [])

    def test_command_line(self):
        out = os.path.join(self.tmp, "train.canary.jsonl")
        rec = os.path.join(self.tmp, "canaries.json")
        with redirect_stdout(io.StringIO()):
            rc = canaries.main(["--train", self.train, "--output", out, "--record", rec])
        self.assertEqual(rc, 0)
        record = json.load(open(rec, encoding="utf-8"))
        self.assertEqual(len(record["canaries"]), 5)
        text = open(out, encoding="utf-8").read()
        for c in record["canaries"]:
            self.assertIn(c, text)


class TestExportAndSmoke(Dataset):
    def test_gguf_commands(self):
        cmds = merge_export.gguf_commands("/llama", "/m", "/o", "ip", "/o/txt")
        self.assertIn("convert_hf_to_gguf.py", cmds[0][1])
        self.assertEqual(cmds[1][0], "/llama/build/bin/llama-imatrix")
        self.assertIn("Q4_K_M", cmds[2])
        self.assertIn("--imatrix", cmds[2])
        self.assertIn("--jinja", cmds[3])
        no_im = merge_export.gguf_commands("/llama", "/m", "/o", "ip", None)
        self.assertEqual(len(no_im), 3)
        self.assertNotIn("--imatrix", no_im[1])

    def test_merge_dry_run(self):
        adapter = os.path.join(self.tmp, "adapter")
        os.makedirs(adapter, exist_ok=True)
        with open(os.path.join(adapter, "adapter_config.json"), "w") as f:
            json.dump({"base_model_name_or_path": "dphn/Dolphin3.0-Llama3.1-8B"}, f)
        self.assertEqual(merge_export.read_adapter_base(adapter), "dphn/Dolphin3.0-Llama3.1-8B")
        env = dict(os.environ)
        env.pop("HF_REPO", None)
        env.pop("LLAMA_CPP", None)
        r = subprocess.run([sys.executable, os.path.join(IPERSONA, "train", "merge_export.py"),
                            "--adapter", adapter, "--outdir", os.path.join(self.tmp, "exp"),
                            "--val", self.val, "--gguf", "--dry-run"],
                           capture_output=True, text=True, cwd=IPERSONA, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[dry-run] merge", r.stdout)
        self.assertIn("llama-quantize", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "exp", "imatrix_text.txt")))

    def test_smoke_request_and_dry_run(self):
        body = smoke_chat.build_request("m", "SYS", "hi", [])
        self.assertEqual(body["messages"][0], {"role": "system", "content": "SYS"})
        self.assertEqual(body["temperature"], 0.9)
        self.assertEqual(body["min_p"], 0.05)
        self.assertEqual(len(smoke_chat.PROMPTS), 10)
        out = os.path.join(self.tmp, "smoke.json")
        with redirect_stdout(io.StringIO()):
            rc = smoke_chat.main(["--dry-run", "--output", out, "--subject", "Nuwan"])
        self.assertEqual(rc, 0)
        res = json.load(open(out, encoding="utf-8"))
        self.assertEqual(len(res["results"]), 10)
        self.assertIn("You are Nuwan", res["system"])


class TestQueue(Dataset):
    def test_slug_and_base_parsing(self):
        self.assertEqual(queue_persona.slug("Chathu Dilki"), "chathu_dilki")
        self.assertEqual(queue_persona.slug("Ñandú  (2)"), "nandu_2")
        p = os.path.join(self.tmp, "stats.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write("# x\n\n- **Base model: `gemma-4`**\n")
        self.assertEqual(queue_persona.base_from_stats(p), "gemma-4-e4b")
        with open(p, "w", encoding="utf-8") as f:
            f.write("- **Base model: `dolphin3.0-llama3.1-8b`**\n")
        self.assertEqual(queue_persona.base_from_stats(p), "dolphin-llama3.1-8b")
        self.assertIsNone(queue_persona.base_from_stats(os.path.join(self.tmp, "nope.md")))

    def test_queue_writes_bundle_and_sheet(self):
        root = os.path.join(self.tmp, "root")
        out = os.path.join(root, "out", "Test Person")
        os.makedirs(os.path.join(out, "dataset"))
        shutil.copy(self.train, os.path.join(out, "dataset", "train.jsonl"))
        shutil.copy(self.val, os.path.join(out, "dataset", "val.jsonl"))
        with open(os.path.join(out, "stats.md"), "w", encoding="utf-8") as f:
            f.write("- **Base model: `gemma-4`**\n")
        with open(os.path.join(out, "style_card.txt"), "w", encoding="utf-8") as f:
            f.write("short lines, lowercase\n")
        with open(os.path.join(out, "subjects.json"), "w", encoding="utf-8") as f:
            json.dump({"owner_name": "Owner Name", "subjects": {"Test Person": {"display_name": "Tess", "relations": {"Owner Name": "sister"}}}}, f)
        with redirect_stdout(io.StringIO()):
            rc = queue_persona.main(["--person", "Test Person", "--root", root])
        self.assertEqual(rc, 0)
        up = os.path.join(out, "upload")
        for name in ("train.canary.jsonl", "val.jsonl", "style_card.txt", "canaries.json"):
            self.assertTrue(os.path.exists(os.path.join(up, name)), name)
        sheet = open(os.path.join(out, "TRAIN-TEST_PERSON.md"), encoding="utf-8").read()
        self.assertIn("--base gemma-4-e4b", sheet)
        self.assertIn('--subject "Tess" --correspondent "Owner Name" --relation "sister"', sheet)
        self.assertIn("ipersona-test_person", sheet)
        self.assertIn("First Gemma 4 run", sheet)
        plan = json.load(open(os.path.join(out, "train-plan", "run_config.json"), encoding="utf-8"))
        self.assertEqual(plan["template"], "gemma-4")
        # second run re-uses the canaries; --base overrides stats.md
        with redirect_stdout(io.StringIO()):
            rc = queue_persona.main(["--person", "Test Person", "--root", root, "--base", "dolphin-llama3.1-8b"])
        self.assertEqual(rc, 0)
        self.assertIn("--base dolphin-llama3.1-8b", open(os.path.join(out, "TRAIN-TEST_PERSON.md"), encoding="utf-8").read())


class TestNotebook(unittest.TestCase):
    def test_notebook_is_valid_and_generated(self):
        nb_path = os.path.join(IPERSONA, "train", "kaggle_notebook.ipynb")
        nb = json.load(open(nb_path, encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        code = "".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
        self.assertIn("unsloth_qlora.py", code)
        self.assertIn("--batch 1", code)
        self.assertNotIn("hf_", code.replace("hf_xxx", ""))     # no token in the notebook


if __name__ == "__main__":
    unittest.main()
