# Installation and Configuration

## Requirements

- Python 3.12 or newer
- SQLite 3 with FTS5 support
- MCP Python SDK 2.4.1 (installed from project dependencies)
- pytest (development dependency)

## Local installation

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

The editable installation provides the `agent-memory` command and the `agent_memory` Python package.

## Verify installation

```bash
python -c "import agent_memory, sqlite3; print(agent_memory.__file__); print(sqlite3.sqlite_version)"
```

Check FTS5 availability:

```bash
python - <<'PY'
import sqlite3
connection = sqlite3.connect(":memory:")
connection.execute("CREATE VIRTUAL TABLE test_fts USING fts5(content)")
print("FTS5 available")
PY
```

## Database location and initialization

The default database is `memory.db` in the repository root. The schema must already exist; `database.initialize_database()` validates the existing schema, enables WAL mode, and checks integrity and foreign keys.

```bash
python - <<'PY'
from agent_memory import database

status = database.initialize_database()
print(status)
PY
```

The initialization check verifies:

- required tables, view, FTS5 table and sync triggers exist,
- SQLite integrity is `ok`,
- foreign-key checks pass,
- the database uses WAL mode,
- foreign keys are enabled on the connection.

## Obsidian vault configuration

The vault defaults to:

```text
~/Documents/AI-Vault
```

Override it before importing the server/module:

```bash
export AGENT_MEMORY_VAULT_PATH="$HOME/Documents/My-Vault"
```

The vault path must already exist and be a directory. Vault tools reject absolute paths, traversal, symlink escapes and `.obsidian` access.

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `AGENT_MEMORY_VAULT_PATH` | Configured local Obsidian vault root | `~/Documents/AI-Vault` |

The memory database path is not environment-configurable; it defaults to the repository's `memory.db`. Python code may pass an explicit `db_path` to database/backup helpers.

## Running tests

```bash
python -m pytest -q
```

Tests use isolated temporary SQLite databases and temporary vault directories. They do not modify the real `memory.db`.

## Running the MCP server

```bash
agent-memory
```

The command starts the MCP stdio server. Configure an MCP client to launch this executable in the project environment.

## Running benchmarks

```bash
python benchmarks/run_benchmarks.py --smoke --output-dir /tmp/agent-memory-bench-smoke
python benchmarks/run_benchmarks.py
```

See [benchmarks/README.md](../benchmarks/README.md) and [performance.md](performance.md).
