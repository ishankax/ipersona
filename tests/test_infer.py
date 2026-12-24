"""infer/: client, smoke test and wake against a fake OpenAI-compatible server; cost model; scripts."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
INFER = os.path.join(IPERSONA, "infer")
sys.path.insert(0, INFER)
sys.path.insert(0, os.path.join(INFER, "hf_endpoint"))

import client as common      # noqa: E402
import cost_model  # noqa: E402
import smoke_test  # noqa: E402
import wake        # noqa: E402


class FakeServer:
    """Answers /v1/chat/completions like vLLM; the first N requests return 503 (waking up)."""

    def __init__(self, fail_first: int = 0) -> None:
        state = {"calls": 0, "fail_first": fail_first, "bodies": [], "auth": []}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                state["bodies"].append(body)
                state["auth"].append(self.headers.get("Authorization"))
                state["calls"] += 1
                if state["calls"] <= state["fail_first"]:
                    self.send_response(503)
                    self.end_headers()
                    return
                user = body["messages"][-1]["content"]
                reply = {"id": "x", "object": "chat.completion", "model": body.get("model"),
                         "choices": [{"index": 0, "message": {"role": "assistant",
                                                              "content": "ow machan 😂\n" + user[:10]},
                                      "finish_reason": "stop"}],
                         "usage": {"prompt_tokens": 80, "completion_tokens": 12, "total_tokens": 92}}
                data = json.dumps(reply).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                data = json.dumps({"data": [{"id": "ipersona"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.state = state
        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:{}/v1".format(self.httpd.server_port)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


class TestClient(unittest.TestCase):
    def test_build_body_defaults_and_overrides(self):
        body = common.build_body("m", [{"role": "user", "content": "hi"}], max_tokens=4, temperature=None)
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["max_tokens"], 4)
        self.assertEqual(body["temperature"], 0.9)
        self.assertEqual(body["min_p"], 0.05)
        self.assertIn("<|eot_id|>", body["stop"])

    def test_chat_against_fake_server(self):
        with FakeServer() as s:
            r = common.chat(s.url, common.build_body("ipersona", [{"role": "user", "content": "kohedha"}]), "KEY")
            self.assertEqual(r.status, 200)
            self.assertTrue(r.text.startswith("ow machan"))
            self.assertEqual(r.completion_tokens, 12)
            self.assertGreater(r.tokens_per_second, 0)
            self.assertEqual(s.state["auth"][0], "Bearer KEY")
            self.assertEqual(common.models(s.url), ["ipersona"])


class TestSmoke(unittest.TestCase):
    def test_cost_per_reply(self):
        self.assertAlmostEqual(smoke_test.cost_per_reply(3.6, 1.0, 0, 0), 0.001, places=5)
        self.assertAlmostEqual(smoke_test.cost_per_reply(3.6, 0, 0.5, 1_000_000), 0.5, places=5)
        self.assertEqual(smoke_test.cost_per_reply(3.6, 0, 0, 100), 0.0)

    def test_summarise(self):
        replies = [{"seconds": 120.0, "tokens_per_second": 1.0, "completion_tokens": 10, "prompt_tokens": 50, "ok": True},
                   {"seconds": 2.0, "tokens_per_second": 30.0, "completion_tokens": 20, "prompt_tokens": 50, "ok": True},
                   {"seconds": 4.0, "tokens_per_second": 20.0, "completion_tokens": 40, "prompt_tokens": 50, "ok": True},
                   {"seconds": 0.0, "tokens_per_second": 0.0, "completion_tokens": 0, "prompt_tokens": 0, "ok": False}]
        s = smoke_test.summarise(replies, 0.70, 0)
        self.assertEqual(s["cold_seconds"], 120.0)
        self.assertEqual(s["warm_seconds_avg"], 3.0)
        self.assertEqual(s["tokens_per_second_avg"], 25.0)
        self.assertEqual(s["failed"], 1)
        self.assertAlmostEqual(s["cost_per_reply_usd"], 3.0 / 3600 * 0.70, places=5)

    def test_end_to_end_against_fake_server(self):
        with FakeServer() as s, tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "smoke.json")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = smoke_test.main(["--endpoint", s.url, "--model", "ipersona", "--hourly", "0.7",
                                      "--output", out])
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertEqual(s.state["calls"], 5)
            report = json.load(open(out, encoding="utf-8"))
            self.assertEqual(report["summary"]["ok"], 5)
            self.assertEqual(len(report["replies"]), 5)
            self.assertIn("cold", buf.getvalue())
            self.assertEqual(s.state["bodies"][0]["messages"][0]["role"], "system")

    def test_failures_are_reported_not_raised(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = smoke_test.main(["--endpoint", "http://127.0.0.1:9/v1", "--model", "x", "--timeout", "2"])
        self.assertEqual(rc, 1)
        self.assertIn("5 failed", buf.getvalue())


class TestWake(unittest.TestCase):
    def test_wake_retries_503_then_succeeds(self):
        wake.time.sleep = lambda s: None          # no real waiting in the test
        with FakeServer(fail_first=2) as s:
            seconds = wake.wake(s.url, "KEY", "ipersona", timeout=60)
            self.assertGreaterEqual(seconds, 0)
            self.assertEqual(s.state["calls"], 3)
            self.assertEqual(s.state["bodies"][0]["max_tokens"], 4)


class TestCostModel(unittest.TestCase):
    def test_kinds(self):
        flat = {"kind": "flat", "rate": 15.0}
        self.assertEqual(cost_model.monthly(flat, 1000, 50, 4, 1200), 15.0)
        tok = {"kind": "per_mtoken", "rate": 1.0}
        self.assertAlmostEqual(cost_model.monthly(tok, 100, 1, 4, 1000), 100 * 30 * 1000 / 1e6)
        hourly = {"kind": "hourly", "rate": 1.0, "idle_minutes": 30, "wake_minutes": 0, "fixed": 0.0}
        # 0 messages, 1 session/day → 30 min/day → 15 h/month → $15
        self.assertAlmostEqual(cost_model.monthly(hourly, 0, 1, 4, 1000), 15.0)
        sec = {"kind": "per_second", "rate": 0.001, "idle_minutes": 0, "wake_minutes": 0}
        self.assertAlmostEqual(cost_model.monthly(sec, 10, 0, 10, 0), 10 * 10 * 0.001 * 30)

    def test_fewer_sessions_cost_less_on_hourly(self):
        h = next(x for x in cost_model.HOSTS if x["kind"] == "hourly")
        self.assertLess(cost_model.monthly(h, 150, 2, 4, 1200), cost_model.monthly(h, 150, 8, 4, 1200))

    def test_render_and_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "c.md")
            with redirect_stdout(io.StringIO()):
                rc = cost_model.main(["--write", out, "--messages-per-day", "100", "--sessions-per-day", "3"])
            self.assertEqual(rc, 0)
            text = open(out, encoding="utf-8").read()
            self.assertIn("| Host | $/month |", text)
            self.assertIn("100.0 messages/day", text)


class TestScripts(unittest.TestCase):
    def test_shell_scripts_parse_and_dockerfile_exists(self):
        for name in ("serve.sh", "autostop.sh"):
            p = os.path.join(INFER, "vllm_container", name)
            r = subprocess.run(["bash", "-n", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        df = open(os.path.join(INFER, "vllm_container", "Dockerfile"), encoding="utf-8").read()
        self.assertIn("FROM vllm/vllm-openai", df)
        self.assertIn("EXPOSE 8000", df)

    def test_serve_refuses_without_api_key(self):
        env = {k: v for k, v in os.environ.items() if k not in ("INFER_API_KEY",)}
        env["MODEL"] = "x"
        r = subprocess.run(["bash", os.path.join(INFER, "vllm_container", "serve.sh")],
                           capture_output=True, text=True, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("INFER_API_KEY", r.stderr)

    def test_no_secrets_in_infer_folder(self):
        for dirpath, _, files in os.walk(INFER):
            for f in files:
                text = open(os.path.join(dirpath, f), encoding="utf-8", errors="ignore").read()
                self.assertNotRegex(text, r"hf_[A-Za-z0-9]{30,}", f)
                self.assertNotIn("BEGIN OPENSSH", text, f)


if __name__ == "__main__":
    unittest.main()
