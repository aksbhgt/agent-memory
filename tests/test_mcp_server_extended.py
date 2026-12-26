
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_memory import database, memory, search
from agent_memory.server import mcp


class MCPServerExtendedTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "mcp_extended_test.db"

        source = sqlite3.connect(database.DEFAULT_DB_PATH)
        destination = sqlite3.connect(self.test_db)

        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()

        def test_connection():
            return database.get_connection(self.test_db)

        self.memory_patch = patch.object(
            memory, "get_connection", test_connection
        )
        self.search_patch = patch.object(
            search, "get_connection", test_connection
        )

        self.memory_patch.start()
        self.search_patch.start()

    def tearDown(self):
        self.memory_patch.stop()
        self.search_patch.stop()
        self.temp_dir.cleanup()

    async def call_tool(self, name, arguments):
        result = await mcp.call_tool(name, arguments)

        self.assertFalse(
            result.is_error,
            f"MCP tool '{name}' returned an error",
        )

        return [
            json.loads(item.text)
            for item in result.content
            if hasattr(item, "text")
        ]

    async def test_all_five_tools_registered(self):
        tools = await mcp.list_tools()

        names = {tool.name for tool in tools}

        self.assertTrue(
            {
                "save_memory",
                "search_memories",
                "get_memory",
                "list_memories",
                "supersede_memory",
            }.issubset(names)
        )
        self.assertEqual(
            names,
            {
                "save_memory",
                "search_memories",
                "get_memory",
                "list_memories",
                "supersede_memory",
                "vault_list",
                "vault_read",
                "vault_search",
                "vault_create",
                "vault_update",
                "vault_move",
                "vault_delete",
                "vault_get_structure",
                "vault_create_canvas",
            },
        )

    async def test_complete_five_tool_lifecycle(self):
        # 1. Save original memory.
        original = await self.call_tool(
            "save_memory",
            {
                "agent": "extended-test-agent",
                "project": "MCP-Extended-Tests",
                "memory_type": "fact",
                "title": "Original integration test memory",
                "content": "Original record with token mcpextendedverify.",
            },
        )

        original_id = original[0]["memory_id"]

        # 2. Save replacement memory.
        replacement = await self.call_tool(
            "save_memory",
            {
                "agent": "extended-test-agent",
                "project": "MCP-Extended-Tests",
                "memory_type": "fact",
                "title": "Updated integration test memory",
                "content": "Updated record with token mcpextendedverify.",
            },
        )

        replacement_id = replacement[0]["memory_id"]

        self.assertNotEqual(original_id, replacement_id)

        # 3. Retrieve original memory.
        retrieved = await self.call_tool(
            "get_memory",
            {"memory_id": original_id},
        )

        self.assertEqual(retrieved[0]["id"], original_id)

        # 4. List active memories.
        listed = await self.call_tool(
            "list_memories",
            {"limit": 100},
        )

        listed_ids = {item["id"] for item in listed}

        self.assertIn(original_id, listed_ids)
        self.assertIn(replacement_id, listed_ids)

        # 5. Search memories.
        results = await self.call_tool(
            "search_memories",
            {
                "query": "mcpextendedverify",
                "project": "MCP-Extended-Tests",
            },
        )

        result_ids = {item["id"] for item in results}

        self.assertIn(original_id, result_ids)
        self.assertIn(replacement_id, result_ids)

        # 6. Supersede original with replacement.
        superseded = await self.call_tool(
            "supersede_memory",
            {
                "old_memory_id": original_id,
                "new_memory_id": replacement_id,
                "reason": "Permanent MCP lifecycle integration test.",
            },
        )

        self.assertTrue(superseded[0]["success"])

        # 7. Confirm historical record is preserved.
        historical = await self.call_tool(
            "get_memory",
            {
                "memory_id": original_id,
                "include_superseded": True,
            },
        )

        self.assertEqual(historical[0]["id"], original_id)

        # 8. Confirm replacement remains retrievable.
        updated = await self.call_tool(
            "get_memory",
            {"memory_id": replacement_id},
        )

        self.assertEqual(updated[0]["id"], replacement_id)

        # 9. Confirm superseded record is absent from active listing.
        active = await self.call_tool(
            "list_memories",
            {"limit": 100},
        )

        active_ids = {item["id"] for item in active}

        self.assertNotIn(original_id, active_ids)
        self.assertIn(replacement_id, active_ids)

        # 10. Confirm search excludes superseded records.
        final_search = await self.call_tool(
            "search_memories",
            {
                "query": "mcpextendedverify",
                "project": "MCP-Extended-Tests",
            },
        )

        final_ids = {item["id"] for item in final_search}

        self.assertNotIn(original_id, final_ids)
        self.assertIn(replacement_id, final_ids)

    async def test_existing_database_records_remain_intact(self):
        with database.get_connection(self.test_db) as connection:
            before = [
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT id, created_at, agent, project, type, title,
                           content, tags, source
                    FROM memories
                    ORDER BY id
                    """
                ).fetchall()
            ]
            supersessions_before = [
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT old_memory_id, new_memory_id, created_at, reason
                    FROM supersessions
                    ORDER BY old_memory_id
                    """
                ).fetchall()
            ]

        original = await self.call_tool(
            "save_memory",
            {
                "agent": "integrity-test-agent",
                "project": "MCP-Extended-Tests",
                "memory_type": "fact",
                "title": "Integrity original",
                "content": "Temporary original record.",
            },
        )
        replacement = await self.call_tool(
            "save_memory",
            {
                "agent": "integrity-test-agent",
                "project": "MCP-Extended-Tests",
                "memory_type": "fact",
                "title": "Integrity replacement",
                "content": "Temporary replacement record.",
            },
        )

        await self.call_tool(
            "supersede_memory",
            {
                "old_memory_id": original[0]["memory_id"],
                "new_memory_id": replacement[0]["memory_id"],
                "reason": "Integrity test supersession.",
            },
        )

        with database.get_connection(self.test_db) as connection:
            after = [
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT id, created_at, agent, project, type, title,
                           content, tags, source
                    FROM memories
                    ORDER BY id
                    """
                ).fetchall()
            ]
            supersessions_after = [
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT old_memory_id, new_memory_id, created_at, reason
                    FROM supersessions
                    ORDER BY old_memory_id
                    """
                ).fetchall()
            ]

        self.assertEqual(after[: len(before)], before)
        self.assertEqual(
            supersessions_after[: len(supersessions_before)],
            supersessions_before,
        )


if __name__ == "__main__":
    unittest.main()
