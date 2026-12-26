# Changelog

All notable changes to Agent Memory are documented in this file.

## [0.2.0] — 2026-12-26

First prepared feature release of the unified local-first Agent Memory and Obsidian workspace MCP server.

### Highlights

- Unified MCP server with **14 tools**:
  - 5 shared-memory tools: `save_memory`, `search_memories`, `get_memory`, `list_memories`, `supersede_memory`.
  - 9 Obsidian vault tools: `vault_list`, `vault_read`, `vault_search`, `vault_create`, `vault_update`, `vault_move`, `vault_delete`, `vault_get_structure`, `vault_create_canvas`.
- Safe local Obsidian vault operations confined to the configured vault root, with traversal/symlink/`.obsidian` protections and recoverable deletes via `.agent-memory-trash`.
- Modular backup and recovery APIs using SQLite `Connection.backup()` with integrity/foreign-key/schema/FTS5 verification, content-digest restore verification, private permissions for new backup files and separate-destination restore.
- Experimental query-expansion module comparing prefix expansion, conservative singular/plural variants and Porter normalization.
- Reproducible synthetic performance benchmarks for 100 / 1,000 / 10,000 memories with JSON and Markdown reports.
- Expanded test suite: **75 passing tests and 110 passing subtests** using isolated temporary databases and temporary vaults.

### Added

- Obsidian vault and JSON Canvas support (`src/agent_memory/vault.py`, `src/agent_memory/canvas.py`, vault tools in `src/agent_memory/server.py`).
- Backup/recovery and WAL checkpoint module (`src/agent_memory/backup.py`), not exposed through MCP.
- Experimental retrieval query expansion module (`src/agent_memory/query_expansion.py`).
- Expanded retrieval evaluation and diagnostics tests.
- Benchmark suite under `benchmarks/`:
  - `dataset.py`, `generate_dataset.py`, `run_benchmarks.py`
  - `benchmarks/README.md`, `benchmarks/REPORT.md`
  - `benchmarks/results/benchmark-results.json`
- Technical documentation:
  - `docs/installation.md`
  - `docs/architecture.md` with Mermaid architecture, schema, lifecycle, search, WAL and backup flow diagrams
  - `docs/database-schema.md`
  - `docs/mcp-tools.md`
  - `docs/backup-recovery.md`
  - `docs/security.md`
  - `docs/performance.md`
- Professional README covering setup, MCP integration, tools, lifecycle, search, experiments, backup, security, testing, benchmarks and limitations.

### Experimental / not in production retrieval

- Query expansion remains isolated and is **not integrated** into production `search_memories` or MCP retrieval.
- Production BM25 weights remain unchanged: `title=5.0`, `content=1.0`, `tags=2.0`.
- Conservative singular/plural query variants are the preferred candidate for a future explicitly approved change.

### Security and data safety

- SQLite databases (`memory.db`, WAL/SHM), backup directories and `.env*` files are Git-ignored.
- Vault operations reject absolute paths, traversal, symlink components, `.obsidian` and internal trash access.
- Backup files are created exclusively with restricted permissions; failed/incomplete outputs are cleaned up.
- Restore never overwrites the active database.
- No cloud services, credentials or new external dependencies are required.

### Benchmarks (synthetic, measured 2026-12-26)

- Environment: Python 3.12.3, SQLite 3.45.1, Linux x86_64, Intel i3-1115G4 (4 logical CPUs), ~8 GB RAM.
- Insertion throughput: 297–329 memories/sec across 100 / 1,000 / 10,000 synthetic records.
- 10,000-record run: baseline search mean 9.118 ms; single lookup mean 0.677 ms; active-list mean 30.826 ms.
- Full benchmark details and methodology: `benchmarks/REPORT.md` and `docs/performance.md`.
- These are synthetic results and not production workload guarantees.

### Known limitations

- Lexical FTS5/BM25 retrieval only; no embeddings or semantic reranker.
- Schema is validated, not auto-created or migrated.
- Backup/restore are manual Python APIs; no scheduler, retention rotation, off-machine replication or encryption at rest.
- Existing `memory.db` permissions are not changed automatically.
- Released under the [MIT License](LICENSE).

### Upgrade notes

- `pyproject.toml` version is now `0.2.0`.
- Existing `memory.db` files are compatible; no schema migration is added in this release.
- New vault features use `AGENT_MEMORY_VAULT_PATH` (default `~/Documents/AI-Vault`), which must exist.
