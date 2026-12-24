"""One tiny OpenAI-compatible client, used by smoke_test.py, wake.py and the bot's dev tools.

Standard library only. Reads INFER_URL / INFER_API_KEY from the environment when not given.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

SAMPLING = {"temperature": 0.9, "min_p": 0.05, "repetition_penalty": 1.05, "max_tokens": 160}
STOP = ["<|eot_id|>", "<end_of_turn>", "<|im_end|>", "</s>"]


class Reply:
    def __init__(self, text: str, seconds: float, prompt_tokens: int, completion_tokens: int,
                 status: int, raw: Optional[Dict[str, Any]] = None) -> None:
        self.text = text
        self.seconds = seconds
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.status = status
        self.raw = raw or {}

    @property
    def tokens_per_second(self) -> float:
        return round(self.completion_tokens / self.seconds, 1) if self.seconds and self.completion_tokens else 0.0


def build_body(model: str, messages: List[Dict[str, str]], **overrides: Any) -> Dict[str, Any]:
    body: Dict[str, Any] = {"model": model, "messages": messages, "stop": STOP}
    body.update(SAMPLING)
    body.update({k: v for k, v in overrides.items() if v is not None})
    return body


def chat(url: str, body: Dict[str, Any], api_key: Optional[str] = None, timeout: int = 600,
         extra_headers: Optional[Dict[str, str]] = None) -> Reply:
    """POST /chat/completions and time it. Raises urllib.error.HTTPError on 4xx/5xx."""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode("utf-8"), headers=headers)
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        status = r.status
        raw = json.loads(r.read().decode("utf-8"))
    seconds = time.time() - t0
    usage = raw.get("usage") or {}
    text = ""
    choices = raw.get("choices") or []
    if choices:
        text = (choices[0].get("message") or {}).get("content") or choices[0].get("text") or ""
    return Reply(text, seconds, int(usage.get("prompt_tokens", 0)),
                 int(usage.get("completion_tokens", 0)), status, raw)


def models(url: str, api_key: Optional[str] = None, timeout: int = 30) -> List[str]:
    headers = {"Authorization": "Bearer " + api_key} if api_key else {}
    req = urllib.request.Request(url.rstrip("/") + "/models", headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = json.loads(r.read().decode("utf-8"))
    return [m.get("id", "") for m in raw.get("data", [])]


def env(name: str, default: Optional[str] = None, required: bool = False) -> Optional[str]:
    v = os.environ.get(name, default)
    if required and not v:
        raise SystemExit("set {} in the environment".format(name))
    return v
