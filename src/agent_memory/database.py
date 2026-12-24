import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "memory.db"

BUSY_TIMEOUT_MS = 5000

REQUIRED_OBJECTS = {
    ("table", "memories"),
    ("table", "supersessions"),
    ("view", "active_memories"),
    ("table", "memories_fts"),
    ("trigger", "memories_ai"),
    ("trigger", "memories_ad"),
    ("trigger", "memories_au"),
}


@contextmanager
def get_connection(
    db_path: Path = DEFAULT_DB_PATH,
) -> Iterator[sqlite3.Connection]:

    db_path = Path(db_path)

    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")

    connection = sqlite3.connect(
        str(db_path),
        timeout=BUSY_TIMEOUT_MS / 1000,
    )

    connection.row_factory = sqlite3.Row

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}"
        )

        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def initialize_database(
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:

    db_path = Path(db_path)

    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")

    with get_connection(db_path) as connection:

        journal_mode = connection.execute(
            "PRAGMA journal_mode = WAL"
        ).fetchone()[0]

        if journal_mode.lower() != "wal":
            raise RuntimeError(
                f"Could not enable WAL mode: {journal_mode}"
            )

        foreign_keys = connection.execute(
            "PRAGMA foreign_keys"
        ).fetchone()[0]

        if foreign_keys != 1:
            raise RuntimeError(
                f"Foreign key enforcement is not enabled: {foreign_keys}"
            )

        objects = {
            (row["type"], row["name"])
            for row in connection.execute(
                """
                SELECT type, name
                FROM sqlite_master
                WHERE type IN ('table', 'view', 'trigger')
                """
            )
        }

        missing = REQUIRED_OBJECTS - objects

        if missing:
            raise RuntimeError(
                f"Missing database objects: {sorted(missing)}"
            )

        integrity = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        if integrity != "ok":
            raise RuntimeError(
                f"Database integrity check failed: {integrity}"
            )

        foreign_key_violations = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if foreign_key_violations:
            raise RuntimeError(
                "Database foreign key check failed: "
                f"{[tuple(row) for row in foreign_key_violations]}"
            )

        memory_count = connection.execute(
            "SELECT COUNT(*) FROM memories"
        ).fetchone()[0]

        return {
            "database": str(db_path),
            "journal_mode": journal_mode,
            "foreign_keys": foreign_keys,
            "busy_timeout": connection.execute(
                "PRAGMA busy_timeout"
            ).fetchone()[0],
            "integrity": integrity,
            "foreign_key_check": "ok",
            "memory_count": memory_count,
            "schema_objects": len(REQUIRED_OBJECTS),
        }
