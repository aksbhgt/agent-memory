# Architecture

## 1. Overview

Agent Memory is a local-first persistent memory and Obsidian workspace server for AI agents. It combines SQLite + FTS5 memory storage, MCP tool exposure, safe local vault operations, experimental retrieval query expansion, verified backup/restore and reproducible performance benchmarks.

## 2. System architecture

```mermaid
flowchart TD
    A["AI Agents"] --> B["MCP Client"]
    B --> C["MCP Server<br/>(stdio)"]
    C --> D["Memory Tools<br/>save/search/get/list/supersede"]
    C --> E["Vault Tools<br/>list/read/search/create/update/move/delete/structure/canvas"]
    D --> F["Memory Engine"]
    F --> G["CRUD"]
    F --> H["Supersession"]
    F --> I["Search (FTS5 + BM25)"]
    F --> J["Query Expansion<br/>(experimental, not wired)"]
    F --> K["Backup and Recovery<br/>(Python API, not MCP)"]
    I --> L["SQLite + FTS5"]
    G --> L
    H --> L
    K --> L
    E --> M["Obsidian Vault<br/>Markdown / Canvas files"]
```

### Components

| Component | File | Responsibility |
|---|---|---|
| MCP Server | `src/agent_memory/server.py` | Registers 5 memory tools and 9 vault tools over stdio. |
| Memory Engine | `src/agent_memory/memory.py` | Validated memory creation, retrieval, listing and supersession. |
| Search Engine | `src/agent_memory/search.py` | FTS5 + weighted BM25 active-memory search with filters. |
| Query Expansion | `src/agent_memory/query_expansion.py` | Experimental prefix/variant normalization approaches; not integrated into production search. |
| Database Module | `src/agent_memory/database.py` | Connection context manager, WAL/config checks and integrity validation. |
| Vault Module | `src/agent_memory/vault.py` | Safe local Obsidian Markdown/Canvas filesystem operations. |
| Canvas Module | `src/agent_memory/canvas.py` | JSON Canvas validation and rendering. |
| Backup Module | `src/agent_memory/backup.py` | Verified online backup, separate-destination restore and WAL checkpoint helper. |

## 3. Database relationships

```mermaid
erDiagram
    MEMORIES {
        INTEGER id PK
        TEXT created_at
        TEXT agent
        TEXT project
        TEXT type
        TEXT title
        TEXT content
        TEXT tags
        TEXT source
    }
    SUPERSESSIONS {
        INTEGER old_memory_id PK,FK
        INTEGER new_memory_id UNIQUE,FK
        TEXT created_at
        TEXT reason
    }
    MEMORIES_FTS {
        INTEGER rowid FK
        TEXT title
        TEXT content
        TEXT tags
    }
    MEMORIES ||--o| SUPERSESSIONS : "old_memory_id"
    MEMORIES ||--o| SUPERSESSIONS : "new_memory_id"
    MEMORIES ||--|| MEMORIES_FTS : "indexed via triggers"
```

### Active memory view

`active_memories` is a SQL view over `memories` excluding IDs referenced as `old_memory_id` in `supersessions`. Normal search joins FTS results with this view; superseded records remain stored and are accessible with `get_memory(..., include_superseded=True)`.

### FTS5 synchronization triggers

- `memories_ai` inserts new rows into `memories_fts`.
- `memories_ad` sends an FTS5 delete command for removed rows.
- `memories_au` deletes old FTS entries and inserts updated entries.

`memories_fts` uses external content (`content='memories'`, `content_rowid='id'`) and tokenizer `unicode61 remove_diacritics 2`.

### Supersession history

`supersede_memory()` acquires `BEGIN IMMEDIATE`, confirms both IDs are active, inserts a row into `supersessions`, and commits. Both memory records remain. `new_memory_id` is unique and both IDs have foreign keys to `memories(id)`.

## 4. Memory lifecycle

```mermaid
flowchart LR
    A["Create memory"] --> B["Store row + FTS trigger"]
    B --> C["Active in search/list"]
    C --> D["New information arrives"]
    D --> E["Create replacement memory"]
    E --> F["Supersede old with reason"]
    F --> G["Old excluded from active view"]
    F --> H["History preserved in memories/supersessions"]
```

## 5. Search and retrieval

```mermaid
flowchart TD
    Q["User query"] --> P["search_memories validation"]
    P --> S["FTS5 MATCH"]
    S --> R["bm25(title=5.0, content=1.0, tags=2.0)"]
    R --> J["Join active_memories"]
    J --> F["Optional project/agent/type filters"]
    F --> O["ORDER BY relevance ASC LIMIT ?"]
```

- SQL values are parameterized; filter SQL fragments are fixed.
- BM25 weights are fixed at title 5.0, content 1.0, tags 2.0.
- FTS5 token matching is exact (`unicode61`), no stemming.
- Query expansion experiments (prefix expansion, conservative singular/plural variants, Porter normalization) remain in `query_expansion.py` and are not integrated into production search or MCP.

## 6. Database reliability and WAL

```mermaid
sequenceDiagram
    participant C as Caller
    participant G as get_connection()
    participant D as SQLite
    C->>G: with get_connection(db_path)
    G->>D: connect(timeout=5s)
    G->>D: PRAGMA foreign_keys = ON
    G->>D: PRAGMA busy_timeout = 5000
    C->>D: parameterized SQL
    alt success
        G->>D: commit()
    else exception
        G->>D: rollback()
    end
    G->>D: close()
```

- Database initialization sets/validates WAL mode, foreign keys, required schema/FTS objects, `integrity_check` and `foreign_key_check`.
- Connections apply foreign keys and busy timeout per connection, then commit/rollback/close.
- SQLite WAL auto-checkpoint remains default; explicit `backup.checkpoint_database()` supports `PASSIVE`, `FULL`, `RESTART`, `TRUNCATE`.
- Long write locks beyond 5 seconds produce an explicit `database is locked` error (verified in benchmarks/tests).

## 7. Backup and restoration flow

```mermaid
flowchart TD
    S["Active memory.db (WAL)"] -->|read-only connection| B["Connection.backup()"]
    B --> T["Exclusive new backup file<br/>backups/ 0700, file 0600"]
    T --> V["verify_database()<br/>integrity, FK, schema, FTS5, counts"]
    V -->|pass| OK["Backup accepted"]
    V -->|fail| DEL["Delete incomplete backup + raise BackupError"]
    OK --> R["restore_database()<br/>separate destination only"]
    R --> RV["Verify restored DB + content digest"]
    RV -->|pass| RO["Restored file ready for manual promotion"]
    RV -->|fail| RD["Delete restore target + raise RestoreError"]
```

- Backups are never raw copies of live database files.
- Restore never targets the active `memory.db`.
- Backup/restore are Python API only and not exposed through MCP.
- Details: [backup-recovery.md](backup-recovery.md).

## 8. Vault architecture

- Vault root defaults to `~/Documents/AI-Vault`; override with `AGENT_MEMORY_VAULT_PATH`.
- All operations resolve under the configured root and reject absolute paths, traversal, symlink components, `.obsidian` and internal trash.
- Markdown is read/written as UTF-8 preserving frontmatter, wikilinks, embeds, callouts and Mermaid.
- Canvas files are validated against JSON Canvas node/edge rules.
- Deletes default to vault-local `.agent-memory-trash` recovery.

## 9. Current limitations

- Retrieval is lexical FTS5 BM25; no embeddings or semantic reranker.
- Experimental query expansion is not integrated into production retrieval.
- Schema is validated, not auto-migrated/created by initialization.
- Backup/restore are manual; no scheduler, retention rotation or off-machine replication.
- No encryption at rest; existing `memory.db` permissions may remain more permissive than `0600`.
- Local single-machine storage with no sync or multi-user auth.

## 10. Related documentation

- [installation.md](installation.md)
- [database-schema.md](database-schema.md)
- [mcp-tools.md](mcp-tools.md)
- [backup-recovery.md](backup-recovery.md)
- [security.md](security.md)
- [performance.md](performance.md)
- [retrieval-evaluation.md](retrieval-evaluation.md)
- [retrieval-optimization.md](retrieval-optimization.md)
