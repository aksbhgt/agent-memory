"""Isolated tests for backup, restore, WAL recovery and permissions."""

import hashlib
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_memory import backup, database
from tests.test_retrieval_diagnostics import SCHEMA_SQL


def file_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class BackupRestoreSecurityTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.temp_dir.name)
        self.data_dir = self.base / "data"
        self.data_dir.mkdir(mode=0o700)
        self.backup_dir = self.base / "backups"
        self.db_path = self.data_dir / "memory.db"
        self.create_database(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_database(self, path: Path):
        with sqlite3.connect(path) as connection:
            connection.executescript(SCHEMA_SQL)
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                INSERT INTO memories (
                    agent, project, type, title, content, tags
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "test-agent",
                    "BackupTests",
                    "fact",
                    "Old superseded memory",
                    "old superseded token oldtoken",
                    "history",
                ),
            )
            connection.execute(
                """
                INSERT INTO memories (
                    agent, project, type, title, content, tags
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "test-agent",
                    "BackupTests",
                    "fact",
                    "Current memory",
                    "unique retain token restoremarker",
                    "backup,test",
                ),
            )
            connection.execute(
                """
                INSERT INTO memories (
                    agent, project, type, title, content, tags
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "test-agent",
                    "BackupTests",
                    "decision",
                    "Third memory",
                    "sqlite fts content thirdmarker",
                    "notes",
                ),
            )
            connection.execute(
                """
                INSERT INTO supersessions (
                    old_memory_id, new_memory_id, reason
                ) VALUES (?, ?, ?)
                """,
                (1, 2, "Replaced old memory for testing."),
            )

    def test_successful_backup_creates_private_verified_file(self):
        source_digest = file_digest(self.db_path)
        self.backup_dir.mkdir(mode=0o755)
        os.chmod(self.backup_dir, 0o755)

        result = backup.backup_database(
            self.db_path,
            self.backup_dir,
            search_query="restoremarker",
        )

        self.assertTrue(result["success"])
        backup_path = Path(result["backup"])
        self.assertTrue(backup_path.is_file())
        self.assertEqual(backup_path.parent, self.backup_dir)
        self.assertNotEqual(backup_path.resolve(), self.db_path.resolve())
        self.assertEqual(result["permissions"], "0o600")
        self.assertEqual(result["directory_permissions"], "0o700")
        self.assertEqual(stat_mode(backup_path), 0o600)
        self.assertEqual(stat_mode(self.backup_dir), 0o700)
        self.assertEqual(result["backup_summary"]["integrity"], "ok")
        self.assertEqual(result["backup_summary"]["foreign_key_check"], "ok")
        self.assertEqual(result["backup_summary"]["memory_count"], 3)
        self.assertEqual(result["backup_summary"]["active_count"], 2)
        self.assertEqual(result["backup_summary"]["supersession_count"], 1)
        self.assertEqual(result["backup_summary"]["search_match_count"], 1)
        self.assertEqual(file_digest(self.db_path), source_digest)

        verified = backup.verify_database(backup_path, search_query="restoremarker")
        self.assertEqual(verified["memory_count"], 3)
        self.assertEqual(verified["fts5_objects"], 5)

    def test_backup_during_concurrent_reads_and_writes(self):
        stop = threading.Event()
        errors = []

        def writer():
            connection = sqlite3.connect(
                str(self.db_path), timeout=5
            )
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA foreign_keys = ON")
            try:
                index = 0
                while not stop.is_set():
                    index += 1
                    connection.execute(
                        """
                        INSERT INTO memories (
                            agent, project, type, title, content, tags
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "concurrent-writer",
                            "BackupTests",
                            "fact",
                            f"Concurrent memory {index}",
                            f"concurrent token {index}",
                            "concurrent",
                        ),
                    )
                    connection.commit()
                    time.sleep(0.001)
            except Exception as error:
                errors.append(error)
            finally:
                connection.close()

        def reader():
            connection = sqlite3.connect(
                str(self.db_path), timeout=5
            )
            connection.execute("PRAGMA busy_timeout = 5000")
            try:
                while not stop.is_set():
                    connection.execute(
                        """
                        SELECT COUNT(*)
                        FROM memories_fts
                        WHERE memories_fts MATCH ?
                        """,
                        ("restoremarker",),
                    ).fetchone()
                    time.sleep(0.001)
            except Exception as error:
                errors.append(error)
            finally:
                connection.close()

        writer_thread = threading.Thread(target=writer, daemon=True)
        reader_thread = threading.Thread(target=reader, daemon=True)
        writer_thread.start()
        reader_thread.start()

        try:
            time.sleep(0.03)
            result = backup.backup_database(
                self.db_path,
                self.backup_dir,
                search_query="restoremarker",
            )
        finally:
            stop.set()
            writer_thread.join(timeout=5)
            reader_thread.join(timeout=5)

        self.assertEqual(errors, [])
        self.assertTrue(result["success"])
        verified = backup.verify_database(Path(result["backup"]))
        self.assertEqual(verified["integrity"], "ok")
        self.assertGreaterEqual(verified["memory_count"], 3)

    def test_backup_integrity_verification_rejects_corrupt_and_incomplete(self):
        result = backup.backup_database(self.db_path, self.backup_dir)
        good_backup = Path(result["backup"])
        self.assertEqual(backup.verify_database(good_backup)["integrity"], "ok")

        corrupt = self.base / "corrupt.sqlite3"
        corrupt.write_bytes(b"not a sqlite database")
        with self.assertRaises(backup.BackupError):
            backup.verify_database(corrupt)

        incomplete = self.base / "incomplete.sqlite3"
        with sqlite3.connect(incomplete) as connection:
            connection.execute("CREATE TABLE memories (id INTEGER)")
        with self.assertRaises(backup.BackupError):
            backup.verify_database(incomplete)

        truncated = self.base / "truncated.sqlite3"
        truncated.write_bytes(good_backup.read_bytes()[:200])
        with self.assertRaises(backup.BackupError):
            backup.verify_database(truncated)

    def test_successful_restore_and_fts5_functionality(self):
        backup_result = backup.backup_database(
            self.db_path,
            self.backup_dir,
            search_query="restoremarker",
        )
        destination = self.base / "restored" / "restored.db"

        result = backup.restore_database(
            backup_result["backup"],
            destination,
            active_db_path=self.db_path,
            search_query="restoremarker",
        )

        self.assertTrue(result["success"])
        self.assertTrue(destination.is_file())
        self.assertEqual(stat_mode(destination), 0o600)
        self.assertEqual(result["restored_summary"]["memory_count"], 3)
        self.assertEqual(result["restored_summary"]["active_count"], 2)
        self.assertEqual(result["restored_summary"]["supersession_count"], 1)
        self.assertEqual(result["restored_summary"]["search_match_count"], 1)

        with sqlite3.connect(destination) as connection:
            rows = connection.execute(
                """
                SELECT m.id
                FROM memories_fts
                JOIN active_memories m ON m.id = memories_fts.rowid
                WHERE memories_fts MATCH ?
                """,
                ("restoremarker",),
            ).fetchall()
            self.assertEqual(rows, [(2,)])

            superseded_rows = connection.execute(
                "SELECT id FROM memories WHERE id = 1"
            ).fetchall()
            self.assertEqual(superseded_rows, [(1,)])

            # Verify triggers still synchronize the restored FTS index.
            connection.execute(
                """
                INSERT INTO memories (
                    agent, project, type, title, content, tags
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "restored-agent",
                    "RestoreTests",
                    "fact",
                    "Restored insert",
                    "fresh inserted restorfreshtoken",
                    "restore",
                ),
            )
            connection.commit()
            fresh_rows = connection.execute(
                """
                SELECT m.title
                FROM memories_fts
                JOIN memories m ON m.id = memories_fts.rowid
                WHERE memories_fts MATCH ?
                """,
                ("restorfreshtoken",),
            ).fetchall()
            self.assertEqual(fresh_rows, [("Restored insert",)])

    def test_wal_backup_and_checkpoint_recovery(self):
        wal_db = self.data_dir / "wal_source.db"
        with sqlite3.connect(wal_db) as connection:
            connection.executescript(SCHEMA_SQL)
            connection.execute("PRAGMA journal_mode = WAL")

        writer = sqlite3.connect(str(wal_db), timeout=5)
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("PRAGMA foreign_keys = ON")
        writer.execute(
            """
            INSERT INTO memories (
                agent, project, type, title, content, tags
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "wal-agent",
                "WalTests",
                "fact",
                "WAL committed memory",
                "walcommittedtoken unique",
                "wal",
            ),
        )
        writer.commit()

        # Keep the writer open so committed data may exist only in the WAL.
        try:
            backup_result = backup.backup_database(
                wal_db,
                self.backup_dir,
                search_query="walcommittedtoken",
            )
            self.assertTrue(backup_result["success"])
            self.assertEqual(
                backup_result["backup_summary"]["search_match_count"], 1
            )
        finally:
            writer.close()

        checkpoint = backup.checkpoint_database(wal_db, "TRUNCATE")
        self.assertTrue(checkpoint["success"])
        self.assertEqual(checkpoint["mode"], "TRUNCATE")
        self.assertFalse((wal_db.parent / (wal_db.name + "-wal")).exists() and (
            wal_db.parent / (wal_db.name + "-wal")
        ).stat().st_size > 0)

        restored = self.base / "wal_restored.db"
        restore_result = backup.restore_database(
            backup_result["backup"],
            restored,
            active_db_path=self.db_path,
            search_query="walcommittedtoken",
        )
        self.assertTrue(restore_result["success"])
        self.assertEqual(restore_result["restored_summary"]["search_match_count"], 1)
        self.assertEqual(backup.verify_database(restored)["memory_count"], 1)

    def test_uncommitted_wal_writes_are_excluded_and_database_recovers(self):
        wal_db = self.data_dir / "interrupted.db"
        with sqlite3.connect(wal_db) as connection:
            connection.executescript(SCHEMA_SQL)
            connection.execute("PRAGMA journal_mode = WAL")

        writer = sqlite3.connect(str(wal_db), timeout=5)
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("PRAGMA foreign_keys = ON")
        writer.execute(
            """
            INSERT INTO memories (
                agent, project, type, title, content, tags
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "wal-agent",
                "WalTests",
                "fact",
                "Committed before interruption",
                "committedtok beforeinterrupt",
                "wal",
            ),
        )
        writer.commit()
        writer.execute("BEGIN IMMEDIATE")
        writer.execute(
            """
            INSERT INTO memories (
                agent, project, type, title, content, tags
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "wal-agent",
                "WalTests",
                "fact",
                "Uncommitted memory",
                "uncommittedtok shouldnotappear",
                "wal",
            ),
        )

        try:
            backup_result = backup.backup_database(
                wal_db,
                self.backup_dir,
                search_query="uncommittedtok",
            )
            self.assertEqual(
                backup_result["backup_summary"]["memory_count"], 1
            )
            self.assertEqual(
                backup_result["backup_summary"]["search_match_count"], 0
            )
        finally:
            writer.rollback()
            writer.close()

        recovered = backup.verify_database(wal_db)
        self.assertEqual(recovered["memory_count"], 1)
        self.assertEqual(recovered["integrity"], "ok")

    def test_invalid_backup_rejected_without_partial_destination(self):
        invalid = self.base / "invalid.sqlite3"
        invalid.write_text("not sqlite", encoding="utf-8")
        destination = self.base / "restored_invalid.db"

        with self.assertRaises(backup.BackupError):
            backup.restore_database(
                invalid,
                destination,
                active_db_path=self.db_path,
            )
        self.assertFalse(destination.exists())

        missing_schema = self.base / "missing_schema.sqlite3"
        with sqlite3.connect(missing_schema) as connection:
            connection.execute("CREATE TABLE unrelated (id INTEGER)")
        with self.assertRaises(backup.BackupError):
            backup.restore_database(
                missing_schema,
                destination,
                active_db_path=self.db_path,
            )
        self.assertFalse(destination.exists())

    def test_missing_source_and_missing_backup_fail_safely(self):
        missing = self.base / "missing.db"
        with self.assertRaises(FileNotFoundError):
            backup.backup_database(missing, self.backup_dir)
        self.assertFalse(self.backup_dir.exists())

        with self.assertRaises(FileNotFoundError):
            backup.restore_database(
                self.base / "missing-backup.sqlite3",
                self.base / "restored.db",
                active_db_path=self.db_path,
            )
        with self.assertRaises(FileNotFoundError):
            backup.checkpoint_database(missing)

    def test_permission_and_filesystem_failures_clean_up(self):
        blocked_dir = self.base / "blocked"
        blocked_dir.write_text("a file, not a directory", encoding="utf-8")
        with self.assertRaises(backup.BackupError):
            backup.backup_database(self.db_path, blocked_dir)

        with patch(
            "agent_memory.backup.os.open",
            side_effect=PermissionError("simulated permission failure"),
        ):
            with self.assertRaises(backup.BackupError):
                backup.backup_database(self.db_path, self.backup_dir)

        if self.backup_dir.exists():
            self.assertEqual(list(self.backup_dir.iterdir()), [])

        good = backup.backup_database(self.db_path, self.backup_dir)
        with patch(
            "agent_memory.backup.os.open",
            side_effect=PermissionError("simulated restore permission failure"),
        ):
            destination = self.base / "denied-restore.db"
            with self.assertRaises(backup.RestoreError):
                backup.restore_database(
                    good["backup"],
                    destination,
                    active_db_path=self.db_path,
                )
            self.assertFalse(destination.exists())

    def test_existing_backups_and_destinations_are_preserved(self):
        first = backup.backup_database(self.db_path, self.backup_dir)
        first_path = Path(first["backup"])
        first_digest = file_digest(first_path)

        second = backup.backup_database(self.db_path, self.backup_dir)
        second_path = Path(second["backup"])

        self.assertNotEqual(first_path, second_path)
        self.assertTrue(first_path.is_file())
        self.assertTrue(second_path.is_file())
        self.assertEqual(file_digest(first_path), first_digest)

        destination = self.base / "existing-destination.db"
        destination.write_bytes(b"existing data must stay")
        existing_digest = file_digest(destination)

        with self.assertRaises(FileExistsError):
            backup.restore_database(
                first_path,
                destination,
                active_db_path=self.db_path,
            )
        self.assertEqual(file_digest(destination), existing_digest)

        # A failed overwrite attempt must also leave the existing file intact.
        invalid = self.base / "invalid-overwrite.sqlite3"
        invalid.write_text("broken", encoding="utf-8")
        with self.assertRaises(backup.BackupError):
            backup.restore_database(
                invalid,
                destination,
                overwrite=True,
                active_db_path=self.db_path,
            )
        self.assertEqual(file_digest(destination), existing_digest)

        overwritten = backup.restore_database(
            first_path,
            destination,
            overwrite=True,
            active_db_path=self.db_path,
        )
        self.assertTrue(overwritten["success"])
        self.assertTrue(overwritten["overwritten"])
        self.assertEqual(backup.verify_database(destination)["memory_count"], 3)

    def test_restore_never_replaces_active_database(self):
        result = backup.backup_database(self.db_path, self.backup_dir)
        active_digest = file_digest(self.db_path)

        with self.assertRaises(backup.RestoreError):
            backup.restore_database(
                result["backup"],
                self.db_path,
                overwrite=True,
                active_db_path=self.db_path,
            )
        self.assertEqual(file_digest(self.db_path), active_digest)

    def test_checkpoint_rejects_invalid_mode(self):
        with self.assertRaises(backup.BackupError):
            backup.checkpoint_database(self.db_path, "INVALID")


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


if __name__ == "__main__":
    unittest.main()
