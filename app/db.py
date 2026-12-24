"""Thin psycopg2 layer. One connection pool, explicit transactions."""
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
import psycopg2.pool

from .config import DATABASE_URL

_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        _pool = psycopg2.pool.SimpleConnectionPool(
            1, 10, dsn=DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor
        )
    return _pool


def reset_pool():
    global _pool
    if _pool is not None:
        try:
            _pool.closeall()
        except Exception:
            pass
    _pool = None


@contextmanager
def connection():
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


@contextmanager
def cursor():
    with connection() as conn:
        with conn.cursor() as cur:
            yield cur


def query(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchall()


def query_one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params or ())
        return cur.rowcount


def insert_returning(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params or ())
        row = cur.fetchone()
        return row
