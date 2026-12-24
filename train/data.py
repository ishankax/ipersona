"""Load and check the training windows (GPU-free; standard library only).

A window is one line of ``dataset/train.jsonl`` from ``pipeline/build_windows.py``:
``{"messages": [{"role": "system"|"user"|"assistant", "content": ...}, ...], ...}``.
Only the ``messages`` key matters here; the rendered ``prompt`` field is ignored
because the real chat template comes from the base model's tokenizer.
"""
from __future__ import annotations

import json
import os
import random
from typing import Any, Dict, Iterable, List, Optional, Tuple

CHARS_PER_TOKEN = 3.5


def read_windows(path: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError as e:
                raise ValueError("{}:{}: not JSON ({})".format(path, lineno, e)) from e
            out.append(row)
            if limit and len(out) >= limit:
                break
    return out


def validate(windows: Iterable[Dict[str, Any]]) -> List[str]:
    """Return a list of problems (empty = fine)."""
    problems: List[str] = []
    for i, w in enumerate(windows):
        msgs = w.get("messages")
        if not isinstance(msgs, list) or not msgs:
            problems.append("window {}: no messages".format(i))
            continue
        roles = [m.get("role") for m in msgs]
        if any(r not in ("system", "user", "assistant") for r in roles):
            problems.append("window {}: unknown role in {}".format(i, roles))
        if "assistant" not in roles:
            problems.append("window {}: no assistant (subject) turn — nothing to learn".format(i))
        if roles.count("system") > 1 or (roles and "system" in roles[1:]):
            problems.append("window {}: system message must be first and single".format(i))
        if any(not isinstance(m.get("content"), str) for m in msgs):
            problems.append("window {}: non-string content".format(i))
    return problems


def trailing_other_turns(windows: Iterable[Dict[str, Any]]) -> int:
    """How many windows end with the other person's turn (trimmed by prepare())."""
    return sum(1 for w in windows if w.get("messages") and w["messages"][-1].get("role") == "user")


def trim_trailing_other(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Drop user turns after the subject's last turn: they carry no loss, only context cost."""
    out = list(messages)
    while out and out[-1]["role"] == "user" and any(m["role"] == "assistant" for m in out):
        out.pop()
    return out


def fold_system_into_first_user(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """For templates without a system role (Gemma): prepend the card to the first user turn."""
    if not messages or messages[0].get("role") != "system":
        return list(messages)
    card = messages[0]["content"].strip()
    rest = [dict(m) for m in messages[1:]]
    for m in rest:
        if m["role"] == "user":
            m["content"] = card + "\n\n" + m["content"]
            return rest
    # no user turn at all: make the card the first user turn
    return [{"role": "user", "content": card}] + rest


def merge_consecutive(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Two turns of the same role in a row break most templates: join them with a newline."""
    out: List[Dict[str, str]] = []
    for m in messages:
        if out and out[-1]["role"] == m["role"] and m["role"] != "system":
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n" + m["content"]}
        else:
            out.append(dict(m))
    return out


def drop_leading_subject(msgs: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Remove subject turns that come before the first 'user' turn (after an optional system).

    Gemma's chat templates raise "Conversation roles must alternate user/assistant/…" when the
    first non-system turn is the model's — i.e. a window that opens with the subject texting
    first. ChatML (Dolphin) accepts it, so this runs only for templates that need it."""
    head = [m for m in msgs[:1] if m["role"] == "system"]
    rest = msgs[len(head):]
    while rest and rest[0]["role"] == "assistant":
        rest = rest[1:]
    return head + rest


def prepare(windows: List[Dict[str, Any]], supports_system: bool,
            user_first: bool = False) -> List[Dict[str, Any]]:
    """The conversations the trainer feeds to apply_chat_template.

    Windows left without any subject turn (after trimming) are dropped: nothing to learn."""
    out = []
    for w in windows:
        msgs = trim_trailing_other(merge_consecutive(w["messages"]))
        if user_first:
            msgs = drop_leading_subject(msgs)
        if not any(m["role"] == "assistant" for m in msgs):
            continue
        if not supports_system:
            msgs = fold_system_into_first_user(msgs)
        out.append({"messages": msgs})
    return out


def stats(windows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(windows)
    turns = sum(len(w["messages"]) for w in windows)
    subject_turns = sum(1 for w in windows for m in w["messages"] if m["role"] == "assistant")
    chars = sum(len(m["content"]) for w in windows for m in w["messages"])
    subject_chars = sum(len(m["content"]) for w in windows for m in w["messages"]
                        if m["role"] == "assistant")
    est_tokens = chars / CHARS_PER_TOKEN
    return {
        "windows": n, "turns": turns, "subject_turns": subject_turns,
        "est_tokens_total": int(est_tokens),
        "est_tokens_per_window": int(est_tokens / n) if n else 0,
        "subject_char_share": round(subject_chars / chars, 3) if chars else 0.0,
        "correspondents": sorted({w.get("correspondent", "") for w in windows}),
    }


def estimate_steps(n_windows: int, epochs: float, batch: int, grad_accum: int) -> int:
    per_epoch = max(1, -(-n_windows // (batch * grad_accum)))
    return int(per_epoch * epochs)


def shuffle(windows: List[Dict[str, Any]], seed: int) -> List[Dict[str, Any]]:
    out = list(windows)
    random.Random(seed).shuffle(out)
    return out


def write_jsonl(rows: Iterable[Dict[str, Any]], path: str) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    return n


def plain_text(windows: Iterable[Dict[str, Any]], max_chars: int = 200_000) -> str:
    """The subject's and others' lines as plain text (for the GGUF imatrix)."""
    parts: List[str] = []
    total = 0
    for w in windows:
        for m in w["messages"]:
            if m["role"] == "system":
                continue
            parts.append(m["content"])
            total += len(m["content"]) + 1
            if total >= max_chars:
                return "\n".join(parts)
    return "\n".join(parts)
