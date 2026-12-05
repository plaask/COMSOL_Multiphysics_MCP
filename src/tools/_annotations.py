"""ToolAnnotations presets, so a client can tell a read from a model-killer.

`mcp` only forwards these as hints, but without them every one of the 139 tools
looked identical to a client: `physics_list` and `physics_feature_delete` were
indistinguishable. Every `@mcp.tool(...)` in this package passes one of the three
constants below.

Which preset applies is decided by the action segment of the tool name, i.e. the
last segment:

    READ    *_list  *_get  *_info  *_search  *_properties  *_features
            *_evaluate  *_progress  *_variables  *_discretization  *_layer
            also: audit_*  catalog_*  docs_*  session_status

    WRITE   *_add  *_create  *_import  *_set  *_toggle  *_assign  *_setup
            also: material_set

    DESTROY *_delete  *_remove  *_cancel
            also: physics_set_interface_selection (drops the solve domain)
"""

from __future__ import annotations

import re

from mcp.types import ToolAnnotations

__all__ = ["READ", "WRITE", "DESTROY", "for_tool"]

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False)

WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False)

# `idempotent_hint` is only meaningful for actions that can be re-run without
# changing the outcome; *_set and *_toggle have that property, *_create does not.
WRITE_IDEMPOTENT = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True
)

DESTROY = ToolAnnotations(read_only_hint=False, destructive_hint=True)

_READ_ACTIONS = frozenset({
    "list", "get", "info", "search", "properties", "features", "evaluate",
    "progress", "variables", "discretization", "layer", "status", "datasets",
    "solutions", "diff", "guide", "best_practices", "troubleshoot", "modules",
    "interfaces", "verified_interfaces", "verified_features",
})
_WRITE_ACTIONS = frozenset({
    "add", "create", "import", "set", "toggle", "assign", "setup", "generate",
    "register", "run", "run_async", "solve", "solve_async", "wait", "sweep",
    "clone", "load", "save", "save_version", "start", "connect", "export",
    "interpolate", "assign_interface",
})
_DESTROY_ACTIONS = frozenset({"delete", "remove", "cancel", "disconnect"})

_IDEMPOTENT_ACTIONS = frozenset({"set", "toggle"})


def for_tool(name: str) -> ToolAnnotations:
    """Pick the annotation preset for a tool name."""
    segments = name.split("_")
    action = segments[-1]
    # two-segment actions such as `run_async` / `save_version`
    if len(segments) >= 2:
        trailing_pair = "_".join(segments[-2:])
        if trailing_pair in _READ_ACTIONS or trailing_pair in _WRITE_ACTIONS \
                or trailing_pair in _DESTROY_ACTIONS:
            action = trailing_pair

    if action in _DESTROY_ACTIONS:
        return DESTROY
    if action in _READ_ACTIONS:
        return READ
    if re.search(r"_(list|get|info|search|properties|features|evaluate)$", name):
        return READ
    if action in _IDEMPOTENT_ACTIONS:
        return WRITE_IDEMPOTENT
    if action in _WRITE_ACTIONS:
        return WRITE
    raise ValueError(
        f"no annotation preset for tool '{name}' (action segment '{action}'); "
        "add the action to _READ_ACTIONS/_WRITE_ACTIONS/_DESTROY_ACTIONS in "
        "src/tools/_annotations.py"
    )
