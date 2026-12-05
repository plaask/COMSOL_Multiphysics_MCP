"""ToolAnnotations presets, so a client can tell a read from a model-killer.

Every ``@mcp.tool(...)`` in this package passes one of the four constants below.

The keyword names matter: ``mcp.types.ToolAnnotations`` declares ``readOnlyHint``,
``destructiveHint``, ``idempotentHint`` and ``openWorldHint`` in camelCase, and its
model config is ``extra="allow"``. Passing the snake_case spelling therefore does
not raise — the values land in ``__pydantic_extra__`` and the real fields stay
``None``, so the client receives an annotation object with no hints in it at all.
``tests/test_architecture.py`` asserts against the wire form to keep this honest.

Which preset applies is decided by the action segment of the tool name, i.e. the
last segment:

    READ    *_list  *_get  *_info  *_search  *_properties  *_features
            *_evaluate  *_progress  *_variables  *_discretization  *_layer
            also: audit_*  catalog_*  docs_*  session_status

    WRITE   *_add  *_create  *_import  *_set  *_toggle  *_assign  *_setup

    DESTROY *_delete  *_remove  *_cancel
            also: physics_set_interface_selection (drops the solve domain)
"""

from __future__ import annotations

from mcp.types import ToolAnnotations

__all__ = ["READ", "WRITE", "WRITE_IDEMPOTENT", "DESTROY"]

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False)

WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)

# `idempotentHint` is only meaningful for actions that can be re-run without
# changing the outcome; *_set and *_toggle have that property, *_create does not.
WRITE_IDEMPOTENT = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True
)

DESTROY = ToolAnnotations(readOnlyHint=False, destructiveHint=True)
