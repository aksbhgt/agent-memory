"""Safe local SQLite backup, verification, restore and checkpoint helpers.

This module is intentionally independent of the MCP interface. Backups are
created with SQLite's online backup API, never by copying live database files.
Restores always target a separate destination and never replace the active
database.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from agent_memory.database import BUSY_TIMEOUT_MS, DEFAULT_DB_PATH, PROJECT_ROOT, REQUIRED_OBJECTS


DEFAULT_BACKUP_DIR = PROJECT_ROOT / "backups"
BACKUP_SUFFIX = ".sqlite3"
BACKUP_DIR_MODE = 0o700
BACKUP_FILE_MODE = 0o600

REQUIRED_FTS_OBJECTS = {
    "memories_fts",
    "memories_fts_data",
    "memories_fts_idx",
    "memories_fts_docsize",
    "memories_fts_config",
}

VALID_CHECKPOINT_MODES = {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}


class BackupError(RuntimeError):
    """Raised when a backup or database verification fails."""


class RestoreError(BackupError):
    """Raised when a restore operation is invalid or fails verification."""


def _sqlite_uri(path: Path, mode: str) -> str:
    return f"file:{quote(str(path.resolve()), safe='/')}?mode={mode}"


def _connect_readonly(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        _sqlite_uri(path, "ro"),
        uri=True,
        timeout=BUSY_TIMEOUT_MS / 1000,
    )
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return connection


def _create_private_file(path: Path) -> None:
    """Create a new empty file exclusively with owner-only permissions."""

    try:
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            BACKUP_FILE_MODE,
        )
    except FileExistsError:
        raise
    except OSError as error:
        raise BackupError(f"Could not create private file: {path}: {error}") from error
    else:
        os.close(descriptor)


def _ensure_private_directory(directory: Path) -> Path:
    directory = Path(directory)

    if directory.is_symlink():
        raise BackupError(f"Backup directory cannot be a symlink: {directory}")

    if directory.exists():
        if not directory.is_dir():
            raise BackupError(f"Backup path is not a directory: {directory}")
    else:
        try:
            directory.mkdir(parents=True, mode=BACKUP_DIR_MODE, exist_ok=True)
        except OSError as error:
            raise BackupError(
                f"Could not create backup directory: {directory}: {error}"
            ) from error

    try:
        os.chmod(directory, BACKUP_DIR_MODE)
    except OSError as error:
        raise BackupError(
            f"Could not set backup directory permissions: {directory}: {error}"
        ) from error

    return directory


def _create_backup_target(backup_dir: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")

    for _ in range(16):
        filename = (
            f"memory-backup-{timestamp}-{uuid.uuid4().hex[:8]}{BACKUP_SUFFIX}"
        )
        target = backup_dir / filename
        try:
            _create_private_file(target)
        except FileExistsError:
            continue
        except OSError as error:
            raise BackupError(
                f"Could not allocate backup file in {backup_dir}: {error}"
            ) from error
        return target

    raise BackupError("Could not allocate a unique backup filename")


def _read_schema_objects(connection: sqlite3.Connection) -> set[tuple[str, str]]:
    return {
        (row["type"], row["name"])
        for row in connection.execute(
            """
            SELECT type, name
            FROM sqlite_master
            WHERE type IN ('table', 'view', 'trigger')
            """
        )
    }


def _snapshot_digest(path: Path, search_query: str | None = None) -> str:
    digest = hashlib.sha256()

    with closing(_connect_readonly(path)) as connection:
        for row in connection.execute(
            """
            SELECT id, created_at, agent, project, type, title,
                   content, tags, source
            FROM memories
            ORDER BY id
            """
        ):
            digest.update(repr(tuple(row)).encode("utf-8"))

        for row in connection.execute(
            """
            SELECT old_memory_id, new_memory_id, created_at, reason
            FROM supersessions
            ORDER BY old_memory_id, new_memory_id
            """
        ):
            digest.update(repr(tuple(row)).encode("utf-8"))

        if search_query is not None:
            if not isinstance(search_query, str) or not search_query.strip():
                raise BackupError("search_query must be None or a non-empty string")
            for row in connection.execute(
                """
                SELECT rowid
                FROM memories_fts
                WHERE memories_fts MATCH ?
                ORDER BY rowid
                """,
                (search_query.strip(),),
            ):
                digest.update(repr(tuple(row)).encode("utf-8"))

    return digest.hexdigest()


def verify_database(
    db_path: Path | str,
    *,
    expected_memory_count: int | None = None,
    expected_active_count: int | None = None,
    expected_supersession_count: int | None = None,
    search_query: str | None = None,
) -> dict[str, Any]:
    """Verify SQLite integrity, schema, FTS5 basic operation and counts."""

    path = Path(db_path)

    if not path.exists():
        raise FileNotFoundError(f"Database not found: {path}")

    if path.is_symlink():
        raise BackupError(f"Database path cannot be a symlink: {path}")

    if not path.is_file():
        raise BackupError(f"Database path is not a file: {path}")

    try:
        with closing(_connect_readonly(path)) as connection:
            integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
            integrity = (
                integrity_rows[0][0] if integrity_rows else "unknown"
            )
            if integrity != "ok" or len(integrity_rows) != 1:
                raise BackupError(
                    f"Database integrity check failed: {integrity}"
                )

            foreign_key_violations = connection.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()
            if foreign_key_violations:
                raise BackupError(
                    "Database foreign key check failed: "
                    f"{[tuple(row) for row in foreign_key_violations]}"
                )

            objects = _read_schema_objects(connection)
            missing = REQUIRED_OBJECTS - objects
            if missing:
                raise BackupError(
                    f"Missing required database objects: {sorted(missing)}"
                )

            missing_fts = {
                name
                for name in REQUIRED_FTS_OBJECTS
                if ("table", name) not in objects
            }
            if missing_fts:
                raise BackupError(
                    f"Missing required FTS5 objects: {sorted(missing_fts)}"
                )

            fts_row_count = connection.execute(
                "SELECT COUNT(*) FROM memories_fts"
            ).fetchone()[0]

            memory_count = connection.execute(
                "SELECT COUNT(*) FROM memories"
            ).fetchone()[0]
            active_count = connection.execute(
                "SELECT COUNT(*) FROM active_memories"
            ).fetchone()[0]
            supersession_count = connection.execute(
                "SELECT COUNT(*) FROM supersessions"
            ).fetchone()[0]

            # Verify a safe literal FTS5 MATCH executes against the index.
            connection.execute(
                "SELECT COUNT(*) FROM memories_fts WHERE memories_fts MATCH ?",
                ("memory",),
            ).fetchone()

            search_match_count = None
            if search_query is not None:
                if not isinstance(search_query, str) or not search_query.strip():
                    raise BackupError(
                        "search_query must be None or a non-empty string"
                    )
                search_match_count = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM memories_fts
                    WHERE memories_fts MATCH ?
                    """,
                    (search_query.strip(),),
                ).fetchone()[0]

    except BackupError:
        raise
    except sqlite3.Error as error:
        raise BackupError(f"Database verification failed: {error}") from error

    if expected_memory_count is not None and memory_count != expected_memory_count:
        raise BackupError(
            "Memory count mismatch: "
            f"expected {expected_memory_count}, got {memory_count}"
        )
    if expected_active_count is not None and active_count != expected_active_count:
        raise BackupError(
            "Active memory count mismatch: "
            f"expected {expected_active_count}, got {active_count}"
        )
    if (
        expected_supersession_count is not None
        and supersession_count != expected_supersession_count
    ):
        raise BackupError(
            "Supersession count mismatch: "
            f"expected {expected_supersession_count}, got {supersession_count}"
        )

    return {
        "database": str(path),
        "integrity": integrity,
        "foreign_key_check": "ok",
        "schema_objects": len(REQUIRED_OBJECTS),
        "fts5_objects": len(REQUIRED_FTS_OBJECTS),
        "fts_row_count": fts_row_count,
        "memory_count": memory_count,
        "active_count": active_count,
        "supersession_count": supersession_count,
        "search_query": search_query,
        "search_match_count": search_match_count,
    }


def backup_database(
    source_db: Path | str = DEFAULT_DB_PATH,
    backup_dir: Path | str = DEFAULT_BACKUP_DIR,
    *,
    search_query: str | None = None,
) -> dict[str, Any]:
    """Create and verify a collision-safe online backup of a SQLite database."""

    source = Path(source_db)

    if not source.exists():
        raise FileNotFoundError(f"Database not found: {source}")

    if not source.is_file():
        raise BackupError(f"Source database is not a file: {source}")

    source_summary = verify_database(source, search_query=search_query)
    directory = _ensure_private_directory(Path(backup_dir))

    if directory.resolve() == source.parent.resolve():
        # Backups must live separately from the active database file.
        raise BackupError(
            "Backup directory must be separate from the source database directory"
        )

    target = _create_backup_target(directory)
    created_target = True

    source_connection = None
    target_connection = None

    try:
        source_connection = _connect_readonly(source)
        target_connection = sqlite3.connect(
            str(target),
            timeout=BUSY_TIMEOUT_MS / 1000,
        )
        target_connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        source_connection.backup(target_connection)
        target_connection.commit()
        target_connection.close()
        target_connection = None
        source_connection.close()
        source_connection = None

        os.chmod(target, BACKUP_FILE_MODE)
        backup_summary = verify_database(target, search_query=search_query)

        return {
            "success": True,
            "source": str(source),
            "backup": str(target),
            "filename": target.name,
            "size_bytes": target.stat().st_size,
            "permissions": oct(target.stat().st_mode & 0o777),
            "directory_permissions": oct(
                directory.stat().st_mode & 0o777
            ),
            "source_summary": source_summary,
            "backup_summary": backup_summary,
        }

    except Exception as error:
        if target_connection is not None:
            try:
                target_connection.close()
            except sqlite3.Error:
                pass
        if source_connection is not None:
            try:
                source_connection.close()
            except sqlite3.Error:
                pass
        if created_target:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(error, (BackupError, FileNotFoundError)):
            raise
        raise BackupError(f"Backup failed: {error}") from error


def restore_database(
    backup_path: Path | str,
    destination_db: Path | str,
    *,
    overwrite: bool = False,
    active_db_path: Path | str = DEFAULT_DB_PATH,
    search_query: str | None = None,
) -> dict[str, Any]:
    """Restore a verified backup into a separate destination database."""

    backup = Path(backup_path)
    destination = Path(destination_db)
    active = Path(active_db_path)

    if not backup.exists():
        raise FileNotFoundError(f"Backup not found: {backup}")

    if not backup.is_file():
        raise RestoreError(f"Backup path is not a file: {backup}")

    backup_summary = verify_database(backup, search_query=search_query)
    backup_digest = _snapshot_digest(backup, search_query=search_query)

    destination_resolved = destination.resolve()
    active_resolved = active.resolve()

    if destination_resolved == active_resolved or destination_resolved == DEFAULT_DB_PATH.resolve():
        raise RestoreError(
            f"Refusing to restore over the active database: {destination}"
        )

    if destination_resolved == backup.resolve():
        raise RestoreError("Restore destination cannot be the backup source")

    if destination.is_symlink():
        raise RestoreError(f"Restore destination cannot be a symlink: {destination}")

    if destination.exists():
        if destination.is_dir():
            raise RestoreError(f"Restore destination is a directory: {destination}")
        if not overwrite:
            raise FileExistsError(
                f"Restore destination already exists: {destination}. "
                "Pass overwrite=True to replace it explicitly."
            )

    parent = destination.parent
    if parent.is_symlink():
        raise RestoreError(f"Restore destination parent cannot be a symlink: {parent}")

    try:
        parent.mkdir(parents=True, mode=BACKUP_DIR_MODE, exist_ok=True)
    except OSError as error:
        raise RestoreError(
            f"Could not create restore destination directory: {parent}: {error}"
        ) from error

    replacing = destination.exists() and overwrite
    if replacing:
        target = parent / f".{destination.name}.restore-{uuid.uuid4().hex}.tmp"
    else:
        target = destination

    try:
        _create_private_file(target)
    except FileExistsError as error:
        raise FileExistsError(
            f"Restore destination already exists: {destination}"
        ) from error
    except (OSError, BackupError) as error:
        raise RestoreError(f"Could not create restore target: {error}") from error

    source_connection = None
    target_connection = None
    accepted = False

    try:
        source_connection = _connect_readonly(backup)
        target_connection = sqlite3.connect(
            str(target),
            timeout=BUSY_TIMEOUT_MS / 1000,
        )
        target_connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        source_connection.backup(target_connection)
        target_connection.commit()
        target_connection.close()
        target_connection = None
        source_connection.close()
        source_connection = None

        os.chmod(target, BACKUP_FILE_MODE)

        restored_summary = verify_database(
            target,
            expected_memory_count=backup_summary["memory_count"],
            expected_active_count=backup_summary["active_count"],
            expected_supersession_count=backup_summary["supersession_count"],
            search_query=search_query,
        )
        restored_digest = _snapshot_digest(target, search_query=search_query)

        if restored_digest != backup_digest:
            raise RestoreError(
                "Restored database content does not match the verified backup"
            )

        if replacing:
            os.replace(target, destination)
            os.chmod(destination, BACKUP_FILE_MODE)

        accepted = True
        return {
            "success": True,
            "backup": str(backup),
            "destination": str(destination),
            "overwritten": replacing,
            "size_bytes": destination.stat().st_size,
            "permissions": oct(destination.stat().st_mode & 0o777),
            "backup_summary": backup_summary,
            "restored_summary": restored_summary,
            "content_digest": restored_digest,
        }

    except Exception as error:
        if target_connection is not None:
            try:
                target_connection.close()
            except sqlite3.Error:
                pass
        if source_connection is not None:
            try:
                source_connection.close()
            except sqlite3.Error:
                pass
        if not accepted:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(error, (RestoreError, BackupError, FileNotFoundError)):
            raise
        raise RestoreError(f"Restore failed: {error}") from error


def checkpoint_database(
    db_path: Path | str = DEFAULT_DB_PATH,
    mode: str = "PASSIVE",
) -> dict[str, Any]:
    """Run an explicit SQLite WAL checkpoint for maintenance/recovery."""

    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"Database not found: {path}")
    if not path.is_file():
        raise BackupError(f"Database path is not a file: {path}")

    normalized_mode = str(mode).strip().upper()
    if normalized_mode not in VALID_CHECKPOINT_MODES:
        raise BackupError(
            "Checkpoint mode must be one of: "
            + ", ".join(sorted(VALID_CHECKPOINT_MODES))
        )

    try:
        connection = sqlite3.connect(
            str(path),
            timeout=BUSY_TIMEOUT_MS / 1000,
        )
        connection.row_factory = sqlite3.Row
        try:
            connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            row = connection.execute(
                f"PRAGMA wal_checkpoint({normalized_mode})"
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise BackupError(f"Checkpoint failed: {error}") from error

    return {
        "success": bool(row and row[0] == 0),
        "database": str(path),
        "mode": normalized_mode,
        "busy": row[0] if row else None,
        "log_frames": row[1] if row else None,
        "checkpointed_frames": row[2] if row else None,
    }
