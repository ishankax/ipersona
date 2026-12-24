# iPersona bot — Telegram + web app on Cloudflare

One Cloudflare Worker is the whole backend: it receives your Telegram messages, remembers
everything (D1 + Vectorize), builds the prompt, calls the model endpoint from `infer/`, and
answers line by line the way the person texts. The same Worker serves a private web chat page
at `/app` with a photo/video gallery. It runs on the Free plan.

## 0. What you need

- The Cloudflare account you already have.
- Node.js (`node --version` ≥ 22; this Mac has 25).
- A Telegram bot token: open Telegram → **@BotFather** → `/newbot` → copy the token.
- Your Telegram user id: message **@userinfobot**, it replies with a number.
- The model endpoint from `infer/` (`INFER_URL`, `INFER_API_KEY`).

## 1. Install and log in (once)

```bash
cd ~/ai-sand/ipersona/bot
```
```bash
npm install
```
```bash
npx wrangler login
```

## 2. Create the storage (once)

```bash
npx wrangler d1 create ipersona
```
Copy the `database_id` it prints into `wrangler.toml` (replace `REPLACE-WITH-ID-FROM-wrangler-d1-create`).

```bash
npx wrangler vectorize create ipersona-memory --dimensions=1024 --metric=cosine
```
```bash
npx wrangler vectorize create-metadata-index ipersona-memory --propertyName=persona --type=string
```
The second command matters: recall filters vectors by persona, and Vectorize only filters on
metadata that has an index — created **before** the vectors are inserted. Without it, vector
recall silently returns nothing (it did until 2026-11-17).
```bash
npx wrangler r2 bucket create ipersona-media
```
```bash
npm run migrate
```

## 3. Settings and secrets

Private values stay out of the repo: `deploy.sh` reads `~/ipersona-data/bot.env`
(`ALLOWED_USER_IDS` = your Telegram id, `OWNER_NAME`, `OWNER_RELATION`, `INFER_URL`,
`INFER_MODEL`, `PERSONA_MODELS`) and passes them to `wrangler deploy --var`; `deploy.sh --secrets`
also uploads the four secrets from `~/ipersona-data/secrets.env`. `wrangler.toml` keeps only
`DEFAULT_PERSONA` and `PERSONAS`.

**Persona ids** are short, lowercase, no spaces (`asha`, `chathu_s`) — the same id you pass to
`import:history --persona`. They are not the folder names (`Chathu Dilki` would not work in
`/persona`).

**One model per persona.** Each person is a different trained model, so tell the bot which model
answers for which persona in `PERSONA_MODELS`:

```
PERSONA_MODELS = "asha=you/ipersona-asha, bimali=you/ipersona-bimali"
```

That is the model name the endpoint expects (an HF repo on a HF Endpoint, a LoRA name under vLLM
multi-LoRA). A persona served by a *different* endpoint gets it after `@`:
`chathu_s=you/ipersona-chathu@https://yyyy.endpoints.huggingface.cloud/v1`, and if that endpoint
has its own key, `npx wrangler secret put INFER_API_KEY_CHATHU_S`. Personas not in the map use
`INFER_URL` / `INFER_MODEL` / `INFER_API_KEY`. `/status` shows which model the current persona uses.

Secrets (each command asks for the value; nothing is written to a file in the repo):

```bash
npx wrangler secret put BOT_TOKEN
```
```bash
npx wrangler secret put WEBHOOK_SECRET
```
```bash
npx wrangler secret put INFER_API_KEY
```
```bash
npx wrangler secret put ADMIN_TOKEN
```

`WEBHOOK_SECRET` and `ADMIN_TOKEN`: make up long random strings (`openssl rand -hex 24`
prints one). `ADMIN_TOKEN` is also the password of the web app until Cloudflare Access is set up.

## 3b. Chat store: D1 or Turso (both supported)

The Worker talks to the chat store through `db(env)` (`src/env.ts`). With nothing extra it uses
the D1 binding. Set `TURSO_URL=libsql://…turso.io` in `~/ipersona-data/bot.env` and
`TURSO_AUTH_TOKEN` in `~/ipersona-data/secrets.env`, redeploy with `bash deploy.sh --secrets`,
and the same SQL runs on **Turso** (SQLite + FTS5 + triggers, like D1). Why both: D1 Free meters
5 M row reads/day (the one-time history import used a day's worth); Turso Free allows 500 M reads
and 10 M writes a month, no card. `/status` and `/admin/health` say which store is active.

Schema and history go into Turso with the same files, via its HTTP API (no CLI needed):

```bash
python3 scripts/turso_apply.py migrations/0001_init.sql migrations/0002_media_rules.sql
```
```bash
python3 scripts/turso_apply.py --chunk 200 import-asha/batch-*.sql
```
```bash
python3 scripts/turso_apply.py --sql "SELECT COUNT(*) AS n FROM messages"
```

If an import stops with a network error, the last chunk may or may not have landed. Remove any
duplicates before resuming with `--start N`:

```bash
python3 scripts/turso_apply.py --sql "DELETE FROM messages WHERE source='history' AND id NOT IN (SELECT MIN(id) FROM messages WHERE source='history' GROUP BY persona, ts, role, chat_id, text)"
```

Facts, style card and embeddings go through the Worker's `/admin/…` endpoints as in step 5 —
they write to whichever store is active. Switching back to D1: empty `TURSO_URL`, redeploy.


### Several people

Give each person an id (lowercase, `_` for spaces) and import each the same way:

```bash
npm run import:history -- --persona chathu_dilki --input "$HOME/ipersona-data/out/Chathu Dilki/filtered.jsonl" --style-card "$HOME/ipersona-data/out/Chathu Dilki/style_card.txt" --out ./import-chathu_dilki
```

List every id in `PERSONAS` (`wrangler.toml`). Only ids in `PERSONA_MODELS` (`bot.env`) get
replies; the rest answer "no trained model yet" and keep their memory, so nobody speaks with
someone else's model. Add `id=model` there once a person is trained, and redeploy.

On Turso the memory vectors are stored in Turso too (`session_vectors`), so the number of people
is not limited by Vectorize Free (~4,880 vectors). Run the `/admin/embed` loop **after** every
import has finished: sessions that have no text yet are marked done and would be skipped.


### /ask — questions about the history (uncensored)

`/ask did she ever talk about moving abroad?` searches the current persona's history (words +
meaning, 12 excerpts) and has an **uncensored** model answer plainly with dates and excerpt numbers —
not in the persona's voice, and no trained persona model is needed, so it works for all 11.

Answering model, first that works:
1. **your own GPU** — set `ASK_GPU_MODEL` in `~/ipersona-data/bot.env` to the uncensored base model
   name served at `INFER_URL` (e.g. the Dolphin base next to the persona LoRAs). Nothing leaves your server.
2. **OpenRouter** — `nousresearch/hermes-4-405b` by default (best at who-said-what on real
   questions), with `cognitivecomputations/dolphin-mistral-24b-venice-edition` (fully uncensored)
   as automatic fallback if Hermes refuses or fails. Measured 2026-11-18: ≈ $0.0006 per question;
   neither refused adult questions about the owner's own chats. Both still guess at some Singlish
   translations — the answer quotes the original words, and the excerpts are listed under it. Create a key at
   openrouter.ai → Keys, add a few dollars of credit, put `ASK_API_KEY=sk-or-…` in
   `~/ipersona-data/secrets.env`, then `bash deploy.sh --secrets`. The matching excerpts and your
   question are sent to OpenRouter and its provider; `ASK_PRIVATE="1"` (default) asks OpenRouter to
   use only providers that do not collect data — if that leaves no provider, /ask says so, and
   `ASK_PRIVATE="0"` lifts it (your choice).

## 4. Deploy and connect Telegram

```bash
npm run deploy
```
It prints the Worker URL, e.g. `https://ipersona-bot.<you>.workers.dev`. Tell Telegram where to
send messages (replace WORKER and TOKEN):

```bash
curl -s -X POST "https://WORKER/admin/set-webhook" -H "Authorization: Bearer TOKEN"
```

Open the bot in Telegram, send `/help`. Then say something. The first reply after a quiet
spell takes a few minutes if the GPU is asleep — the bot says "waking up…".

## 5. Load the history, facts, style card and media

From the importer's output (`~/ipersona-data/out/<person>/`):

```bash
npm run import:history -- --persona nuwan --input ~/ipersona-data/out/nuwan/filtered.jsonl --facts ~/ipersona-data/out/nuwan/facts.jsonl --style-card ~/ipersona-data/out/nuwan/style_card.txt --out ./import-nuwan
```

It writes SQL files and a `RUN.md` with the exact commands (D1 Free takes 100,000 rows a day,
so a large history is loaded over a few days). Then the vectors:

```bash
curl -s -X POST "https://WORKER/admin/embed?limit=50" -H "Authorization: Bearer TOKEN"
```

repeat until it answers `{"embedded":0}` (the nightly cron also does this).

Media: build and approve the catalogue with `media/catalog.py` (see `../media/README.md`), then
`python3 media/catalog.py export --person nuwan` and follow its `RUN.md` (upload.sh + media.sql).
Apply the second migration first if the database was created before it existed: `npm run migrate`. The `import-*` and `media-*` folders hold real data and
are ignored by git.

## 6. The web app

`https://WORKER/app` — enter the `ADMIN_TOKEN` once; the persona switch is at the top, the
gallery tab shows the approved media (including videos too large for Telegram).

To put it behind Cloudflare Access instead of the token (recommended once it works): Zero Trust
→ Access → Applications → Add → Self-hosted → domain = your worker URL → policy: allow your
e-mail → copy the **Application Audience (AUD) tag** into `ACCESS_AUD` and your team name into
`ACCESS_TEAM` in `wrangler.toml` → `npm run deploy`.

## Commands in Telegram

| Command | What |
|---|---|
| `/persona <name>` | switch persona (each has its own memory) |
| `/ask <question>` | answer from memory with dates ("when did we last talk about kandy") |
| `/memories <words>` | list matching memories with ids |
| `/forget m123` / `f12` / `s4` | delete a message, a fact, or a whole session |
| `/mood <text>` / `/mood clear` | nudge the persona's mood |
| `/pause` / `/resume` | stop / start replying |
| `/photo [words]` / `/video [words]` | send an approved file matching the words; "send me a pic" / "photo ekak ewanna" in chat works too |
| `/mediastats` | what has been sent, when |
| `/export` | last 500 messages as a text file |
| `/status` | persona, counts, endpoint |

## How it works (for the curious)

- Telegram → `/webhook` (secret header checked, stranger ids ignored) → a Durable Object per
  chat queues the message and answers 1.5 s later, so a burst of your messages becomes one turn
  and replies come line by line with 1–3 s typing pauses. Cold endpoints (minutes) are fine
  because the DO is not bound by the webhook's time limit.
- Memory: every message goes to D1 with its Singlish search key (`kawada` finds `kewada`);
  sessions (gap > 30 min) get one bge-m3 vector each in Vectorize (that is why the Free plan's
  ≈ 4,800 vectors last for years). Recall = FTS top 8 + vector top 8 → reciprocal-rank fusion
  with a recency bonus → the best 5, injected as `[You remember (date): …]` lines.
- Every 40 turns the persona writes itself ≤ 150-word notes (the rolling summary). Every night
  a cron extracts facts from the day's chat and embeds the sessions that closed.
- Prompt budget ≤ 3,000 input tokens: memories are dropped first (oldest), then old turns.
- Nothing said on Telegram is ever written to a training file — memory tables only.

## When Workers Paid ($5/month) becomes necessary

- More than ~4,800 sessions in Vectorize (years of use), or
- replies failing with CPU-time errors (the Free plan allows 10 ms of CPU per request; the
  fusion and prompt building take ~1–2 ms, so this should not happen), or
- more than 100,000 D1 row writes in a day (only during a big history import).

## Tests

```bash
npm test
```

44 tests: the Singlish key port is checked against outputs of the Python implementation, the
fusion, the prompt budget, the reply splitter, the endpoint client (503 retry, "waking up"),
the Telegram wrapper and the commands. The Worker itself is exercised the first time you
deploy — expect to paste me one error from `npx wrangler tail` if something is off.
