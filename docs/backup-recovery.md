# Backup and Recovery

Backup and restore are local-only Python APIs in `agent_memory.backup`. They are **not exposed through MCP** and never automatically replace the active database.

## Safety model

- Uses `sqlite3.Connection.backup()`, never a raw file copy of a live database.
- Supports WAL-mode databases.
- Backups are stored separately from the active database (default `backups/`, Git-ignored).
- Backup directories use permissions `0700`; backup and restored files use `0600`.
- Backups use exclusive file creation with UTC timestamp + random suffix; existing backups are never overwritten.
- Incomplete/failed backups are removed safely.
- Restore targets only a separate destination and refuses the active database path.
- Existing destination files are preserved unless explicit `overwrite=True` is passed for a non-active destination.

## Create a backup

```python
from agent_memory import backup

result = backup.backup_database(
    "memory.db",
    "backups",
    search_query="optional_search_term",
)
print(result["backup"])
```

`backup_database()` verifies the source first, copies it online, then verifies the backup.

### Verification checks

`verify_database()` checks:

- `PRAGMA integrity_check == ok`
- `PRAGMA foreign_key_check` returns no rows
- required schema objects: `memories`, `supersessions`, `active_memories`, `memories_fts`, triggers
- required FTS5 shadow tables
- FTS5 `MATCH` query executes successfully
- memory, active-memory and supersession counts
- optional search query match count

## Restore a backup

```python
from agent_memory import backup

result = backup.restore_database(
    "backups/memory-backup-...sqlite3",
    "restored-memory.db",
    active_db_path="memory.db",
    search_query="optional_search_term",
)
```

Restoration:

1. Verifies the backup before writing anything.
2. Restores into the separate destination using the SQLite backup API.
3. Verifies integrity, foreign keys, schema, FTS5 execution and counts.
4. Compares a SHA-256 digest of memory rows, supersession rows and FTS result IDs against the source backup.
5. Reports success only after verification passes.
6. Does not rename or replace the active database.

After restore, manually inspect the restored file and promote it only as an explicit operator decision. Never point production at an unverified directory.

## WAL checkpoint helper

```python
from agent_memory import backup

result = backup.checkpoint_database("memory.db", "PASSIVE")
```

Allowed modes: `PASSIVE`, `FULL`, `RESTART`, `TRUNCATE`. This is optional maintenance tooling; normal SQLite WAL auto-checkpoint behavior remains in place. Do not run maintenance operations against a database in active use without coordination.

## Failure handling

- Missing source/backup path raises `FileNotFoundError`.
- Invalid/corrupt/incomplete databases raise `BackupError`.
- Invalid restore destination/active-database replacement raises `RestoreError`.
- Permission/filesystem errors are wrapped with cleanup of any partially created backup or restore target.
- Failed overwrite attempts leave the existing destination untouched.

## Recovery limitations

- No automatic backup scheduler or retention rotation.
- No off-machine replication.
- No encryption at rest.
- Existing `memory.db` permissions are not automatically changed by backup/restore.
- Restore does not automatically promote the restored database.
- Busy timeout is 5 seconds; long locks may cause explicit `database is locked` errors (verified in benchmarks).
