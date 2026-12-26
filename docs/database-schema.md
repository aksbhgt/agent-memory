# Database Schema

The memory database is a local SQLite database stored at `memory.db` in the repository root. It uses WAL mode, foreign-key enforcement and FTS5 for full-text retrieval.

## Tables

### `memories`

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | Memory identifier |
| `created_at` | TEXT NOT NULL | UTC timestamp default via `strftime` |
| `agent` | TEXT NOT NULL | Agent that saved the memory |
| `project` | TEXT NOT NULL | Project/namespace |
| `type` | TEXT NOT NULL | One of `decision`, `fact`, `preference`, `bug-fix`, `todo` |
| `title` | TEXT NOT NULL | Short title |
| `content` | TEXT NOT NULL | Main memory content |
| `tags` | TEXT NOT NULL DEFAULT `''` | Searchable tags |
| `source` | TEXT | Optional source metadata |

### `supersessions`

| Column | Type | Notes |
|---|---|---|
| `old_memory_id` | INTEGER PRIMARY KEY | Superseded memory; references `memories(id)` |
| `new_memory_id` | INTEGER NOT NULL UNIQUE | Replacement memory; references `memories(id)` |
| `created_at` | TEXT NOT NULL | UTC timestamp |
| `reason` | TEXT NOT NULL | Why replacement occurred |

A check constraint requires `old_memory_id <> new_memory_id`. Both original and replacement rows remain in `memories`; history is preserved.

### `active_memories` view

```sql
CREATE VIEW active_memories AS
SELECT m.*
FROM memories m
WHERE NOT EXISTS (
    SELECT 1 FROM supersessions s
    WHERE s.old_memory_id = m.id
);
```

Normal retrieval joins FTS5 results against `active_memories`, excluding superseded records. `get_memory(..., include_superseded=True)` can still retrieve historical rows.

## FTS5 search index

`memories_fts` is an external-content FTS5 virtual table:

```sql
CREATE VIRTUAL TABLE memories_fts USING fts5(
    title,
    content,
    tags,
    content='memories',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);
```

FTS5 manages shadow tables `memories_fts_data`, `memories_fts_idx`, `memories_fts_docsize` and `memories_fts_config`.

### Synchronization triggers

Three triggers keep the FTS index synchronized with `memories`:

- `memories_ai`: after insert, inserts the new row into `memories_fts`.
- `memories_ad`: after delete, sends an FTS5 `'delete'` command for the old row.
- `memories_au`: after update, deletes the old FTS entry and inserts the new one.

## Relationships

```mermaid
erDiagram
    MEMORIES ||--o| SUPERSESSIONS : "old_memory_id"
    MEMORIES ||--o| SUPERSESSIONS : "new_memory_id"
    MEMORIES ||--|| MEMORIES_FTS : "indexed by trigger"
    MEMORIES ||--o{ ACTIVE_MEMORIES : "view filters"
    SUPERSESSIONS }o--|| ACTIVE_MEMORIES : "excludes old"
```

## WAL and connections

- `initialize_database()` sets `PRAGMA journal_mode = WAL` and verifies WAL mode.
- `get_connection()` enables `PRAGMA foreign_keys = ON` and `PRAGMA busy_timeout = 5000` for each connection.
- Connections commit on successful context exit, roll back on errors and close in `finally`.
- Supersession validation uses `BEGIN IMMEDIATE` before checking active records and inserting the relationship.
- WAL auto-checkpoint uses SQLite defaults; `backup.checkpoint_database()` provides an explicit maintenance checkpoint (`PASSIVE`, `FULL`, `RESTART`, `TRUNCATE`).

## Backup/restore validation

`verify_database()` checks required tables/view/trigger objects, FTS5 shadow tables, FTS5 `MATCH` execution, `PRAGMA integrity_check` and `PRAGMA foreign_key_check`. See [backup-recovery.md](backup-recovery.md).

## Schema limitations

- The schema is validated, not automatically created or migrated. A fresh database requires applying the schema separately.
- No schema version table exists yet.
- FTS5 uses `unicode61 remove_diacritics 2` without stemming; query expansion remains experimental.
