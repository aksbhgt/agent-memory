
import sqlite3
import tempfile
import unittest

from pathlib import Path
from statistics import mean
from unittest.mock import patch

from agent_memory import database, memory, search


def precision_at_k(retrieved_ids, relevant_ids, k):
    if not isinstance(k, int) or isinstance(k, bool) or k < 1:
        raise ValueError("k must be a positive integer")

    return len(set(retrieved_ids[:k]) & relevant_ids) / k


def recall_at_k(retrieved_ids, relevant_ids, k):
    if not relevant_ids:
        return 0.0

    return len(set(retrieved_ids[:k]) & relevant_ids) / len(relevant_ids)

def precision_at_1(retrieved_ids, relevant_ids):
    return precision_at_k(retrieved_ids, relevant_ids, 1)


def ndcg_at_k(retrieved_ids, relevant_ids, k):
    if not isinstance(k, int) or isinstance(k, bool) or k < 1:
        raise ValueError("k must be a positive integer")

    if not relevant_ids:
        return 0.0

    import math

    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, memory_id in enumerate(retrieved_ids[:k], start=1)
        if memory_id in relevant_ids
    )

    ideal_relevant = min(len(relevant_ids), k)

    idcg = sum(
        1.0 / math.log2(rank + 1)
        for rank in range(1, ideal_relevant + 1)
    )

    return dcg / idcg if idcg else 0.0
def mean_reciprocal_rank(retrieved_ids, relevant_ids):
    for rank, memory_id in enumerate(retrieved_ids, start=1):
        if memory_id in relevant_ids:
            return 1.0 / rank

    return 0.0


class RetrievalEvaluationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "evaluation.db"

        # Copy the existing schema into an isolated database.
        with sqlite3.connect(database.DEFAULT_DB_PATH) as source:
            with sqlite3.connect(self.test_db) as destination:
                source.backup(destination)

        # Clear copied records. The real database remains untouched.
        with sqlite3.connect(self.test_db) as connection:
            connection.execute("DELETE FROM supersessions")
            connection.execute("DELETE FROM memories")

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

        self.cases = {}
        self.superseded_ids = set()

        self.seed_dataset()

    def tearDown(self):
        self.search_patcher.stop()
        self.memory_patcher.stop()
        self.temp_dir.cleanup()

    def add_record(self, query, title, content, relevant):
        memory_id = memory.create_memory(
            agent="evaluation-agent",
            project="retrieval-evaluation",
            memory_type="fact",
            title=title,
            content=content,
            tags="retrieval benchmark",
        )

        if relevant:
            self.cases[query]["relevant_ids"].add(memory_id)

        return memory_id

    def search_with_weights(self, query, weights, limit=5):
        with search.get_connection() as connection:
            rows = connection.execute(
                """
                SELECT
                    m.id,
                    bm25(memories_fts, ?, ?, ?) AS relevance
                FROM memories_fts
                JOIN active_memories m
                    ON m.id = memories_fts.rowid
                WHERE memories_fts MATCH ?
                    AND m.project = ?
                ORDER BY relevance ASC
                LIMIT ?
                """,
                (
                    weights[0],
                    weights[1],
                    weights[2],
                    query,
                    "retrieval-evaluation",
                    limit,
                ),
            ).fetchall()

        return [row["id"] for row in rows]

    def seed_dataset(self):

        # 1. PostgreSQL connection pooling
        query = "postgresql connection pooling"
        self.cases[query] = {"relevant_ids": set()}

        self.add_record(
            query,
            "PostgreSQL connection pooling configuration",
            "Configure PgBouncer to reuse database sessions efficiently.",
            True,
        )
        self.add_record(
            query,
            "PostgreSQL connection pooling optimization",
            "Reuse database connections to reduce setup overhead.",
            True,
        )
        self.add_record(
            query,
            "PostgreSQL connection pooling troubleshooting",
            "Investigate network latency and server timeout settings.",
            False,
        )
        self.add_record(
            query,
            "PostgreSQL connection pooling security",
            "Review credentials, access permissions and database security.",
            False,
        )
        self.add_record(
            query,
            "PostgreSQL connection pooling documentation",
            "Document database connection pooling terminology and concepts.",
            False,
        )

        # 2. Python virtual environments
        query = "python virtual environment"
        self.cases[query] = {"relevant_ids": set()}

        self.add_record(
            query,
            "Python virtual environment setup",
            "Create isolated dependencies using python venv.",
            True,
        )
        self.add_record(
            query,
            "Python virtual environment dependency management",
            "Activate and manage packages inside isolated environments.",
            True,
        )
        self.add_record(
            query,
            "Python virtual environment troubleshooting",
            "Investigate shell activation and terminal configuration.",
            False,
        )
        self.add_record(
            query,
            "Python virtual environment deployment",
            "Document application deployment and hosting procedures.",
            False,
        )
        self.add_record(
            query,
            "Python virtual environment documentation",
            "Write general Python language documentation and tutorials.",
            False,
        )

        # 3. MCP server integration
        query = "MCP server integration"
        self.cases[query] = {"relevant_ids": set()}

        self.add_record(
            query,
            "MCP server integration configuration",
            "Register an MCP server with an AI client using stdio.",
            True,
        )
        self.add_record(
            query,
            "MCP server integration testing",
            "Verify tool discovery and successful MCP client requests.",
            True,
        )
        self.add_record(
            query,
            "MCP server integration documentation",
            "Write general project documentation and installation notes.",
            False,
        )
        self.add_record(
            query,
            "MCP server integration monitoring",
            "Inspect application resource usage and process health.",
            False,
        )
        self.add_record(
            query,
            "MCP server integration deployment",
            "Document deployment environments and release procedures.",
            False,
        )

        # 4. SQLite transaction handling
        query = "SQLite transaction handling"
        self.cases[query] = {"relevant_ids": set()}

        self.add_record(
            query,
            "SQLite transaction handling with rollback",
            "Use transactions to preserve consistency after failed writes.",
            True,
        )
        self.add_record(
            query,
            "SQLite transaction handling and commit",
            "Commit successful database operations atomically.",
            True,
        )
        self.add_record(
            query,
            "SQLite transaction handling performance",
            "Measure query execution time and database throughput.",
            False,
        )
        self.add_record(
            query,
            "SQLite transaction handling backups",
            "Create and verify database backup files.",
            False,
        )
        self.add_record(
            query,
            "SQLite transaction handling documentation",
            "Document SQLite database features and configuration options.",
            False,
        )

        # 5. Memory supersession history
        query = "memory supersession history"
        self.cases[query] = {"relevant_ids": set()}

        old_id = self.add_record(
            query,
            "Memory supersession history original",
            "Old memory record containing outdated project decisions.",
            False,
        )

        new_id = self.add_record(
            query,
            "Memory supersession history replacement",
            "Preserve memory history while retrieving current decisions.",
            True,
        )

        self.add_record(
            query,
            "Memory supersession history preservation",
            "Keep historical records and maintain supersession relationships.",
            True,
        )

        self.add_record(
            query,
            "Memory supersession history reporting",
            "Generate reports describing historical memory changes.",
            False,
        )

        self.add_record(
            query,
            "Memory supersession history audit",
            "Review old records and their replacement relationships.",
            False,
        )

        # An additional active record ensures five searchable results.
        self.add_record(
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

        self.superseded_ids.add(old_id)

    def test_bm25_weight_experiments(self):
        configurations = {
            "baseline_5_1_2": (5.0, 1.0, 2.0),
            "title_heavy_8_1_2": (8.0, 1.0, 2.0),
            "balanced_3_2_2": (3.0, 2.0, 2.0),
            "content_heavy_3_4_2": (3.0, 4.0, 2.0),
            "tags_heavy_3_1_5": (3.0, 1.0, 5.0),
        }

        print("\n========== BM25 WEIGHT EXPERIMENTS ==========")

        for name, weights in configurations.items():
            precision_scores = []
            recall_scores = []
            mrr_scores = []

            for query, case in self.cases.items():
                retrieved_ids = self.search_with_weights(
                    query, weights, limit=5
                )
                relevant_ids = case["relevant_ids"]

                precision_scores.append(
                    precision_at_k(retrieved_ids, relevant_ids, 5)
                )
                recall_scores.append(
                    recall_at_k(retrieved_ids, relevant_ids, 5)
                )
                mrr_scores.append(
                    mean_reciprocal_rank(retrieved_ids, relevant_ids)
                )

                self.assertEqual(len(retrieved_ids), 5)
                self.assertTrue(
                    self.superseded_ids.isdisjoint(retrieved_ids)
                )

            print(f"\nConfiguration: {name}")
            print(f"Weights (title, content, tags): {weights}")
            print(f"Precision@5: {mean(precision_scores):.3f}")
            print(f"Recall@5: {mean(recall_scores):.3f}")
            print(f"MRR: {mean(mrr_scores):.3f}")

            self.assertEqual(mean(recall_scores), 1.0)

    def test_metric_calculations(self):
        retrieved = [10, 20, 30, 40, 50]
        relevant = {20, 40}

        self.assertAlmostEqual(
            precision_at_k(retrieved, relevant, 5), 0.4
        )
        self.assertAlmostEqual(
            recall_at_k(retrieved, relevant, 5), 1.0
        )
        self.assertAlmostEqual(
            mean_reciprocal_rank(retrieved, relevant), 0.5
        )
        self.assertAlmostEqual(
            precision_at_1(retrieved, relevant), 0.0
        )

        self.assertAlmostEqual(
            ndcg_at_k(retrieved, relevant, 5),
            0.6509209298,
            places=6,
        )

    def test_new_metrics_edge_cases(self):
        self.assertEqual(precision_at_1([], {10}), 0.0)
        self.assertEqual(precision_at_1([10], set()), 0.0)

        self.assertEqual(ndcg_at_k([], {10}, 5), 0.0)
        self.assertEqual(ndcg_at_k([10, 20], set(), 5), 0.0)
        self.assertEqual(ndcg_at_k([10, 20], {10, 20}, 2), 1.0)

        for invalid_k in (0, -1, True, 1.5):
            with self.subTest(k=invalid_k):
                with self.assertRaises(ValueError):
                    ndcg_at_k([10], {10}, invalid_k)


    def test_multi_query_retrieval_baseline(self):
        precision_scores = []
        recall_scores = []
        mrr_scores = []
        precision_at_1_scores = []
        ndcg_scores = []

        print("\n========== MULTI-QUERY RETRIEVAL BASELINE ==========")

        for query, case in self.cases.items():
            results = search.search_memories(
                query,
                limit=5,
                project="retrieval-evaluation",
            )
            retrieved_ids = [item["id"] for item in results]
            relevant_ids = case["relevant_ids"]

            precision = precision_at_k(retrieved_ids, relevant_ids, 5)
            recall = recall_at_k(retrieved_ids, relevant_ids, 5)
            mrr = mean_reciprocal_rank(retrieved_ids, relevant_ids)
            p_at_1 = precision_at_1(retrieved_ids, relevant_ids)
            ndcg = ndcg_at_k(retrieved_ids, relevant_ids, 5)

            precision_scores.append(precision)
            recall_scores.append(recall)
            mrr_scores.append(mrr)
            precision_at_1_scores.append(p_at_1)
            ndcg_scores.append(ndcg)

            print(f"\nQuery: {query}")
            print(f"Retrieved IDs: {retrieved_ids}")
            print(f"Relevant IDs: {sorted(relevant_ids)}")
            print(f"Precision@1: {p_at_1:.3f}")
            print(f"Precision@5: {precision:.3f}")
            print(f"Recall@5: {recall:.3f}")
            print(f"MRR: {mrr:.3f}")
            print(f"NDCG@5: {ndcg:.3f}")

            self.assertEqual(len(results), 5)
            self.assertEqual(recall, 1.0)

            for metric in (precision, recall, mrr, p_at_1, ndcg):
                self.assertGreaterEqual(metric, 0.0)
                self.assertLessEqual(metric, 1.0)

            self.assertTrue(
                self.superseded_ids.isdisjoint(retrieved_ids)
            )

        print("\n========== MACRO AVERAGES ==========")
        print(f"Queries evaluated: {len(self.cases)}")
        print(f"Precision@1: {mean(precision_at_1_scores):.3f}")
        print(f"Precision@5: {mean(precision_scores):.3f}")
        print(f"Recall@5: {mean(recall_scores):.3f}")
        print(f"MRR: {mean(mrr_scores):.3f}")
        print(f"NDCG@5: {mean(ndcg_scores):.3f}")

        self.assertEqual(len(self.cases), 5)



if __name__ == "__main__":
    unittest.main()
