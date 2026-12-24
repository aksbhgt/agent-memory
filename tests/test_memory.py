
import sqlite3
import tempfile
import unittest

from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from agent_memory import database, memory, search


class MemoryEngineTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "test_memory.db"

        # Create an isolated copy of the existing database.
        # Tests will never modify the real memory.db.
        with sqlite3.connect(database.DEFAULT_DB_PATH) as source:
            with sqlite3.connect(self.test_db) as destination:
                source.backup(destination)

        self.stack = ExitStack()

        connection_provider = lambda: database.get_connection(
            self.test_db
        )

        self.stack.enter_context(
            patch(
                "agent_memory.memory.get_connection",
                side_effect=connection_provider,
            )
        )

        self.stack.enter_context(
            patch(
                "agent_memory.search.get_connection",
                side_effect=connection_provider,
            )
        )

    def tearDown(self):
        self.stack.close()
        self.temp_dir.cleanup()

    def test_create_and_retrieve_memory(self):
        memory_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Automated test memory",
            content="This memory was created during automated testing.",
        )

        result = memory.get_memory(memory_id)

        self.assertIsNotNone(result)
        self.assertEqual(result["title"], "Automated test memory")

    def test_active_memory_listing(self):
        memory_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Active test memory",
            content="This memory should appear in active results.",
        )

        active_ids = [
            item["id"]
            for item in memory.list_active_memories(limit=100)
        ]

        self.assertIn(memory_id, active_ids)

    def test_memory_supersession_preserves_history(self):
        old_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Old test memory",
            content="Original information.",
        )

        new_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Updated test memory",
            content="Updated information.",
        )

        memory.supersede_memory(
            old_memory_id=old_id,
            new_memory_id=new_id,
            reason="Automated supersession test.",
        )

        self.assertIsNone(memory.get_memory(old_id))

        self.assertIsNotNone(
            memory.get_memory(old_id, include_superseded=True)
        )

        self.assertIsNotNone(memory.get_memory(new_id))

    def test_search_excludes_superseded_memories(self):
        old_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Obsolete quartz marker",
            content="This information is outdated.",
        )

        new_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Replacement memory",
            content="This is the updated information.",
        )

        memory.supersede_memory(
            old_memory_id=old_id,
            new_memory_id=new_id,
            reason="Testing search filtering.",
        )

        results = search.search_memories(
            "quartz",
            limit=10,
        )

        result_ids = [item["id"] for item in results]

        self.assertNotIn(old_id, result_ids)

    def test_invalid_memory_type_is_rejected(self):
        with self.assertRaises(ValueError):
            memory.create_memory(
                agent="test-agent",
                project="Testing",
                memory_type="invalid",
                title="Invalid memory",
                content="This should not be saved.",
            )

    def test_self_supersession_is_rejected(self):
        memory_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Self supersession test",
            content="Testing invalid relationships.",
        )

        with self.assertRaises(ValueError):
            memory.supersede_memory(
                old_memory_id=memory_id,
                new_memory_id=memory_id,
                reason="This must fail.",
            )


    def test_search_filters_by_project_agent_and_type(self):
        memory.create_memory(
            agent="agent-alpha",
            project="Project-Alpha",
            memory_type="decision",
            title="Quartzfilter authentication",
            content="Authentication testing record.",
        )
        memory.create_memory(
            agent="agent-beta",
            project="Project-Beta",
            memory_type="fact",
            title="Quartzfilter database",
            content="Database testing record.",
        )

        by_project = search.search_memories(
            "quartzfilter", project="Project-Alpha"
        )
        by_agent = search.search_memories(
            "quartzfilter", agent="agent-beta"
        )
        by_type = search.search_memories(
            "quartzfilter", memory_type="decision"
        )

        self.assertEqual(len(by_project), 1)
        self.assertEqual(by_project[0]["project"], "Project-Alpha")
        self.assertEqual(len(by_agent), 1)
        self.assertEqual(by_agent[0]["agent"], "agent-beta")
        self.assertEqual(len(by_type), 1)
        self.assertEqual(by_type[0]["type"], "decision")

    def test_title_has_higher_bm25_weight_than_content(self):
        memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Quartzrankingtoken reference",
            content="A generic reference record.",
        )
        memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Generic reference record",
            content="Quartzrankingtoken appears in this content.",
        )

        results = search.search_memories(
            "quartzrankingtoken", limit=5
        )

        title_result = next(
            item for item in results
            if "Quartzrankingtoken" in item["title"]
        )
        content_result = next(
            item for item in results
            if "Quartzrankingtoken" in item["content"]
        )

        self.assertLess(
            title_result["relevance"],
            content_result["relevance"],
        )

    def test_empty_search_query_is_rejected(self):
        for query in ("", "   ", None):
            with self.subTest(query=query):
                with self.assertRaises(ValueError):
                    search.search_memories(query)

    def test_invalid_search_limits_are_rejected(self):
        for limit in (0, -1, True, 1.5):
            with self.subTest(limit=limit):
                with self.assertRaises(ValueError):
                    search.search_memories("sqlite", limit=limit)

    def test_malformed_fts_query_is_rejected(self):
        with self.assertRaises(ValueError):
            search.search_memories("NEAR(")

    def test_repeated_supersession_is_rejected_without_extra_record(self):
        old_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Original repeated supersession",
            content="Original information.",
        )
        new_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Replacement repeated supersession",
            content="Updated information.",
        )

        memory.supersede_memory(
            old_id, new_id, "First supersession."
        )

        with database.get_connection(self.test_db) as connection:
            before = connection.execute(
                "SELECT COUNT(*) FROM supersessions"
            ).fetchone()[0]

        with self.assertRaises(ValueError):
            memory.supersede_memory(
                old_id, new_id, "Attempted duplicate."
            )

        with database.get_connection(self.test_db) as connection:
            after = connection.execute(
                "SELECT COUNT(*) FROM supersessions"
            ).fetchone()[0]

        self.assertEqual(before, after)

    def test_failed_supersession_rolls_back(self):
        old_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Rollback original",
            content="Original information.",
        )

        with database.get_connection(self.test_db) as connection:
            before = connection.execute(
                "SELECT COUNT(*) FROM supersessions"
            ).fetchone()[0]

        with self.assertRaises(ValueError):
            memory.supersede_memory(
                old_id, 999999, "Invalid replacement."
            )

        with database.get_connection(self.test_db) as connection:
            after = connection.execute(
                "SELECT COUNT(*) FROM supersessions"
            ).fetchone()[0]

        self.assertEqual(before, after)
        self.assertIsNotNone(memory.get_memory(old_id))

    def test_invalid_memory_types_are_rejected(self):
        for memory_type in ("invalid", "", "   ", None, 123, True, ["fact"]):
            with self.subTest(memory_type=memory_type):
                with self.assertRaises(ValueError):
                    memory.create_memory(
                        agent="test-agent",
                        project="Testing",
                        memory_type=memory_type,
                        title="Invalid memory",
                        content="This should not be saved.",
                    )

    def test_invalid_memory_sources_are_rejected(self):
        for source in (123, True, False, [], {}, object()):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    memory.create_memory(
                        agent="test-agent",
                        project="Testing",
                        memory_type="fact",
                        title="Invalid source",
                        content="This should not be saved.",
                        source=source,
                    )

    def test_valid_memory_sources_are_accepted(self):
        for source in (None, "", "automated test"):
            with self.subTest(source=source):
                memory_id = memory.create_memory(
                    agent="test-agent",
                    project="Testing",
                    memory_type="fact",
                    title="Valid source",
                    content="This should be saved.",
                    source=source,
                )

                result = memory.get_memory(memory_id)

                self.assertIsNotNone(result)
                self.assertEqual(result["source"], source)

    def test_invalid_memory_ids_are_rejected(self):
        for memory_id in (0, -1, True, False, None, "1", 1.5):
            with self.subTest(memory_id=memory_id):
                with self.assertRaises(ValueError):
                    memory.get_memory(memory_id)

    def test_invalid_include_superseded_values_are_rejected(self):
        memory_id = memory.create_memory(
            agent="test-agent",
            project="Testing",
            memory_type="fact",
            title="Boolean validation",
            content="Testing include_superseded validation.",
        )

        for include_superseded in ("true", "false", 1, 0, None, []):
            with self.subTest(include_superseded=include_superseded):
                with self.assertRaises(ValueError):
                    memory.get_memory(
                        memory_id,
                        include_superseded=include_superseded,
                    )

    def test_invalid_search_filters_are_rejected(self):
        invalid_values = ("", "   ", 123, True, False, [], object())

        for filter_name in ("project", "agent", "memory_type"):
            for value in invalid_values:
                with self.subTest(filter_name=filter_name, value=value):
                    with self.assertRaises(ValueError):
                        search.search_memories(
                            "sqlite",
                            **{filter_name: value},
                        )

    def test_search_filters_are_whitespace_normalized(self):
        memory_id = memory.create_memory(
            agent="agent-alpha",
            project="Project-Alpha",
            memory_type="decision",
            title="Quartzwhitespace marker",
            content="Whitespace normalization test record.",
        )

        results = search.search_memories(
            "quartzwhitespace",
            project="  Project-Alpha  ",
            agent="\tagent-alpha\n",
            memory_type=" decision ",
        )

        self.assertEqual([item["id"] for item in results], [memory_id])

    def test_database_foreign_key_verification(self):
        status = database.initialize_database(self.test_db)

        self.assertEqual(status["foreign_keys"], 1)
        self.assertEqual(status["foreign_key_check"], "ok")

    def test_database_foreign_key_violations_are_rejected(self):
        with sqlite3.connect(self.test_db) as connection:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute(
                """
                INSERT INTO supersessions (
                    old_memory_id,
                    new_memory_id,
                    reason
                )
                VALUES (?, ?, ?)
                """,
                (999999, 888888, "Orphaned supersession test."),
            )

        with self.assertRaises(RuntimeError) as context:
            database.initialize_database(self.test_db)

        self.assertIn("foreign key check failed", str(context.exception).lower())


if __name__ == "__main__":
    unittest.main()
