"""Base models, LoRA profiles and chat-template markers for the training scripts.

Change the base in ONE place: ``--base <key>`` on the command line, or edit
``DEFAULT_BASE`` below once ``stats.md`` has decided (Latin-script corpus →
``dolphin-llama3.1-8b``; Sinhala script common → ``gemma-4-e4b``).

Every entry says which chat-template family it uses, because the loss mask
(train on the subject's turns only) is cut on the template's own turn markers.
Repos marked ``verify`` were named from research notes, not opened: check the
exact repo id on huggingface.co before the run.
"""
from __future__ import annotations

from typing import Any, Dict

DEFAULT_BASE = "dolphin-llama3.1-8b"

# Template families and the markers that start a user / assistant turn.
# Unsloth's train_on_responses_only() masks everything except what follows
# ``response_part`` up to the next ``instruction_part``.
TEMPLATES: Dict[str, Dict[str, Any]] = {
    "llama-3.1": {
        "unsloth_name": "llama-3.1",
        "instruction_part": "<|start_header_id|>user<|end_header_id|>\n\n",
        "response_part": "<|start_header_id|>assistant<|end_header_id|>\n\n",
        "supports_system": True,
        "eos": "<|eot_id|>",
    },
    "chatml": {                       # Dolphin 3.0 (ChatML on Llama 3.1), Qwen3 instruct (no <think>), Dolphin 2.x
        "unsloth_name": "chatml",
        "instruction_part": "<|im_start|>user\n",
        "response_part": "<|im_start|>assistant\n",
        "supports_system": True,
        "eos": "<|im_end|>",
    },
    "gemma": {                        # Gemma 3: no system role
        "unsloth_name": "gemma-3",
        "instruction_part": "<start_of_turn>user\n",
        "response_part": "<start_of_turn>model\n",
        "supports_system": False,
        "user_first": True,           # template raises unless the first non-system turn is the user's
        "eos": "<end_of_turn>",
    },
    "gemma-4": {                      # Gemma 4: NEW turn tokens (verified 2026-11-17 against
        "unsloth_name": "gemma-4",    # google/gemma-4-E4B-it chat_template.jinja); system role exists;
        "instruction_part": "<|turn>user\n",     # Unsloth ships this template under the name "gemma-4"
        "response_part": "<|turn>model\n",
        "supports_system": True,
        "user_first": True,           # verified on a GPU 2026-11-17: "Conversation roles must alternate"
        "eos": "<turn|>",
    },
    "mistral": {                      # Mistral-Nemo (Tekken tokenizer)
        "unsloth_name": "mistral",
        "instruction_part": "[INST]",
        "response_part": "[/INST]",
        "supports_system": True,
        "eos": "</s>",
    },
}

BASES: Dict[str, Dict[str, Any]] = {
    "dolphin-llama3.1-8b": {
        "repo": "dphn/Dolphin3.0-Llama3.1-8B", "rev": "main", "template": "chatml",
        "params_b": 8, "min_vram_gb": 16, "status": "default (Latin-script corpus)",
        "notes": "Uncensored SFT of Llama-3.1-8B; its chat template is ChatML (<|im_start|>), "
                 "verified on the model card 2026-11-16 — the tokenizer's own template is used. "
                 "Reportedly keeps some refusals without a system prompt — the system card is always present.",
    },
    "gemma-4-e4b": {
        "repo": "google/gemma-4-E4B", "rev": "main", "template": "gemma-4", "multimodal": True,
        "params_b": 4.5, "min_vram_gb": 16, "status": "default if Sinhala script > 15 % (repo id verified 2026-11-17, not gated)",
        "notes": "BASE checkpoint, not -it. Only family with native Sinhala vocabulary "
                 "(R0 measurement). Ships without a chat template, so Unsloth's named 'gemma-4' "
                 "template (<|turn>role … <turn|>) is applied; pass --template-file to use Google's "
                 "exact one from google/gemma-4-E4B-it. Multimodal class (Gemma4ForConditionalGeneration): "
                 "loaded with FastModel, vision layers frozen.",
    },
    "gemma-4-12b": {
        "repo": "google/gemma-4-12B", "rev": "main", "template": "gemma-4", "multimodal": True,
        "params_b": 12, "min_vram_gb": 24, "status": "script branch, larger (repo id verified 2026-11-17)",
        "notes": "As gemma-4-e4b; needs a 24 GB GPU for QLoRA at 2k context.",
    },
    "nemo-12b-rpmax": {
        "repo": "ArliAI/Mistral-Nemo-12B-ArliAI-RPMax-v1.3", "rev": "main", "template": "mistral",
        "params_b": 12, "min_vram_gb": 24, "status": "A/B #1, Latin-script branch (verify repo id)",
        "notes": "Naturally uncensored base, strongest roleplay tune per prompt 08. Tokenizer is "
                 "poor on Sinhala script (57.8 tok/msg). vLLM needs --tokenizer-mode mistral.",
    },
    "stheno-8b": {
        "repo": "Sao10K/L3.1-8B-Stheno-v3.4", "rev": "main", "template": "llama-3.1",
        "params_b": 8, "min_vram_gb": 16, "status": "A/B, Latin-script branch (verify repo id)",
        "notes": "Roleplay tune of Llama-3.1-8B-Instruct.",
    },
    "qwen3-8b-abliterated": {
        "repo": "huihui-ai/Qwen3-8B-abliterated", "rev": "main", "template": "chatml",
        "params_b": 8, "min_vram_gb": 16, "status": "A/B, script branch",
        "notes": "Disable thinking: the qwen3-instruct template is used so no <think> tags are "
                 "injected during SFT (unsloth #3383).",
    },
    "gemma3-12b-abliterated": {
        "repo": "mlabonne/gemma-3-12b-it-abliterated", "rev": "main", "template": "gemma", "multimodal": True,
        "params_b": 12, "min_vram_gb": 24, "status": "A/B, script branch",
        "notes": "Multimodal wrapper: load with FastModel, finetune_vision_layers=False.",
    },
}

PROFILES: Dict[str, Dict[str, Any]] = {
    "first": {"r": 32, "alpha": 64, "dropout": 0.05, "lr": 1.5e-4, "epochs": 1,
              "why": "plan default: strong adapter, one pass, least over-fit risk"},
    "second": {"r": 16, "alpha": 16, "dropout": 0.05, "lr": 2e-4, "epochs": 2,
               "why": "follow-up if the style is under-fit after the first run"},
}

TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]

# Sampling defaults used by smoke_chat.py and the bot (from the plan).
SAMPLING = {"temperature": 0.9, "min_p": 0.05, "repetition_penalty": 1.05, "max_tokens": 160}


def resolve_base(key_or_repo: str) -> Dict[str, Any]:
    """A BASES entry by key, or an ad-hoc entry for a raw repo id."""
    if key_or_repo in BASES:
        return dict(BASES[key_or_repo], key=key_or_repo)
    low = key_or_repo.lower()
    if "gemma-4" in low or "gemma4" in low:
        template = "gemma-4"
    elif "gemma" in low:
        template = "gemma"
    elif "qwen" in low or "dolphin-2" in low:
        template = "chatml"
    elif "nemo" in low or "mistral" in low or "ministral" in low:
        template = "mistral"
    else:
        template = "llama-3.1"
    return {"key": key_or_repo, "repo": key_or_repo, "rev": "main", "template": template,
            "multimodal": template in ("gemma", "gemma-4"),
            "params_b": 0, "min_vram_gb": 16, "status": "ad hoc", "notes": "template guessed from the name"}
