"""Deterministic synthetic dataset generation for Agent Memory benchmarks.

All benchmark databases are temporary SQLite databases. The real memory.db is
never opened for writing or used as a benchmark dataset.
"""

from __future__ import annotations

import json
import random
import sqlite3
from pathlib import Path
from typing import Any


SCHEMA_SQL = """
CREATE TABLE memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    agent TEXT NOT NULL,
    project TEXT NOT NULL,
    type TEXT NOT NULL CHECK (
        type IN ('decision', 'fact', 'preference', 'bug-fix', 'todo')
    ),
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    source TEXT
);

CREATE TABLE supersessions (
    old_memory_id INTEGER PRIMARY KEY,
    new_memory_id INTEGER NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    reason TEXT NOT NULL,
    FOREIGN KEY (old_memory_id) REFERENCES memories(id),
    FOREIGN KEY (new_memory_id) REFERENCES memories(id),
    CHECK (old_memory_id <> new_memory_id)
);

CREATE VIEW active_memories AS
SELECT m.*
FROM memories m
WHERE NOT EXISTS (
    SELECT 1
    FROM supersessions s
    WHERE s.old_memory_id = m.id
);

CREATE VIRTUAL TABLE memories_fts USING fts5(
    title,
    content,
    tags,
    content='memories',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER memories_ai
AFTER INSERT ON memories
BEGIN
    INSERT INTO memories_fts(rowid, title, content, tags)
    VALUES (new.id, new.title, new.content, new.tags);
END;

CREATE TRIGGER memories_ad
AFTER DELETE ON memories
BEGIN
    INSERT INTO memories_fts(
        memories_fts, rowid, title, content, tags
    )
    VALUES ('delete', old.id, old.title, old.content, old.tags);
END;

CREATE TRIGGER memories_au
AFTER UPDATE ON memories
BEGIN
    INSERT INTO memories_fts(
        memories_fts, rowid, title, content, tags
    )
    VALUES ('delete', old.id, old.title, old.content, old.tags);

    INSERT INTO memories_fts(rowid, title, content, tags)
    VALUES (new.id, new.title, new.content, new.tags);
END;
"""

AGENTS = ["codex-agent", "claude-agent", "local-agent", "workspace-agent"]
PROJECTS = [
    "Agent-Memory",
    "AI-Vault",
    "Retrieval-Lab",
    "Workspace-Server",
    "Backup-Recovery",
]
TYPES = ["fact", "decision", "preference", "bug-fix", "todo"]

TOPICS = [
    {
        "title": "PostgreSQL connection pooling configuration",
        "content": (
            "Configure PgBouncer to reuse database sessions and database "
            "connections efficiently for PostgreSQL clients."
        ),
        "tags": "postgres,connection,pooling,database",
    },
    {
        "title": "Python virtual environment setup",
        "content": (
            "Create isolated dependencies using python venv and activate "
            "the virtual environment for each project."
        ),
        "tags": "python,virtual,environment,setup",
    },
    {
        "title": "MCP server integration configuration",
        "content": (
            "Register an MCP server with an AI client using stdio and verify "
            "tool discovery during MCP integration testing."
        ),
        "tags": "mcp,server,integration,testing",
    },
    {
        "title": "SQLite transaction handling with rollback",
        "content": (
            "Use a transaction rollback after failed writes and commit "
            "successful SQLite database operations atomically."
        ),
        "tags": "sqlite,transaction,rollback,database",
    },
    {
        "title": "Memory supersession history preservation",
        "content": (
            "Preserve historical memory records and maintain supersession "
            "relationships while retrieving current decisions."
        ),
        "tags": "memory,supersession,history",
    },
    {
        "title": "Obsidian vault backup retention policy",
        "content": (
            "Keep daily backups for thirty days and expire backup snapshots "
            "according to the configured retention policy."
        ),
        "tags": "obsidian,backup,retention,policy",
    },
    {
        "title": "Obsidian Canvas knowledge graph",
        "content": (
            "Create JSON Canvas documents with text nodes, file nodes and "
            "labeled edges for Obsidian knowledge mapping."
        ),
        "tags": "obsidian,canvas,graph,documentation",
    },
    {
        "title": "Vault wikilink and callout documentation",
        "content": (
            "Use wikilinks, embeds, callouts and Mermaid diagrams in "
            "Obsidian Markdown project documentation."
        ),
        "tags": "obsidian,markdown,wikilink,mermaid",
    },
    {
        "title": "Search ranking evaluation metrics",
        "content": (
            "Measure Precision@1, Precision@5, Recall@5, MRR and NDCG@5 "
            "on a reproducible retrieval evaluation dataset."
        ),
        "tags": "search,retrieval,evaluation,metrics",
    },
    {
        "title": "SQLite backup integrity verification",
        "content": (
            "Use the SQLite online backup API, then verify integrity_check, "
            "foreign_key_check, schema objects and FTS5 search."
        ),
        "tags": "sqlite,backup,integrity,recovery",
    },
    {
        "title": "File permission hardening for local backups",
        "content": (
            "Store backup directories with restrictive permissions and create "
            "backup files with owner-only access."
        ),
        "tags": "security,permissions,backup,local",
    },
    {
        "title": "WAL checkpoint and recovery notes",
        "content": (
            "Investigate WAL checkpoint behavior, busy timeout handling and "
            "safe recovery after interrupted writes."
        ),
        "tags": "sqlite,wal,recovery,checkpoint",
    },
    {
        "title": "MCP tool input validation",
        "content": (
            "Validate memory fields, search limits and filter values before "
            "executing parameterized SQLite queries."
        ),
        "tags": "mcp,validation,security,sqlite",
    },
    {
        "title": "Shared memory project conventions",
        "content": (
            "Search shared memory before starting work, save durable decisions "
            "and update project documentation after substantial work."
        ),
        "tags": "memory,workflow,conventions,documentation",
    },
    {
        "title": "Query expansion singular plural experiment",
        "content": (
            "Compare prefix expansion, conservative singular plural variants "
            "and token normalization without changing production weights."
        ),
        "tags": "search,query,expansion,experiment",
    },
    {
        "title": "SQLite FTS5 tokenizer and snippets",
        "content": (
            "Use the unicode61 tokenizer with remove_diacritics and inspect "
            "snippet highlighting for search result context."
        ),
        "tags": "sqlite,fts5,tokenizer,search",
    },
    {
        "title": "Active memory view filtering",
        "content": (
            "Join FTS5 results with the active_memories view so superseded "
            "records are excluded from normal retrieval results."
        ),
        "tags": "sqlite,view,active,retrieval",
    },
    {
        "title": "Database foreign key consistency",
        "content": (
            "Enable foreign key enforcement per connection and verify "
            "supersession relationships with foreign_key_check."
        ),
        "tags": "sqlite,foreignkey,integrity,database",
    },
    {
        "title": "Local workspace documentation workflow",
        "content": (
            "Update Overview, Architecture, Decisions, Tasks and Changelog "
            "notes after substantial project work."
        ),
        "tags": "documentation,obsidian,workflow,project",
    },
    {
        "title": "SQLite query performance notes",
        "content": (
            "Measure insertion throughput, single lookup latency, active "
            "memory retrieval and FTS5 query latency with perf_counter."
        ),
        "tags": "performance,benchmark,sqlite,search",
    },
]

FILLER_WORDS = [
    "configuration",
    "documentation",
    "maintenance",
    "verification",
    "workspace",
    "retrieval",
    "optimization",
    "operation",
    "consistency",
    "integration",
    "recovery",
    "validation",
    "monitoring",
    "isolation",
    "evaluation",
]


def generate_records(size: int, seed: int = 42) -> list[dict[str, Any]]:
    """Return deterministic synthetic memory records for a dataset size."""

    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        raise ValueError("size must be a positive integer")

    rng = random.Random(seed + size)
    records = []

    for index in range(size):
        topic = TOPICS[index % len(TOPICS)]
        ticket = rng.randint(1000, 9999)
        filler_a, filler_b, filler_c = rng.sample(FILLER_WORDS, 3)
        title = f"{topic['title']} [{ticket}-{index}]"
        content = (
            f"{topic['content']} Related {filler_a} and {filler_b} notes "
            f"for project memory record {index} with {filler_c} details."
        )
        tags = f"{topic['tags']},synthetic,{index % 17}"
        records.append(
            {
                "agent": AGENTS[index % len(AGENTS)],
                "project": PROJECTS[index % len(PROJECTS)],
                "memory_type": TYPES[index % len(TYPES)],
                "title": title,
                "content": content,
                "tags": tags,
                "source": f"benchmark://synthetic/{index}",
                "index": index,
            }
        )

    return records


def generate_supersession_pairs(
    size: int,
    seed: int = 42,
) -> list[tuple[int, int, str]]:
    """Return deterministic, non-overlapping old/new index pairs (~10%)."""

    pairs = []
    if size < 3:
        return pairs

    target = max(1, size // 10)
    rng = random.Random(seed + size + 777)
    candidates = list(range(1, size))
    rng.shuffle(candidates)
    used: set[int] = set()

    for old_index in candidates:
        if len(pairs) >= target:
            break
        new_index = old_index + 1
        if new_index >= size:
            continue
        if old_index in used or new_index in used:
            continue
        used.add(old_index)
        used.add(new_index)
        pairs.append(
            (
                old_index,
                new_index,
                f"Benchmark supersession for synthetic record {old_index}.",
            )
        )

    return pairs


def create_schema(db_path: Path | str) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(SCHEMA_SQL)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.commit()
    finally:
        connection.close()


def populate_database(
    db_path: Path | str,
    size: int,
    seed: int = 42,
) -> dict[str, Any]:
    """Create a temporary benchmark database using direct SQL inserts.

    This helper is for quickly generating a dataset file. The benchmark runner
    measures the real memory.create_memory() API separately.
    """

    path = Path(db_path)
    create_schema(path)
    records = generate_records(size, seed)
    pairs = generate_supersession_pairs(size, seed)

    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executemany(
            """
            INSERT INTO memories (
                agent, project, type, title, content, tags, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    item["agent"],
                    item["project"],
                    item["memory_type"],
                    item["title"],
                    item["content"],
                    item["tags"],
                    item["source"],
                )
                for item in records
            ],
        )
        ids = [row[0] for row in connection.execute(
            "SELECT id FROM memories ORDER BY id"
        )]
        connection.executemany(
            """
            INSERT INTO supersessions (
                old_memory_id, new_memory_id, reason
            ) VALUES (?, ?, ?)
            """,
            [
                (ids[old_index], ids[new_index], reason)
                for old_index, new_index, reason in pairs
            ],
        )
        connection.commit()
    finally:
        connection.close()

    return {
        "database": str(path),
        "size": size,
        "seed": seed + size,
        "supersessions": len(pairs),
        "active": size - len(pairs),
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Generate a deterministic temporary synthetic benchmark DB."
    )
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--db", required=True)
    args = parser.parse_args()

    result = populate_database(args.db, args.size, args.seed)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
