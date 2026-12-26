"""Validation and generation helpers for Obsidian Canvas JSON files."""

from __future__ import annotations

import json
import math
import re
from typing import Any


NODE_TYPES = {"text", "file", "link", "group"}
SIDES = {"top", "right", "bottom", "left"}
ENDS = {"none", "arrow"}
COLOR_PATTERN = re.compile(r"^(#[0-9a-fA-F]{6}|[1-6])$")

NODE_FIELDS = {
    "id",
    "type",
    "x",
    "y",
    "width",
    "height",
    "color",
    "text",
    "file",
    "subpath",
    "url",
    "label",
    "background",
    "backgroundStyle",
}

EDGE_FIELDS = {
    "id",
    "fromNode",
    "fromSide",
    "fromEnd",
    "toNode",
    "toSide",
    "toEnd",
    "color",
    "label",
}


class CanvasValidationError(ValueError):
    """Raised when canvas data does not follow the JSON Canvas format."""


def _number(value: Any, field: str, *, positive: bool = False) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CanvasValidationError(f"{field} must be a number")

    if not math.isfinite(value):
        raise CanvasValidationError(f"{field} must be finite")

    if positive and value <= 0:
        raise CanvasValidationError(f"{field} must be greater than zero")

    return value


def _required_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CanvasValidationError(f"{field} must be a non-empty string")
    return value


def _validate_color(value: Any, field: str) -> str:
    if not isinstance(value, str) or not COLOR_PATTERN.match(value):
        raise CanvasValidationError(
            f"{field} must be a #RRGGBB hex color or a preset from 1 to 6"
        )
    return value


def _validate_node(node: Any, index: int) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise CanvasValidationError(f"nodes[{index}] must be an object")

    node_id = _required_string(node.get("id"), f"nodes[{index}].id")
    node_type = node.get("type")

    if node_type not in NODE_TYPES:
        raise CanvasValidationError(
            f"nodes[{index}].type must be one of: {', '.join(sorted(NODE_TYPES))}"
        )

    validated: dict[str, Any] = {
        "id": node_id,
        "type": node_type,
        "x": _number(node.get("x"), f"nodes[{index}].x"),
        "y": _number(node.get("y"), f"nodes[{index}].y"),
        "width": _number(node.get("width"), f"nodes[{index}].width", positive=True),
        "height": _number(node.get("height"), f"nodes[{index}].height", positive=True),
    }

    if node_type == "text":
        if not isinstance(node.get("text"), str):
            raise CanvasValidationError(f"nodes[{index}].text must be a string")
        validated["text"] = node["text"]
    elif node_type == "file":
        validated["file"] = _required_string(
            node.get("file"), f"nodes[{index}].file"
        )
        if "subpath" in node:
            if not isinstance(node["subpath"], str):
                raise CanvasValidationError(
                    f"nodes[{index}].subpath must be a string"
                )
            validated["subpath"] = node["subpath"]
    elif node_type == "link":
        validated["url"] = _required_string(
            node.get("url"), f"nodes[{index}].url"
        )
    elif node_type == "group":
        if "label" in node:
            if not isinstance(node["label"], str):
                raise CanvasValidationError(
                    f"nodes[{index}].label must be a string"
                )
            validated["label"] = node["label"]
        if "background" in node:
            if not isinstance(node["background"], str):
                raise CanvasValidationError(
                    f"nodes[{index}].background must be a string"
                )
            validated["background"] = node["background"]
        if "backgroundStyle" in node:
            if node["backgroundStyle"] not in {"cover", "ratio", "repeat"}:
                raise CanvasValidationError(
                    f"nodes[{index}].backgroundStyle must be cover, ratio, or repeat"
                )
            validated["backgroundStyle"] = node["backgroundStyle"]

    if "color" in node:
        validated["color"] = _validate_color(
            node["color"], f"nodes[{index}].color"
        )

    return validated


def _validate_edge(edge: Any, index: int, node_ids: set[str]) -> dict[str, Any]:
    if not isinstance(edge, dict):
        raise CanvasValidationError(f"edges[{index}] must be an object")

    edge_id = _required_string(edge.get("id"), f"edges[{index}].id")
    from_node = _required_string(
        edge.get("fromNode"), f"edges[{index}].fromNode"
    )
    to_node = _required_string(edge.get("toNode"), f"edges[{index}].toNode")

    if from_node not in node_ids:
        raise CanvasValidationError(
            f"edges[{index}].fromNode references an unknown node: {from_node}"
        )

    if to_node not in node_ids:
        raise CanvasValidationError(
            f"edges[{index}].toNode references an unknown node: {to_node}"
        )

    validated: dict[str, Any] = {
        "id": edge_id,
        "fromNode": from_node,
        "toNode": to_node,
    }

    for field in ("fromSide", "toSide"):
        if field in edge:
            if edge[field] not in SIDES:
                raise CanvasValidationError(
                    f"edges[{index}].{field} must be one of: top, right, bottom, left"
                )
            validated[field] = edge[field]

    for field in ("fromEnd", "toEnd"):
        if field in edge:
            if edge[field] not in ENDS:
                raise CanvasValidationError(
                    f"edges[{index}].{field} must be none or arrow"
                )
            validated[field] = edge[field]

    if "color" in edge:
        validated["color"] = _validate_color(
            edge["color"], f"edges[{index}].color"
        )

    if "label" in edge:
        if not isinstance(edge["label"], str):
            raise CanvasValidationError(f"edges[{index}].label must be a string")
        validated["label"] = edge["label"]

    return validated


def build_canvas(
    nodes: list[dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Build and validate a JSON Canvas document."""

    if nodes is None:
        nodes = []
    if edges is None:
        edges = []

    if not isinstance(nodes, list):
        raise CanvasValidationError("nodes must be a list")

    if not isinstance(edges, list):
        raise CanvasValidationError("edges must be a list")

    validated_nodes: list[dict[str, Any]] = []
    node_ids: set[str] = set()

    for index, node in enumerate(nodes):
        validated = _validate_node(node, index)
        if validated["id"] in node_ids:
            raise CanvasValidationError(
                f"Duplicate node id: {validated['id']}"
            )
        node_ids.add(validated["id"])
        validated_nodes.append(validated)

    validated_edges: list[dict[str, Any]] = []
    edge_ids: set[str] = set()

    for index, edge in enumerate(edges):
        validated = _validate_edge(edge, index, node_ids)
        if validated["id"] in edge_ids:
            raise CanvasValidationError(
                f"Duplicate edge id: {validated['id']}"
            )
        if validated["id"] in node_ids:
            raise CanvasValidationError(
                f"Edge id conflicts with node id: {validated['id']}"
            )
        edge_ids.add(validated["id"])
        validated_edges.append(validated)

    return {
        "nodes": validated_nodes,
        "edges": validated_edges,
    }


def validate_canvas(data: Any) -> dict[str, list[dict[str, Any]]]:
    """Validate an existing canvas document object."""

    if not isinstance(data, dict):
        raise CanvasValidationError("Canvas document must be an object")

    return build_canvas(
        nodes=data.get("nodes", []),
        edges=data.get("edges", []),
    )


def render_canvas(canvas_data: dict[str, Any]) -> str:
    """Return formatted, valid JSON for a canvas document."""

    validated = validate_canvas(canvas_data)
    return json.dumps(validated, indent=2, ensure_ascii=False) + "\n"
