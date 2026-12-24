
import sqlite3

from agent_memory.database import get_connection


def search_memories(
    query: str,
    limit: int = 5,
    project: str | None = None,
    agent: str | None = None,
    memory_type: str | None = None,
) -> list[dict]:
    """
    Search active memories using FTS5 and weighted BM25 ranking.

    BM25 weights:
        title   = 5.0
        content = 1.0
        tags    = 2.0
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty")

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")

    for filter_name, filter_value in {
        "project": project,
        "agent": agent,
        "memory_type": memory_type,
    }.items():
        if filter_value is not None and (
            not isinstance(filter_value, str) or not filter_value.strip()
        ):
            raise ValueError(
                f"{filter_name} filter must be None or a non-empty string"
            )

    filters = []
    parameters = [query.strip()]

    if project is not None:
        filters.append("m.project = ?")
        parameters.append(project.strip())

    if agent is not None:
        filters.append("m.agent = ?")
        parameters.append(agent.strip())

    if memory_type is not None:
        filters.append("m.type = ?")
        parameters.append(memory_type.strip())

    where_clause = ""

    if filters:
        where_clause = "AND " + " AND ".join(filters)

    parameters.append(limit)

    sql = f"""
        SELECT
            m.id,
            m.created_at,
            m.agent,
            m.project,
            m.type,
            m.title,
            m.content,
            m.tags,
            m.source,
            bm25(memories_fts, 5.0, 1.0, 2.0) AS relevance,
            snippet(
                memories_fts,
                1,
                '[',
                ']',
                '...',
                15
            ) AS snippet

        FROM memories_fts

        JOIN active_memories m
            ON m.id = memories_fts.rowid

        WHERE memories_fts MATCH ?
        {where_clause}

        ORDER BY relevance ASC

        LIMIT ?
    """

    try:
        with get_connection() as connection:
            rows = connection.execute(
                sql,
                parameters,
            ).fetchall()

            return [dict(row) for row in rows]

    except sqlite3.OperationalError as error:
        if "fts5" in str(error).lower() or "syntax error" in str(error).lower():
            raise ValueError(
                f"Invalid FTS5 search query: {query}"
            ) from error

        raise
