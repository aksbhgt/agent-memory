\
from mcp.server import MCPServer

from agent_memory import memory, search


mcp = MCPServer(
    name="agent-memory",
    version="0.1.0",
    instructions=(
        "Local persistent memory server for AI agents. "
        "Save useful facts, decisions, preferences and project context. "
        "Search memories before answering questions that may need prior context. "
        "Use get_memory to retrieve a specific record, list_memories to browse "
        "active records, and supersede_memory to update outdated information "
        "without deleting historical records."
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


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
