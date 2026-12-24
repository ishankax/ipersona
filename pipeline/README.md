# iPersona data pipeline

This folder turns your chat exports into a training set for the chatbot.

Everything here runs on your Mac with Python 3.10 or newer.

**Every command below is run from inside the `ipersona` folder.** Open Terminal
and do this once per session (adjust the path to where you cloned the repo):

```bash
cd ~/ai-sand/ipersona
```

**Only one extra package is needed** (for the tokenizer measurement at the very end):

```bash
pip3 install -r pipeline/requirements.txt
```

You never commit your real messages. Everything you produce goes into
`data/`, which is already blocked by `.gitignore`.

---

## The plan in one picture

```
your exports  ->  parse_*.py  ->  redact.py  ->  filter_people.py  ->  build_windows.py
                (step 1)        (step 2)      (step 3)             (step 4)
                                                                      |
                                            stats.py  <--------------+
                                       tokenizer_cost.py
```

Run the steps in order. Each step writes a new file and never changes the one
before it, so you can always go back and redo a step.

---

## Step 0 — Tell the pipeline who the subjects are

Open `pipeline/subjects.json` and put **your** names in it. There are two
subjects: the owner and one other adult who has signed a consent form.

```json
"names": {
  "whatsapp": ["Your Name As WhatsApp Shows It"],
  "messenger": ["Your Name As Messenger Shows It"],
  "sms": ["0771234567"]
}
```

Put every name the subject uses in each app, separated by commas. The names
must match the export **exactly** (the pipeline ignores capitalisation and
extra spaces, but not spelling).

Also open `pipeline/exclude.txt` and list everybody whose messages must **not**
be used: anyone under 18, and anyone who has not given consent. One name per
line.

---

## Step 1 — Parse the exports

Put your exports somewhere outside the repo, for example
`~/ipersona-data/raw/`. Then run one command per export file.

**WhatsApp** (one command per chat you exported):

```bash
python3 pipeline/parse_whatsapp.py --subject owner \
  --input "$HOME/ipersona-data/raw/whatsapp/WhatsApp Chat with Kamani.txt" \
  --output "data/owner_whatsapp.jsonl"
```

**Messenger** (point it at the unzipped export folder — it finds every
conversation inside):

```bash
python3 pipeline/parse_messenger.py --subject owner \
  --input "$HOME/ipersona-data/raw/messenger" \
  --output "data/owner_messenger.jsonl"
```

**SMS** (one command per XML file):

```bash
python3 pipeline/parse_sms.py --subject owner \
  --input "$HOME/ipersona-data/raw/sms/sms-20241231.xml" \
  --output "data/owner_sms.jsonl"
```

*Produces: one `.jsonl` file per export — one message per line.*

Now join them into one file per subject:

```bash
cat data/owner_whatsapp.jsonl data/owner_messenger.jsonl \
    data/owner_sms.jsonl > data/owner_all.jsonl
```

Do the same for the second subject, using `--subject kumari`.

---

## Step 2 — Remove anything private (phone numbers, NICs, codes)

```bash
python3 pipeline/redact.py --subject owner \
  --input data/owner_all.jsonl \
  --output data/owner_all.redacted.jsonl \
  --review data/owner_review.jsonl
```

*Produces: `owner_all.redacted.jsonl` (safe to use) and `owner_review.jsonl`
(a list of everything that was replaced).*

**Read the review file.** It lists every single thing that was removed, with
the original value and where it was. Open it in a text editor and check nothing
important was caught by mistake. If something was missed, add the pattern to
`pipeline/redact.py` and run the step again.

To redact only the high-confidence things and leave the noisier ones (street
addresses) alone:

```bash
python3 pipeline/redact.py --subject owner --precision high ...
```

---

## Step 3 — Drop the people who must not be included

```bash
python3 pipeline/filter_people.py --subject owner \
  --input data/owner_all.redacted.jsonl \
  --output data/owner_filtered.jsonl
```

*Produces: `owner_filtered.jsonl` — the people in `exclude.txt` are gone, and
so are group chats.*

Group chats are dropped because a model trained on them learns to answer a
group, not a person. If you want to keep them anyway, add
`--include-groups`.

---

## Step 4 — Build the training set

```bash
python3 pipeline/build_windows.py --subject owner --consent-confirmed \
  --input data/owner_filtered.jsonl \
  --outdir data/owner_dataset
```

*Produces four files inside `data/owner_dataset/`:*

| File | What it is |
|---|---|
| `train.jsonl` | The training data. |
| `val.jsonl` | A small slice for checking the model is not overfitting. |
| `holdout_latest_month.jsonl` | The most recent month, kept back to test on. |
| `holdout_correspondent.jsonl` | One whole person, kept back to test on. |

**The script refuses to run without `--consent-confirmed`.** That flag is your
way of saying the subject's written consent is on file. It will not build
anything without it.

If the script warns that `train.jsonl` is empty, it means every conversation
fell into one of the two holdouts — usually because the export covers less than
a month, or because there is only one other person. Export more history, or
shorten the holdout:

```bash
python3 pipeline/build_windows.py --subject owner --consent-confirmed \
  --input data/owner_filtered.jsonl \
  --outdir data/owner_dataset --holdout-days 7
```

Do the same again for the second subject:

```bash
python3 pipeline/build_windows.py --subject kumari --consent-confirmed \
  --input data/kumari_filtered.jsonl \
  --outdir data/kumari_dataset
```

---

## Step 5 — Measure the data, and pick the base model

```bash
python3 pipeline/stats.py --subject owner \
  --input data/owner_filtered.jsonl \
  --output data/owner_stats.md
```

*Produces: `owner_stats.md`.*

**The number to look at** is near the top of that file: the share of the
subject's own messages that contain **Sinhala script**.

- **Over 15%** → use a **Gemma 4** base checkpoint (it is the only model family
  with a Sinhala vocabulary built in).
- **15% or less** → use **Dolphin3.0-Llama3.1-8B** (on Latin-script Singlish
  every modern tokenizer costs the same, so the choice barely matters).

The report also shows the emoji rate, the burst sizes, the very-short-reply
share and the per-year counts — all useful sanity checks on the export.

---

## Step 6 — Check the tokenizer cost

```bash
python3 pipeline/tokenizer_cost.py --output data/tokenizer_cost.md
```

*Produces: `tokenizer_cost.md` — a table of tokens per message for
Llama-3.1-8B, Qwen3-8B and Mistral-Nemo.*

By default this uses the invented sample messages in
`docs/research-results/tok-samples.txt`. To measure **your own** messages
instead:

```bash
python3 pipeline/tokenizer_cost.py \
  --messages data/owner_filtered.jsonl \
  --output data/tokenizer_cost.md
```

This step downloads only the `tokenizer.json` file (a plain word list) for
each model. No model weights are downloaded and no code from the internet is
run.

If you already have a `tokenizer.json` on your Mac, you can use it instead and
download nothing at all:

```bash
python3 pipeline/tokenizer_cost.py --repos "" \
  --tokenizer "Llama-3.1-8B=~/Downloads/tokenizer.json" \
  --output data/tokenizer_cost.md
```

Repeat `--tokenizer` for more than one model.

---

## Running the tests

```bash
cd ipersona
python3 -m unittest discover -s tests -v
```

All tests run on **invented** data in `tests/fixtures/`. Your real messages are
never touched.

---

## If something goes wrong

| Message | What it means | What to do |
|---|---|---|
| `Unknown subject 'x'` | The name is not in `subjects.json`. | Fix the spelling in `subjects.json`. |
| `Couldn't tell which sender is the subject` (Messenger) | The subject's Messenger name is missing. | Add it under `"messenger"` in `subjects.json`. |
| `Refusing to build a training set without --consent-confirmed` | Working as intended. | Only add the flag once the consent form is signed. |
| `WARNING: train.jsonl is EMPTY` | Every conversation fell into a holdout. | Export more history, or re-run with `--holdout-days 7`. |
| `input file not found` | The path is wrong. | Check the path; `~` works in quotes. |
| A parse printed `0 messages` | The export is not in the expected format. | Check the file is text (WhatsApp, SMS) or JSON (Messenger). |

---

## What each file does

| File | What it does |
|---|---|
| `common.py` | Shared helpers: the message format, subject names, Sinhala and emoji detection. |
| `subjects.json` | **You edit this.** The two subjects and their names per app. |
| `exclude.txt` | **You edit this.** People whose messages must not be used. |
| `parse_whatsapp.py` | Reads a WhatsApp `.txt` export (both the Android and iOS formats). |
| `parse_messenger.py` | Reads a Facebook Messenger JSON export, fixing Meta's broken encoding. |
| `parse_sms.py` | Reads an SMS Backup & Restore XML file. |
| `redact.py` | Replaces phone numbers, NICs, one-time codes, bank numbers, passport numbers, emails, links and addresses with placeholders like `<PHONE_1>`. It also replaces a correspondent that is a phone number. |
| `filter_people.py` | Drops excluded people and group chats. |
| `build_windows.py` | Joins bursts, cuts windows, and writes the training set. Needs `--consent-confirmed`. |
| `stats.py` | The data report, including the Sinhala share that picks the base model. |
| `tokenizer_cost.py` | Tokens per message for the candidate base models. |
| `requirements.txt` | The one extra package needed (`tokenizers`). |
