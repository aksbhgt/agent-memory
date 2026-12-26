"""
Focused diagnostics for retrieval ranking problems.

These tests do not change production retrieval behavior. They build an
isolated temporary SQLite database and document why lexical BM25 ranks
labelled-irrelevant memories above relevant ones in the evaluation dataset.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_memory import database, memory, search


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


class RetrievalDiagnosticsTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "diagnostics.db"

        with sqlite3.connect(self.test_db) as connection:
            connection.executescript(SCHEMA_SQL)

        self.memory_patcher = patch(
            "agent_memory.memory.get_connection",
            side_effect=lambda: database.get_connection(self.test_db),
        )
        self.search_patcher = patch(
            "agent_memory.search.get_connection",
            side_effect=lambda: database.get_connection(self.test_db),
        )
        self.memory_patcher.start()
        self.search_patcher.start()

        self.records = {}
        self.seed_dataset()

    def tearDown(self):
        self.search_patcher.stop()
        self.memory_patcher.stop()
        self.temp_dir.cleanup()

    def add_record(self, key, title, content):
        memory_id = memory.create_memory(
            agent="diagnostic-agent",
            project="retrieval-diagnostics",
            memory_type="fact",
            title=title,
            content=content,
            tags="retrieval benchmark",
        )
        self.records[key] = memory_id
        return memory_id

    def seed_dataset(self):
        self.add_record(
            "pg_configuration",
            "PostgreSQL connection pooling configuration",
            "Configure PgBouncer to reuse database sessions efficiently.",
        )
        self.add_record(
            "pg_optimization",
            "PostgreSQL connection pooling optimization",
            "Reuse database connections to reduce setup overhead.",
        )
        self.add_record(
            "pg_troubleshooting",
            "PostgreSQL connection pooling troubleshooting",
            "Investigate network latency and server timeout settings.",
        )
        self.add_record(
            "pg_security",
            "PostgreSQL connection pooling security",
            "Review credentials, access permissions and database security.",
        )
        self.add_record(
            "pg_documentation",
            "PostgreSQL connection pooling documentation",
            "Document database connection pooling terminology and concepts.",
        )

        self.add_record(
            "mcp_configuration",
            "MCP server integration configuration",
            "Register an MCP server with an AI client using stdio.",
        )
        self.add_record(
            "mcp_testing",
            "MCP server integration testing",
            "Verify tool discovery and successful MCP client requests.",
        )
        self.add_record(
            "mcp_documentation",
            "MCP server integration documentation",
            "Write general project documentation and installation notes.",
        )
        self.add_record(
            "mcp_monitoring",
            "MCP server integration monitoring",
            "Inspect application resource usage and process health.",
        )
        self.add_record(
            "mcp_deployment",
            "MCP server integration deployment",
            "Document deployment environments and release procedures.",
        )

        # Background entries reproduce the evaluation corpus size so query
        # terms have positive IDF, as they do in the full evaluation dataset.
        for index in range(15):
            memory.create_memory(
                agent="diagnostic-agent",
                project="retrieval-diagnostics",
                memory_type="fact",
                title=f"Background filler entry number {index}",
                content=(
                    f"Unrelated filler vocabulary item {index} "
                    "alpha beta gamma delta."
                ),
                tags="retrieval benchmark",
            )

    def column_scores(self, query, weights):
        with database.get_connection(self.test_db) as connection:
            rows = connection.execute(
                """
                SELECT m.id, bm25(memories_fts, ?, ?, ?) AS score
                FROM memories_fts
                JOIN active_memories m ON m.id = memories_fts.rowid
                WHERE memories_fts MATCH ?
                    AND m.project = ?
                ORDER BY score ASC
                """,
                (
                    weights[0],
                    weights[1],
                    weights[2],
                    query,
                    "retrieval-diagnostics",
                ),
            ).fetchall()
        return {row["id"]: row["score"] for row in rows}

    def test_postgresql_irrelevant_doc_wins_via_content_term_overlap(self):
        query = "postgresql connection pooling"
        title_only = self.column_scores(query, (1.0, 0.0, 0.0))
        content_only = self.column_scores(query, (0.0, 1.0, 0.0))

        results = search.search_memories(
            query,
            limit=5,
            project="retrieval-diagnostics",
        )

        print("\n=== PostgreSQL connection pooling diagnostic ===")
        print("Title-only BM25 (title, content, tags) = (1, 0, 0)")
        for key in (
            "pg_configuration",
            "pg_optimization",
            "pg_documentation",
            "pg_troubleshooting",
            "pg_security",
        ):
            memory_id = self.records[key]
            print(
                f"  {key}: id={memory_id} "
                f"title_score={title_only[memory_id]:.6f} "
                f"content_score={content_only[memory_id]:.6f}"
            )
        print("Actual ranking:", [(item["id"], item["title"]) for item in results])

        # All five titles contain all three query terms, are the same length,
        # and therefore receive the same title-only BM25 score.
        for key in (
            "pg_configuration",
            "pg_optimization",
            "pg_documentation",
            "pg_troubleshooting",
            "pg_security",
        ):
            self.assertAlmostEqual(
                title_only[self.records[key]],
                title_only[self.records["pg_configuration"]],
                places=6,
            )

        # Only the documentation record repeats "connection pooling" in its
        # content, so it gets an extra content-column score and ranks first.
        self.assertLess(
            content_only[self.records["pg_documentation"]],
            content_only[self.records["pg_configuration"]],
        )
        self.assertAlmostEqual(
            content_only[self.records["pg_configuration"]],
            0.0,
            places=6,
        )
        self.assertEqual(
            results[0]["id"],
            self.records["pg_documentation"],
        )

    def test_mcp_shorter_irrelevant_doc_wins_via_length_normalization(self):
        query = "MCP server integration"
        title_only = self.column_scores(query, (1.0, 0.0, 0.0))

        results = search.search_memories(
            query,
            limit=5,
            project="retrieval-diagnostics",
        )

        print("\n=== MCP server integration diagnostic ===")
        print("Title-only BM25 (title, content, tags) = (1, 0, 0)")
        for key in (
            "mcp_configuration",
            "mcp_testing",
            "mcp_documentation",
            "mcp_monitoring",
            "mcp_deployment",
        ):
            memory_id = self.records[key]
            with database.get_connection(self.test_db) as connection:
                row = connection.execute(
                    "SELECT title, content FROM memories WHERE id = ?",
                    (memory_id,),
                ).fetchone()
            print(
                f"  {key}: id={memory_id} "
                f"title_score={title_only[memory_id]:.6f} "
                f"tokens(title)={len(row['title'].split())} "
                f"tokens(content)={len(row['content'].split())}"
            )
        print("Actual ranking:", [(item["id"], item["title"]) for item in results])

        # Every candidate title contains every query term once. FTS5 BM25
        # length-normalizes using the whole row, so the shortest false-positive
        # content (deployment) gets the best title score.
        self.assertLess(
            title_only[self.records["mcp_deployment"]],
            title_only[self.records["mcp_configuration"]],
        )
        self.assertEqual(
            results[0]["id"],
            self.records["mcp_deployment"],
        )

    def test_tokenization_is_exact_without_stemming(self):
        singular_id = memory.create_memory(
            agent="diagnostic-agent",
            project="token-diagnostics",
            memory_type="fact",
            title="Database connection setting",
            content="Testing singular exact token matching.",
        )
        plural_id = memory.create_memory(
            agent="diagnostic-agent",
            project="token-diagnostics",
            memory_type="fact",
            title="Database connections setting",
            content="Testing plural exact token matching.",
        )

        with database.get_connection(self.test_db) as connection:
            schema_sql = connection.execute(
                "SELECT sql FROM sqlite_master WHERE name = 'memories_fts'"
            ).fetchone()[0]
            tokenizer = (
                "unicode61 remove_diacritics 2"
                if "tokenize='unicode61 remove_diacritics 2'" in schema_sql
                else schema_sql
            )

        singular_results = search.search_memories(
            "connection",
            limit=10,
            project="token-diagnostics",
        )
        plural_results = search.search_memories(
            "connections",
            limit=10,
            project="token-diagnostics",
        )

        print("\n=== Tokenization diagnostic ===")
        print("FTS5 tokenizer:", tokenizer)
        print("Search 'connection':", [item["id"] for item in singular_results])
        print("Search 'connections':", [item["id"] for item in plural_results])

        self.assertEqual(tokenizer, "unicode61 remove_diacritics 2")
        self.assertEqual(
            [item["id"] for item in singular_results],
            [singular_id],
        )
        self.assertEqual(
            [item["id"] for item in plural_results],
            [plural_id],
        )

        # Query terms are joined with implicit AND, so all terms must match.
        self.assertEqual(
            search.search_memories(
                "connection missingterm",
                limit=10,
                project="token-diagnostics",
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
