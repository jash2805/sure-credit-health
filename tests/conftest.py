"""Test setup: point the app at a scratch database and seed it once."""
import os
import pathlib
import sys

import psycopg2
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_DSN = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://sure:sure@127.0.0.1:5432/sure_test"
)


def _ensure_database():
    """Create the test database if the server is reachable and it is missing."""
    try:
        conn = psycopg2.connect(TEST_DSN)
        conn.close()
        return
    except psycopg2.OperationalError as exc:
        if "does not exist" not in str(exc):
            pytest.skip("Postgres not reachable at %s (%s)" % (TEST_DSN, exc))
    head, sep, query = TEST_DSN.partition("?")
    base, _, dbname = head.rpartition("/")
    admin = psycopg2.connect(base + "/postgres" + (sep + query if sep else ""))
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute('CREATE DATABASE "%s"' % dbname)
    admin.close()


_ensure_database()
os.environ["DATABASE_URL"] = TEST_DSN

from app import db  # noqa: E402
from scripts import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_database():
    db.reset_pool()
    init_db.main([])
    yield
