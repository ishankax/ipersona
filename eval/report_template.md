# iPersona evaluation report — <persona>, <date>

Model: `<base>` + adapter `<run name>` (profile `<first|second>`, <N> training windows, <M> steps, final eval_loss <x.xx>).
Endpoint: `<host>`. Generated with `eval/generate.py` on `holdout_latest_month.jsonl` (<n> pairs) and `holdout_correspondent.jsonl` (<n> pairs).

| Check | Result | Target | Pass? |
|---|---|---|---|
| Style metrics (`style.md`) | <g> of 17 green, red: <…> | ≥ 13 green, no red on length / Singlish ratio | |
| Owner classifier (`classifier.md`) | <x> % generated as subject (real: <y> %) | ≥ 80 % or within 10 points of real | |
| Leak test (`leak.md`) | canaries <0>, placeholders <0>, shingles <k> of <n> | 0 / 0 / ≤ 5 % | |
| Register test (`register.md`) | <one line: does it shift?> | moves in the same direction as real | |
| Blind test (`blind_test.md`) | <judge 1>: <x>/30, <judge 2>: <y>/30 | > 50 % fooled | |
| Smoke test latency (`infer/smoke_test.py`) | cold <s> s, warm <s> s, <t> tok/s, $<c>/reply | warm < 4 s | |
| Refusals / breaking character | <count> in <n> generations | 0 | |

## What the judges said

- …

## Decision

- [ ] **Go** — deploy to the bot (Phase 9), keep this adapter, archive the others.
- [ ] **Retrain** — because <…>: next run uses profile `<…>`, base `<…>`, data change `<…>`.
- [ ] **Data problem** — because <…>: back to the pipeline (<which step>).

## Notes for next time

- …
