# Security Considerations

Agent Memory is local-first. It does not call cloud services or expose remote network endpoints; MCP transport is stdio.

## SQL and input handling

- All user values use parameterized SQLite parameters.
- `get_memory()` selects between fixed internal table names (`active_memories` / `memories`) based on a validated boolean.
- Search filter clauses are hardcoded; filter values are parameterized.
- Memory fields, types, limits, source values and supersession IDs are validated.
- FTS5 syntax errors are converted to validation errors.
- No arbitrary shell/code execution is exposed through MCP.

## Filesystem and path handling

- Active database default: repository-root `memory.db` (Git-ignored, along with `memory.db-wal` / `memory.db-shm`).
- Vault operations are confined to the configured vault root.
- Vault rejects absolute paths, `..` traversal, Windows-style traversal, null bytes, symlink components, `.obsidian` and internal trash directory.
- Vault reads/writes accept only supported Markdown/Canvas document types and bounded operations.
- Backup/restore validate paths, reject symlink destination/parent where applicable, and refuse to target the active database.

## File permissions

- New backup directories are restricted to `0700`.
- New backup/restored database files are created with `0600`.
- Files are created exclusively (`O_CREAT | O_EXCL`) to avoid accidental overwrite/race.
- Existing `memory.db` is currently mode `644` in this workspace and was **not automatically chmodded** during Day 6. On shared multi-user machines consider manually tightening permissions only with explicit authorization.
- `.env` files and `.env.*` are Git-ignored.

## Backup and recovery security

- Online backup API avoids copying live WAL-consistent files directly.
- Backups are verified for integrity, foreign keys, schema objects and FTS5 functionality.
- Restore verifies content digests and never replaces the active database.
- Incomplete backups/restores are cleaned up.
- Backup/restore are not exposed through MCP.

## Data exposure and logging

- The backup/recovery module does not log memory contents.
- MCP server currently has no content logging; vault/backup path errors may include local filesystem paths.
- Database contains personal/project memories; do not commit it to Git or share backups publicly.
- Vault instructions forbid storing credentials/secrets in the vault.

## Remaining risks

- No encryption at rest for SQLite or backups.
- Existing `memory.db` permissions remain permissive (`644`) until changed explicitly.
- No multi-user access control, authentication or audit log.
- Backups are local only; no encrypted/off-machine replication.
- Restore promotion is manual.
- SQLite busy timeout is 5 seconds; long write locks produce an explicit error.
