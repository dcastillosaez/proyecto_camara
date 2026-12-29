"""backup_sqlite: copia completa aunque los ultimos commits sigan en el fichero -wal."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from backend.storage.backup import backup_sqlite


def _rows(path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]


def test_backup_includes_commits_still_in_the_wal(tmp_path):
    db = tmp_path / "events.db"
    with closing(sqlite3.connect(db)) as live:      # abierta: sin checkpoint al cerrar
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("CREATE TABLE t (id INTEGER)")
        live.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(50)])
        live.commit()
        assert (tmp_path / "events.db-wal").stat().st_size > 0
        backup = backup_sqlite(db)
    assert backup is not None and backup.parent == tmp_path / "backups"
    assert backup.name.startswith("events-")
    assert _rows(backup) == 50


def test_backup_skips_missing_or_empty_database(tmp_path):
    assert backup_sqlite(tmp_path / "no-existe.db") is None
    (tmp_path / "vacia.db").touch()
    assert backup_sqlite(tmp_path / "vacia.db") is None
    assert not (tmp_path / "backups").exists()
