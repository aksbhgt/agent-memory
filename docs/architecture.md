
# Architecture

## 1. Overview

Agent Memory is a local-first persistent memory system for AI agents.

It uses Python for application logic, SQLite for persistent storage, FTS5 for full-text retrieval, and the Model Context Protocol (MCP) for communication with compatible AI clients.

The system is designed to preserve memories across application restarts while allowing agents to retrieve relevant information and maintain historical context.

## 2. System Architecture

```mermaid
flowchart TD
    A["AI Agent / MCP Client"] <-->|"MCP over stdio"| B["MCP Server"]
    B --> C["Memory Operations"]
    B --> D["Search Engine"]
    C --> E["SQLite Database"]
    D --> F["FTS5 Search Index"]
    F --> E
    E --> G["Active Memories View"]
    E --> H["Supersession History"]
```

### Components

| Component | Responsibility |
|---|---|
| MCP Server | Exposes memory operations to compatible AI clients. |
| Memory Module | Creates, retrieves, lists and supersedes memories. |
| Search Module | Performs full-text search and relevance ranking. |
| Database Module | Manages SQLite connections and integrity checks. |
| SQLite | Stores persistent memory records and relationships. |
| FTS5 | Provides indexed full-text search. |

## 3. Database Design

### memories

Stores the original memory records.

Important fields:

- `id`: Unique memory identifier.
- `created_at`: UTC creation timestamp.
- `agent`: Agent associated with the memory.
- `project`: Project associated with the memory.
- `type`: Memory category.
- `title`: Short memory heading.
- `content`: Main memory content.
- `tags`: Searchable tags.
- `source`: Optional source information.

Supported memory types:

- decision
- fact
- preference
- bug-fix
- todo

### supersessions

Tracks when one memory replaces another.

- `old_memory_id`: Previously valid memory.
- `new_memory_id`: Replacement memory.
- `reason`: Explanation for the replacement.
- `created_at`: Supersession timestamp.

Original memory records are preserved rather than deleted.

### active_memories

A database view that excludes memories referenced as `old_memory_id` in the supersessions table.

Normal retrieval operations use this view to avoid returning superseded memories.

## 4. Search Architecture

SQLite FTS5 indexes three fields:

- Title
- Content
- Tags

The index uses the `unicode61` tokenizer with diacritic removal.

Database triggers synchronize the search index after memory insertion, deletion and updates.

### BM25 Ranking

Search results use weighted BM25 ranking:

| Field | Weight |
|---|---:|
| Title | 5.0 |
| Tags | 2.0 |
| Content | 1.0 |

This prioritizes title matches while retaining the ability to find relevant information in memory content and tags.

Results are filtered to active memories and can optionally be restricted by project, agent or memory type.

## 5. Memory Lifecycle

```mermaid
flowchart TD
    A["Create Memory"] --> B["Store in SQLite"]
    B --> C["Index with FTS5"]
    C --> D["Available for Search"]
    D --> E["New Information Arrives"]
    E --> F["Create Replacement Memory"]
    F --> G["Supersede Old Memory"]
    G --> H["Preserve Both Records"]
    H --> I["Exclude Old Memory from Active Results"]
```

Supersession uses a write transaction with `BEGIN IMMEDIATE` to acquire the SQLite write lock before validating and recording the relationship.

Both records remain stored. Historical records can still be retrieved explicitly.

## 6. MCP Interface

The MCP server uses stdio transport and exposes five tools:

| Tool | Purpose |
|---|---|
| `save_memory` | Store a new memory. |
| `search_memories` | Search active memories. |
| `get_memory` | Retrieve a memory by ID. |
| `list_memories` | List active memories. |
| `supersede_memory` | Record a replacement relationship. |

The MCP server delegates operations to the existing Python modules instead of duplicating database logic.

## 7. Database Reliability

The database connection manager provides:

- SQLite WAL journal mode.
- Foreign-key enforcement.
- 5-second busy timeout.
- Automatic transaction commit on success.
- Rollback when an operation raises an exception.
- Connection cleanup.

Database initialization verifies required schema objects, SQLite integrity and foreign-key consistency.

The database must already exist with the expected schema; initialization validates and configures it rather than creating a fresh schema.

## 8. Security Considerations

- SQL values use parameterized queries.
- Memory inputs are validated before storage.
- Database operations are local by default.
- The real SQLite database is excluded from Git.
- Supersession relationships use foreign-key constraints.

The current implementation does not provide encryption at rest, multi-user access control or remote authentication. Local filesystem permissions remain important.

## 9. Current Limitations

- Retrieval uses lexical full-text search rather than vector embeddings.
- Storage is local to one machine.
- No automatic synchronization between separate database copies.
- No built-in encryption at rest.
- No automatic backup or disaster-recovery scheduler.
- MCP integration requires a compatible client configuration.

## 10. Technology Stack

- Python 3.12+
- SQLite 3 with FTS5
- MCP Python SDK 2.4.1
- pytest
- setuptools

---

Project: Agent Memory  
Repository: https://github.com/aksbhgt/agent-memory
