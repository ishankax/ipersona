# iPersona media library — what the bot may send

The bot sends a photo, video or voice note only when it is in **your catalogue** with
`allowed=yes`. Nothing else, ever. The catalogue is a CSV you edit, outside the repo:
`~/ipersona-data/media/catalog-<person>.csv`.

Rules the code enforces (both here and inside the Worker):

1. only `allowed=yes` rows are exported and sendable;
2. a row with `explicit` 2 or 3 is skipped unless `consent_ref` names the signed consent record;
3. the file's `sha256` must still match — an edited or swapped file is refused;
4. no file is ever generated or edited; `compress.py` only makes smaller *copies* for Telegram;
5. every send is logged in the Worker (`media_sends` table, see `/mediastats` in Telegram).

## 1. Build the catalogue

After `ingest/run.py` has listed the media it found:

```bash
cd ~/ai-sand/ipersona
```
```bash
python3 media/catalog.py init --person nuwan
```

Extra folders (a phone's camera roll, a shared album):

```bash
python3 media/catalog.py init --person nuwan --add ~/Pictures/for-ipersona
```

Every new row starts with `allowed=no`. Open the CSV (Numbers or Excel) and fill in:

| Column | What to put |
|---|---|
| `people` | who is in it (`nuwan`, `nuwan,fathima`) |
| `setting` | `home`, `beach`, `office`, `car`, `restaurant`, … |
| `mood` | `happy`, `sleepy`, `teasing`, `serious`, … |
| `clothing` | free text, used for matching ("the red dress") |
| `explicit` | 0 = anyone could see it · 1 = private · 2 = intimate · 3 = most private |
| `place`, `taken_on` | optional |
| `caption_style` | optional hint: `none`, `one word`, `teasing`, `emoji only` |
| `tags` | comma-separated words the bot matches against what you ask for (`selfie, kandy, night, red dress`) — Singlish is fine (`photo eka`, `hotel eke`) |
| `allowed` | `yes` to let the bot send it |
| `consent_ref` | required when `explicit` ≥ 2, e.g. `consent-2026-11-01-fathima` |

## 2. Check it

```bash
python3 media/catalog.py check --person nuwan
```

Lists every row that cannot be sent and why (missing consent_ref, changed file, …) and the
files too big for Telegram.

```bash
python3 media/catalog.py stats --person nuwan
```

## 3. Telegram-sized copies (optional)

Photos over 10 MB and videos over 50 MB cannot go through Telegram (they still show in the
web app). Make smaller copies — originals untouched, copies inherit the same rules:

```bash
python3 media/compress.py --person nuwan
```

(videos need ffmpeg: `brew install ffmpeg`).

## 4. Export to the bot

```bash
python3 media/catalog.py export --person nuwan
```

then follow `~/ipersona-data/out/nuwan/media-export/RUN.md` (one `upload.sh`, one
`media.sql`). Re-run `export` whenever the catalogue changes; it replaces the rows.

## How the bot decides to send

1. Your message is checked for a media request two ways: a word list with Singlish variants
   (`photo`, `pic`, `selfie`, `video`, `ewanna`, `denna`, …) and, if that is unsure, the model
   itself is asked (temperature 0): *does this ask for a photo or video, which kind, what hints?*
2. Hints (`beach`, `red dress`, `last night`) are matched against `tags`, `setting`, `mood`,
   `clothing`, `place` using the same Singlish key as search, so `biich` still finds `beach`.
3. Among the matching, sendable files the least-recently-sent wins (no repeats until all have
   been sent once); the persona's reply comes first, then the file with a short caption in its
   own voice (or none — `caption_style`).
4. No match → the persona answers in character and sends nothing.
