-- Meaning search (2026-11-18): short pieces of conversation (≤ 8 messages / ~700 chars, split at
-- 30-minute gaps), each embedded once into the CHUNKS Vectorize index ("c:<id>").
CREATE TABLE IF NOT EXISTS chunks (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  persona     TEXT NOT NULL,
  chat_id     TEXT NOT NULL,
  start_ts    INTEGER NOT NULL,
  end_ts      INTEGER NOT NULL,
  n           INTEGER NOT NULL,
  text        TEXT NOT NULL,
  embedded_ts INTEGER
);
CREATE INDEX IF NOT EXISTS ix_chunks_backlog ON chunks(id) WHERE embedded_ts IS NULL;
CREATE INDEX IF NOT EXISTS ix_chunks_persona_ts ON chunks(persona, start_ts);
