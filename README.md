
# Agent Memory

A local-first persistent memory system for AI agents, built with Python, SQLite, FTS5 and the Model Context Protocol (MCP).

## Features

- Persistent memory storage using SQLite.
- Full-text search using SQLite FTS5.
- BM25 relevance ranking.
- Memory filtering by project, agent and type.
- Memory history preservation through supersession.
- MCP server for integration with compatible AI clients.
- Local database with no cloud dependency.

## Available MCP Tools

| Tool | Description |
|---|---|
| `save_memory` | Save a persistent memory. |
| `search_memories` | Search active memories using FTS5 and BM25. |
| `get_memory` | Retrieve a memory by ID. |
| `list_memories` | List active memories. |
| `supersede_memory` | Replace outdated memories while preserving history. |

## Requirements

- Python 3.12+
- SQLite with FTS5 support
- MCP Python SDK 2.4.1

## Installation

Clone the repository and enter its directory:

```bash
git clone https://github.com/aksbhgt/agent-memory.git
cd agent-memory
```

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the package:

```bash
python -m pip install -e .
```

## Running the MCP Server

Start the server:

```bash
agent-memory
```

The server uses the MCP stdio transport.

Configure a compatible MCP client to launch the `agent-memory` executable.

## Running Tests

```bash
python -m pytest -v
```

## Database

The default database is `memory.db` in the project root.

The database uses SQLite WAL mode, foreign-key enforcement and a 5-second busy timeout.

**Important:** The local database contains personal and project memories. Do not commit your real database to GitHub.

## Project Status

The initial memory engine and five MCP tools have been implemented and tested.

Current automated test suite: 26 passing tests.

## License

License not yet selected.
