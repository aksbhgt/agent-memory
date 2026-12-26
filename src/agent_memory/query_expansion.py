"""Experimental FTS5 query-expansion approaches.

This module is intentionally not wired into the production search path. It
keeps the original prefix-expansion experiment and adds two additional
approaches for Day 5 comparison:

- Conservative query-side singular/plural variants.
- Token normalization through an isolated FTS5 porter auxiliary table.
"""

from __future__ import annotations

import re
import sqlite3

from agent_memory import search


TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
TEMP_PORTER_TABLE = "memories_fts_porter"


def tokenize_query(query: str) -> list[str]:
    """Split a user query into literal search tokens.

    Punctuation and FTS5 syntax characters are treated as separators. Empty
    input or input with no searchable tokens is rejected.
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty")

    tokens = TOKEN_PATTERN.findall(query)

    if not tokens:
        raise ValueError("Search query contains no searchable terms")

    return tokens


def _validate_search_arguments(
    limit: int,
    project: str | None,
    agent: str | None,
    memory_type: str | None,
) -> None:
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


def expand_query(query: str) -> str:
    """Approach A: implicit-AND FTS5 prefix expression."""

    tokens = tokenize_query(query)
    return " AND ".join(f'"{token}"*' for token in tokens)


def singular_plural_variants(token: str) -> list[str]:
    """Return token itself plus conservative singular/plural variants."""

    variants = [token]
    lower = token.lower()

    if len(token) < 4:
        return variants

    def add(candidate: str) -> None:
        if candidate and candidate.lower() not in {
            item.lower() for item in variants
        }:
            variants.append(candidate)

    if lower.endswith("ies") and len(token) > 4:
        add(token[:-3] + "y")
    elif lower.endswith("s") and not lower.endswith(("ss", "us", "is")):
        add(token[:-1])
    elif lower.endswith("y") and lower[-2] not in "aeiou":
        add(token[:-1] + "ies")
    elif lower.endswith(("ing", "ed")):
        pass
    elif lower.endswith(("s", "x", "z", "ch", "sh")):
        add(token + "es")
    else:
        add(token + "s")

    return variants


def expand_query_variants(query: str) -> str:
    """Approach B: exact singular/plural variants joined with implicit AND."""

    groups = []
    for token in tokenize_query(query):
        variants = singular_plural_variants(token)
        if len(variants) == 1:
            groups.append(f'"{variants[0]}"')
        else:
            groups.append(
                "(" + " OR ".join(f'"{item}"' for item in variants) + ")"
            )
    return " AND ".join(groups)


def search_memories_expanded(
    query: str,
    limit: int = 5,
    project: str | None = None,
    agent: str | None = None,
    memory_type: str | None = None,
) -> list[dict]:
    """Approach A: run existing search with prefix-expanded FTS5 query."""

    expanded = expand_query(query)

    return search.search_memories(
        query=expanded,
        limit=limit,
        project=project,
        agent=agent,
        memory_type=memory_type,
    )


def search_memories_variants(
    query: str,
    limit: int = 5,
    project: str | None = None,
    agent: str | None = None,
    memory_type: str | None = None,
) -> list[dict]:
    """Approach B: run existing search with singular/plural variants."""

    expanded = expand_query_variants(query)

    return search.search_memories(
        query=expanded,
        limit=limit,
        project=project,
        agent=agent,
        memory_type=memory_type,
    )


def search_memories_normalized(
    query: str,
    limit: int = 5,
    project: str | None = None,
    agent: str | None = None,
    memory_type: str | None = None,
) -> list[dict]:
    """Approach C: evaluate token normalization via a temp porter FTS table.

    This builds an isolated temporary FTS5 table inside the current SQLite
    connection. It does not alter the production schema or memories table.
    """

    tokens = tokenize_query(query)
    _validate_search_arguments(limit, project, agent, memory_type)

    filters = []
    parameters = [" AND ".join(f'"{token}"' for token in tokens)]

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
            bm25({TEMP_PORTER_TABLE}, 5.0, 1.0, 2.0) AS relevance,
            snippet(
                {TEMP_PORTER_TABLE},
                1,
                '[',
                ']',
                '...',
                15
            ) AS snippet
        FROM {TEMP_PORTER_TABLE}
        JOIN active_memories m
            ON m.id = {TEMP_PORTER_TABLE}.rowid
        WHERE {TEMP_PORTER_TABLE} MATCH ?
        {where_clause}
        ORDER BY relevance ASC
        LIMIT ?
    """

    with search.get_connection() as connection:
        connection.execute(
            f"DROP TABLE IF EXISTS temp.{TEMP_PORTER_TABLE}"
        )
        connection.execute(
            f"""
            CREATE VIRTUAL TABLE temp.{TEMP_PORTER_TABLE}
            USING fts5(
                title,
                content,
                tags,
                tokenize='porter unicode61 remove_diacritics 2'
            )
            """
        )
        connection.execute(
            f"""
            INSERT INTO temp.{TEMP_PORTER_TABLE} (
                rowid,
                title,
                content,
                tags
            )
            SELECT id, title, content, tags FROM memories
            """
        )

        try:
            rows = connection.execute(sql, parameters).fetchall()
        except sqlite3.OperationalError as error:
            if "fts5" in str(error).lower() or "syntax error" in str(error).lower():
                raise ValueError(
                    f"Invalid FTS5 search query: {query}"
                ) from error
            raise

        return [dict(row) for row in rows]
