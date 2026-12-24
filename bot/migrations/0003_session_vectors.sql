-- Session memory vectors stored in the chat store itself (Turso/libSQL native vectors).
-- Used when the store is Turso: Vectorize Free holds only ~4,880 vectors of 1024 dims, which one
-- persona (Asha: 4,468 sessions) nearly fills. On D1 this table is created but stays empty
-- (F32_BLOB is only a type name to plain SQLite) and Vectorize is used instead.
CREATE TABLE IF NOT EXISTS session_vectors (
  session_id    INTEGER PRIMARY KEY,
  persona       TEXT NOT NULL,
  ts            INTEGER NOT NULL,
  correspondent TEXT NOT NULL DEFAULT '',
  channel       TEXT NOT NULL DEFAULT '',
  emb           F32_BLOB(1024) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_session_vectors_persona ON session_vectors(persona);
