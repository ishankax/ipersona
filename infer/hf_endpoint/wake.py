#!/usr/bin/env python3
"""Wake a scale-to-zero Hugging Face endpoint and report cold vs warm latency.

    export INFER_URL=https://xxxx.endpoints.huggingface.cloud/v1  INFER_API_KEY=hf_...
    python3 infer/hf_endpoint/wake.py --model ipersona

Sends one tiny request with ``X-Scale-Up-Timeout`` (so the endpoint starts a
replica instead of answering 503) and waits; then a second request to show the
warm latency. The bot calls the same thing when the first message of a session
arrives, and tells you "waking up…".
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import client as common  # noqa: E402


def wake(url: str, key: str, model: str, timeout: int = 900) -> float:
    """Return seconds until the first successful reply (retries 503s)."""
    body = common.build_body(model, [{"role": "user", "content": "hi"}], max_tokens=4)
    t0 = time.time()
    while True:
        try:
            common.chat(url, body, key, timeout=timeout, extra_headers={"X-Scale-Up-Timeout": str(timeout)})
            return time.time() - t0
        except urllib.error.HTTPError as e:
            if e.code in (502, 503) and time.time() - t0 < timeout:
                time.sleep(10)
                continue
            raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--endpoint", default=None)
    ap.add_argument("--model", default=os.environ.get("INFER_MODEL", "ipersona"))
    ap.add_argument("--timeout", type=int, default=900)
    args = ap.parse_args(argv)
    url = args.endpoint or common.env("INFER_URL", required=True)
    key = common.env("INFER_API_KEY")
    cold = wake(url, key, args.model, args.timeout)
    print("cold: {:.1f} s".format(cold))
    r = common.chat(url, common.build_body(args.model, [{"role": "user", "content": "hi"}], max_tokens=4), key)
    print("warm: {:.2f} s".format(r.seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
