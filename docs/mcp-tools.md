# MCP Tools

The unified MCP server (`agent-memory`) runs over stdio and registers **14 tools**: 5 shared memory tools and 9 Obsidian vault tools. The MCP server instructions tell connected agents to search shared memory, read/write project notes, save durable decisions, update tasks/docs, and supersede outdated memories.

## Shared memory tools

| Tool | Arguments | Description |
|---|---|---|
| `save_memory` | `agent`, `project`, `memory_type`, `title`, `content`, `tags=""`, `source=None` | Validate and save a persistent memory. Returns `memory_id`. |
| `search_memories` | `query`, `limit=5`, `project=None`, `agent=None`, `memory_type=None` | Search active memories using FTS5 with BM25 weights title=5.0, content=1.0, tags=2.0. Returns matching records with relevance and snippet. |
| `get_memory` | `memory_id`, `include_superseded=False` | Retrieve a memory by ID from `active_memories` or full `memories` history. |
| `list_memories` | `limit=20` | List most recently created active memories. |
| `supersede_memory` | `old_memory_id`, `new_memory_id`, `reason` | Record a replacement relationship without deleting either record. Old memory disappears from active view/search. |

### Memory lifecycle

1. Create records with `save_memory`.
2. Create a replacement memory when information changes.
3. Call `supersede_memory(old, new, reason)`.
4. Active search/listing excludes the old memory; both records remain in historical storage.
5. Use `get_memory(..., include_superseded=True)` for historical retrieval.

Memory types: `decision`, `fact`, `preference`, `bug-fix`, `todo`.

## Obsidian vault tools

Vault operations are confined to the configured vault (default `~/Documents/AI-Vault`, override with `AGENT_MEMORY_VAULT_PATH`). Ordinary tools reject `.obsidian`, the internal `.agent-memory-trash` directory, absolute paths, traversal and symlink escapes.

| Tool | Arguments | Description |
|---|---|---|
| `vault_list` | `folder=""`, `recursive=False` | List folders and Markdown/Canvas documents. |
| `vault_read` | `path` | Read a Markdown document. |
| `vault_search` | `query`, `folder=None`, `case_sensitive=False`, `max_results=50` | Search document names and contents. |
| `vault_create` | `path`, `content=""`, `overwrite=False`, `is_folder=False` | Create a Markdown document or folder; refuses overwrite unless explicit. |
| `vault_update` | `path`, `content`, `mode="replace"`, `append=False`, `create_if_missing=False` | Replace, append or prepend Markdown content. |
| `vault_move` | `source`, `destination`, `overwrite=False` | Move/rename documents or folders inside the vault. |
| `vault_delete` | `path`, `permanent=False` | Delete recoverably by default into `.agent-memory-trash`; permanent deletion requires explicit flag. |
| `vault_get_structure` | `depth=None` | Return nested folder/document structure and counts. |
| `vault_create_canvas` | `path`, `nodes=None`, `edges=None`, `overwrite=False` | Validate and create Obsidian JSON Canvas `.canvas` files. |

## Not exposed through MCP

The following are intentionally not MCP tools:

- SQLite backup/restore (`agent_memory.backup` Python API only)
- WAL checkpoint helper
- arbitrary shell/code execution
- filesystem access outside the configured vault
- query expansion production integration (experimental module only)

## Error handling and validation

- Memory/search arguments are validated for non-empty fields, allowed types, positive limits and valid filters.
- Vault tool errors are converted to MCP tool errors.
- FTS5 query syntax errors are reported as validation errors.
- Database/backup paths are not exposed as MCP tool arguments.
