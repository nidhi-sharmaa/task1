"""Markdown -> normalized JSON.

The normalized form is parser-independent: regardless of which converter
produced the Markdown, downstream steps (elements, chunking) consume the same
block structure.

    {
      "schema_version": 1,
      "source_method": "markitdown",
      "blocks": [
        {"type": "heading", "level": 2, "text": "...", "ordinal": 0},
        {"type": "paragraph", "text": "...", "ordinal": 1},
        ...
      ]
    }
"""

from __future__ import annotations

import re
from typing import Any

SCHEMA_VERSION = 1
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_LIST_ITEM = re.compile(r"^\s*([-*+]|\d+\.)\s+(.*)$")


def to_normalized(markdown: str, source_method: str) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    lines = markdown.splitlines()
    i = 0
    n = len(lines)

    def emit(block_type: str, text: str, level: int | None = None) -> None:
        text = text.strip()
        if not text:
            return
        block: dict[str, Any] = {"type": block_type, "text": text, "ordinal": len(blocks)}
        if level is not None:
            block["level"] = level
        blocks.append(block)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # closing fence
            emit("code", "\n".join(code_lines))
            continue

        # Heading
        m = _HEADING.match(stripped)
        if m:
            emit("heading", m.group(2), level=len(m.group(1)))
            i += 1
            continue

        # Table (consecutive pipe rows)
        if stripped.startswith("|"):
            table_lines = []
            while i < n and lines[i].strip().startswith("|"):
                table_lines.append(lines[i].strip())
                i += 1
            emit("table", "\n".join(table_lines))
            continue

        # List (consecutive list items)
        if _LIST_ITEM.match(line):
            item_lines = []
            while i < n and _LIST_ITEM.match(lines[i]):
                item_lines.append(_LIST_ITEM.match(lines[i]).group(2).strip())
                i += 1
            emit("list", "\n".join(item_lines))
            continue

        # Paragraph (consecutive non-blank, non-special lines)
        para_lines = []
        while i < n and lines[i].strip() and not _is_special(lines[i]):
            para_lines.append(lines[i].strip())
            i += 1
        emit("paragraph", " ".join(para_lines))

    return {
        "schema_version": SCHEMA_VERSION,
        "source_method": source_method,
        "blocks": blocks,
    }


def _is_special(line: str) -> bool:
    s = line.strip()
    return (
        s.startswith("#")
        or s.startswith("```")
        or s.startswith("|")
        or bool(_LIST_ITEM.match(line))
    )
