-- Agent runtime: idempotent tool replay after a crash, and a private schema for LangGraph checkpoints.

-- A run resumed from its last checkpoint may replay a tool node. The tool_use id from the model
-- lets the executor return the recorded result instead of executing the side effect twice.
ALTER TABLE tool_executions ADD COLUMN tool_use_id text;
CREATE UNIQUE INDEX tool_executions_run_tool_use_uq ON tool_executions (run_id, tool_use_id)
    WHERE tool_use_id IS NOT NULL;

-- LangGraph's PostgresSaver creates its own tables. Keep them out of the public schema, which is the
-- one Supabase exposes through its REST API.
CREATE SCHEMA IF NOT EXISTS langgraph;
REVOKE ALL ON SCHEMA langgraph FROM PUBLIC;
