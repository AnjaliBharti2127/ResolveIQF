from sqlalchemy import inspect

from app.db import get_engine
from app.models import Base


def test_orm_models_match_migrated_schema():
    insp = inspect(get_engine())
    tables = set(insp.get_table_names())
    problems = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            problems.append(f"missing table {table.name}")
            continue
        db_cols = {c["name"] for c in insp.get_columns(table.name)}
        problems += [f"{table.name}.{c.name} missing in DB" for c in table.columns if c.name not in db_cols]
        problems += [f"{table.name}.{c} not mapped in ORM" for c in db_cols - {c.name for c in table.columns}]
    assert not problems, problems


def test_rls_enabled_on_every_table():
    from sqlalchemy import text
    with get_engine().connect() as conn:
        rows = conn.execute(text("SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                                 "WHERE n.nspname='public' AND c.relkind='r' AND NOT c.relrowsecurity")).all()
    assert [r[0] for r in rows] == []
