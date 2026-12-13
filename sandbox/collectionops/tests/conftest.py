from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from collectionops.app import create_app
from collectionops.db import connect
from collectionops.seed import build_database


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    build_database(path)
    return path


@pytest.fixture
def conn(db_path):
    c = connect(db_path)
    yield c
    c.close()


@pytest.fixture
def client(db_path):
    return TestClient(create_app(db_path, None, clock=lambda: datetime(2026, 12, 11, 6, 0, tzinfo=UTC)))
