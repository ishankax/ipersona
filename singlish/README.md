# iPersona Singlish layer

Tools that understand Singlish spelling (kawada / kewada / kawda) **for search and statistics
only**. The raw text is never changed for training or display — that is the rule from the
plan, and every script here keeps it.

Every command is run from inside the `ipersona` folder:

```bash
cd ~/ai-sand/ipersona
```

The input of every script is a pipeline JSONL. If you used the importer, that is
`~/ipersona-data/out/<person>/filtered.jsonl` and the identity file is
`~/ipersona-data/out/<person>/subjects.json` — pass it with `--subjects` and use
the person's folder name as `--subject`. Below, `OUT` stands for that output folder.

| Script | What it does | Status (synthetic fixtures only) |
|---|---|---|
| `normalize.py` | adds a search `key` and a vowel-less `skeleton` to each message (`aiyooo`→`aiyo`, `w↔v`, `ee→i`, …) | tested |
| `langid.py` | tags each word `si-latin / en / si-script / num / emoji / other` with an own char-n-gram classifier (fastText has no Singlish label) | **100 % on the 200-token labelled fixture** (`tests/fixtures/langid_labels.tsv`); real-chat accuracy unknown |
| `lexicon.py` | learns which spellings are the same word from the corpus (PMI co-occurrence + edit distance + shared skeleton), with a guard list and `overrides.csv` | rules alone collapse 2 of 9 invented variant sets, rules + learned aliases 6 of 9, + overrides 9 of 9 (`docs/research-results/B2-singlish-lexicon-results.md`) |
| `style_profile.py` | per-speaker style JSON (lengths, bursts, reply delay, casing, emoji, laughter, elongation, openers/closers, code-switch rate, preferred spellings) and a ≤ 120-word **style card** for the system prompt | tested |
| `augment.py` | respells words in the **other person's** turns using the lexicon; the subject's turns are byte-identical (tested) | tested |
| `index_text.py` | writes the three fields the bot indexes: raw, key, skeleton | tested |

## Commands, in order

1. Search keys (the importer's `search.sqlite` already uses this; run it only if you want the file):
```bash
python3 singlish/normalize.py --subject nuwan --subjects OUT/subjects.json --input OUT/filtered.jsonl --output OUT/normalized.jsonl
```

2. Language tags (optional, for the statistics):
```bash
python3 singlish/langid.py --subject nuwan --subjects OUT/subjects.json --input OUT/filtered.jsonl --output OUT/langid.jsonl
```

3. The variant lexicon (learns from your own chats; the more messages, the better):
```bash
python3 singlish/lexicon.py --subject nuwan --subjects OUT/subjects.json --input OUT/filtered.jsonl --output OUT/lexicon.json --overrides singlish/overrides.csv
```
Open `OUT/lexicon.json` → `clusters` and check a few. A wrong merge (two different words
treated as one) goes into `singlish/overrides.csv` as `word,word` (maps a word to itself) or
into the guard list; a missed merge goes in as `variant,head`. Run again.

4. The style profile and the style card:
```bash
python3 singlish/style_profile.py --subject nuwan --subjects OUT/subjects.json --input OUT/filtered.jsonl --lexicon OUT/lexicon.json --output OUT/style_profile.json --card OUT/style_card.txt
```
Read `OUT/style_card.txt`. It is what the model is told about how this person writes. Edit it
if something is wrong — it is plain text.

5. Build the training set **with** the style card (replaces step 4 of `pipeline/README.md`):
```bash
python3 pipeline/build_windows.py --subject nuwan --subjects OUT/subjects.json --consent-confirmed --input OUT/filtered.jsonl --outdir OUT/dataset --style-card OUT/style_card.txt
```

6. Optional — more spelling variety for the model (other people's turns only):
```bash
python3 singlish/augment.py --input OUT/filtered.jsonl --lexicon OUT/lexicon.json --output OUT/augmented.jsonl --rate 0.15 --seed 1
```
then build a second dataset from `OUT/augmented.jsonl` into `OUT/dataset_aug` and append its
`train.jsonl` to the first one (`cat OUT/dataset_aug/train.jsonl >> OUT/dataset/train.jsonl`).
Use this only if the evaluation (Phase 9) shows the model stumbles on spellings it has not seen.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Known limits

- The Swa-Bhasha Sinhala–Singlish dataset (GitHub `Sumanathilaka/Swa-Bhasha-Sinhala-Singlish-Dataset`)
  was **not** fetched by the session that built the lexicon (no web access): licence unverified,
  not used. The lexicon learns from your own corpus instead, which is what matters for one
  person's spelling.
- `langid.py` scored 100 % on the 200-token fixture written by the same session — a real chat will
  score lower. The `--labels` flag re-measures on any TSV you label by hand (`token<TAB>label`).
- The style card is statistics in words; it does not replace the fine-tune, it steers it.
