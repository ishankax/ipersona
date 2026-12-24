-- iPersona memory store (D1 / SQLite). Everything is namespaced by persona.
-- Nothing in these tables is ever used for training; this is the bot's memory only.

CREATE TABLE IF NOT EXISTS messages (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  persona     TEXT NOT NULL,
  ts          INTEGER NOT NULL,            -- unix seconds
  role        TEXT NOT NULL,               -- 'user' (the owner) | 'assistant' (the persona)
  source      TEXT NOT NULL DEFAULT 'bot', -- 'bot' | 'web' | 'history'
  channel     TEXT NOT NULL DEFAULT 'telegram',
  chat_id     TEXT NOT NULL DEFAULT '',    -- Telegram chat id, 'web:<email>', or the imported chat id
  correspondent TEXT NOT NULL DEFAULT '',  -- for imported history: who the persona was talking to
  session_id  INTEGER,                     -- conversation session (gap > 30 min starts a new one)
  text        TEXT NOT NULL,
  key         TEXT NOT NULL DEFAULT '',    -- Singlish search key (singlish.ts)
  skeleton    TEXT NOT NULL DEFAULT '',
  media_ref   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_messages_persona_ts ON messages(persona, ts);
CREATE INDEX IF NOT EXISTS ix_messages_session ON messages(session_id);

-- Full-text search over raw text and the Singlish key (external-content FTS5).
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
  text, key, content='messages', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, text, key) VALUES (new.id, new.text, new.key);
END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, text, key) VALUES ('delete', old.id, old.text, old.key);
END;
CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, text, key) VALUES ('delete', old.id, old.text, old.key);
  INSERT INTO messages_fts(rowid, text, key) VALUES (new.id, new.text, new.key);
END;

-- One row per conversation session; one Vectorize vector per session (Free plan ≈ 4,800 vectors).
CREATE TABLE IF NOT EXISTS sessions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  persona     TEXT NOT NULL,
  correspondent TEXT NOT NULL DEFAULT '',
  channel     TEXT NOT NULL DEFAULT 'telegram',
  start_ts    INTEGER NOT NULL,
  end_ts      INTEGER NOT NULL,
  n_messages  INTEGER NOT NULL DEFAULT 0,
  summary     TEXT NOT NULL DEFAULT '',     -- short text that gets embedded (first ~1,500 chars)
  embedded_ts INTEGER                       -- NULL until the vector is in Vectorize
);
CREATE INDEX IF NOT EXISTS ix_sessions_persona ON sessions(persona, end_ts);

CREATE TABLE IF NOT EXISTS facts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  persona     TEXT NOT NULL,
  text        TEXT NOT NULL,
  source      TEXT NOT NULL DEFAULT '',     -- 'profile' | 'chat:<message ids>' | 'owner'
  ts          INTEGER NOT NULL,
  confidence  REAL NOT NULL DEFAULT 0.8,
  active      INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_facts_persona ON facts(persona, active);

CREATE TABLE IF NOT EXISTS summaries (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  persona     TEXT NOT NULL,
  period      TEXT NOT NULL,                -- 'rolling' | 'YYYY-MM-DD'
  ts          INTEGER NOT NULL,
  text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_summaries_persona ON summaries(persona, ts);

CREATE TABLE IF NOT EXISTS media (
  id          TEXT PRIMARY KEY,             -- id from media_catalog.csv
  persona     TEXT NOT NULL,
  kind        TEXT NOT NULL,                -- photo | video | audio
  r2_key      TEXT NOT NULL,
  filename    TEXT NOT NULL,
  consent_level INTEGER NOT NULL DEFAULT 0, -- 0 public, 1 private, 2 intimate
  tags        TEXT NOT NULL DEFAULT '',
  bytes       INTEGER NOT NULL DEFAULT 0,
  sent_count  INTEGER NOT NULL DEFAULT 0,
  last_sent_ts INTEGER
);

CREATE TABLE IF NOT EXISTS chats (
  chat_id     TEXT PRIMARY KEY,             -- Telegram chat id or 'web:<email>'
  persona     TEXT NOT NULL,
  paused      INTEGER NOT NULL DEFAULT 0,
  mood        TEXT NOT NULL DEFAULT '',
  turns_since_summary INTEGER NOT NULL DEFAULT 0,
  updated_ts  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS style_cards (
  persona     TEXT PRIMARY KEY,
  text        TEXT NOT NULL,
  updated_ts  INTEGER NOT NULL
);
