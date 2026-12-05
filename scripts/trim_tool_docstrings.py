"""Strip the tool-docstring lines that duplicate what the schema already says.

Two categories are pure repetition across all 83 tools:

* the three addressing arguments — `model_name`, `component_name`,
  `geometry_name`, plus their `*_tag` spellings — whose default rule was stated
  138 times and now lives in the server's `instructions`;
* every `Returns:` block, which described a response envelope that is uniform.

What is kept is everything that carries information the schema cannot: the
teaching paragraph of each tool, and every argument line whose meaning is not
recoverable from its name (`inner` takes 'first'/'last', `properties` takes
`{property: value}`, `feature_type` takes 'ElectrodeReaction').

Run with `--check` to see what would go without writing:

    python scripts/trim_tool_docstrings.py [--check]
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import sys
import textwrap

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Directories holding tool definitions. `node.py` is included deliberately: its
# docstrings are long for the same reason the per-branch ones were.
TARGET_DIRS = [
    ROOT / "src" / "tools",
    ROOT / "src" / "knowledge",
]

# Arguments whose meaning is fixed by the conventions in src/server.py.
ADDRESSING = frozenset({
    "model_name", "component_name", "geometry_name",
    "component_tag", "geometry_tag", "solution_tag", "geom_tag",
})

# Tool whose Responses: block is the only place a non-obvious contract is stated.
KEEP_RETURNS = frozenset()


def _is_docstring(node) -> bool:
    return (isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str))


def _normalise(text: str) -> list:
    """Split a docstring into lines with the body indent removed.

    A tool docstring's first line sits at column 0 and the rest carry the
    enclosing `def`'s indentation, so `textwrap.dedent` does nothing. The common
    indent of the non-blank lines after the first is what has to go.
    """
    lines = text.expandtabs().splitlines()
    if not lines:
        return []
    rest = [line for line in lines[1:] if line.strip()]
    indent = min((len(line) - len(line.lstrip()) for line in rest), default=0)
    normalised = [lines[0].rstrip()]
    for line in lines[1:]:
        normalised.append(line[indent:].rstrip() if line.strip() else "")
    return normalised


def _trim_docstring(text: str) -> str:
    """Drop the addressing-argument lines and the Returns: block.

    The text is normalised first: a nested tool's docstring is indented by the
    enclosing `def`, so indentation has to be removed before a line can be
    classified as an argument, a continuation or prose.

    An addressing line is recognised by its *name*, at any indent inside the
    `Args:` block: `model_name` is a continuation-indented argument in tools
    whose preceding description wrapped, and a column check would miss those.
    """
    lines = _normalise(text)
    kept: list = []
    index = 0
    in_args = False

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped == "Args:":
            in_args = True
            kept.append(line)
            index += 1
            continue

        if stripped.startswith("Returns:"):
            in_args = False
            index += 1
            while index < len(lines) and (not lines[index].strip()
                                          or lines[index].startswith(" ")):
                index += 1
            while kept and not kept[-1].strip():
                kept.pop()
            continue

        if in_args and stripped:
            name = stripped.split(":", 1)[0].strip()
            is_argument_start = ":" in stripped and not stripped.startswith('"')
            if name in ADDRESSING and is_argument_start:
                index += 1
                # Drop its continuation lines, which are indented further.
                while index < len(lines) and lines[index].startswith(" ") \
                        and lines[index].strip():
                    index += 1
                continue

        if stripped and not line.startswith(" ") and stripped != "Args:" \
                and ":" in stripped and not stripped.startswith('"'):
            # A non-argument prose line ending the Args block.
            in_args = False

        kept.append(line)
        index += 1

    # Collapse the blank runs a removed line can leave behind.
    output: list = []
    for line in kept:
        if not line.strip() and output and not output[-1].strip():
            continue
        output.append(line)
    while output and not output[-1].strip():
        output.pop()
    return "\n".join(output)


def _tool_docstrings(path: pathlib.Path):
    """Yield the docstring nodes of functions decorated with mcp.tool."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        decorated = any(
            (isinstance(d, ast.Call)
             and getattr(d.func, "attr", "") == "tool")
            or (isinstance(d, ast.Attribute) and d.attr == "tool")
            for d in node.decorator_list
        )
        if not decorated:
            continue
        body = node.body
        if body and _is_docstring(body[0]):
            yield node, body[0]


def process(path: pathlib.Path, check: bool) -> tuple[int, int]:
    """Rewrite the tool docstrings of one file. Returns (files, chars_saved)."""
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    replacements = []

    for node, doc in _tool_docstrings(path):
        # Work on the raw source text, not `doc.value.value`: the evaluated string
        # has had its escapes processed, so writing it back would turn a
        # docstring that describes `\uXXXX` escapes into a syntax error.
        segment = ast.get_source_segment(source, doc)
        if segment is None:
            continue
        quote = '"""' if segment.lstrip().startswith('"""') else "'''"
        raw_body = segment.lstrip()[3:-3]
        trimmed = _trim_docstring(raw_body)
        if trimmed.strip() == raw_body.strip():
            continue
        replacements.append((doc.lineno, doc.end_lineno, quote, trimmed))

    if not replacements:
        return 1, 0

    saved = 0
    for start, end, quote, trimmed in sorted(replacements, reverse=True):
        indent = " " * (len(lines[start - 1]) - len(lines[start - 1].lstrip()))
        body = "\n".join(indent + line if line else line
                         for line in trimmed.splitlines())
        new_block = f"{indent}{quote}\n{body}\n{indent}{quote}\n"
        old = "".join(lines[start - 1:end])
        saved += max(0, len(old) - len(new_block))
        if not check:
            lines[start - 1:end] = [new_block]
    if not check:
        path.write_text("".join(lines), encoding="utf-8")
    return 1, saved


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="report the saving without writing")
    args = parser.parse_args(argv)

    total = 0
    for directory in TARGET_DIRS:
        for path in sorted(directory.glob("*.py")):
            _, saved = process(path, args.check)
            if saved:
                print(f"{path.relative_to(ROOT)}: -{saved} chars")
                total += saved

    print(f"\n{'would save' if args.check else 'saved'} {total} chars")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
