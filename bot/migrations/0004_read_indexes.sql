-- Indexes that keep row READS small (Turso Free meters 500M reads/month, D1 Free 5M/day).
-- Without the first one, every imported message scanned all of its persona's sessions
-- (~750M reads for 342k messages on 2026-11-17 — it used up both free quotas).
CREATE INDEX IF NOT EXISTS ix_sessions_persona_summary ON sessions(persona, summary);
-- currentSession(): the newest session with this correspondent/channel, per stored message.
CREATE INDEX IF NOT EXISTS ix_sessions_lookup ON sessions(persona, correspondent, channel, end_ts);
-- embedBacklog(): only sessions still waiting (embedded_ts is reset to NULL when a session grows).
CREATE INDEX IF NOT EXISTS ix_sessions_backlog ON sessions(end_ts) WHERE embedded_ts IS NULL;
-- recentTurns()/export/web history: one chat's newest messages, not the whole persona.
CREATE INDEX IF NOT EXISTS ix_messages_chat ON messages(persona, chat_id, ts);
