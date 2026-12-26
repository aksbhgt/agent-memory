import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_memory import canvas, vault
from agent_memory.server import mcp


class VaultMCPTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.temp_dir.name)
        self.vault_path = self.base / "Test-Vault"
        self.vault_path.mkdir()
        self.outside_path = self.base / "outside"
        self.outside_path.mkdir()

        obsidian_dir = self.vault_path / ".obsidian"
        obsidian_dir.mkdir()
        self.mcp_config = obsidian_dir / "app.json"
        self.mcp_config.write_text(
            '{"note": "SECRET_OBSIDIAN_CONFIG_TOKEN"}',
            encoding="utf-8",
        )

        self.outside_secret = self.outside_path / "secret.md"
        self.outside_secret.write_text(
            "SECRET_OUTSIDE_VAULT_TOKEN",
            encoding="utf-8",
        )

        self.vault_patch = patch.object(
            vault,
            "DEFAULT_VAULT_PATH",
            self.vault_path,
        )
        self.vault_patch.start()

    async def asyncTearDown(self):
        self.vault_patch.stop()
        self.temp_dir.cleanup()

    async def call_tool(self, name, arguments=None):
        result = await mcp.call_tool(name, arguments or {})

        self.assertFalse(
            result.is_error,
            f"MCP tool '{name}' returned an error: "
            + " ".join(
                getattr(item, "text", "")
                for item in result.content
            ),
        )

        if result.structured_content is not None and "result" in result.structured_content:
            return result.structured_content["result"]

        payloads = [
            json.loads(item.text)
            for item in result.content
            if hasattr(item, "text")
        ]

        if len(payloads) == 1:
            return payloads[0]

        return payloads

    async def call_tool_error(self, name, arguments=None):
        try:
            result = await mcp.call_tool(name, arguments or {})
        except Exception as error:
            return str(error)

        self.assertTrue(
            result.is_error,
            f"MCP tool '{name}' unexpectedly succeeded",
        )

        return " ".join(
            getattr(item, "text", "")
            for item in result.content
        )

    async def test_vault_tools_registered(self):
        tools = await mcp.list_tools()
        names = {tool.name for tool in tools}

        self.assertTrue(
            {
                "vault_list",
                "vault_read",
                "vault_search",
                "vault_create",
                "vault_update",
                "vault_move",
                "vault_delete",
                "vault_get_structure",
                "vault_create_canvas",
            }.issubset(names)
        )

    async def test_create_read_and_list_markdown(self):
        markdown = (
            "---\n"
            "project: Agent-Memory\n"
            "tags: [mcp, vault]\n"
            "---\n\n"
            "# Session Note\n\n"
            "Links: [[Architecture]] and ![[Diagram.png]]\n\n"
            "> [!NOTE] Callout content\n"
            "> Preserve this exactly.\n\n"
            "```mermaid\n"
            "flowchart TD\n"
            "    A --> B\n"
            "```\n"
        )

        folder_result = await self.call_tool(
            "vault_create",
            {"path": "Projects/Agent-Memory/Sessions/", "is_folder": True},
        )
        self.assertTrue(folder_result["success"])
        self.assertEqual(folder_result["type"], "folder")

        create_result = await self.call_tool(
            "vault_create",
            {
                "path": "Projects/Agent-Memory/Sessions/2026-12-25.md",
                "content": markdown,
            },
        )
        self.assertTrue(create_result["success"])
        self.assertEqual(
            create_result["path"],
            "Projects/Agent-Memory/Sessions/2026-12-25.md",
        )

        read_result = await self.call_tool(
            "vault_read",
            {"path": "Projects/Agent-Memory/Sessions/2026-12-25.md"},
        )
        self.assertEqual(read_result["content"], markdown)

        root_listing = await self.call_tool("vault_list")
        self.assertEqual(root_listing["folders"], ["Projects"])
        self.assertNotIn(".obsidian", root_listing["folders"])

        recursive_listing = await self.call_tool(
            "vault_list",
            {"folder": "Projects", "recursive": True},
        )
        self.assertIn(
            "Projects/Agent-Memory/Sessions/2026-12-25.md",
            recursive_listing["documents"],
        )

    async def test_vault_search_names_and_contents(self):
        await self.call_tool(
            "vault_create",
            {
                "path": "Projects/Search.md",
                "content": "Stored unique token quartzvaulttoken.\n",
            },
        )
        await self.call_tool(
            "vault_create",
            {
                "path": "Projects/Other.md",
                "content": "No matching body here.\n",
            },
        )

        by_content = await self.call_tool(
            "vault_search",
            {"query": "quartzvaulttoken"},
        )
        self.assertEqual(
            [item["path"] for item in by_content],
            ["Projects/Search.md"],
        )

        by_name = await self.call_tool(
            "vault_search",
            {"query": "other"},
        )
        self.assertEqual(
            [item["path"] for item in by_name],
            ["Projects/Other.md"],
        )

        no_leaks = await self.call_tool(
            "vault_search",
            {"query": "SECRET_OBSIDIAN_CONFIG_TOKEN"},
        )
        self.assertEqual(no_leaks, [])

    async def test_vault_update_replace_and_append(self):
        await self.call_tool(
            "vault_create",
            {"path": "Notes/Update.md", "content": "First line.\n"},
        )

        replaced = await self.call_tool(
            "vault_update",
            {
                "path": "Notes/Update.md",
                "content": "Replacement line.\n",
                "mode": "replace",
            },
        )
        self.assertEqual(replaced["mode"], "replace")

        appended = await self.call_tool(
            "vault_update",
            {
                "path": "Notes/Update.md",
                "content": "Appended line.\n",
                "append": True,
            },
        )
        self.assertEqual(appended["mode"], "append")

        read_result = await self.call_tool(
            "vault_read",
            {"path": "Notes/Update.md"},
        )
        self.assertEqual(
            read_result["content"],
            "Replacement line.\nAppended line.\n",
        )

        premended = await self.call_tool(
            "vault_update",
            {
                "path": "Notes/Update.md",
                "content": "Header.\n",
                "mode": "prepend",
            },
        )
        self.assertEqual(premended["mode"], "prepend")

        read_result = await self.call_tool(
            "vault_read",
            {"path": "Notes/Update.md"},
        )
        self.assertTrue(read_result["content"].startswith("Header.\n"))

    async def test_vault_move_and_structure(self):
        await self.call_tool(
            "vault_create",
            {"path": "Inbox/Note.md", "content": "# Move me\n"},
        )

        move_result = await self.call_tool(
            "vault_move",
            {
                "source": "Inbox/Note.md",
                "destination": "Archive/Moved.md",
            },
        )
        self.assertTrue(move_result["success"])
        self.assertEqual(move_result["destination"], "Archive/Moved.md")

        old_read_error = await self.call_tool_error(
            "vault_read",
            {"path": "Inbox/Note.md"},
        )
        self.assertIn("not found", old_read_error.lower())

        moved = await self.call_tool(
            "vault_read",
            {"path": "Archive/Moved.md"},
        )
        self.assertEqual(moved["content"], "# Move me\n")

        structure = await self.call_tool("vault_get_structure")
        self.assertEqual(structure["name"], "Test-Vault")
        self.assertEqual(structure["folder_count"], 2)
        self.assertEqual(structure["document_count"], 1)
        archive = next(
            item
            for item in structure["folders"]
            if item["path"] == "Archive"
        )
        self.assertEqual(archive["documents"][0]["path"], "Archive/Moved.md")

        shallow = await self.call_tool(
            "vault_get_structure",
            {"depth": 0},
        )
        self.assertEqual(shallow["folders"], [])

    async def test_vault_delete_is_recoverable_by_default(self):
        await self.call_tool(
            "vault_create",
            {"path": "Trash-Me.md", "content": "Recoverable content.\n"},
        )

        delete_result = await self.call_tool(
            "vault_delete",
            {"path": "Trash-Me.md"},
        )
        self.assertTrue(delete_result["success"])
        self.assertTrue(delete_result["recoverable"])
        self.assertFalse((self.vault_path / "Trash-Me.md").exists())

        recovery_path = self.vault_path / delete_result["recovery_path"]
        self.assertTrue(recovery_path.is_file())
        self.assertEqual(
            recovery_path.read_text(encoding="utf-8"),
            "Recoverable content.\n",
        )

        await self.call_tool(
            "vault_create",
            {"path": "Permanent.md", "content": "Delete permanently.\n"},
        )
        permanent = await self.call_tool(
            "vault_delete",
            {"path": "Permanent.md", "permanent": True},
        )
        self.assertTrue(permanent["success"])
        self.assertFalse(permanent["recoverable"])
        self.assertFalse((self.vault_path / "Permanent.md").exists())

    async def test_vault_create_canvas(self):
        nodes = [
            {
                "id": "start",
                "type": "text",
                "text": "Start [[Home]]",
                "x": 0,
                "y": 0,
                "width": 240,
                "height": 120,
                "color": "#336699",
            },
            {
                "id": "note",
                "type": "file",
                "file": "Projects/Agent-Memory/Overview.md",
                "x": 320,
                "y": 0,
                "width": 240,
                "height": 120,
            },
        ]
        edges = [
            {
                "id": "edge-1",
                "fromNode": "start",
                "fromSide": "right",
                "toNode": "note",
                "toSide": "left",
                "toEnd": "arrow",
                "label": "depends on",
            }
        ]

        result = await self.call_tool(
            "vault_create_canvas",
            {
                "path": "Canvases/Map",
                "nodes": nodes,
                "edges": edges,
            },
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["path"], "Canvases/Map.canvas")
        self.assertEqual(result["node_count"], 2)
        self.assertEqual(result["edge_count"], 1)

        canvas_path = self.vault_path / "Canvases/Map.canvas"
        data = json.loads(canvas_path.read_text(encoding="utf-8"))
        validated = canvas.validate_canvas(data)
        self.assertEqual(len(validated["nodes"]), 2)
        self.assertEqual(len(validated["edges"]), 1)

    async def test_canvas_validation_rejects_invalid_data(self):
        invalid_nodes = [
            [
                {
                    "id": "a",
                    "type": "unknown",
                    "x": 0,
                    "y": 0,
                    "width": 10,
                    "height": 10,
                }
            ],
            [
                {
                    "id": "a",
                    "type": "text",
                    "text": "one",
                    "x": 0,
                    "y": 0,
                    "width": 10,
                    "height": 10,
                },
                {
                    "id": "a",
                    "type": "text",
                    "text": "duplicate",
                    "x": 20,
                    "y": 0,
                    "width": 10,
                    "height": 10,
                },
            ],
            [
                {
                    "id": "a",
                    "type": "text",
                    "text": "bad width",
                    "x": 0,
                    "y": 0,
                    "width": 0,
                    "height": 10,
                }
            ],
        ]

        for nodes in invalid_nodes:
            with self.subTest(nodes=nodes):
                with self.assertRaises(canvas.CanvasValidationError):
                    canvas.build_canvas(nodes=nodes)

        with self.assertRaises(canvas.CanvasValidationError):
            canvas.build_canvas(
                nodes=[
                    {
                        "id": "a",
                        "type": "text",
                        "text": "ok",
                        "x": 0,
                        "y": 0,
                        "width": 10,
                        "height": 10,
                    }
                ],
                edges=[
                    {
                        "id": "e",
                        "fromNode": "a",
                        "toNode": "missing",
                    }
                ],
            )

        error = await self.call_tool_error(
            "vault_create_canvas",
            {
                "path": "Bad.canvas",
                "nodes": [
                    {
                        "id": "a",
                        "type": "text",
                        "x": 0,
                        "y": 0,
                        "width": 10,
                        "height": 10,
                    }
                ],
            },
        )
        self.assertIn("text must be a string", error.lower())
        self.assertFalse((self.vault_path / "Bad.canvas").exists())

    async def test_existing_documents_are_not_overwritten(self):
        await self.call_tool(
            "vault_create",
            {"path": "Protected.md", "content": "Original.\n"},
        )

        await self.call_tool_error(
            "vault_create",
            {"path": "Protected.md", "content": "Replacement.\n"},
        )

        unchanged = await self.call_tool(
            "vault_read",
            {"path": "Protected.md"},
        )
        self.assertEqual(unchanged["content"], "Original.\n")

        overwritten = await self.call_tool(
            "vault_create",
            {
                "path": "Protected.md",
                "content": "Explicit replacement.\n",
                "overwrite": True,
            },
        )
        self.assertTrue(overwritten["overwritten"])

        changed = await self.call_tool(
            "vault_read",
            {"path": "Protected.md"},
        )
        self.assertEqual(changed["content"], "Explicit replacement.\n")

    async def test_path_traversal_is_rejected(self):
        traversal_paths = [
            "../outside/secret.md",
            "Projects/../../outside/secret.md",
            str(self.outside_secret),
            str(self.outside_secret).replace("/", "\\"),
        ]

        for candidate in traversal_paths:
            with self.subTest(path=candidate):
                await self.call_tool_error(
                    "vault_read",
                    {"path": candidate},
                )
                await self.call_tool_error(
                    "vault_create",
                    {"path": candidate, "content": "Leak"},
                )

        self.assertEqual(
            self.outside_secret.read_text(encoding="utf-8"),
            "SECRET_OUTSIDE_VAULT_TOKEN",
        )
        self.assertFalse((self.outside_path / "new.md").exists())

    async def test_symlink_escape_is_rejected(self):
        (self.vault_path / "escape-dir").symlink_to(
            self.outside_path,
            target_is_directory=True,
        )
        (self.vault_path / "escape-file.md").symlink_to(
            self.outside_secret,
        )

        for candidate in (
            "escape-dir/secret.md",
            "escape-file.md",
        ):
            with self.subTest(path=candidate):
                await self.call_tool_error(
                    "vault_read",
                    {"path": candidate},
                )
                await self.call_tool_error(
                    "vault_create",
                    {"path": candidate, "content": "Leak"},
                )
                await self.call_tool_error(
                    "vault_update",
                    {"path": candidate, "content": "Leak"},
                )
                await self.call_tool_error(
                    "vault_delete",
                    {"path": candidate},
                )

        await self.call_tool_error(
            "vault_move",
            {
                "source": "escape-file.md",
                "destination": "stolen.md",
            },
        )

        search_results = await self.call_tool(
            "vault_search",
            {"query": "SECRET_OUTSIDE_VAULT_TOKEN"},
        )
        self.assertEqual(search_results, [])
        self.assertEqual(
            self.outside_secret.read_text(encoding="utf-8"),
            "SECRET_OUTSIDE_VAULT_TOKEN",
        )
        self.assertFalse((self.outside_path / "new.md").exists())

    async def test_obsidian_directory_is_protected(self):
        protected_paths = [
            ".obsidian",
            ".obsidian/app.json",
            "Projects/../.obsidian/app.json",
        ]

        for candidate in protected_paths:
            with self.subTest(path=candidate):
                await self.call_tool_error(
                    "vault_read",
                    {"path": candidate},
                )
                await self.call_tool_error(
                    "vault_create",
                    {"path": candidate, "content": "Hacked"},
                )
                await self.call_tool_error(
                    "vault_update",
                    {"path": candidate, "content": "Hacked"},
                )
                await self.call_tool_error(
                    "vault_delete",
                    {"path": candidate},
                )

        await self.call_tool_error(
            "vault_move",
            {
                "source": ".obsidian/app.json",
                "destination": "stolen.json",
            },
        )
        await self.call_tool_error(
            "vault_create",
            {"path": ".obsidian", "is_folder": True},
        )

        listing = await self.call_tool(
            "vault_list",
            {"recursive": True},
        )
        self.assertNotIn(".obsidian", listing["folders"])
        self.assertNotIn(".obsidian/app.json", listing["documents"])

        structure = await self.call_tool("vault_get_structure")
        self.assertNotIn(".obsidian", json.dumps(structure))

        self.assertEqual(
            self.mcp_config.read_text(encoding="utf-8"),
            '{"note": "SECRET_OBSIDIAN_CONFIG_TOKEN"}',
        )

    async def test_invalid_paths_and_file_types_are_rejected(self):
        for path in ("", "   ", "note.txt", ".hidden.txt"):
            with self.subTest(path=path):
                await self.call_tool_error(
                    "vault_create",
                    {"path": path, "content": "Invalid"},
                )

        non_markdown = self.vault_path / "attachment.txt"
        non_markdown.write_text("not markdown", encoding="utf-8")

        await self.call_tool_error(
            "vault_read",
            {"path": "attachment.txt"},
        )
        await self.call_tool_error(
            "vault_update",
            {"path": "attachment.txt", "content": "changed"},
        )
        await self.call_tool_error(
            "vault_delete",
            {"path": "attachment.txt"},
        )

        self.assertEqual(
            non_markdown.read_text(encoding="utf-8"),
            "not markdown",
        )

        await self.call_tool_error(
            "vault_delete",
            {"path": "."},
        )


if __name__ == "__main__":
    unittest.main()
