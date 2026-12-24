-- One-time 6-digit codes to sign the Android app in without typing the long ADMIN_TOKEN.
CREATE TABLE IF NOT EXISTS pair_codes (
  code       TEXT PRIMARY KEY,
  created_ts INTEGER NOT NULL,
  used_ts    INTEGER NOT NULL DEFAULT 0
);
-- Failed attempts, for rate limiting (brute force of 6 digits is blocked after a few tries).
CREATE TABLE IF NOT EXISTS pair_attempts (
  ts INTEGER NOT NULL,
  ok INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_pair_attempts_ts ON pair_attempts(ts);
