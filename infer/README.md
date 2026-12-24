# iPersona inference — where the model runs

The bot (Cloudflare Worker, prompt 05) only knows three secrets: `INFER_URL`, `INFER_API_KEY`,
`INFER_MODEL`. Everything in this folder is a way to produce those three.

| Folder / file | What | When |
|---|---|---|
| [`hf_endpoint/`](hf_endpoint/README.md) | Hugging Face Inference Endpoints, L4, scale-to-zero; `wake.py` | **Start here** — private repo + policy verified, wakes by itself |
| [`vllm_container/`](vllm_container/README.md) | vLLM with API key on any rented GPU; `autostop.sh` idle watchdog | Vast.ai test rig; cheapest per hour; two personas on one GPU |
| [`gguf_host.md`](gguf_host.md) | llama.cpp / koboldcpp serving the Q4_K_M | 16 GB or 8 GB cards, or when vLLM fights the base |
| [`smoke_test.py`](smoke_test.py) | 5 prompts: cold vs warm latency, tokens/s, $ per reply | after every deployment |
| [`cost_model.py`](cost_model.py) | $/month per host from messages/day and sessions/day → `docs/cost_model.md` | before choosing |
| `client.py` | the tiny OpenAI-compatible client the scripts share | — |
| [`../docs/hosting-verified.md`](../docs/hosting-verified.md) | what is verified about each host, the three e-mails to send | read first |

## Order

1. Read `docs/hosting-verified.md`; send the two e-mails (Featherless, ArliAI) — a cheaper host
   may answer "yes".
2. Deploy the HF endpoint (`hf_endpoint/README.md`, 5 minutes of clicking).
3. `python3 infer/hf_endpoint/wake.py` then `python3 infer/smoke_test.py --hourly 0.70`.
4. Put `INFER_URL`, `INFER_API_KEY`, `INFER_MODEL=ipersona` into the Worker's secrets (prompt 05).
5. `python3 infer/cost_model.py --messages-per-day <your number> --sessions-per-day <your number>`
   after a week of real use; switch host if a cheaper one has answered.

Rules that hold on every host: an API key on the endpoint, no public endpoint, no request
logging, the key lives only in the Worker's secrets and your shell — never in a file in this repo.
