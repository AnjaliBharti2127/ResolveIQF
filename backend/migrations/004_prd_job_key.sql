-- A PRD version produced by a background job records the job's key, so a job retried after a crash
-- does not create the same version twice.
ALTER TABLE prd_versions ADD COLUMN job_key text;
CREATE UNIQUE INDEX prd_versions_job_key_uq ON prd_versions (job_key) WHERE job_key IS NOT NULL;
