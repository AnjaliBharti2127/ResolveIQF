-- ResolveIQ initial schema.
-- Text + CHECK constraints instead of Postgres enums: easier to evolve with plain migrations.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE organizations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    slug        text NOT NULL UNIQUE,
    issue_prefix text NOT NULL DEFAULT 'RIQ',
    next_issue_number integer NOT NULL DEFAULT 1,
    next_ticket_number integer NOT NULL DEFAULT 1,
    settings    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- users.id is the Supabase auth.users id (sub claim). No FK to auth schema so the
-- same migrations run on plain Postgres for local development and tests.
CREATE TABLE users (
    id           uuid PRIMARY KEY,
    email        text NOT NULL UNIQUE,
    display_name text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE memberships (
    user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id     uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    role       text NOT NULL CHECK (role IN ('requester','engineer','product_manager','admin')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, org_id)
);

CREATE TABLE issues (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    number          integer NOT NULL,
    title           text NOT NULL,
    description     text NOT NULL,
    status          text NOT NULL DEFAULT 'open' CHECK (status IN
                    ('open','needs_info','investigating','awaiting_approval','escalated',
                     'prd_in_review','planned','in_progress','resolved','closed')),
    classification  text CHECK (classification IN
                    ('bug','new_feature','enhancement','configuration','duplicate','undetermined')),
    priority        text NOT NULL DEFAULT 'medium' CHECK (priority IN ('low','medium','high','critical')),
    requester_id    uuid NOT NULL REFERENCES users(id),
    owner_id        uuid REFERENCES users(id),
    duplicate_of_id uuid REFERENCES issues(id),
    agent_status    text NOT NULL DEFAULT 'idle' CHECK (agent_status IN ('idle','queued','running','failed')),
    reopen_count    integer NOT NULL DEFAULT 0,
    embedding       vector(256),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    resolved_at     timestamptz,
    closed_at       timestamptz,
    UNIQUE (org_id, number)
);
CREATE INDEX issues_org_status_idx ON issues (org_id, status);

CREATE TABLE messages (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id    uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    author_type text NOT NULL CHECK (author_type IN ('user','agent','system')),
    author_id   uuid REFERENCES users(id),
    content     text NOT NULL,
    metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX messages_issue_idx ON messages (issue_id, created_at);

-- Structured working memory ("case file") for the agent, one row per issue.
CREATE TABLE agent_state (
    issue_id   uuid PRIMARY KEY REFERENCES issues(id) ON DELETE CASCADE,
    org_id     uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    state      jsonb NOT NULL DEFAULT '{}'::jsonb,
    version    integer NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agent_runs (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id      uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    trigger       text NOT NULL CHECK (trigger IN ('issue_created','user_message','approval_decision','prd_revision','reopen','retry','followup')),
    triggered_by  uuid REFERENCES users(id),
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed')),
    steps         integer NOT NULL DEFAULT 0,
    tool_calls    integer NOT NULL DEFAULT 0,
    input_tokens  integer NOT NULL DEFAULT 0,
    output_tokens integer NOT NULL DEFAULT 0,
    cost_usd      numeric(12,6) NOT NULL DEFAULT 0,
    outcome       jsonb,
    error         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    started_at    timestamptz,
    finished_at   timestamptz
);
CREATE INDEX agent_runs_issue_idx ON agent_runs (issue_id, created_at);

CREATE TABLE llm_calls (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id             uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    run_id             uuid REFERENCES agent_runs(id) ON DELETE CASCADE,
    issue_id           uuid REFERENCES issues(id) ON DELETE CASCADE,
    purpose            text NOT NULL,
    model              text NOT NULL,
    input_tokens       integer NOT NULL DEFAULT 0,
    output_tokens      integer NOT NULL DEFAULT 0,
    cache_read_tokens  integer NOT NULL DEFAULT 0,
    cache_write_tokens integer NOT NULL DEFAULT 0,
    cost_usd           numeric(12,6) NOT NULL DEFAULT 0,
    latency_ms         integer NOT NULL DEFAULT 0,
    stop_reason        text,
    error              text,
    created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX llm_calls_org_created_idx ON llm_calls (org_id, created_at);

CREATE TABLE tool_executions (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id      uuid REFERENCES issues(id) ON DELETE CASCADE,
    run_id        uuid REFERENCES agent_runs(id) ON DELETE CASCADE,
    tool_name     text NOT NULL,
    input         jsonb NOT NULL DEFAULT '{}'::jsonb,
    output        jsonb,
    status        text NOT NULL CHECK (status IN ('succeeded','failed','denied','timeout')),
    denial_reason text,
    error         text,
    actor_type    text NOT NULL DEFAULT 'agent' CHECK (actor_type IN ('agent','user','system')),
    actor_id      uuid REFERENCES users(id),
    duration_ms   integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tool_exec_issue_idx ON tool_executions (issue_id, created_at);

CREATE TABLE evidence (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id            uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id          uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    seq               integer NOT NULL,
    kind              text NOT NULL CHECK (kind IN ('tool_result','knowledge','user_statement','test_result')),
    tool_execution_id uuid REFERENCES tool_executions(id) ON DELETE SET NULL,
    knowledge_id      uuid,
    message_id        uuid REFERENCES messages(id) ON DELETE SET NULL,
    summary           text NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (issue_id, seq)
);

CREATE TABLE classifications (
    id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id                   uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id                 uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    version                  integer NOT NULL,
    label                    text NOT NULL CHECK (label IN ('bug','new_feature','enhancement','configuration','duplicate','undetermined')),
    rationale                text NOT NULL,
    evidence_refs            jsonb NOT NULL DEFAULT '[]'::jsonb,
    ungrounded_refs          jsonb NOT NULL DEFAULT '[]'::jsonb,
    self_reported_confidence text CHECK (self_reported_confidence IN ('low','medium','high')),
    source                   text NOT NULL CHECK (source IN ('agent','human')),
    created_by               uuid REFERENCES users(id),
    run_id                   uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
    change_reason            text,
    created_at               timestamptz NOT NULL DEFAULT now(),
    UNIQUE (issue_id, version)
);

CREATE TABLE patch_proposals (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id        uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    run_id          uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
    attempt         integer NOT NULL,
    root_cause      text NOT NULL,
    edits           jsonb NOT NULL,
    diff            text NOT NULL,
    status          text NOT NULL DEFAULT 'proposed' CHECK (status IN
                    ('proposed','applied','tests_passed','tests_failed','rejected','pr_created')),
    workspace_id    text,
    test_result     jsonb,
    pr_url          text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (issue_id, attempt)
);

CREATE TABLE approvals (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id       uuid REFERENCES issues(id) ON DELETE CASCADE,
    kind           text NOT NULL CHECK (kind IN ('create_pull_request','prd_signoff','policy_exception')),
    subject_type   text NOT NULL,
    subject_id     uuid NOT NULL,
    summary        text NOT NULL,
    required_roles jsonb NOT NULL,
    status         text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','cancelled')),
    requested_by_type text NOT NULL CHECK (requested_by_type IN ('agent','user')),
    requested_by   uuid REFERENCES users(id),
    decided_by     uuid REFERENCES users(id),
    decided_at     timestamptz,
    decision_note  text,
    created_at     timestamptz NOT NULL DEFAULT now()
);
-- At most one pending approval per subject and kind (idempotent requests).
CREATE UNIQUE INDEX approvals_one_pending ON approvals (kind, subject_id) WHERE status = 'pending';

CREATE TABLE prds (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id        uuid NOT NULL UNIQUE REFERENCES issues(id) ON DELETE CASCADE,
    title           text NOT NULL,
    status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','in_review','approved')),
    current_version integer NOT NULL DEFAULT 0,
    approved_version integer,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE prd_versions (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    prd_id           uuid NOT NULL REFERENCES prds(id) ON DELETE CASCADE,
    version          integer NOT NULL,
    content          jsonb NOT NULL,
    change_summary   text NOT NULL,
    based_on_version integer,
    created_by_type  text NOT NULL CHECK (created_by_type IN ('agent','user')),
    created_by       uuid REFERENCES users(id),
    approved_by      uuid REFERENCES users(id),
    approved_at      timestamptz,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (prd_id, version)
);

-- Requirements that stakeholders agreed on. They are never silently changed.
CREATE TABLE prd_decisions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    prd_id          uuid NOT NULL REFERENCES prds(id) ON DELETE CASCADE,
    requirement_key text NOT NULL,
    statement       text NOT NULL,
    status          text NOT NULL DEFAULT 'agreed' CHECK (status IN ('agreed','superseded')),
    source          text NOT NULL CHECK (source IN ('prd_approval','conflict_resolution')),
    source_version  integer,
    decided_by      uuid REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX prd_decisions_one_agreed ON prd_decisions (prd_id, requirement_key) WHERE status = 'agreed';

CREATE TABLE prd_feedback (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    prd_id          uuid NOT NULL REFERENCES prds(id) ON DELETE CASCADE,
    version         integer NOT NULL,
    author_id       uuid NOT NULL REFERENCES users(id),
    requirement_key text,
    body            text NOT NULL,
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open','incorporated','conflicting','declined')),
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE conflicts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    prd_id          uuid NOT NULL REFERENCES prds(id) ON DELETE CASCADE,
    requirement_key text,
    description     text NOT NULL,
    positions       jsonb NOT NULL,
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
    resolution      text,
    resolved_by     uuid REFERENCES users(id),
    resolved_at     timestamptz,
    detected_by     text NOT NULL CHECK (detected_by IN ('guard','agent')),
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE tickets (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id              uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id            uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    prd_id              uuid REFERENCES prds(id) ON DELETE CASCADE,
    prd_version         integer,
    key                 text NOT NULL,
    title               text NOT NULL,
    description         text NOT NULL,
    acceptance_criteria jsonb NOT NULL DEFAULT '[]'::jsonb,
    requirement_keys    jsonb NOT NULL DEFAULT '[]'::jsonb,
    status              text NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','blocked','done')),
    assignee_id         uuid REFERENCES users(id),
    depends_on          jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, key)
);

CREATE TABLE knowledge_documents (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    doc_type       text NOT NULL CHECK (doc_type IN ('business_rule','product_doc','resolved_issue','prd','runbook','decision_feedback')),
    title          text NOT NULL,
    content        text NOT NULL,
    rule_key       text,
    source         text NOT NULL,
    version        integer NOT NULL DEFAULT 1,
    status         text NOT NULL DEFAULT 'current' CHECK (status IN ('current','superseded','draft')),
    supersedes_id  uuid REFERENCES knowledge_documents(id),
    effective_from date,
    reviewed_at    date,
    issue_id       uuid REFERENCES issues(id) ON DELETE SET NULL,
    created_by     uuid REFERENCES users(id),
    metadata       jsonb NOT NULL DEFAULT '{}'::jsonb,
    embedding      vector(256),
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX knowledge_org_type_idx ON knowledge_documents (org_id, doc_type, status);

CREATE TABLE notifications (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    issue_id   uuid REFERENCES issues(id) ON DELETE CASCADE,
    kind       text NOT NULL,
    title      text NOT NULL,
    body       text NOT NULL,
    read_at    timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX notifications_user_idx ON notifications (user_id, read_at, created_at DESC);

CREATE TABLE followups (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id       uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    kind           text NOT NULL CHECK (kind IN ('awaiting_info','pending_approval','validation_request','blocked_ticket','escalation_unowned')),
    subject_id     uuid,
    target_user_id uuid REFERENCES users(id),
    message        text NOT NULL,
    due_at         timestamptz NOT NULL,
    status         text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','sent','cancelled')),
    attempts       integer NOT NULL DEFAULT 0,
    sent_at        timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX followups_due_idx ON followups (status, due_at);
CREATE UNIQUE INDEX followups_one_scheduled ON followups (issue_id, kind, coalesce(subject_id, '00000000-0000-0000-0000-000000000000'::uuid)) WHERE status = 'scheduled';

CREATE TABLE jobs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid REFERENCES organizations(id) ON DELETE CASCADE,
    kind            text NOT NULL,
    payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
    idempotency_key text NOT NULL UNIQUE,
    status          text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','dead')),
    attempts        integer NOT NULL DEFAULT 0,
    max_attempts    integer NOT NULL DEFAULT 3,
    run_at          timestamptz NOT NULL DEFAULT now(),
    locked_by       text,
    locked_until    timestamptz,
    last_error      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_claim_idx ON jobs (status, run_at);

CREATE TABLE audit_events (
    id          bigserial PRIMARY KEY,
    org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    actor_type  text NOT NULL CHECK (actor_type IN ('user','agent','system')),
    actor_id    uuid,
    action      text NOT NULL,
    entity_type text NOT NULL,
    entity_id   text,
    issue_id    uuid,
    details     jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_org_created_idx ON audit_events (org_id, created_at DESC);

-- Audit log is append-only.
CREATE FUNCTION audit_events_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only';
END $$;
CREATE TRIGGER audit_events_no_update BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_events_immutable();

CREATE TABLE ai_feedback (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    issue_id        uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    target_type     text NOT NULL CHECK (target_type IN ('classification','message','root_cause','prd')),
    target_id       uuid,
    rating          text NOT NULL CHECK (rating IN ('helpful','incorrect')),
    comment         text,
    corrected_label text,
    user_id         uuid NOT NULL REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- Supabase exposes the public schema through PostgREST. The backend connects with
-- a privileged role, so RLS with no policies blocks the anon/authenticated keys
-- without affecting the API service.
DO $$
DECLARE t text;
BEGIN
    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    END LOOP;
END $$;
