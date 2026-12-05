"""Re-align the box-drawing diagrams whose contents grew during the rename.

The workflow guide draws each modelling step as an ASCII box joined to the next by
a connector. Renaming tools made several rows longer than the box border, so the
figure no longer lines up.

The unit of alignment is the fenced code block, not the individual box: the
connectors are drawn at fixed columns, so every box in one figure has to share a
width. Widening boxes one at a time leaves the columns ragged, and computing
border and content widths with different formulas makes the pass non-idempotent —
it shrinks or grows the figure slightly on every run.

    python scripts/reflow_doc_boxes.py [--check]
"""

from __future__ import annotations

import argparse
import pathlib

TOP = "\u250c"          # ┌
BOTTOM = "\u2514"       # └
HORIZONTAL = "\u2500"   # ─
VERTICAL = "\u2502"     # │
CORNER_TR = "\u2510"    # ┐
CORNER_BR = "\u2518"    # ┘
ARROWS = "\u25bc\u25b2\u2193\u2191"  # ▼ ▲ ↓ ↑

BORDER_CHARS = set(TOP + BOTTOM + HORIZONTAL + CORNER_TR + CORNER_BR)
CONNECTOR_CHARS = set(VERTICAL + ARROWS + " ")

TARGETS = [
    "src/knowledge/prompts/workflow.md",
    "README.md",
    "README_CN.md",
]


def _content_width(row: str, total: int) -> int:
    """Render one interior row at a total width, keeping its text centred-left."""
    content = row.strip().strip(VERTICAL).strip()
    padding = max(1, total - len(content) - 4)
    return content, padding


def reflow_block(rows: list) -> list:
    """Give every box in one fenced block the same total width."""
    if not any(row.strip().startswith(TOP) for row in rows):
        return rows

    # The widest thing already in the block decides the new width.
    widest = 0
    for row in rows:
        stripped = row.strip()
        if not stripped:
            continue
        if stripped[0] in BORDER_CHARS:
            widest = max(widest, len(stripped))
        elif stripped[0] == VERTICAL and stripped.endswith(VERTICAL):
            widest = max(widest, len(stripped))
    widest = max(widest, 20)

    updated = []
    for row in rows:
        stripped = row.strip()
        if not stripped:
            updated.append(row)
            continue
        if stripped[0] in BORDER_CHARS:
            rebuilt = stripped[0] + HORIZONTAL * (widest - 2) + stripped[-1]
            updated.append(rebuilt)
        elif stripped[0] == VERTICAL and stripped.endswith(VERTICAL):
            content, padding = _content_width(stripped, widest)
            updated.append(VERTICAL + "  " + content + " " * padding + VERTICAL)
        elif stripped[0] in ARROWS:
            # Keep a connector arrow under the vertical the box uses.
            column = len(row) - len(row.lstrip())
            updated.append(" " * column + stripped[0])
        elif stripped == VERTICAL:
            column = len(row) - len(row.lstrip())
            updated.append(" " * column + VERTICAL)
        else:
            updated.append(row)
    return updated


def reflow(text: str) -> str:
    """Re-align every fenced block that contains box drawing."""
    lines = text.split("\n")
    output = []
    inside = False
    block: list = []

    for line in lines:
        if line.strip().startswith("```"):
            if inside:
                output.extend(reflow_block(block))
                block = []
                inside = False
            else:
                inside = True
            output.append(line)
            continue
        if inside:
            block.append(line)
        else:
            output.append(line)

    if block:
        output.extend(block)
    return "\n".join(output)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)

    root = pathlib.Path(args.root)
    stale = 0
    for relative in TARGETS:
        path = root / relative
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        updated = reflow(text)
        if updated == text:
            continue
        stale += 1
        if args.check:
            print(f"{relative}: box widths are stale")
        else:
            path.write_text(updated, encoding="utf-8")
            print(f"reflowed {relative}")

    if args.check and stale:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
