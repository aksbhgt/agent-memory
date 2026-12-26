"""Safe, local-only operations for an Obsidian Markdown vault.

All paths are resolved relative to the configured vault root.  Symlinks,
path traversal, absolute paths and Obsidian's ``.obsidian`` settings
directory are rejected.
"""

from __future__ import annotations

import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_memory import canvas


DEFAULT_VAULT_PATH = Path(
    os.environ.get(
        "AGENT_MEMORY_VAULT_PATH",
        Path.home() / "Documents" / "AI-Vault",
    )
).expanduser()

PROTECTED_DIRECTORIES = {".obsidian"}
INTERNAL_TRASH_DIR = ".agent-memory-trash"
MARKDOWN_EXTENSION = ".md"
CANVAS_EXTENSION = ".canvas"
DOCUMENT_EXTENSIONS = {MARKDOWN_EXTENSION, CANVAS_EXTENSION}


class VaultError(ValueError):
    """Raised for invalid vault operations or paths."""


class VaultSecurityError(VaultError):
    """Raised when an operation could escape the vault boundary."""


def _root(vault_root: Path | str | None = None) -> Path:
    root = Path(DEFAULT_VAULT_PATH if vault_root is None else vault_root)
    root = root.expanduser()

    if not root.exists():
        raise FileNotFoundError(f"Vault not found: {root}")

    if not root.is_dir():
        raise VaultError(f"Vault path is not a directory: {root}")

    return root.resolve()


def _normalize_relative_path(
    relative_path: str | Path,
    *,
    allow_root: bool = False,
) -> Path:
    if not isinstance(relative_path, (str, Path)):
        raise VaultError("Path must be a string")

    raw = str(relative_path).strip()

    if "\x00" in raw:
        raise VaultSecurityError("Path contains a null byte")

    if not raw:
        if allow_root:
            return Path()
        raise VaultError("Path cannot be empty")

    # Treat both slash styles as separators so Windows-style traversal
    # attempts are rejected on every platform.
    raw = raw.replace("\\", "/")

    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise VaultSecurityError(f"Absolute paths are not allowed: {relative_path}")

    parts: list[str] = []

    for part in raw.split("/"):
        if part in ("", "."):
            continue

        if part == "..":
            raise VaultSecurityError(
                f"Path traversal is not allowed: {relative_path}"
            )

        if part in PROTECTED_DIRECTORIES:
            raise VaultSecurityError(
                f"Access to protected directory is not allowed: {part}"
            )

        if part == INTERNAL_TRASH_DIR:
            raise VaultSecurityError(
                "Access to the internal recovery directory is not allowed"
            )

        parts.append(part)

    if not parts:
        if allow_root:
            return Path()
        raise VaultError("Path cannot be empty")

    return Path(*parts)


def _resolve_path(
    relative_path: str | Path,
    root: Path,
    *,
    allow_root: bool = False,
) -> tuple[str, Path, Path]:
    relative = _normalize_relative_path(
        relative_path,
        allow_root=allow_root,
    )

    current = root

    for part in relative.parts:
        current = current / part

        if current.is_symlink():
            raise VaultSecurityError(
                f"Symlink paths are not allowed: {relative.as_posix()}"
            )

    candidate = (root / relative).resolve(strict=False)

    if candidate != root and root not in candidate.parents:
        raise VaultSecurityError(
            f"Path escapes the configured vault: {relative_path}"
        )

    if candidate == root and not allow_root:
        raise VaultError("Path cannot refer to the vault root")

    return relative.as_posix(), root / relative, candidate


def _with_markdown_extension(
    relative_path: str | Path,
    root: Path,
) -> tuple[str, Path, Path]:
    relative = _normalize_relative_path(relative_path)

    if relative.suffix == "":
        relative = relative.with_name(relative.name + MARKDOWN_EXTENSION)

    if relative.suffix.lower() != MARKDOWN_EXTENSION:
        raise VaultError(
            f"Only Markdown documents ({MARKDOWN_EXTENSION}) are supported"
        )

    return _resolve_path(relative, root)


def _with_canvas_extension(
    relative_path: str | Path,
    root: Path,
) -> tuple[str, Path, Path]:
    relative = _normalize_relative_path(relative_path)

    if relative.suffix == "":
        relative = relative.with_name(relative.name + CANVAS_EXTENSION)

    if relative.suffix.lower() != CANVAS_EXTENSION:
        raise VaultError(
            f"Only Canvas documents ({CANVAS_EXTENSION}) are supported"
        )

    return _resolve_path(relative, root)


def _require_bool(name: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise VaultError(f"{name} must be a boolean")
    return value


def _require_positive_int(name: str, value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise VaultError(f"{name} must be a positive integer")
    return value


def _is_excluded_name(name: str) -> bool:
    return name in PROTECTED_DIRECTORIES or name == INTERNAL_TRASH_DIR


def _iter_vault_documents(base: Path, root: Path):
    for current, directories, files in os.walk(base, followlinks=False):
        directories[:] = sorted(
            directory
            for directory in directories
            if not _is_excluded_name(directory)
            and not (Path(current) / directory).is_symlink()
        )

        for filename in sorted(files):
            file_path = Path(current) / filename

            if file_path.is_symlink():
                continue

            if file_path.suffix.lower() not in DOCUMENT_EXTENSIONS:
                continue

            relative = file_path.relative_to(root).as_posix()
            yield relative, file_path


def vault_list(
    folder: str = "",
    recursive: bool = False,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """List immediate (or recursive) folders and documents in the vault."""

    root = _root(vault_root)
    _require_bool("recursive", recursive)

    relative_name, target, resolved = _resolve_path(
        folder,
        root,
        allow_root=True,
    )

    if not resolved.exists():
        raise FileNotFoundError(f"Folder not found: {relative_name}")

    if not resolved.is_dir():
        raise VaultError(f"Path is not a folder: {relative_name}")

    folders: list[str] = []
    documents: list[str] = []

    if recursive:
        for current, directories, files in os.walk(target, followlinks=False):
            directories[:] = sorted(
                directory
                for directory in directories
                if not _is_excluded_name(directory)
                and not (Path(current) / directory).is_symlink()
            )

            current_path = Path(current)

            for directory in directories:
                folder_path = current_path / directory
                folders.append(folder_path.relative_to(root).as_posix())

            for filename in sorted(files):
                file_path = current_path / filename
                if file_path.is_symlink():
                    continue
                if file_path.suffix.lower() not in DOCUMENT_EXTENSIONS:
                    continue
                documents.append(file_path.relative_to(root).as_posix())
    else:
        for entry in sorted(target.iterdir(), key=lambda item: item.name):
            if entry.is_symlink() or _is_excluded_name(entry.name):
                continue

            if entry.is_dir():
                folders.append(entry.relative_to(root).as_posix())
            elif entry.is_file() and entry.suffix.lower() in DOCUMENT_EXTENSIONS:
                documents.append(entry.relative_to(root).as_posix())

    folders.sort()
    documents.sort()

    return {
        "path": relative_name,
        "folders": folders,
        "documents": documents,
        "files": list(documents),
    }


def vault_read(
    path: str,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Read a Markdown document from the vault."""

    root = _root(vault_root)
    relative_name, target, resolved = _with_markdown_extension(path, root)

    if not resolved.exists():
        raise FileNotFoundError(f"Document not found: {relative_name}")

    if not resolved.is_file():
        raise VaultError(f"Path is not a document: {relative_name}")

    try:
        content = resolved.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise VaultError(f"Document is not valid UTF-8: {relative_name}") from error

    return {
        "path": relative_name,
        "name": target.name,
        "content": content,
    }


def vault_search(
    query: str,
    folder: str | None = None,
    case_sensitive: bool = False,
    max_results: int = 50,
    vault_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Search document names and contents inside the vault."""

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty")

    _require_bool("case_sensitive", case_sensitive)
    max_results = _require_positive_int("max_results", max_results)

    if folder is not None and (not isinstance(folder, str) or not folder.strip()):
        raise ValueError("folder must be None or a non-empty string")

    root = _root(vault_root)

    if folder is None:
        base = root
    else:
        _, _, base = _resolve_path(folder.strip(), root, allow_root=True)
        if not base.exists():
            raise FileNotFoundError(f"Folder not found: {folder.strip()}")
        if not base.is_dir():
            raise VaultError(f"Path is not a folder: {folder.strip()}")

    needle = query.strip() if case_sensitive else query.strip().casefold()
    results: list[dict[str, Any]] = []

    for relative, file_path in _iter_vault_documents(base, root):
        try:
            content = file_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            content = ""

        name_text = relative if case_sensitive else relative.casefold()
        name_match = needle in name_text or needle in (
            file_path.name if case_sensitive else file_path.name.casefold()
        )

        matches: list[dict[str, Any]] = []
        for line_number, line in enumerate(content.splitlines(), start=1):
            haystack = line if case_sensitive else line.casefold()
            if needle in haystack:
                matches.append(
                    {
                        "line": line_number,
                        "text": line.strip()[:500],
                    }
                )

        if name_match or matches:
            results.append(
                {
                    "path": relative,
                    "name": file_path.name,
                    "name_match": name_match,
                    "matches": matches,
                    "match_count": len(matches),
                }
            )

    results.sort(key=lambda item: (not item["name_match"], item["path"]))

    return results[:max_results]


def vault_create(
    path: str,
    content: str = "",
    overwrite: bool = False,
    is_folder: bool = False,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Create a Markdown document or folder without accidental overwrites."""

    if not isinstance(content, str):
        raise VaultError("content must be a string")

    _require_bool("overwrite", overwrite)
    _require_bool("is_folder", is_folder)

    if not isinstance(path, str) or not path.strip():
        raise VaultError("Path cannot be empty")

    root = _root(vault_root)
    raw_path = path.strip().replace("\\", "/")
    folder_requested = is_folder or raw_path.endswith("/")

    if folder_requested:
        relative_name, target, resolved = _resolve_path(raw_path.rstrip("/"), root)

        if resolved.exists():
            if not resolved.is_dir():
                raise VaultError(
                    f"Path exists and is not a folder: {relative_name}"
                )
            return {
                "success": True,
                "path": relative_name,
                "type": "folder",
                "created": False,
                "existed": True,
            }

        resolved.mkdir(parents=True, exist_ok=True)
        return {
            "success": True,
            "path": relative_name,
            "type": "folder",
            "created": True,
            "existed": False,
        }

    relative_name, target, resolved = _with_markdown_extension(path, root)

    if resolved.exists():
        if resolved.is_dir():
            raise VaultError(f"Path is a folder, not a document: {relative_name}")
        if not overwrite:
            raise FileExistsError(
                f"Document already exists: {relative_name}. "
                "Pass overwrite=True to replace it."
            )

    resolved.parent.mkdir(parents=True, exist_ok=True)

    if overwrite:
        resolved.write_text(content, encoding="utf-8")
    else:
        try:
            with resolved.open("x", encoding="utf-8") as handle:
                handle.write(content)
        except FileExistsError as error:
            raise FileExistsError(
                f"Document already exists: {relative_name}. "
                "Pass overwrite=True to replace it."
            ) from error

    return {
        "success": True,
        "path": relative_name,
        "type": "document",
        "created": True,
        "overwritten": overwrite,
    }


def vault_update(
    path: str,
    content: str,
    mode: str = "replace",
    append: bool = False,
    create_if_missing: bool = False,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Replace, append to, or prepend to an existing Markdown document."""

    if not isinstance(content, str):
        raise VaultError("content must be a string")

    if not isinstance(mode, str):
        raise VaultError("mode must be a string")

    _require_bool("append", append)
    _require_bool("create_if_missing", create_if_missing)

    normalized_mode = mode.strip().lower()

    if append:
        if normalized_mode not in ("replace", "append"):
            raise VaultError("append cannot be combined with a different mode")
        normalized_mode = "append"

    if normalized_mode not in {"replace", "append", "prepend"}:
        raise VaultError("mode must be one of: replace, append, prepend")

    root = _root(vault_root)
    relative_name, target, resolved = _with_markdown_extension(path, root)

    if resolved.exists() and resolved.is_dir():
        raise VaultError(f"Path is a folder, not a document: {relative_name}")

    if not resolved.exists():
        if not create_if_missing:
            raise FileNotFoundError(f"Document not found: {relative_name}")
        resolved.parent.mkdir(parents=True, exist_ok=True)
        existing = ""
    else:
        try:
            existing = resolved.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise VaultError(f"Document is not valid UTF-8: {relative_name}") from error

    if normalized_mode == "replace":
        updated = content
    elif normalized_mode == "append":
        updated = existing + content
    else:
        updated = content + existing

    resolved.write_text(updated, encoding="utf-8")

    return {
        "success": True,
        "path": relative_name,
        "mode": normalized_mode,
        "size": len(updated.encode("utf-8")),
    }


def vault_move(
    source: str,
    destination: str,
    overwrite: bool = False,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Move or rename a document or folder inside the vault."""

    _require_bool("overwrite", overwrite)
    root = _root(vault_root)

    if not isinstance(source, str) or not source.strip():
        raise VaultError("Source path cannot be empty")

    if not isinstance(destination, str) or not destination.strip():
        raise VaultError("Destination path cannot be empty")

    def resolve_existing_or_document(raw: str):
        candidate_relative = _normalize_relative_path(raw)
        direct_relative, direct_target, direct_resolved = _resolve_path(
            candidate_relative,
            root,
        )

        if direct_resolved.exists():
            if direct_resolved.is_dir():
                return direct_relative, direct_target, direct_resolved

            if direct_resolved.suffix.lower() == MARKDOWN_EXTENSION:
                return _with_markdown_extension(candidate_relative, root)

            if direct_resolved.suffix.lower() == CANVAS_EXTENSION:
                return _with_canvas_extension(candidate_relative, root)

            raise VaultError(
                "Only Markdown documents, Canvas documents, or folders are supported"
            )

        if candidate_relative.suffix == "":
            for extension in (MARKDOWN_EXTENSION, CANVAS_EXTENSION):
                candidate = candidate_relative.with_name(
                    candidate_relative.name + extension
                )
                target = root / candidate
                if target.exists() or target.is_symlink():
                    if extension == MARKDOWN_EXTENSION:
                        return _with_markdown_extension(candidate, root)
                    return _with_canvas_extension(candidate, root)

            return direct_relative, direct_target, direct_resolved

        if candidate_relative.suffix.lower() == MARKDOWN_EXTENSION:
            return _with_markdown_extension(candidate_relative, root)

        if candidate_relative.suffix.lower() == CANVAS_EXTENSION:
            return _with_canvas_extension(candidate_relative, root)

        raise VaultError(
            "Only Markdown documents, Canvas documents, or folders are supported"
        )

    source_relative, source_target, source_resolved = resolve_existing_or_document(
        source,
    )

    if not source_resolved.exists():
        raise FileNotFoundError(f"Source not found: {source_relative}")

    if source_resolved.is_file() and source_resolved.suffix.lower() == MARKDOWN_EXTENSION:
        destination_relative, destination_target, destination_resolved = (
            _with_markdown_extension(destination, root)
        )
    elif source_resolved.is_file() and source_resolved.suffix.lower() == CANVAS_EXTENSION:
        destination_relative, destination_target, destination_resolved = (
            _with_canvas_extension(destination, root)
        )
    else:
        destination_relative, destination_target, destination_resolved = (
            _resolve_path(destination, root)
        )

    if source_resolved == destination_resolved:
        raise VaultError("Source and destination are the same path")

    if source_resolved.is_dir() and destination_resolved.is_relative_to(source_resolved):
        raise VaultError("Cannot move a folder inside itself")

    if destination_resolved.exists():
        if not overwrite:
            raise FileExistsError(
                f"Destination already exists: {destination_relative}. "
                "Pass overwrite=True to replace it."
            )
        if destination_resolved.is_dir() != source_resolved.is_dir():
            raise VaultError("Cannot overwrite a file with a folder or vice versa")
        if destination_resolved.is_dir():
            raise VaultError("Overwriting an existing folder is not supported")
        destination_resolved.unlink()

    destination_resolved.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source_resolved), str(destination_resolved))

    return {
        "success": True,
        "source": source_relative,
        "destination": destination_relative,
    }


def vault_delete(
    path: str,
    permanent: bool = False,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Delete a document or folder, recoverably by default."""

    _require_bool("permanent", permanent)
    root = _root(vault_root)

    if not isinstance(path, str) or not path.strip():
        raise VaultError("Path cannot be empty")

    candidate = _normalize_relative_path(path)
    direct_relative, direct_target, direct_resolved = _resolve_path(candidate, root)

    if direct_resolved.exists():
        relative_name, target, resolved = (
            direct_relative,
            direct_target,
            direct_resolved,
        )
    elif candidate.suffix == "":
        relative_name, target, resolved = (
            direct_relative,
            direct_target,
            direct_resolved,
        )

        for extension in (MARKDOWN_EXTENSION, CANVAS_EXTENSION):
            candidate_with_extension = candidate.with_name(candidate.name + extension)
            candidate_target = root / candidate_with_extension

            if candidate_target.exists() or candidate_target.is_symlink():
                if extension == MARKDOWN_EXTENSION:
                    relative_name, target, resolved = _with_markdown_extension(
                        candidate_with_extension,
                        root,
                    )
                else:
                    relative_name, target, resolved = _with_canvas_extension(
                        candidate_with_extension,
                        root,
                    )
                break
    elif candidate.suffix.lower() == MARKDOWN_EXTENSION:
        relative_name, target, resolved = _with_markdown_extension(candidate, root)
    elif candidate.suffix.lower() == CANVAS_EXTENSION:
        relative_name, target, resolved = _with_canvas_extension(candidate, root)
    else:
        raise VaultError(
            "Only Markdown documents, Canvas documents, or folders can be deleted"
        )

    if not resolved.exists():
        raise FileNotFoundError(f"Path not found: {relative_name}")

    if resolved == root:
        raise VaultError("Cannot delete the vault root")

    if resolved.is_file() and resolved.suffix.lower() not in DOCUMENT_EXTENSIONS:
        raise VaultError("Only Markdown and Canvas documents can be deleted")

    is_folder = resolved.is_dir()
    recovery_relative: str | None = None

    if permanent:
        if resolved.is_dir():
            shutil.rmtree(resolved)
        else:
            resolved.unlink()
    else:
        trash_root = root / INTERNAL_TRASH_DIR

        if trash_root.is_symlink():
            raise VaultSecurityError("Internal recovery directory cannot be a symlink")

        trash_root.mkdir(exist_ok=True)

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        trash_batch = trash_root / f"{timestamp}-{uuid.uuid4().hex[:8]}"
        destination = trash_batch / Path(relative_name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(resolved), str(destination))
        recovery_relative = destination.relative_to(root).as_posix()

    return {
        "success": True,
        "path": relative_name,
        "type": "folder" if is_folder else "document",
        "deleted": True,
        "recoverable": not permanent,
        "recovery_path": recovery_relative,
    }


def vault_get_structure(
    depth: int | None = None,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Return a nested folder/document structure for the vault."""

    if depth is not None:
        if not isinstance(depth, int) or isinstance(depth, bool) or depth < 0:
            raise VaultError("depth must be a non-negative integer or None")

    root = _root(vault_root)

    def build_node(directory: Path, current_depth: int) -> dict[str, Any]:
        relative = (
            "" if directory == root else directory.relative_to(root).as_posix()
        )
        folders: list[dict[str, Any]] = []
        documents: list[dict[str, Any]] = []

        for entry in sorted(directory.iterdir(), key=lambda item: item.name):
            if entry.is_symlink() or _is_excluded_name(entry.name):
                continue

            if entry.is_dir():
                if depth is None or current_depth < depth:
                    folders.append(build_node(entry, current_depth + 1))
            elif entry.is_file() and entry.suffix.lower() in DOCUMENT_EXTENSIONS:
                documents.append(
                    {
                        "name": entry.name,
                        "path": entry.relative_to(root).as_posix(),
                        "type": (
                            "canvas"
                            if entry.suffix.lower() == CANVAS_EXTENSION
                            else "markdown"
                        ),
                    }
                )

        return {
            "name": directory.name,
            "path": relative,
            "folders": folders,
            "documents": documents,
        }

    folder_count = 0

    for current, directories, _ in os.walk(root, followlinks=False):
        directories[:] = [
            directory
            for directory in directories
            if not _is_excluded_name(directory)
            and not (Path(current) / directory).is_symlink()
        ]
        folder_count += len(directories)

    structure = build_node(root, 0)
    structure["folder_count"] = folder_count
    structure["document_count"] = sum(
        1 for _ in _iter_vault_documents(root, root)
    )
    return structure


def vault_create_canvas(
    path: str,
    nodes: list[dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    overwrite: bool = False,
    vault_root: Path | str | None = None,
) -> dict[str, Any]:
    """Validate and create an Obsidian Canvas document."""

    _require_bool("overwrite", overwrite)
    validated = canvas.build_canvas(nodes=nodes, edges=edges)
    rendered = canvas.render_canvas(validated)

    root = _root(vault_root)
    relative_name, target, resolved = _with_canvas_extension(path, root)

    if resolved.exists():
        if resolved.is_dir():
            raise VaultError(f"Path is a folder, not a document: {relative_name}")
        if not overwrite:
            raise FileExistsError(
                f"Canvas already exists: {relative_name}. "
                "Pass overwrite=True to replace it."
            )

    resolved.parent.mkdir(parents=True, exist_ok=True)

    if overwrite:
        resolved.write_text(rendered, encoding="utf-8")
    else:
        try:
            with resolved.open("x", encoding="utf-8") as handle:
                handle.write(rendered)
        except FileExistsError as error:
            raise FileExistsError(
                f"Canvas already exists: {relative_name}. "
                "Pass overwrite=True to replace it."
            ) from error

    return {
        "success": True,
        "path": relative_name,
        "type": "canvas",
        "created": True,
        "overwritten": overwrite,
        "node_count": len(validated["nodes"]),
        "edge_count": len(validated["edges"]),
    }
