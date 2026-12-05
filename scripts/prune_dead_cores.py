"""Remove module-level functions that no longer have a caller.

The tool refactor left the ``*_core`` helpers behind when the tool wrapping them
moved into the node kernel. Each of them was a 20–40 line body that duplicated
what ``node.py`` now does, and leaving them in place would mean two
implementations of the same write, one of them dead.

Run with ``--check`` to list what would go without writing:

    python scripts/prune_dead_cores.py [--check]
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOLS = ROOT / "src" / "tools"

# Cores whose only caller was a tool the node kernel absorbed.
DEAD_IN_PHYSICS = [
    "feature_info_core", "feature_create_core", "feature_set_core",
    "feature_toggle_core", "feature_delete_core", "feature_properties_core",
    "set_feature_selection_core", "set_interface_selection_core",
    "interface_properties_core", "interface_set_core",
]
DEAD_IN_PHYSICS_HELPERS = ["_detailed_props"]
DEAD_IN_GEOMETRY = [
    "geometry_list_features_core", "geometry_feature_delete_core",
    "geometry_set_feature_selection_core",
]
DEAD_IN_RESULT = ["node_create_core", "node_set_core", "node_delete_core"]
DEAD_IN_STUDY = ["solver_list_core", "solver_set_core", "solver_toggle_core"]

TARGETS = {
    "physics.py": DEAD_IN_PHYSICS + DEAD_IN_PHYSICS_HELPERS,
    "geometry.py": DEAD_IN_GEOMETRY,
    "result.py": DEAD_IN_RESULT,
    "study.py": DEAD_IN_STUDY,
}


def _still_referenced(name: str, path: pathlib.Path) -> bool:
    """True when the name is used anywhere outside its own definition file.

    `scripts/` is excluded: the pruning script itself lists these names, and
    searching it would make every candidate look live.
    """
    pattern = re.compile(r"\b" + re.escape(name) + r"\b")
    search = [*ROOT.glob("src/**/*.py"), *ROOT.glob("tests/**/*.py")]
    for candidate in search:
        if candidate == path:
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if pattern.search(text):
            return True
    return False


def _drop(path: pathlib.Path, names: list, check: bool) -> list:
    """Remove the named module-level functions, returning what went."""
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    tree = ast.parse(source)
    ranges = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            end = node.end_lineno
            if end < len(lines) and not lines[end].strip():
                end += 1
            ranges.append((node.lineno, end, node.name))

    if not check:
        for start, end, _ in sorted(ranges, reverse=True):
            del lines[start - 1:end]
        path.write_text("".join(lines), encoding="utf-8")
    return [name for _, _, name in ranges]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    for filename, names in TARGETS.items():
        path = TOOLS / filename
        present = [name for name in names if re.search(
            r"^def " + re.escape(name) + r"\(", path.read_text(encoding="utf-8"), re.M
        )]
        live = [name for name in present if _still_referenced(name, path)]
        if live:
            print(f"{filename}: SKIP, still referenced: {live}", file=sys.stderr)
        droppable = [name for name in present if name not in live]
        if not droppable:
            continue
        dropped = _drop(path, droppable, args.check)
        verb = "would drop" if args.check else "dropped"
        print(f"{filename}: {verb} {len(dropped)} — {dropped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
