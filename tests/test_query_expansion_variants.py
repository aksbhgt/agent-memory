"""Day 5 final comparison: prefix vs variants vs token normalization.

All tests use isolated temporary SQLite databases. The original and expanded
benchmark definitions are imported unchanged from their existing test files.
"""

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
from tests.test_retrieval_evaluation_expanded import (
    NEW_TOPICS,
    ORIGINAL_CASES,
)


class QueryExpansionComparisonTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "comparison.db"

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

        self.original_cases = {}
        self.new_cases = {}
        self.seed_benchmarks()

    def tearDown(self):
        self.search_patcher.stop()
        self.memory_patcher.stop()
        self.temp_dir.cleanup()

    def create(self, project, title, content, tags="retrieval benchmark"):
        return memory.create_memory(
            agent="comparison-agent",
            project=project,
            memory_type="fact",
            title=title,
            content=content,
            tags=tags,
        )

    def seed_benchmarks(self):
        supersede_pair = None

        for query, records in ORIGINAL_CASES.items():
            self.original_cases[query] = {"relevant_ids": set()}
            for title, content, relevant in records:
                memory_id = self.create(
                    "retrieval-evaluation",
                    title,
                    content,
                    tags="retrieval benchmark",
                )
                if relevant:
                    self.original_cases[query]["relevant_ids"].add(memory_id)
                if title == "Memory supersession history original":
                    supersede_pair = [memory_id, None]
                elif title == "Memory supersession history replacement":
                    supersede_pair[1] = memory_id

        memory.supersede_memory(
            supersede_pair[0],
            supersede_pair[1],
            "Evaluation of outdated memory exclusion.",
        )

        for topic in NEW_TOPICS.values():
            seeded = []
            for record in topic["records"]:
                memory_id = self.create(
                    "expanded-evaluation",
                    record["title"],
                    record["content"],
                    tags=record["tags"],
                )
                seeded.append((memory_id, record))

            for query in topic["queries"]:
                self.new_cases[query] = {
                    "relevant_ids": {
                        memory_id
                        for memory_id, record in seeded
                        if record["relevant"]
                    },
                }

    def evaluate(self, search_function, cases, project):
        metric_values = {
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
                project=project,
            )
            ids = [item["id"] for item in results]
            relevant = case["relevant_ids"]
            rankings[query] = ids

            metric_values["Precision@1"].append(precision_at_1(ids, relevant))
            metric_values["Precision@5"].append(
                precision_at_k(ids, relevant, 5)
            )
            metric_values["Recall@5"].append(
                recall_at_k(ids, relevant, 5)
            )
            metric_values["MRR"].append(
                mean_reciprocal_rank(ids, relevant)
            )
            metric_values["NDCG@5"].append(
                ndcg_at_k(ids, relevant, 5)
            )

        return (
            {name: mean(values) for name, values in metric_values.items()},
            rankings,
        )

    def approaches(self):
        return {
            "baseline": search.search_memories,
            "prefix": query_expansion.search_memories_expanded,
            "variants": query_expansion.search_memories_variants,
            "normalization": query_expansion.search_memories_normalized,
        }

    def test_compare_all_approaches_on_new_and_combined_benchmarks(self):
        new_results = {}
        combined_results = {}

        print("\n========== DAY 5 FINAL APPROACH COMPARISON ==========")
        for name, function in self.approaches().items():
            new_metrics, new_rankings = self.evaluate(
                function,
                self.new_cases,
                "expanded-evaluation",
            )
            original_metrics, _ = self.evaluate(
                function,
                self.original_cases,
                "retrieval-evaluation",
            )
            new_results[name] = (new_metrics, new_rankings)

            n_original = len(self.original_cases)
            n_new = len(self.new_cases)
            total = n_original + n_new
            combined_metrics = {
                metric: (
                    original_metrics[metric] * n_original
                    + new_metrics[metric] * n_new
                ) / total
                for metric in new_metrics
            }
            combined_results[name] = combined_metrics

            print(f"\nApproach: {name}")
            print("  New realistic benchmark (7 queries):")
            for metric, value in new_metrics.items():
                print(f"    {metric}: {value:.3f}")
            print("  Combined benchmark (12 queries):")
            for metric, value in combined_metrics.items():
                print(f"    {metric}: {value:.3f}")

        # Baseline and prefix must retain the previously reported metrics.
        self.assertAlmostEqual(
            combined_results["baseline"]["Precision@1"], 0.417, places=3
        )
        self.assertAlmostEqual(
            combined_results["baseline"]["Precision@5"], 0.400, places=3
        )
        self.assertAlmostEqual(
            combined_results["baseline"]["Recall@5"], 0.806, places=3
        )
        self.assertAlmostEqual(
            combined_results["baseline"]["MRR"], 0.694, places=3
        )
        self.assertAlmostEqual(
            combined_results["baseline"]["NDCG@5"], 0.653, places=3
        )
        self.assertAlmostEqual(
            combined_results["prefix"]["Recall@5"], 0.944, places=3
        )

        # Prefix and conservative variants improve or preserve every metric.
        for name in ("prefix", "variants"):
            for metric in combined_results[name]:
                self.assertGreaterEqual(
                    combined_results[name][metric] + 1e-12,
                    combined_results["baseline"][metric],
                    f"{name} regressed {metric}",
                )

        # Porter normalization recovers plural forms but shows an MRR
        # regression on the hard-negative dataset (transaction -> transactional).
        self.assertGreater(
            combined_results["normalization"]["Recall@5"],
            combined_results["baseline"]["Recall@5"],
        )
        self.assertLess(
            combined_results["normalization"]["MRR"],
            combined_results["baseline"]["MRR"],
        )


class MorphologyAndRegressionTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "morphology.db"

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

    def create(self, title, content, project="morphology", tags="notes"):
        return memory.create_memory(
            agent="morphology-agent",
            project=project,
            memory_type="fact",
            title=title,
            content=content,
            tags=tags,
        )

    def ids(self, function, query, project="morphology"):
        return {
            item["id"]
            for item in function(query, limit=20, project=project)
        }

    def test_bidirectional_singular_plural_matching(self):
        pairs = [
            ("connection", "connections"),
            ("transaction", "transactions"),
            ("session", "sessions"),
            ("configuration", "configurations"),
        ]

        pair_ids = {}
        for singular, plural in pairs:
            singular_id = self.create(
                f"{singular} note",
                f"Uses {singular} in this record.",
            )
            plural_id = self.create(
                f"{plural} note",
                f"Uses {plural} in this record.",
            )
            pair_ids[(singular, plural)] = (singular_id, plural_id)

        for singular, plural in pairs:
            singular_id, plural_id = pair_ids[(singular, plural)]
            expected = {singular_id, plural_id}
            for query in (singular, plural):
                with self.subTest(singular=singular, plural=plural, query=query):
                    baseline_ids = self.ids(
                        search.search_memories, query
                    )
                    prefix_ids = self.ids(
                        query_expansion.search_memories_expanded, query
                    )
                    variant_ids = self.ids(
                        query_expansion.search_memories_variants, query
                    )
                    normalized_ids = self.ids(
                        query_expansion.search_memories_normalized, query
                    )

                    # Baseline matches only the exact form used in the query.
                    if query == singular:
                        self.assertIn(singular_id, baseline_ids)
                        self.assertNotIn(plural_id, baseline_ids)
                    else:
                        self.assertIn(plural_id, baseline_ids)
                        self.assertNotIn(singular_id, baseline_ids)

                    # Prefix handles singular -> plural, but not plural -> singular.
                    if query == singular:
                        self.assertTrue(expected.issubset(prefix_ids))
                    else:
                        self.assertIn(plural_id, prefix_ids)
                        self.assertNotIn(singular_id, prefix_ids)

                    # Variants and normalization are bidirectional.
                    self.assertTrue(expected.issubset(variant_ids))
                    self.assertTrue(expected.issubset(normalized_ids))

    def test_false_positives_on_hard_negatives_and_unrelated_terms(self):
        connection_id = self.create(
            "Connection settings",
            "Configure the connection timeout.",
        )
        connections_id = self.create(
            "Connections guide",
            "Manage pooled connections.",
        )
        connectionless_id = self.create(
            "Connectionless UDP notes",
            "Send datagrams without setup.",
        )
        transaction_id = self.create(
            "Transaction handling",
            "Commit a database transaction.",
        )
        transactional_id = self.create(
            "Transactional email retries",
            "Retry transactional messages to customers.",
        )
        session_id = self.create(
            "Session storage",
            "Store session identifiers securely.",
        )
        sessions_id = self.create(
            "Sessions overview",
            "Revoke sessions after logout.",
        )
        sessionization_id = self.create(
            "Sessionization analytics",
            "Group events into user profiles.",
        )

        connection_expected = {connection_id, connections_id}
        for function in (
            query_expansion.search_memories_expanded,
            query_expansion.search_memories_variants,
            query_expansion.search_memories_normalized,
        ):
            results = self.ids(function, "connection")
            self.assertTrue(connection_expected.issubset(results))

        # Prefix expansion over-matches longer unrelated words sharing a prefix.
        self.assertIn(
            connectionless_id,
            self.ids(query_expansion.search_memories_expanded, "connection"),
        )
        # Exact singular/plural variants avoid that unrelated extension.
        self.assertNotIn(
            connectionless_id,
            self.ids(query_expansion.search_memories_variants, "connection"),
        )
        # Porter normalization matches the unrelated 'sessionization' stem.
        self.assertIn(
            sessionization_id,
            self.ids(
                query_expansion.search_memories_normalized,
                "session",
            ),
        )
        # Porter normalization also matches 'transactional' for transaction.
        self.assertIn(
            transactional_id,
            self.ids(
                query_expansion.search_memories_normalized,
                "transaction",
            ),
        )
        self.assertIn(
            transaction_id,
            self.ids(
                query_expansion.search_memories_normalized,
                "transaction",
            ),
        )

    def test_punctuation_malformed_empty_and_implicit_and_semantics(self):
        both_id = self.create(
            "Connection transaction",
            "Both connection and transaction appear.",
        )
        connection_id = self.create(
            "Connection only",
            "Only connection appears.",
        )
        transaction_id = self.create(
            "Transaction only",
            "Only transaction appears.",
        )
        near_id = self.create(
            "Near literal",
            "Contains the literal token NEAR.",
        )

        for function in (
            query_expansion.search_memories_expanded,
            query_expansion.search_memories_variants,
            query_expansion.search_memories_normalized,
        ):
            with self.subTest(function=function.__name__):
                # Punctuation is treated as a separator.
                self.assertEqual(
                    self.ids(function, "connection-transaction!"),
                    {both_id},
                )

                # Implicit AND semantics: every term is required.
                self.assertEqual(
                    self.ids(function, "connection transaction"),
                    {both_id},
                )
                self.assertNotIn(
                    connection_id,
                    self.ids(function, "connection transaction"),
                )
                self.assertNotIn(
                    transaction_id,
                    self.ids(function, "connection transaction"),
                )

                # Malformed FTS syntax is sanitized as literal input.
                self.assertEqual(
                    self.ids(function, "NEAR("),
                    {near_id},
                )
                for malformed in ('"unterminated', "foo OR", "-title:x"):
                    result = function(
                        malformed,
                        limit=10,
                        project="morphology",
                    )
                    self.assertIsInstance(result, list)

                # Empty and punctuation-only queries are rejected.
                for empty in ("", "   ", "---", "()[]", "*", None):
                    with self.assertRaises(ValueError):
                        function(empty)

                # Filters are honored.
                other_project_id = self.create(
                    "Connection other project",
                    "Connection in another project.",
                    project="other-project",
                )
                filtered_ids = {
                    item["id"]
                    for item in function(
                        "connection",
                        limit=20,
                        project="morphology",
                    )
                }
                self.assertNotIn(other_project_id, filtered_ids)
                self.assertIn(both_id, filtered_ids)

                # Invalid limits are rejected.
                for invalid_limit in (0, -1, True, 1.5):
                    with self.assertRaises(ValueError):
                        function("connection", limit=invalid_limit)


if __name__ == "__main__":
    unittest.main()
