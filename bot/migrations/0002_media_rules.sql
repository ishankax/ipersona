-- Media rules from media/catalog.py: allowed flag, consent reference, sha256, descriptive fields, send log.
ALTER TABLE media ADD COLUMN people TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN setting TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN mood TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN clothing TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN place TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN taken_on TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN caption_style TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN allowed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE media ADD COLUMN consent_ref TEXT NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN sha256 TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS media_sends (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts        INTEGER NOT NULL,
  persona   TEXT NOT NULL,
  chat_id   TEXT NOT NULL,
  media_id  TEXT NOT NULL,
  kind      TEXT NOT NULL,
  hints     TEXT NOT NULL DEFAULT '',
  caption   TEXT NOT NULL DEFAULT '',
  channel   TEXT NOT NULL DEFAULT 'telegram'
);
CREATE INDEX IF NOT EXISTS ix_media_sends_persona ON media_sends(persona, ts);
