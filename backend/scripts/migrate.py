"""Apply backend/migrations/*.sql in order. Each file runs in its own transaction.

Usage: python -m scripts.migrate [--database-url URL]
"""
import argparse
import sys
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def migrate(conninfo: str, *, verbose: bool = True) -> list[str]:
    applied_now = []
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
        conn.execute("ALTER TABLE schema_migrations ENABLE ROW LEVEL SECURITY")
        done = {r[0] for r in conn.execute("SELECT filename FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,))
            applied_now.append(path.name)
            if verbose:
                print(f"applied {path.name}")
    if verbose and not applied_now:
        print("database is up to date")
    return applied_now


def main() -> int:
    from app.db import psycopg_conninfo
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()
    url = (args.database_url or psycopg_conninfo()).replace("postgresql+psycopg://", "postgresql://")
    migrate(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
