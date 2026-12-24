-- Android app (2026-11-18): one shared live history per person, profiles, uploads, cost log.

-- Live (non-imported) messages of one person, newest first — the shared chat across Telegram and
-- the app. Partial index: only live rows, so a person with 100k imported messages stays cheap.
CREATE INDEX IF NOT EXISTS ix_messages_live ON messages(persona, ts) WHERE source != 'history';

CREATE TABLE IF NOT EXISTS persona_profiles (
  persona      TEXT PRIMARY KEY,
  display_name TEXT NOT NULL DEFAULT '',
  about        TEXT NOT NULL DEFAULT '',
  photo_key    TEXT NOT NULL DEFAULT '',     -- R2 key of the profile photo
  updated_ts   INTEGER NOT NULL DEFAULT 0
);

-- Photos/videos the owner sends from the app (the persona's own media library is `media`).
CREATE TABLE IF NOT EXISTS uploads (
  id       TEXT PRIMARY KEY,                -- random id, also in messages.media_ref as "upload:<id>"
  persona  TEXT NOT NULL,
  r2_key   TEXT NOT NULL,
  kind     TEXT NOT NULL,                   -- photo | video | audio | file
  mime     TEXT NOT NULL DEFAULT '',
  bytes    INTEGER NOT NULL DEFAULT 0,
  ts       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_uploads_persona ON uploads(persona, ts);

-- What paid model calls cost (OpenRouter reports the exact cost per call).
CREATE TABLE IF NOT EXISTS usage_log (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  ts         INTEGER NOT NULL,
  kind       TEXT NOT NULL,                 -- ask | chat
  persona    TEXT NOT NULL DEFAULT '',
  model      TEXT NOT NULL DEFAULT '',
  tokens_in  INTEGER NOT NULL DEFAULT 0,
  tokens_out INTEGER NOT NULL DEFAULT 0,
  cost       REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_usage_ts ON usage_log(ts);
