"""Expanded retrieval evaluation dataset with explicit relevance rationales.

The original five-query benchmark in test_retrieval_evaluation.py is left
untouched. This file adds realistic queries where relevance depends on content
or tags, singular/plural variants, and hard negatives with overlapping terms.
All data lives in an isolated temporary SQLite database.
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


# Each topic has one or more query variants and five labelled candidates.
# Every candidate documents why it is relevant or irrelevant to that topic.
NEW_TOPICS = {
    "database_connections": {
        "queries": ["database connections"],
        "records": [
            {
                "title": "PgBouncer setup",
                "content": "Pool database connections for PostgreSQL clients.",
                "tags": "postgres,pooling",
                "relevant": True,
                "why": "Relevant: directly describes pooling database connections.",
            },
            {
                "title": "Connection reuse policy",
                "content": "Keep database connection limits bounded per worker.",
                "tags": "database,connection",
                "relevant": True,
                "why": "Relevant: connection reuse policy, though singular 'connection' does not prefix-match plural 'connections'.",
            },
            {
                "title": "Application startup",
                "content": "Open database connections lazily and reuse them across requests.",
                "tags": "database,performance",
                "relevant": True,
                "why": "Relevant: describes database connection reuse in application startup.",
            },
            {
                "title": "Database network connections",
                "content": "Inspect inbound TCP database connections for firewall alerts.",
                "tags": "security,network",
                "relevant": False,
                "why": "Hard negative: repeats query terms but concerns firewall monitoring, not connection pooling.",
            },
            {
                "title": "Database migration checklist",
                "content": "Run schema migrations before deployment.",
                "tags": "database,deployment",
                "relevant": False,
                "why": "Hard negative: shares database terminology but has no connection concept.",
            },
        ],
    },
    "transaction_rollback": {
        "queries": ["transaction rollback", "transactions rollback"],
        "records": [
            {
                "title": "Write failure recovery",
                "content": "Perform a transaction rollback after failed writes.",
                "tags": "sqlite,transactions",
                "relevant": True,
                "why": "Relevant: explicit transaction rollback recovery guidance.",
            },
            {
                "title": "Atomic write failure",
                "content": "Rollback incomplete transactions to keep database consistent.",
                "tags": "sqlite,transactions",
                "relevant": True,
                "why": "Relevant: plural 'transactions' should be found by singular query prefix expansion.",
            },
            {
                "title": "SQLite transaction handling",
                "content": "Commit or rollback a transaction atomically.",
                "tags": "sqlite,transactions",
                "relevant": True,
                "why": "Relevant: atomic transaction commit/rollback behavior.",
            },
            {
                "title": "Deployment rollback transaction",
                "content": "Rollback each deployment transaction after a failed release.",
                "tags": "deployment,operations",
                "relevant": False,
                "why": "Hard negative: repeats query terms but refers to deployment releases, not database writes.",
            },
            {
                "title": "Billing transaction rollback",
                "content": "Rollback failed payment transactions in the billing service.",
                "tags": "billing",
                "relevant": False,
                "why": "Hard negative: repeats query terms but concerns payment billing, not database consistency.",
            },
        ],
    },
    "session_rotation": {
        "queries": ["session rotation"],
        "records": [
            {
                "title": "Auth middleware hardening",
                "content": "Rotate session identifiers after privilege changes.",
                "tags": "auth,sessions",
                "relevant": True,
                "why": "Relevant: rotates session identifiers after privilege changes.",
            },
            {
                "title": "Login security notes",
                "content": "Implement sessions rotation and revoke old cookies.",
                "tags": "auth,sessions",
                "relevant": True,
                "why": "Relevant: plural 'sessions' is a singular/plural variant of the query term.",
            },
            {
                "title": "Cookie lifecycle",
                "content": "Session token rotation prevents replay attacks.",
                "tags": "auth,security",
                "relevant": True,
                "why": "Relevant: session token rotation security guidance.",
            },
            {
                "title": "Session cache eviction",
                "content": "Rotate cache keys for session buckets.",
                "tags": "cache,sessions",
                "relevant": False,
                "why": "Hard negative: repeats session and rotation terms but is about cache eviction.",
            },
            {
                "title": "Media rotation schedule",
                "content": "Store session recordings for thirty days.",
                "tags": "media,archive",
                "relevant": False,
                "why": "Hard negative: shares rotation and session words but concerns media recordings.",
            },
        ],
    },
    "configuration_validation": {
        "queries": ["configuration schema validation"],
        "records": [
            {
                "title": "Startup checks",
                "content": "Validate configuration files against the JSON schema.",
                "tags": "config,validation",
                "relevant": True,
                "why": "Relevant: validates configuration files against a schema.",
            },
            {
                "title": "Settings loader",
                "content": "Reject invalid configurations against the settings schema before service boot.",
                "tags": "config,validation",
                "relevant": True,
                "why": "Relevant: plural 'configurations' should match singular query term via prefix expansion while schema and validation also match.",
            },
            {
                "title": "Config guard",
                "content": "Check configuration schema validation during startup.",
                "tags": "config,validation",
                "relevant": True,
                "why": "Relevant: explicit configuration schema validation check.",
            },
            {
                "title": "Documentation examples",
                "content": "Validate documentation examples for configuration schema formatting.",
                "tags": "docs,config",
                "relevant": False,
                "why": "Hard negative: repeats all query terms but is about documentation formatting examples.",
            },
            {
                "title": "Backup archive validation",
                "content": "Validate configuration schema backups before restore.",
                "tags": "backup,config",
                "relevant": False,
                "why": "Hard negative: repeats query terms but validates archived backups, not runtime configuration.",
            },
        ],
    },
    "testing_convention": {
        "queries": ["testing convention"],
        "records": [
            {
                "title": "Project guidelines",
                "content": "Write focused tests and keep fixtures isolated.",
                "tags": "testing,conventions,preference",
                "relevant": True,
                "why": "Relevant: testing convention is expressed through plural tag 'conventions'.",
            },
            {
                "title": "Tooling standards",
                "content": "Prefer pytest style testing conventions across repositories.",
                "tags": "standards,testing",
                "relevant": True,
                "why": "Relevant: describes testing conventions using plural form in content.",
            },
            {
                "title": "Contribution guide",
                "content": "Follow the testing convention used by all repositories.",
                "tags": "conventions,testing,standards",
                "relevant": True,
                "why": "Relevant: explicitly states the project testing convention.",
            },
            {
                "title": "Conference schedule",
                "content": "Book conference convention testing sessions.",
                "tags": "events,conference",
                "relevant": False,
                "why": "Hard negative: repeats convention and testing words but refers to event sessions.",
            },
            {
                "title": "Meetup planning",
                "content": "Review conference conventions and testing booth logistics.",
                "tags": "events",
                "relevant": False,
                "why": "Hard negative: event logistics with overlapping terminology, not software testing practice.",
            },
        ],
    },
    "backup_retention_policy": {
        "queries": ["backup retention policy"],
        "records": [
            {
                "title": "Disaster recovery notes",
                "content": "Keep daily backups for thirty days.",
                "tags": "backup,retention,policy",
                "relevant": True,
                "why": "Relevant: daily backup retention window, with policy terms in tags.",
            },
            {
                "title": "Storage lifecycle",
                "content": "Expire backup snapshots according to the retention policy.",
                "tags": "storage,lifecycle",
                "relevant": True,
                "why": "Relevant: backup snapshot expiration follows retention policy.",
            },
            {
                "title": "Database snapshot schedule",
                "content": "Retain backup snapshots based on the configured retention policy.",
                "tags": "backup,retention,policy",
                "relevant": True,
                "why": "Relevant: explicit backup snapshot retention policy.",
            },
            {
                "title": "HR policy archive",
                "content": "Archive old HR backup policy documents for retention audits.",
                "tags": "compliance,hr",
                "relevant": False,
                "why": "Hard negative: repeats query terms but concerns HR policy documents, not system backups.",
            },
            {
                "title": "Retention bonus review",
                "content": "Backup payroll records for retention bonus policy reviews.",
                "tags": "finance",
                "relevant": False,
                "why": "Hard negative: repeats query terms in a finance/payroll context.",
            },
        ],
    },
}


# Compact reproduction of the original five-query benchmark so the expanded
# dataset can also report combined metrics. The source benchmark file remains
# untouched for historical comparison.
ORIGINAL_CASES = {
    "postgresql connection pooling": [
        ("PostgreSQL connection pooling configuration", "Configure PgBouncer to reuse database sessions efficiently.", True),
        ("PostgreSQL connection pooling optimization", "Reuse database connections to reduce setup overhead.", True),
        ("PostgreSQL connection pooling troubleshooting", "Investigate network latency and server timeout settings.", False),
        ("PostgreSQL connection pooling security", "Review credentials, access permissions and database security.", False),
        ("PostgreSQL connection pooling documentation", "Document database connection pooling terminology and concepts.", False),
    ],
    "python virtual environment": [
        ("Python virtual environment setup", "Create isolated dependencies using python venv.", True),
        ("Python virtual environment dependency management", "Activate and manage packages inside isolated environments.", True),
        ("Python virtual environment troubleshooting", "Investigate shell activation and terminal configuration.", False),
        ("Python virtual environment deployment", "Document application deployment and hosting procedures.", False),
        ("Python virtual environment documentation", "Write general Python language documentation and tutorials.", False),
    ],
    "MCP server integration": [
        ("MCP server integration configuration", "Register an MCP server with an AI client using stdio.", True),
        ("MCP server integration testing", "Verify tool discovery and successful MCP client requests.", True),
        ("MCP server integration documentation", "Write general project documentation and installation notes.", False),
        ("MCP server integration monitoring", "Inspect application resource usage and process health.", False),
        ("MCP server integration deployment", "Document deployment environments and release procedures.", False),
    ],
    "SQLite transaction handling": [
        ("SQLite transaction handling with rollback", "Use transactions to preserve consistency after failed writes.", True),
        ("SQLite transaction handling and commit", "Commit successful database operations atomically.", True),
        ("SQLite transaction handling performance", "Measure query execution time and database throughput.", False),
        ("SQLite transaction handling backups", "Create and verify database backup files.", False),
        ("SQLite transaction handling documentation", "Document SQLite database features and configuration options.", False),
    ],
    "memory supersession history": [
        ("Memory supersession history original", "Old memory record containing outdated project decisions.", False),
        ("Memory supersession history replacement", "Preserve memory history while retrieving current decisions.", True),
        ("Memory supersession history preservation", "Keep historical records and maintain supersession relationships.", True),
        ("Memory supersession history reporting", "Generate reports describing historical memory changes.", False),
        ("Memory supersession history audit", "Review old records and their replacement relationships.", False),
        ("Memory supersession history documentation", "Document memory history terminology and system concepts.", False),
    ],
}


class ExpandedRetrievalEvaluationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "expanded_evaluation.db"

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
        self.rationales = {}
        self.seed_original_dataset()
        self.seed_new_dataset()

    def tearDown(self):
        self.search_patcher.stop()
        self.memory_patcher.stop()
        self.temp_dir.cleanup()

    def add_record(self, project, title, content, tags):
        return memory.create_memory(
            agent="expanded-evaluation-agent",
            project=project,
            memory_type="fact",
            title=title,
            content=content,
            tags=tags,
        )

    def seed_original_dataset(self):
        supersede_pair = None

        for query, records in ORIGINAL_CASES.items():
            self.original_cases[query] = {"relevant_ids": set()}
            for title, content, relevant in records:
                memory_id = memory.create_memory(
                    agent="expanded-evaluation-agent",
                    project="retrieval-evaluation",
                    memory_type="fact",
                    title=title,
                    content=content,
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

    def seed_new_dataset(self):
        for topic_key, topic in NEW_TOPICS.items():
            seeded_records = []
            for record in topic["records"]:
                self.assertIn("why", record)
                self.assertTrue(record["why"].strip())
                memory_id = self.add_record(
                    project="expanded-evaluation",
                    title=record["title"],
                    content=record["content"],
                    tags=record["tags"],
                )
                seeded_records.append((memory_id, record))

            for query in topic["queries"]:
                case = {
                    "relevant_ids": set(),
                    "candidates": {},
                    "topic": topic_key,
                }
                self.new_cases[query] = case

                for memory_id, record in seeded_records:
                    if record["relevant"]:
                        case["relevant_ids"].add(memory_id)
                    case["candidates"][memory_id] = {
                        "title": record["title"],
                        "relevant": record["relevant"],
                        "why": record["why"],
                    }
                    self.rationales[(query, memory_id)] = record["why"]

    def evaluate(self, search_function, cases, project):
        scores = {
            "Precision@1": [],
            "Precision@5": [],
            "Recall@5": [],
            "MRR": [],
            "NDCG@5": [],
        }
        per_query = {}

        for query, case in cases.items():
            results = search_function(
                query,
                limit=5,
                project=project,
            )
            retrieved_ids = [item["id"] for item in results]
            relevant_ids = case["relevant_ids"]

            query_scores = {
                "Precision@1": precision_at_1(retrieved_ids, relevant_ids),
                "Precision@5": precision_at_k(retrieved_ids, relevant_ids, 5),
                "Recall@5": recall_at_k(retrieved_ids, relevant_ids, 5),
                "MRR": mean_reciprocal_rank(retrieved_ids, relevant_ids),
                "NDCG@5": ndcg_at_k(retrieved_ids, relevant_ids, 5),
            }
            per_query[query] = {
                "retrieved_ids": retrieved_ids,
                "relevant_ids": sorted(relevant_ids),
                "scores": query_scores,
            }

            for name, value in query_scores.items():
                scores[name].append(value)

        macro = {name: mean(values) for name, values in scores.items()}
        return macro, per_query

    def print_report(self, label, baseline_macro, expanded_macro, baseline_per_query, expanded_per_query):
        print(f"\n========== {label} ==========")
        for query in baseline_per_query:
            baseline = baseline_per_query[query]
            expanded = expanded_per_query[query]
            print(f"\nQuery: {query}")
            print(f"  Relevant IDs: {baseline['relevant_ids']}")
            print(f"  Baseline IDs: {baseline['retrieved_ids']}")
            print(f"  Expanded IDs: {expanded['retrieved_ids']}")
            print(
                "  Baseline metrics: "
                + ", ".join(
                    f"{name}={value:.3f}"
                    for name, value in baseline["scores"].items()
                )
            )
            print(
                "  Expanded metrics: "
                + ", ".join(
                    f"{name}={value:.3f}"
                    for name, value in expanded["scores"].items()
                )
            )

        print(f"\n{label} macro averages:")
        for name in baseline_macro:
            print(
                f"  {name}: baseline={baseline_macro[name]:.3f} "
                f"expanded={expanded_macro[name]:.3f} "
                f"delta={expanded_macro[name] - baseline_macro[name]:+.3f}"
            )

    def test_relevance_rationales_are_explicit(self):
        for query, case in self.new_cases.items():
            self.assertTrue(case["relevant_ids"], f"No relevant records for {query}")
            self.assertEqual(len(case["candidates"]), 5)

            total_relevant = sum(
                1
                for item in case["candidates"].values()
                if item["relevant"]
            )
            total_irrelevant = sum(
                1
                for item in case["candidates"].values()
                if not item["relevant"]
            )
            self.assertEqual(total_relevant, len(case["relevant_ids"]))
            self.assertGreater(total_relevant, 0)
            self.assertGreater(total_irrelevant, 0)

            for memory_id, item in case["candidates"].items():
                why = self.rationales[(query, memory_id)]
                self.assertIn("Relevant:" if item["relevant"] else "Hard negative:", why)

    def test_original_benchmark_remains_unchanged(self):
        baseline_macro, _ = self.evaluate(
            search.search_memories,
            self.original_cases,
            "retrieval-evaluation",
        )
        expanded_macro, _ = self.evaluate(
            query_expansion.search_memories_expanded,
            self.original_cases,
            "retrieval-evaluation",
        )

        self.assertAlmostEqual(baseline_macro["Precision@1"], 0.600)
        self.assertAlmostEqual(baseline_macro["Precision@5"], 0.400)
        self.assertAlmostEqual(baseline_macro["Recall@5"], 1.000)
        self.assertAlmostEqual(baseline_macro["MRR"], 0.800)
        self.assertAlmostEqual(baseline_macro["NDCG@5"], 0.779, places=3)

        for name in baseline_macro:
            self.assertAlmostEqual(baseline_macro[name], expanded_macro[name], places=9)

    def test_new_realistic_dataset_compares_baseline_and_expansion(self):
        baseline_macro, baseline_per_query = self.evaluate(
            search.search_memories,
            self.new_cases,
            "expanded-evaluation",
        )
        expanded_macro, expanded_per_query = self.evaluate(
            query_expansion.search_memories_expanded,
            self.new_cases,
            "expanded-evaluation",
        )

        self.print_report(
            "NEW REALISTIC QUERIES",
            baseline_macro,
            expanded_macro,
            baseline_per_query,
            expanded_per_query,
        )

        # Expansion should measurably recover records whose only matching
        # query term appears as a plural variant in content or tags.
        for name in baseline_macro:
            self.assertGreaterEqual(
                expanded_macro[name] + 1e-12,
                baseline_macro[name],
                f"Regression in {name}",
            )
        self.assertGreater(
            expanded_macro["Recall@5"],
            baseline_macro["Recall@5"],
        )

    def test_combined_expanded_dataset_metrics(self):
        combined_cases = {}
        combined_cases.update(self.original_cases)
        combined_cases.update(self.new_cases)

        # Keep original and new records in separate projects; evaluate each
        # project separately and combine query-level metrics by weighting.
        original_baseline, _ = self.evaluate(
            search.search_memories,
            self.original_cases,
            "retrieval-evaluation",
        )
        original_expanded, _ = self.evaluate(
            query_expansion.search_memories_expanded,
            self.original_cases,
            "retrieval-evaluation",
        )
        new_baseline, _ = self.evaluate(
            search.search_memories,
            self.new_cases,
            "expanded-evaluation",
        )
        new_expanded, _ = self.evaluate(
            query_expansion.search_memories_expanded,
            self.new_cases,
            "expanded-evaluation",
        )

        n_original = len(self.original_cases)
        n_new = len(self.new_cases)
        total = n_original + n_new

        combined_baseline = {
            name: (
                original_baseline[name] * n_original
                + new_baseline[name] * n_new
            ) / total
            for name in original_baseline
        }
        combined_expanded = {
            name: (
                original_expanded[name] * n_original
                + new_expanded[name] * n_new
            ) / total
            for name in original_expanded
        }

        print("\n========== COMBINED EXPANDED DATASET ==========")
        print(f"Queries: {total} ({n_original} original + {n_new} new)")
        for name in combined_baseline:
            print(
                f"  {name}: baseline={combined_baseline[name]:.3f} "
                f"expanded={combined_expanded[name]:.3f} "
                f"delta={combined_expanded[name] - combined_baseline[name]:+.3f}"
            )

        self.assertEqual(len(combined_cases), total)
        for name in combined_baseline:
            self.assertGreaterEqual(
                combined_expanded[name] + 1e-12,
                combined_baseline[name],
            )


if __name__ == "__main__":
    unittest.main()
