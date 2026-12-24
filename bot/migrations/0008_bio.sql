-- Sinhala biography per person (2026-11-18), generated from the history and shown in the app profile.
ALTER TABLE persona_profiles ADD COLUMN bio TEXT NOT NULL DEFAULT '';
ALTER TABLE persona_profiles ADD COLUMN bio_ts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE persona_profiles ADD COLUMN bio_model TEXT NOT NULL DEFAULT '';
