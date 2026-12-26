from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from agent_memory import memory, search, vault


def _vault_call(function, **kwargs):
    try:
        return function(**kwargs)
    except ToolError:
        raise
    except (ValueError, OSError) as error:
        raise ToolError(str(error)) from error


mcp = MCPServer(
    name="agent-memory",
    version="0.2.0",
    instructions=(
        "Unified local-first AI workspace server for shared SQLite memory and "
        "the local Obsidian Markdown vault. "
        "Before starting work that may need prior context, search shared memory "
        "with search_memories and read relevant project notes from Obsidian "
        "using vault_search, vault_list, vault_read, or vault_get_structure. "
        "Save durable decisions, preferences, facts, and progress with "
        "save_memory. Supersede outdated memories with supersede_memory rather "
        "than silently losing historical context. "
        "After substantial work, update Obsidian tasks and project documentation "
        "with vault_update or vault_create. Use vault_create_canvas for valid "
        "Obsidian graph or flowchart canvases. "
        "All operations are local. Never store credentials, secrets, tokens, or "
        "passwords in shared memory or the vault."
    ),
)


@mcp.tool()
def save_memory(
    agent: str,
    project: str,
    memory_type: str,
    title: str,
    content: str,
    tags: str = "",
    source: str | None = None,
) -> dict:
    """Save a new persistent memory."""
    memory_id = memory.create_memory(
        agent=agent,
        project=project,
        memory_type=memory_type,
        title=title,
        content=content,
        tags=tags,
        source=source,
    )

    return {
        "success": True,
        "memory_id": memory_id,
        "message": "Memory saved successfully.",
    }


@mcp.tool()
def search_memories(
    query: str,
    limit: int = 5,
    project: str | None = None,
    agent: str | None = None,
    memory_type: str | None = None,
) -> list[dict]:
    """Search active memories using full-text search and BM25 ranking."""
    results = search.search_memories(
        query=query,
        limit=limit,
        project=project,
        agent=agent,
        memory_type=memory_type,
    )

    return [dict(item) for item in results]


@mcp.tool()
def get_memory(
    memory_id: int,
    include_superseded: bool = False,
) -> dict | None:
    """Retrieve a memory by ID, optionally including superseded records."""
    result = memory.get_memory(
        memory_id=memory_id,
        include_superseded=include_superseded,
    )

    return dict(result) if result is not None else None


@mcp.tool()
def list_memories(limit: int = 20) -> list[dict]:
    """List the most recently created active memories."""
    results = memory.list_active_memories(limit=limit)

    return [dict(item) for item in results]


@mcp.tool()
def supersede_memory(
    old_memory_id: int,
    new_memory_id: int,
    reason: str,
) -> dict:
    """Supersede an outdated memory while preserving its historical record."""
    memory.supersede_memory(
        old_memory_id=old_memory_id,
        new_memory_id=new_memory_id,
        reason=reason,
    )

    return {
        "success": True,
        "old_memory_id": old_memory_id,
        "new_memory_id": new_memory_id,
        "message": "Memory superseded successfully. Historical record preserved.",
    }


@mcp.tool()
def vault_list(
    folder: str = "",
    recursive: bool = False,
) -> dict:
    """List folders and Markdown/Canvas documents in the Obsidian vault."""
    return _vault_call(
        vault.vault_list,
        folder=folder,
        recursive=recursive,
    )


@mcp.tool()
def vault_read(path: str) -> dict:
    """Read a Markdown document from the Obsidian vault."""
    return _vault_call(vault.vault_read, path=path)


@mcp.tool()
def vault_search(
    query: str,
    folder: str | None = None,
    case_sensitive: bool = False,
    max_results: int = 50,
) -> list[dict]:
    """Search Obsidian document names and contents."""
    return _vault_call(
        vault.vault_search,
        query=query,
        folder=folder,
        case_sensitive=case_sensitive,
        max_results=max_results,
    )


@mcp.tool()
def vault_create(
    path: str,
    content: str = "",
    overwrite: bool = False,
    is_folder: bool = False,
) -> dict:
    """Create a Markdown document or folder in the Obsidian vault."""
    return _vault_call(
        vault.vault_create,
        path=path,
        content=content,
        overwrite=overwrite,
        is_folder=is_folder,
    )


@mcp.tool()
def vault_update(
    path: str,
    content: str,
    mode: str = "replace",
    append: bool = False,
    create_if_missing: bool = False,
) -> dict:
    """Update, append to, or prepend to an Obsidian Markdown document."""
    return _vault_call(
        vault.vault_update,
        path=path,
        content=content,
        mode=mode,
        append=append,
        create_if_missing=create_if_missing,
    )


@mcp.tool()
def vault_move(
    source: str,
    destination: str,
    overwrite: bool = False,
) -> dict:
    """Move or rename an Obsidian document or folder safely."""
    return _vault_call(
        vault.vault_move,
        source=source,
        destination=destination,
        overwrite=overwrite,
    )


@mcp.tool()
def vault_delete(
    path: str,
    permanent: bool = False,
) -> dict:
    """Delete an Obsidian document or folder, recoverably by default."""
    return _vault_call(
        vault.vault_delete,
        path=path,
        permanent=permanent,
    )


@mcp.tool()
def vault_get_structure(depth: int | None = None) -> dict:
    """Return the Obsidian vault folder and document structure."""
    return _vault_call(vault.vault_get_structure, depth=depth)


@mcp.tool()
def vault_create_canvas(
    path: str,
    nodes: list[dict] | None = None,
    edges: list[dict] | None = None,
    overwrite: bool = False,
) -> dict:
    """Validate and create a JSON Canvas (.canvas) document."""
    return _vault_call(
        vault.vault_create_canvas,
        path=path,
        nodes=nodes,
        edges=edges,
        overwrite=overwrite,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
