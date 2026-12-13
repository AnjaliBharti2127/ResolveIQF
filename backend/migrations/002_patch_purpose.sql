-- Distinguish reproduction patches (new failing tests only) from fix attempts,
-- and keep the evidence a patch was based on.
ALTER TABLE patch_proposals ADD COLUMN purpose text NOT NULL DEFAULT 'fix' CHECK (purpose IN ('fix','reproduction'));
ALTER TABLE patch_proposals ADD COLUMN evidence_refs jsonb NOT NULL DEFAULT '[]'::jsonb;
