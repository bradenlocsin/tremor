import sqlite3

import pytest

from tremor.storage import add_column_if_missing, connect


def _cols(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_add_column_if_missing_is_idempotent(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE t (a INTEGER)")
    assert add_column_if_missing(conn, "t", "b", "TEXT") is True
    assert add_column_if_missing(conn, "t", "b", "TEXT") is False
    assert _cols(conn, "t") == {"a", "b"}


class _RacingConn:
    """Wraps a connection; a second process adds the column right after our PRAGMA check."""

    def __init__(self, conn, other, table, column):
        self.conn, self.other, self.table, self.column = conn, other, table, column

    def execute(self, sql, *args):
        out = self.conn.execute(sql, *args)
        if sql.startswith("PRAGMA table_info"):
            rows = out.fetchall()
            self.other.execute(f"ALTER TABLE {self.table} ADD COLUMN {self.column} REAL")
            self.other.commit()
            return iter(rows)
        return out


def test_add_column_tolerates_a_concurrent_migration(tmp_path):
    db = tmp_path / "t.db"
    setup = sqlite3.connect(db)
    setup.execute("CREATE TABLE t (a INTEGER)")
    setup.commit()
    ours, other = sqlite3.connect(db), sqlite3.connect(db)
    racing = _RacingConn(ours, other, "t", "b")
    assert add_column_if_missing(racing, "t", "b", "REAL") is False
    assert _cols(ours, "t") == {"a", "b"}


def test_add_column_reraises_other_errors(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        add_column_if_missing(conn, "missing_table", "b", "TEXT")


def test_connect_twice_keeps_v2_columns(tmp_path):
    db = tmp_path / "tremor.db"
    connect(db).close()
    conn = connect(db)
    assert {"severity", "lat", "lon"} <= _cols(conn, "events")
