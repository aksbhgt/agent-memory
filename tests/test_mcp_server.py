import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_memory import database, memory, search
from agent_memory.server import mcp


class MCPServerTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_db = Path(self.temp_dir.name) / "mcp_test.db"

        source = sqlite3.connect(database.DEFAULT_DB_PATH)
        destination = sqlite3.connect(self.test_db)
        source.backup(destination)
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

    async def asyncTearDown(self):
        self.memory_patch.stop()
        self.search_patch.stop()
        self.temp_dir.cleanup()

    async def test_registered_tools(self):
        tools = await mcp.list_tools()
        names = {tool.name for tool in tools}

        self.assertIn("save_memory", names)
        self.assertIn("search_memories", names)

    async def test_save_and_search_through_mcp(self):
        saved = await mcp.call_tool(
            "save_memory",
            {
                "agent": "mcp-test-agent",
                "project": "MCP-Automated-Test",
                "memory_type": "fact",
                "title": "Automated MCP verification",
                "content": "MCP successfully saved this isolated test memory.",
                "tags": "mcp,automated,test",
            },
        )

        self.assertFalse(saved.is_error)

        saved_data = json.loads(saved.content[0].text)
        self.assertTrue(saved_data["success"])
        self.assertGreater(saved_data["memory_id"], 0)

        results = await mcp.call_tool(
            "search_memories",
            {
                "query": "automated verification",
                "project": "MCP-Automated-Test",
            },
        )

        self.assertFalse(results.is_error)

        result_data = results.structured_content["result"]

        self.assertGreaterEqual(len(result_data), 1)
        self.assertEqual(
            result_data[0]["title"],
            "Automated MCP verification",
        )
        self.assertEqual(
            result_data[0]["project"],
            "MCP-Automated-Test",
        )


if __name__ == "__main__":
    unittest.main()
