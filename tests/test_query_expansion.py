"""Isolated tests for the experimental FTS5 query-expansion layer."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from agent_memory import database, memory, query_expansion, search
from tests.test_retrieval_diagnostics import SCHEMA_SQL
from tests.test_retrieval_evaluation import (
    mean_reciprocal_rank,
    ndcg_at_k,
    precision_at_1,
    precision_at_k,
    recall_at_k,
)


class QueryExpansionExperimentTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "expansion.db"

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

    def tearDown(self):
        self.search_patcher.stop()
        self.memory_patcher.stop()
        self.temp_dir.cleanup()

    def add_memory(self, title, content, project="expansion-tests"):
        return memory.create_memory(
            agent="expansion-agent",
            project=project,
            memory_type="fact",
            title=title,
            content=content,
            tags="expansion experiment",
        )

    def test_tokenization_and_sanitized_expansion(self):
        self.assertEqual(
            query_expansion.tokenize_query("PostgreSQL connection pooling"),
            ["PostgreSQL", "connection", "pooling"],
        )
        self.assertEqual(
            query_expansion.expand_query("PostgreSQL connection pooling"),
            '"PostgreSQL"* AND "connection"* AND "pooling"*',
        )
        self.assertEqual(
            query_expansion.expand_query("MCP, server-integration (stdio)!"),
            '"MCP"* AND "server"* AND "integration"* AND "stdio"*',
        )
        # FTS5 syntax characters are stripped, so they cannot inject operators.
        self.assertEqual(
            query_expansion.expand_query('"unterminated OR title:x -bad*'),
            '"unterminated"* AND "OR"* AND "title"* AND "x"* AND "bad"*',
        )
        self.assertEqual(
            query_expansion.expand_query("NEAR("),
            '"NEAR"*',
        )

    def test_empty_and_unsearchable_queries_are_rejected(self):
        for query in (
            "",
            "   ",
            None,
            123,
            True,
            "---",
            "()[]{}",
            "...",
            '"',
            "*",
        ):
            with self.subTest(query=query):
                with self.assertRaises(ValueError):
                    query_expansion.expand_query(query)

    def test_prefix_queries_match_singular_and_plural(self):
        pairs = [
            ("connection", "connections"),
            ("transaction", "transactions"),
            ("session", "sessions"),
            ("configuration", "configurations"),
        ]

        singular_ids = {}
        plural_ids = {}

        for singular, plural in pairs:
            singular_ids[singular] = self.add_memory(
                f"{singular} handling note",
                f"Singular token {singular} in content.",
            )
            plural_ids[singular] = self.add_memory(
                f"{plural} handling note",
                f"Plural token {plural} in content.",
            )

        for singular, plural in pairs:
            with self.subTest(prefix=singular):
                baseline_results = search.search_memories(
                    singular,
                    limit=10,
                    project="expansion-tests",
                )
                expanded_results = query_expansion.search_memories_expanded(
                    singular,
                    limit=10,
                    project="expansion-tests",
                )

                baseline_ids = {item["id"] for item in baseline_results}
                expanded_ids = {item["id"] for item in expanded_results}

                self.assertIn(singular_ids[singular], baseline_ids)
                self.assertNotIn(plural_ids[singular], baseline_ids)

                self.assertIn(singular_ids[singular], expanded_ids)
                self.assertIn(plural_ids[singular], expanded_ids)

    def test_multiple_terms_preserve_implicit_and(self):
        both_id = self.add_memory(
            "Connection pooling",
            "Both connection and pooling appear here.",
        )
        connection_id = self.add_memory(
            "Connection only",
            "Only connection appears here.",
        )
        pooling_id = self.add_memory(
            "Pooling only",
            "Only pooling appears here.",
        )

        results = query_expansion.search_memories_expanded(
            "connection pooling",
            limit=10,
            project="expansion-tests",
        )
        self.assertEqual([item["id"] for item in results], [both_id])

        punctuated = query_expansion.search_memories_expanded(
            "connection-pooling",
            limit=10,
            project="expansion-tests",
        )
        self.assertEqual([item["id"] for item in punctuated], [both_id])

        only_connection = query_expansion.search_memories_expanded(
            "connection transaction",
            limit=10,
            project="expansion-tests",
        )
        self.assertEqual(only_connection, [])

        self.assertNotIn(
            connection_id,
            [item["id"] for item in results],
        )
        self.assertNotIn(
            pooling_id,
            [item["id"] for item in results],
        )

    def test_malformed_input_is_safely_handled(self):
        note_id = self.add_memory(
            "Malformed syntax safety",
            "A note containing the literal word NEAR.",
        )

        for query in ("NEAR(", '"unterminated', "foo OR", "-title:x"):
            with self.subTest(query=query):
                results = query_expansion.search_memories_expanded(
                    query,
                    limit=10,
                    project="expansion-tests",
                )
                self.assertIsInstance(results, list)

        results = query_expansion.search_memories_expanded(
            "NEAR(",
            limit=10,
            project="expansion-tests",
        )
        self.assertEqual([item["id"] for item in results], [note_id])

    def test_operators_are_treated_as_literal_terms(self):
        self.add_memory(
            "alpha beta",
            "Both alpha and beta appear without the operator word.",
        )

        results = query_expansion.search_memories_expanded(
            "alpha OR beta",
            limit=10,
            project="expansion-tests",
        )

        self.assertEqual(results, [])

    def test_limits_and_filters_are_forwarded(self):
        alpha_id = self.add_memory(
            "alpha configuration",
            "Project filter target.",
            project="filter-project",
        )
        self.add_memory(
            "alpha configuration",
            "Other project.",
            project="other-project",
        )

        results = query_expansion.search_memories_expanded(
            "configuration",
            limit=10,
            project="filter-project",
        )
        self.assertEqual([item["id"] for item in results], [alpha_id])

        for invalid_limit in (0, -1, True, 1.5):
            with self.subTest(limit=invalid_limit):
                with self.assertRaises(ValueError):
                    query_expansion.search_memories_expanded(
                        "configuration",
                        limit=invalid_limit,
                    )

    def seed_evaluation_dataset(self):
        cases = {}

        def add_case_record(query, title, content, relevant):
            memory_id = self.add_memory(
                title,
                content,
                project="retrieval-evaluation",
            )
            if relevant:
                cases[query]["relevant_ids"].add(memory_id)
            return memory_id

        # 1. PostgreSQL connection pooling
        query = "postgresql connection pooling"
        cases[query] = {"relevant_ids": set()}
        add_case_record(
            query,
            "PostgreSQL connection pooling configuration",
            "Configure PgBouncer to reuse database sessions efficiently.",
            True,
        )
        add_case_record(
            query,
            "PostgreSQL connection pooling optimization",
            "Reuse database connections to reduce setup overhead.",
            True,
        )
        add_case_record(
            query,
            "PostgreSQL connection pooling troubleshooting",
            "Investigate network latency and server timeout settings.",
            False,
        )
        add_case_record(
            query,
            "PostgreSQL connection pooling security",
            "Review credentials, access permissions and database security.",
            False,
        )
        add_case_record(
            query,
            "PostgreSQL connection pooling documentation",
            "Document database connection pooling terminology and concepts.",
            False,
        )

        # 2. Python virtual environments
        query = "python virtual environment"
        cases[query] = {"relevant_ids": set()}
        add_case_record(
            query,
            "Python virtual environment setup",
            "Create isolated dependencies using python venv.",
            True,
        )
        add_case_record(
            query,
            "Python virtual environment dependency management",
            "Activate and manage packages inside isolated environments.",
            True,
        )
        add_case_record(
            query,
            "Python virtual environment troubleshooting",
            "Investigate shell activation and terminal configuration.",
            False,
        )
        add_case_record(
            query,
            "Python virtual environment deployment",
            "Document application deployment and hosting procedures.",
            False,
        )
        add_case_record(
            query,
            "Python virtual environment documentation",
            "Write general Python language documentation and tutorials.",
            False,
        )

        # 3. MCP server integration
        query = "MCP server integration"
        cases[query] = {"relevant_ids": set()}
        add_case_record(
            query,
            "MCP server integration configuration",
            "Register an MCP server with an AI client using stdio.",
            True,
        )
        add_case_record(
            query,
            "MCP server integration testing",
            "Verify tool discovery and successful MCP client requests.",
            True,
        )
        add_case_record(
            query,
            "MCP server integration documentation",
            "Write general project documentation and installation notes.",
            False,
        )
        add_case_record(
            query,
            "MCP server integration monitoring",
            "Inspect application resource usage and process health.",
            False,
        )
        add_case_record(
            query,
            "MCP server integration deployment",
            "Document deployment environments and release procedures.",
            False,
        )

        # 4. SQLite transaction handling
        query = "SQLite transaction handling"
        cases[query] = {"relevant_ids": set()}
        add_case_record(
            query,
            "SQLite transaction handling with rollback",
            "Use transactions to preserve consistency after failed writes.",
            True,
        )
        add_case_record(
            query,
            "SQLite transaction handling and commit",
            "Commit successful database operations atomically.",
            True,
        )
        add_case_record(
            query,
            "SQLite transaction handling performance",
            "Measure query execution time and database throughput.",
            False,
        )
        add_case_record(
            query,
            "SQLite transaction handling backups",
            "Create and verify database backup files.",
            False,
        )
        add_case_record(
            query,
            "SQLite transaction handling documentation",
            "Document SQLite database features and configuration options.",
            False,
        )

        # 5. Memory supersession history
        query = "memory supersession history"
        cases[query] = {"relevant_ids": set()}
        old_id = add_case_record(
            query,
            "Memory supersession history original",
            "Old memory record containing outdated project decisions.",
            False,
        )
        new_id = add_case_record(
            query,
            "Memory supersession history replacement",
            "Preserve memory history while retrieving current decisions.",
            True,
        )
        add_case_record(
            query,
            "Memory supersession history preservation",
            "Keep historical records and maintain supersession relationships.",
            True,
        )
        add_case_record(
            query,
            "Memory supersession history reporting",
            "Generate reports describing historical memory changes.",
            False,
        )
        add_case_record(
            query,
            "Memory supersession history audit",
            "Review old records and their replacement relationships.",
            False,
        )
        add_case_record(
            query,
            "Memory supersession history documentation",
            "Document memory history terminology and system concepts.",
            False,
        )

        memory.supersede_memory(
            old_id,
            new_id,
            "Evaluation of outdated memory exclusion.",
        )

        return cases

    def evaluate(self, search_function, cases):
        metrics = {
            "Precision@1": [],
            "Precision@5": [],
            "Recall@5": [],
            "MRR": [],
            "NDCG@5": [],
        }
        rankings = {}

        for query, case in cases.items():
            results = search_function(
                query,
                limit=5,
                project="retrieval-evaluation",
            )
            retrieved_ids = [item["id"] for item in results]
            relevant_ids = case["relevant_ids"]
            rankings[query] = retrieved_ids

            metrics["Precision@1"].append(
                precision_at_1(retrieved_ids, relevant_ids)
            )
            metrics["Precision@5"].append(
                precision_at_k(retrieved_ids, relevant_ids, 5)
            )
            metrics["Recall@5"].append(
                recall_at_k(retrieved_ids, relevant_ids, 5)
            )
            metrics["MRR"].append(
                mean_reciprocal_rank(retrieved_ids, relevant_ids)
            )
            metrics["NDCG@5"].append(
                ndcg_at_k(retrieved_ids, relevant_ids, 5)
            )

        return {
            name: mean(values)
            for name, values in metrics.items()
        }, rankings

    def test_expanded_retrieval_metrics_against_baseline(self):
        cases = self.seed_evaluation_dataset()

        baseline_metrics, baseline_rankings = self.evaluate(
            search.search_memories,
            cases,
        )
        expanded_metrics, expanded_rankings = self.evaluate(
            query_expansion.search_memories_expanded,
            cases,
        )

        print("\n=== Query expansion experiment ===")
        print("Baseline rankings:", baseline_rankings)
        print("Expanded rankings:", expanded_rankings)
        print("Baseline metrics:", baseline_metrics)
        print("Expanded metrics:", expanded_metrics)

        self.assertAlmostEqual(baseline_metrics["Precision@1"], 0.600)
        self.assertAlmostEqual(baseline_metrics["Precision@5"], 0.400)
        self.assertAlmostEqual(baseline_metrics["Recall@5"], 1.000)
        self.assertAlmostEqual(baseline_metrics["MRR"], 0.800)
        self.assertAlmostEqual(baseline_metrics["NDCG@5"], 0.779, places=3)

        self.assertAlmostEqual(expanded_metrics["Precision@1"], 0.600)
        self.assertAlmostEqual(expanded_metrics["Precision@5"], 0.400)
        self.assertAlmostEqual(expanded_metrics["Recall@5"], 1.000)
        self.assertAlmostEqual(expanded_metrics["MRR"], 0.800)
        self.assertAlmostEqual(expanded_metrics["NDCG@5"], 0.779, places=3)

        for metric_name in baseline_metrics:
            self.assertGreaterEqual(
                expanded_metrics[metric_name] + 1e-12,
                baseline_metrics[metric_name],
                f"Regression in {metric_name}",
            )


if __name__ == "__main__":
    unittest.main()
