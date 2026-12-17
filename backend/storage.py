"""Transactional store for the local demo and the isolated PostgreSQL nsp schema."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import os
import sqlite3


def database_url():
    return os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL")


class Record(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def _record(cursor):
    keys = [column.name for column in cursor.description] if cursor.description else []
    return lambda values: Record(zip(keys, values))


class Postgres:
    """Translate the fixed SQLite statements used by service.py. Bind all values separately."""
    def __init__(self, connection):
        self.db = connection
        self.db.execute("SET LOCAL search_path TO nsp")

    def execute(self, sql, params=()):
        sql = sql.strip()
        if sql == "BEGIN IMMEDIATE":
            # Serialize the same short write transactions across scheduler and API.
            return self.db.execute("SELECT pg_advisory_xact_lock(7920148)")
        if sql.startswith("SELECT 1 FROM sqlite_master"):
            self.execute("BEGIN IMMEDIATE")
            self.db.execute("CREATE SCHEMA IF NOT EXISTS nsp")
            return self.db.execute("SELECT 1 WHERE to_regclass('nsp.item_benefits') IS NOT NULL")
        sql = sql.replace("?", "%s")
        if sql.startswith("INSERT OR IGNORE"):
            sql = sql.replace("INSERT OR IGNORE", "INSERT", 1) + " ON CONFLICT DO NOTHING"
        if sql.startswith("INSERT INTO validation_runs("):
            row = self.db.execute(sql + " RETURNING id", params).fetchone()
            return SimpleNamespace(lastrowid=row[0])
        return self.db.execute(sql, params)

    def executescript(self, ddl):
        for statement in ddl.split(";"):
            if statement.strip():
                self.execute(statement.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY"))


@contextmanager
def connect(path):
    url = database_url()
    if url:
        import psycopg
        options = {"sslmode": "require"} if os.getenv("SUPABASE_DB_URL") else {}
        with psycopg.connect(url, row_factory=_record, connect_timeout=3,
                             prepare_threshold=None, **options) as connection:
            yield Postgres(connection)
        return
    Path(path).parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(path, timeout=90)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    finally:
        db.close()
