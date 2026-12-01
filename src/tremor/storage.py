"""SQLite storage. One file, WAL mode, so jobs can write while the dashboard reads."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    ticker      TEXT NOT NULL,
    date        TEXT NOT NULL,          -- ISO trading date
    close       REAL NOT NULL,          -- adjusted close
    source      TEXT NOT NULL,          -- Provenance: where the price came from
    license     TEXT NOT NULL,          -- License tag: 'commercial' | 'non-commercial'
    fetched_at  TEXT NOT NULL,          -- when TREMOR learned it
    PRIMARY KEY (ticker, date)
);

CREATE TABLE IF NOT EXISTS assets_meta (
    ticker            TEXT PRIMARY KEY,
    first_trade_date  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    event_type    TEXT NOT NULL,
    region        TEXT NOT NULL,
    occurred_on   TEXT NOT NULL,        -- when it happened (ISO date)
    reported_at   TEXT,                 -- when it was first reported
    actors        TEXT,                 -- JSON list
    summary       TEXT,
    source_url    TEXT,
    source_name   TEXT,
    license       TEXT NOT NULL,
    fidelity      TEXT NOT NULL,        -- 'full' | 'lower'
    origin        TEXT NOT NULL         -- 'seed' | 'gdelt'
);
"""


# Columns added after the first release; connect() adds any that are missing.
EVENT_COLUMNS_V2 = {
    "refinement_path": "TEXT",      # seed | live | wayback | gdelt-only
    "model": "TEXT",                # refinement model id
    "taxonomy_version": "INTEGER",
    "severity": "INTEGER",
    "assets": "TEXT",               # JSON list of tickers the refinement linked
    "lat": "REAL",
    "lon": "REAL",
}


def add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, decl: str) -> bool:
    """ALTER TABLE ADD COLUMN unless the column exists. Returns True if this call added it.

    Several processes can open the same file at once (ADR-0013); two of them may both see the
    column missing and both try to add it. The loser's "duplicate column name" is harmless.
    """
    if column in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
        return False
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    except sqlite3.OperationalError as e:
        if "duplicate column name" not in str(e).lower():
            raise
        return False
    return True


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Long waits: refinement, Eval scoring and the dashboard can share the file (ADR-0013).
    conn = sqlite3.connect(path, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    for col, typ in EVENT_COLUMNS_V2.items():
        add_column_if_missing(conn, "events", col, typ)
    conn.commit()
    return conn
