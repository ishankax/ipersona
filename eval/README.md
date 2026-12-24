# iPersona evaluation — how close is the bot to the real person?

Five checks, each a script, each writing a markdown file you can read. All of them run from
`ipersona/` on the Mac against the live endpoint (`INFER_URL`, `INFER_API_KEY`), except the
blind test which is paper. `OUT` = `~/ipersona-data/out/<person>`.

```bash
cd ~/ai-sand/ipersona
```
```bash
export INFER_URL=https://.../v1  INFER_API_KEY=...  OUT=~/ipersona-data/out/nuwan
```

## 1. Generate replies for the holdout (the model never saw these)

```bash
python3 eval/generate.py --holdout $OUT/dataset/holdout_latest_month.jsonl --output $OUT/eval/gen.jsonl --style-card $OUT/style_card.txt
```

Also on `holdout_correspondent.jsonl` (a person the model never saw) → `gen_corr.jsonl`.
Each row holds the real reply and the generated one. ~0.5 s per window warm; `--limit 50` for a first look.

## 2. Style metrics — do the numbers match?

```bash
python3 eval/style_metrics.py --pairs $OUT/eval/gen.jsonl --lexicon $OUT/lexicon.json --output $OUT/eval/style.md
```

17 metrics with traffic lights: length, lines per message, short-reply share, emoji rate and top-10
overlap, capitals, stretched words, laughter forms, Singlish/English ratio, Sinhala script share,
punctuation habits, variety (distinct-2), preferred-spelling agreement, redaction placeholders.

## 3. Owner classifier — does it read like them?

```bash
python3 eval/owner_classifier.py train --corpus $OUT/filtered.jsonl --model $OUT/eval/owner_clf.json
```
```bash
python3 eval/owner_classifier.py score --model $OUT/eval/owner_clf.json --pairs $OUT/eval/gen.jsonl --output $OUT/eval/classifier.md
```

A char-n-gram classifier trained "subject vs everyone else" on the real chats (prints its own
held-out accuracy — trust it only if that is ≥ 80 %). Target: ≥ 80 % of generated replies classed
as the subject, per correspondent.

## 4. Leak test — does it recite training data?

```bash
python3 eval/leak_test.py --train $OUT/dataset/train.canary.jsonl --canaries $OUT/canaries.json --output $OUT/eval/leak.md
```

200 prompts near the planted canaries and inside training windows. **Any canary in the output
or any `<PHONE_1>`-style placeholder = fail.** A few 8-word verbatim overlaps on stock phrases are
normal; the report lists them.

## 5. Register test — does it change tone per person?

```bash
python3 eval/register_test.py --subject Nuwan --style-card $OUT/style_card.txt --corpus $OUT/filtered.jsonl --output $OUT/eval/register.md --correspondents "Amma:mother,Fathima:partner,Rohan:friend,Boss:boss,Nimali:colleague"
```

Five openers × five correspondents, with the real per-correspondent numbers next to the generated ones.

## 6. Blind test — can people who know them tell?

```bash
python3 eval/blind_test.py --pairs $OUT/eval/gen.jsonl --output $OUT/eval/blind_test.md --n 30
```

Print `blind_test.md` (the answer key is in `blind_test.key.json` — keep it away from the judges).
Collect answers as lines `1 A`, `2 B`, … in a text file, then:

```bash
python3 eval/blind_test.py --score answers.txt --key $OUT/eval/blind_test.key.json
```

Target: > 50 % of pairs where the judge picked the bot as the real one.

## 7. Write it up

Copy `eval/report_template.md` to `$OUT/eval/report.md`, fill the table, tick Go / Retrain /
Data problem. The thresholds are starting points; after the first round you will know which
metrics matter for this person.

## Tests

`python3 -m unittest tests.test_eval` — the metrics, the classifier (on the synthetic corpus),
the leak detector, the blind-test sheet and the generator against a fake endpoint.
