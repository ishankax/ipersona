# iPersona import — drop files in a folder, run one command

This is the "just paste the data" way to use the pipeline. You make one folder
per person, drop every export into it (zipped or not, with or without media),
and run one command. It unpacks, recognises, parses, cleans, measures, indexes
and tells you what it found and what it needs from you.

## 1. One-time setup (2 minutes)

Open **Terminal** (⌘-space, type Terminal). Paste these one at a time:

```bash
mkdir -p ~/ipersona-data/raw
```

```bash
cd ~/ai-sand/ipersona
```

That's it. Nothing to install: it uses only the Python that is already on the Mac.

## 2. Make a folder per person and drop the exports in

```
~/ipersona-data/raw/
    nuwan/            ← one folder per person, any name you like
        me.txt          ← this person's names and numbers (see below)
        WhatsApp Chat with Fathima.zip
        WhatsApp Chat with Amma.txt
        sms-20241231.xml
        facebook-nuwan.zip
        imazing/
            Fathima.csv
    fathima/
        me.txt
        ...
```

You can keep zips zipped. Sub-folders are fine. Several accounts or phone
numbers for one person are fine — they all go in the same folder.

### `me.txt` — who this person is

One name or number per line: every display name this person has in WhatsApp
and Messenger, and every phone number their own phones had (for SMS/iMessage):

```
Nuwan Rajapaksha
Nuwan
0771234567
+94712345678
```

If you leave `me.txt` out, the importer fills it in: **you** are the sender who appears in
several folders (written to `raw/owner.txt`), so everyone else in a folder is that person.
The names it chose are listed in `STATUS.md`; check them once.

**The folder name is the persona's name.** It goes into every training card ("You are Fathima,
texting …") and into the bot. The names in `me.txt` only say which messages are theirs — the
phone-contact label ("Fathima office", "Bimali Sex") never becomes the persona's name.

Optional files in the same folder:

| File | What it is | Example line |
|---|---|---|
| `contacts.csv` | phone number → name, so SMS shows names | `0779988776,Fathima` |
| `relations.csv` | name → relation, used in the training prompt | `Fathima,partner` |
| `exclude.txt` | people whose messages must never be used (minors, no consent) | `Nimal` |

A `raw/exclude.txt` one level up applies to every person.

### What exports it understands

| Source | How to export | Status |
|---|---|---|
| WhatsApp | chat → ⋮ → More → Export chat (with or without media) | tested |
| Android SMS | *SMS Backup & Restore* app → XML | tested |
| Android SMS (other app) | *SMS Exporter* (smartpositive.com) → CSV or TXT | tested on real files |
| iPhone SMS / iMessage | iMazing → Messages → Export (CSV or TXT) | **unverified** — written from iMazing's column names, not a real file; if it reports 0 messages, send me the first line (the header) of the CSV |
| Facebook / Messenger | facebook.com → Settings → Download your information → **JSON** | tested |
| Facebook HTML download | same, HTML format | **unverified** — works on the 2019–2024 page layout |
| Facebook profile | included in the download (`profile_information.json`) | tested |
| Photos, videos, voice notes | anywhere in the folder | catalogued, not moved |

## 3. Run it

```bash
python3 ingest/run.py
```

One person only:

```bash
python3 ingest/run.py --person nuwan
```

Also build the training set (only after the consent form is signed):

```bash
python3 ingest/run.py --person nuwan --consent-confirmed
```

Run it as often as you like: files it has already read are skipped, new or
changed files are picked up.

## 4. Read the status

Everything lands in `~/ipersona-data/out/<person>/`:

| File | What it is |
|---|---|
| `STATUS.md` | **Start here.** Every export found, how many messages, how many are yours, warnings, next steps. |
| `all.jsonl` | every message, merged and de-duplicated |
| `all.redacted.jsonl` | the same with phone numbers, NICs, codes, emails, links replaced |
| `review.jsonl` | **read every line** — each thing that was removed, with the original |
| `filtered.jsonl` | redacted minus excluded people and group chats (this feeds training) |
| `stats.md` | counts per source/person/year, Sinhala-script share, base-model decision |
| `facts.jsonl` | one-line facts from the Facebook profile (for the bot's memory) |
| `media_catalog.csv` | every photo/video/voice note: where it is, which chat, whether a message refers to it. Fill `consent_level` before the bot may send any of them. |
| `search.sqlite` | the search index |
| `dataset/` | `train.jsonl` etc. — only with `--consent-confirmed` |
| `subjects.json` | the identity file the pipeline scripts use (built from `me.txt`) |

The same status is printed in the Terminal. `~/ipersona-data/out/STATUS.md`
is the one-line summary for all people.

Nothing in `raw/` is ever changed. Zips are unpacked into `raw/<person>/_unpacked/`.

## 5. Search the history

```bash
python3 ingest/search.py --person nuwan "kandy trip"
```

```bash
python3 ingest/search.py --person nuwan "kawada enne" --who fathima --since 2023-01-01
```

```bash
python3 ingest/search.py --person nuwan --list-people
```

It matches the words as typed **and** their Singlish search key, so `kawada`
also finds `kewada` and `kawda` once the Singlish layer is in. Each hit shows
the date, who said it, and two messages before and after.

Asking questions in plain language ("when did we last talk about Kandy?") is
the bot's `/ask` command (Phase 6): it uses this same index plus the persona
model, so it needs no extra account.

## 6. Sort the media into folders (optional)

```bash
python3 ingest/run.py --person nuwan --copy-media ~/ipersona-data/media
```

Copies every photo/video/voice note into
`~/ipersona-data/media/<person>/<photo|video|audio>/<chat>/`. The catalogue then
points at the copies. The raw export is still untouched.

## If something is wrong

| What STATUS.md says | What to do |
|---|---|
| *your names were GUESSED* | Open `raw/<person>/me.txt`, fix the names, run again. |
| *none of the messages are yours* | The name in `me.txt` is not spelled exactly as that export writes it. Copy it from the export. |
| *0 messages recognised* (iMazing) | Send the first line of the file (the column names). |
| *Files I did not recognise* | Harmless; they are ignored. Tell me if one of them is a chat export. |
| *training set NOT built* | Read the reason on that line; usually the export is too short. |
