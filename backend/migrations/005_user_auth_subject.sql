-- Links a profile to an identity-provider subject when they differ (e.g. seeded demo users signing in
-- through Supabase, whose `sub` is assigned by Supabase). Linking is an explicit admin action
-- (scripts/link_user.py), never automatic by email.
ALTER TABLE users ADD COLUMN auth_subject text;
CREATE UNIQUE INDEX users_auth_subject_uq ON users (auth_subject) WHERE auth_subject IS NOT NULL;
