import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE agents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    team TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE customers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    timezone TEXT NOT NULL,
    days_past_due INTEGER NOT NULL,
    outstanding_paise INTEGER NOT NULL,
    whatsapp_opt_out INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE transactions (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    agent_id TEXT NOT NULL REFERENCES agents(id),
    amount_paise INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('SUCCESS','REVERSED','FAILED')),
    received_at TEXT NOT NULL,      -- ISO-8601 UTC
    business_date TEXT NOT NULL,    -- YYYY-MM-DD in Asia/Kolkata
    channel TEXT NOT NULL
);
CREATE TABLE calls (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id),
    customer_id TEXT NOT NULL REFERENCES customers(id),
    started_at TEXT NOT NULL,
    business_date TEXT NOT NULL,
    disposition TEXT NOT NULL CHECK (disposition IN ('CONNECTED','NO_ANSWER','WRONG_NUMBER','PTP','REFUSED','BLOCKED')),
    handle_seconds INTEGER NOT NULL,
    setup_ms INTEGER NOT NULL
);
CREATE TABLE message_deliveries (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    template TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    business_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('DELIVERED','TEMPLATE_REJECTED','QUOTA_EXCEEDED','OPTED_OUT'))
);
CREATE INDEX tx_date ON transactions (business_date);
CREATE INDEX calls_date ON calls (business_date);
"""


def connect(path: str | Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    else:
        conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn
