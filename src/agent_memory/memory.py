
from typing import Optional

from agent_memory.database import get_connection


VALID_TYPES = {
    "decision",
    "fact",
    "preference",
    "bug-fix",
    "todo",
}


def create_memory(
    agent: str,
    project: str,
    memory_type: str,
    title: str,
    content: str,
    tags: str = "",
    source: Optional[str] = None,
) -> int:
    """Save a new persistent memory and return its ID."""

    if not isinstance(memory_type, str) or memory_type not in VALID_TYPES:
        raise ValueError(f"Invalid memory type: {memory_type}")

    for field_name, value in {
        "agent": agent,
        "project": project,
        "title": title,
        "content": content,
    }.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} cannot be empty")

    if not isinstance(tags, str):
        raise ValueError("tags must be a string")

    if source is not None and not isinstance(source, str):
        raise ValueError("source must be a string or None")

    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO memories (
                agent,
                project,
                type,
                title,
                content,
                tags,
                source
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent.strip(),
                project.strip(),
                memory_type,
                title.strip(),
                content.strip(),
                tags.strip(),
                source,
            ),
        )

        return cursor.lastrowid


def get_memory(
    memory_id: int,
    include_superseded: bool = False,
) -> Optional[dict]:
    """Retrieve one memory by ID."""

    if not isinstance(memory_id, int) or isinstance(memory_id, bool) or memory_id < 1:
        raise ValueError("memory_id must be a positive integer")

    if not isinstance(include_superseded, bool):
        raise ValueError("include_superseded must be a boolean")

    table = "memories" if include_superseded else "active_memories"

    with get_connection() as connection:
        row = connection.execute(
            f"SELECT * FROM {table} WHERE id = ?",
            (memory_id,),
        ).fetchone()

        return dict(row) if row else None


def list_active_memories(limit: int = 20) -> list[dict]:
    """Return the most recently created active memories."""

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")

    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM active_memories
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        return [dict(row) for row in rows]

def supersede_memory(
    old_memory_id: int,
    new_memory_id: int,
    reason: str,
) -> dict:
    """
    Mark an existing active memory as superseded by another
    active memory. Both original records remain preserved.
    """

    for name, value in {
        "old_memory_id": old_memory_id,
        "new_memory_id": new_memory_id,
    }.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"{name} must be a positive integer")

    if old_memory_id == new_memory_id:
        raise ValueError("A memory cannot supersede itself")

    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A supersession reason is required")

    with get_connection() as connection:
        # Acquire the write lock before checking and inserting.
        connection.execute("BEGIN IMMEDIATE")

        old_memory = connection.execute(
            "SELECT id FROM active_memories WHERE id = ?",
            (old_memory_id,),
        ).fetchone()

        if old_memory is None:
            raise ValueError(
                f"Old memory {old_memory_id} does not exist "
                "or is already superseded"
            )

        new_memory = connection.execute(
            "SELECT id FROM active_memories WHERE id = ?",
            (new_memory_id,),
        ).fetchone()

        if new_memory is None:
            raise ValueError(
                f"New memory {new_memory_id} does not exist "
                "or is already superseded"
            )

        connection.execute(
            """
            INSERT INTO supersessions (
                old_memory_id,
                new_memory_id,
                reason
            )
            VALUES (?, ?, ?)
            """,
            (
                old_memory_id,
                new_memory_id,
                reason.strip(),
            ),
        )

        return {
            "old_memory_id": old_memory_id,
            "new_memory_id": new_memory_id,
            "reason": reason.strip(),
            "status": "superseded",
        }
