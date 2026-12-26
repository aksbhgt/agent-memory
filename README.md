# Agent Memory

A local-first persistent memory and Obsidian workspace MCP server for AI agents, built with Python 3.12, SQLite, FTS5 and the Model Context Protocol.

## Overview

Agent Memory gives multiple AI agents a shared local memory and documentation workflow. Agents can save durable facts, decisions, preferences and progress in SQLite, search prior context with FTS5 + BM25, preserve history through supersession, and read/update project documentation in a local Obsidian vault. Everything runs locally over MCP stdio; there are no cloud dependencies.

## Problem being solved

AI agents lose context between sessions and across tools. Project knowledge ends up split between chat history, source repositories and documentation vaults. Agent Memory provides one local interface for:

- durable shared memories with historical supersession,
- full-text retrieval with optional project/agent/type filters,
- safe access to linked Obsidian project notes, tasks and Canvas diagrams,
- verified local backup and restore without touching the active database,
- reproducible evaluation and performance benchmarks.

## Key features

- SQLite persistent memory storage with WAL mode, foreign keys and 5-second busy timeout.
- FTS5 full-text search with weighted BM25 ranking (`title=5.0`, `content=1.0`, `tags=2.0`).
- Memory CRUD, filters, active-memory view and non-destructive supersession history.
- Unified MCP server with **14 tools**: 5 shared-memory tools and 9 Obsidian vault tools.
- Obsidian Markdown support (YAML frontmatter, wikilinks, embeds, callouts, Mermaid) and Canvas JSON validation.
- Vault path confinement with traversal, symlink escape and `.obsidian` protection.
- Experimental query-expansion module (prefix expansion, conservative singular/plural variants, token normalization) not integrated into production retrieval.
- Local verified SQLite backup/restore via `Connection.backup()` and safe separate-destination restore.
- Reproducible synthetic benchmarks and measured report under `benchmarks/`.
- No cloud services, no new database, no paid dependencies.

## Architecture

```mermaid
flowchart TD
    A["AI Agents"] --> B["MCP Client"]
    B --> C["MCP Server<br/>(stdio)"]
    C --> D["Memory Tools<br/>5 tools"]
    C --> E["Vault Tools<br/>9 tools"]
    D --> F["Memory Engine"]
    F --> G["CRUD + Supersession"]
    F --> H["Search (FTS5 + BM25)"]
    F --> I["Query Expansion (experimental)"]
    F --> J["Backup / Restore (Python API)"]
    G --> K["SQLite + FTS5"]
    H --> K
    J --> K
    E --> L["Local Obsidian Vault"]
```

Detailed diagrams and component notes: [docs/architecture.md](docs/architecture.md).

## Technology stack

- Python 3.12+
- SQLite 3 with FTS5 (tested with SQLite 3.45.1)
- MCP Python SDK `mcp==2.4.1`
- pytest for isolated tests
- setuptools editable package

## Installation requirements

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Full installation and verification commands: [docs/installation.md](docs/installation.md).

## Environment and configuration

| Variable | Purpose | Default |
|---|---|---|
| `AGENT_MEMORY_VAULT_PATH` | Local Obsidian vault root | `~/Documents/AI-Vault` |

- Active database default: repository-root `memory.db` (Git-ignored with `-wal`/`-shm`).
- The vault path must exist and be a directory.
- No MCP secrets or cloud configuration is required.

## Database initialization

The schema must already exist. Validate/configure the existing database:

```bash
python - <<'PY'
from agent_memory import database
print(database.initialize_database())
PY
```

This verifies required objects, WAL mode, foreign keys, integrity and foreign-key consistency. See [docs/database-schema.md](docs/database-schema.md).

## Running the MCP server

```bash
agent-memory
```

The server uses MCP stdio transport and registers all memory and vault tools. Configure a compatible MCP client to launch the `agent-memory` executable.

Example configuration for MCP clients that use `mcpServers` JSON (replace paths with your local checkout and vault):

```json
{
  "mcpServers": {
    "agent-memory": {
      "command": "/absolute/path/to/agent-memory/.venv/bin/agent-memory",
      "env": {
        "AGENT_MEMORY_VAULT_PATH": "/absolute/path/to/your/vault"
      }
    }
  }
}
```

Restart the MCP client after changing configuration. Keep `memory.db` and your vault local; neither is included in the repository.

## Available MCP tools

### Shared memory (5)

| Tool | Description |
|---|---|
| `save_memory` | Validate and save a persistent memory. |
| `search_memories` | Search active memories using FTS5 + weighted BM25. |
| `get_memory` | Retrieve a memory by ID, optionally including superseded history. |
| `list_memories` | List recent active memories. |
| `supersede_memory` | Record a replacement relationship while preserving history. |

### Obsidian vault (9)

| Tool | Description |
|---|---|
| `vault_list` | List folders and Markdown/Canvas documents. |
| `vault_read` | Read a Markdown document. |
| `vault_search` | Search document names and contents. |
| `vault_create` | Create Markdown documents or folders; explicit overwrite only. |
| `vault_update` | Replace, append or prepend Markdown content. |
| `vault_move` | Move/rename documents or folders inside the vault. |
| `vault_delete` | Recoverable delete by default via `.agent-memory-trash`. |
| `vault_get_structure` | Return nested vault structure and counts. |
| `vault_create_canvas` | Validate and create Obsidian JSON Canvas files. |

Full argument/behavior reference: [docs/mcp-tools.md](docs/mcp-tools.md).

## Memory lifecycle and supersession

```mermaid
flowchart LR
    A["save_memory"] --> B["memories row + FTS trigger"]
    B --> C["active_memories view"]
    C --> D["Create replacement"]
    D --> E["supersede_memory(old, new, reason)"]
    E --> F["Old excluded from active search/list"]
    E --> G["Both records preserved for history"]
```

Memory types: `decision`, `fact`, `preference`, `bug-fix`, `todo`. Supersession uses `BEGIN IMMEDIATE`, validates active IDs and records a reason. No memory rows are deleted.

## Search and retrieval architecture

- FTS5 table `memories_fts` indexes `title`, `content`, `tags` with `unicode61 remove_diacritics 2`.
- Triggers synchronize `memories` inserts/deletes/updates.
- Search joins FTS results with `active_memories` and orders by `bm25(memories_fts, 5.0, 1.0, 2.0)` ascending (more negative is better).
- Optional filters: project, agent, memory type; values are parameterized.
- Exact tokenization means no stemming in production.

## Query expansion experiments

`src/agent_memory/query_expansion.py` contains experimental approaches compared against baseline without changing production retrieval:

- FTS5 prefix expansion.
- Conservative query-side singular/plural variants.
- Porter token normalization in an isolated temporary FTS table.

Day 5 evaluation results (synthetic benchmarks, not production guarantees):

| Approach (combined 12 query evaluation) | P@1 | P@5 | Recall@5 | MRR | NDCG@5 |
|---|---:|---:|---:|---:|---:|
| Baseline | 0.417 | 0.400 | 0.806 | 0.694 | 0.653 |
| Prefix expansion | 0.417 | 0.483 | 0.944 | 0.694 | 0.749 |
| Conservative variants | 0.583 | 0.500 | 0.972 | 0.792 | 0.830 |
| Porter normalization | 0.417 | 0.517 | 1.000 | 0.667 | 0.764 |

Recommendation: conservative variants are the preferred candidate for a future explicitly approved production change. **Production retrieval and MCP tools currently remain unchanged.** Evaluation details: [docs/retrieval-evaluation.md](docs/retrieval-evaluation.md), [docs/retrieval-optimization.md](docs/retrieval-optimization.md).

## Backup and restore

`agent_memory.backup` provides local-only Python APIs (not exposed through MCP):

```python
from agent_memory import backup

result = backup.backup_database()  # memory.db -> backups/
restored = backup.restore_database(
    result["backup"],
    "restored-memory.db",
)
checkpoint = backup.checkpoint_database("memory.db", "PASSIVE")
```

- Backups use SQLite `Connection.backup()`, not live file copies.
- Backups are timestamped/collision-safe, stored separately, with `0700` directories and `0600` files.
- Verification checks integrity, foreign keys, schema, FTS5 execution and counts.
- Restore targets only a separate destination, verifies content digest, and never replaces the active database.
- Existing backups are never overwritten; failed/incomplete files are cleaned up.

Procedures and limitations: [docs/backup-recovery.md](docs/backup-recovery.md).

## Security considerations

- Parameterized SQL and validated MCP inputs; no shell/code execution through MCP.
- Vault path confinement rejects traversal, symlink escapes, absolute paths and `.obsidian`.
- Backup/restore enforce private permissions and safe path checks.
- Real database and backup directories are Git-ignored.
- Existing `memory.db` permissions are currently `644` and are not automatically modified; no encryption at rest; backup/restore are manual/local-only.
- Never store credentials or secrets in memories or the vault.

Full audit notes and remaining risks: [docs/security.md](docs/security.md).

## Testing instructions

```bash
python -m pytest -q
```

Tests use temporary SQLite databases and temporary vault directories. Current suite: **75 passed, 110 subtests passed**. Coverage includes memory CRUD/supersession, database integrity/foreign keys, MCP tools, vault security, retrieval evaluation/diagnostics, query-expansion experiments and backup/restore/WAL recovery.

## Performance benchmark instructions

```bash
python benchmarks/run_benchmarks.py --smoke --output-dir /tmp/agent-memory-bench-smoke
python benchmarks/run_benchmarks.py
```

Full results and instructions:

- [benchmarks/README.md](benchmarks/README.md)
- [benchmarks/REPORT.md](benchmarks/REPORT.md)
- [benchmarks/results/benchmark-results.json](benchmarks/results/benchmark-results.json)
- [docs/performance.md](docs/performance.md)

Latest measured synthetic results include 100 / 1,000 / 10,000 memory datasets, insertion throughput, lookup/search latency, query-expansion overhead, concurrency, storage and backup/restore timings. They are synthetic measurements, not production guarantees.

## Current limitations and roadmap

Current limitations:

- Lexical FTS5/BM25 only; no embeddings or semantic reranker.
- Experimental query expansion is not integrated into production retrieval.
- SQLite schema is validated, not auto-created or migrated.
- No automatic backup scheduler, retention rotation, off-machine replication or encryption at rest.
- Existing `memory.db` permissions may remain permissive until explicitly hardened.
- Local single-machine use; no multi-user auth or sync.

Possible future work (not implemented):

- Adopt conservative singular/plural variants after explicit approval.
- Add schema versioning/migrations if schema changes become necessary.
- Consider active-memory ordering index and optional bulk insertion API based on benchmark findings.
- Consider scheduled encrypted local backups/retention tooling.
- Configure other MCP clients when authorized.

## Release history

See [CHANGELOG.md](CHANGELOG.md) for versioned release notes. Current prepared release: `v0.2.0`.

## License

Licensed under the [MIT License](LICENSE). Copyright (c) 2026 Akash Bhagat.
