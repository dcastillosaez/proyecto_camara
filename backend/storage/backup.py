"""Copia consistente de una base SQLite, tambien con la aplicacion usandola.

Las bases del proyecto estan en modo WAL: los ultimos commits viven en el fichero
``-wal`` hasta el siguiente checkpoint. Copiar solo el ``.db`` los pierde, y la
copia puede quedar vacia o corrupta. La API de backup de SQLite los incluye.
"""

from __future__ import annotations

import datetime
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

logger = logging.getLogger(__name__)


def backup_sqlite(db_path: str | Path) -> Path | None:
    """Copia *db_path* a ``backups/<nombre>-<fecha>.db`` junto a la base.

    Devuelve None, sin crear nada, si la base no existe o aun no tiene tablas."""
    source_path = Path(db_path)
    if not source_path.exists():
        return None
    with closing(sqlite3.connect(source_path)) as source:
        if source.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0:
            return None
        backups_dir = source_path.parent / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = backups_dir / f"{source_path.stem}-{stamp}{source_path.suffix}"
        with closing(sqlite3.connect(backup_path)) as target:
            source.backup(target)
    logger.info("Backed up %s -> %s", source_path, backup_path)
    return backup_path
