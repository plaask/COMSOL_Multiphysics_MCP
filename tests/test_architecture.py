"""Guards on the tool architecture itself.

These tests fail when the layer structure drifts: a tool whose name does not match
its owning module, a topic leaking into a tool name, a response without the shared
envelope, or a tool registered without annotations. They run without COMSOL —
everything here is static inspection of the registered tool table.
"""

from __future__ import annotations

import collections
import inspect
import re

import pytest

from src.tools import LAYERS
from tests.conftest import FakeMCP, register_all

# The twelve layers, in Model Builder order. `session`, `model`, `node`, `catalog`,
# `audit` and `docs` are not branches of the tree but are still single-purpose
# domains. `node` owns the action axis that every branch shares.
LAYER_NAMES = [
    "session", "model", "global", "geometry", "material",
    "physics", "mesh", "study", "result", "node", "catalog", "audit", "docs",
]

EXPECTED_TOTAL = 83

# Topic words that must never appear as a tool-name segment: a topic is a value of
# `physics_type`, not a layer.
FORBIDDEN_IN_NAMES = ("electro", "acoustic", "thermal", "laminar", "pde", "battery")


@pytest.fixture(scope="module")
def registered():
    """Register every layer once and return (tools, annotations)."""
    mcp = FakeMCP()
    register_all(mcp)
    return mcp.tools, mcp.annotations


def test_tool_count(registered):
    tools, _ = registered
    assert len(tools) == EXPECTED_TOTAL, (
        f"expected {EXPECTED_TOTAL} tools, got {len(tools)}: {sorted(tools)}"
    )


def test_every_name_is_layer_prefixed(registered):
    tools, _ = registered
    pattern = re.compile(r"^(" + "|".join(LAYER_NAMES) + r")_[a-z][a-z0-9_]*$")
    bad = [name for name in tools if not pattern.match(name)]
    assert not bad, f"tool names outside the layer scheme: {bad}"


def test_no_topic_words_in_names(registered):
    tools, _ = registered
    leaks = [
        name for name in tools
        if any(word in name for word in FORBIDDEN_IN_NAMES)
    ]
    assert not leaks, (
        f"topic words leaked into tool names (they belong in physics_type): {leaks}"
    )


def test_one_namespace_per_module(registered):
    """Every prefix maps to exactly one source module."""
    tools, _ = registered
    module_of = collections.defaultdict(set)
    for name, function in tools.items():
        prefix = name.split("_")[0]
        module_of[prefix].add(inspect.getmodule(function).__name__.rsplit(".", 1)[-1])

    crossed = {
        prefix: modules
        for prefix, modules in module_of.items()
        if len(modules) > 1
    }
    assert not crossed, f"namespaces spanning several modules: {crossed}"


def test_namespaces_cover_every_layer(registered):
    tools, _ = registered
    prefixes = {name.split("_")[0] for name in tools}
    assert prefixes == set(LAYER_NAMES), (
        f"missing layers: {set(LAYER_NAMES) - prefixes}; "
        f"unexpected: {prefixes - set(LAYER_NAMES)}"
    )


def test_every_tool_is_annotated(registered):
    _, annotations = registered
    missing = [name for name, ann in annotations.items() if ann is None]
    assert not missing, f"tools registered without annotations: {missing}"

    no_read_only = [
        name for name, ann in annotations.items() if ann.readOnlyHint is None
    ]
    assert not no_read_only, (
        f"annotations without an explicit readOnlyHint: {no_read_only}"
    )


def test_destructive_tools_are_marked(registered):
    """Every *_delete / *_remove / *_cancel tool must be flagged destructive."""
    _, annotations = registered
    wrong = []
    for name, ann in annotations.items():
        action = name.split("_")[-1]
        if action in ("delete", "remove", "cancel"):
            if not ann.destructiveHint or ann.readOnlyHint:
                wrong.append(name)
    assert not wrong, f"destructive tools not marked as such: {wrong}"


def test_read_tools_do_not_mutate_flags(registered):
    """Read-annotated tools must not also claim destructive behaviour."""
    _, annotations = registered
    wrong = [
        name for name, ann in annotations.items()
        if ann.readOnlyHint and ann.destructiveHint
    ]
    assert not wrong, f"tools marked both read-only and destructive: {wrong}"


def test_annotations_survive_serialisation():
    """The hints must reach the client under their protocol names.

    Passing snake_case keyword arguments to `ToolAnnotations` does not raise —
    `extra="allow"` stores them beside the real fields — so the presets can look
    correct in Python while every tool ships with `readOnlyHint: null`. This
    asserts the serialised form a client actually reads.
    """
    from tests.conftest import FakeMCP
    from src.tools._annotations import DESTROY, READ, WRITE, WRITE_IDEMPOTENT

    for preset in (READ, WRITE, WRITE_IDEMPOTENT, DESTROY):
        payload = preset.model_dump(by_alias=True, exclude_none=True)
        assert "readOnlyHint" in payload, (
            f"{preset!r} serialises to {payload}, which carries no readOnlyHint"
        )
        leftovers = {
            key for key in preset.model_extra or {}
            if key in ("read_only_hint", "destructive_hint", "idempotent_hint")
        }
        assert not leftovers, (
            f"snake_case names landed in model_extra instead of the real fields: "
            f"{leftovers}"
        )


def test_layers_register_in_tree_order():
    """`LAYERS` order must match the documented build order."""
    modules = []
    for register in LAYERS:
        module = inspect.getmodule(register)
        modules.append(module.__name__.rsplit(".", 1)[-1])

    expected = [
        "session", "model", "global_defs", "geometry", "material",
        "physics", "mesh", "study", "result", "node", "catalog", "audit",
        "embedded",
    ]
    assert modules == expected, (
        f"registration order drifts from the Model Builder order: {modules}"
    )


def test_no_duplicate_tool_names(registered):
    """A name registered twice would silently shadow the first implementation."""
    mcp = FakeMCP()
    collisions = []
    original = mcp.tool

    def tracking_tool(name=None, **kwargs):
        decorator = original(name=name, **kwargs)

        def wrapped(function):
            registered_name = name or function.__name__
            if registered_name in mcp.tools:
                collisions.append(registered_name)
            return decorator(function)

        return wrapped

    mcp.tool = tracking_tool
    register_all(mcp)
    assert not collisions, f"tool names registered more than once: {collisions}"


# --- documentation stays in sync -------------------------------------------

DOC_FILES = [
    "README.md",
    "README_CN.md",
    "src/knowledge/prompts/workflow.md",
    "src/knowledge/prompts/physics_guide.md",
    "src/knowledge/prompts/electrochemistry.md",
]

# Identifiers that match the layer-prefixed pattern but are parameters, variables
# or module names rather than tools.
_NOT_TOOLS = {
    "model_name", "model_resources", "geometry_name", "geometry_final",
    "mesh_name", "physics_name", "physics_tag", "physics_type",
    "physics_configured", "study_name", "study_type", "study_solved",
    "result_final", "result_value",
    # module names that share a layer prefix
    "global_defs", "physics_registry", "model_resources",
}

_TOOL_LIKE = re.compile(
    r"\b((?:session|model|global|geometry|material|physics|mesh|study|"
    r"result|catalog|audit|docs)_[a-z][a-z0-9_]*)\b"
)


@pytest.mark.parametrize("document", DOC_FILES)
def test_documentation_only_names_existing_tools(document):
    """A doc that names a tool that no longer exists is worse than no doc."""
    import pathlib

    path = pathlib.Path(document)
    if not path.exists():
        pytest.skip(f"{document} is not present")

    registered = set(_registered_tool_names())
    mentioned = {
        match.group(0)
        for match in _TOOL_LIKE.finditer(path.read_text(encoding="utf-8"))
    }
    unknown = sorted(mentioned - _NOT_TOOLS - registered)
    assert not unknown, (
        f"{document} refers to tools that do not exist: {unknown}. "
        "Run scripts/rename_docs_to_layers.py after renaming a tool."
    )


def _registered_tool_names():
    mcp = FakeMCP()
    return register_all(mcp).keys()


# --- helpers must not be shadowed by the tools that wrap them --------------

def test_tool_bodies_do_not_shadow_module_helpers(registered):
    """A nested tool whose name matches a module-level function hides it.

    `catalog_info` was both a module helper and a nested tool, so the tool called
    itself and blew the recursion limit. The helper is now `coverage_summary`,
    and this test fails if the pattern comes back.
    """
    import ast
    import pathlib

    offenders = []
    for path in sorted(pathlib.Path("src/tools").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module_functions = {
            node.name for node in tree.body if isinstance(node, ast.FunctionDef)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for inner in node.body:
                if not isinstance(inner, ast.FunctionDef):
                    continue
                if inner.name in module_functions:
                    offenders.append(f"{path.name}: {inner.name}")

    assert not offenders, (
        "these nested tools shadow a module-level function of the same name, so "
        f"calling one recurses into itself: {offenders}"
    )


def test_no_tool_recurses_into_itself(registered):
    """No tool may hit the recursion limit on a bare call.

    Tools that need a model return a model-not-found error, which is fine; what
    must not happen is RecursionError from a name collision. The `docs_*` tools
    are skipped because importing them pulls in the embedding model.
    """
    tools, _ = registered
    recursion = []
    for name, function in tools.items():
        if name.startswith("docs_"):
            continue
        try:
            function()
        except RecursionError:
            recursion.append(name)
        except Exception:
            # missing arguments or no model: expected without a live session
            continue
    assert not recursion, f"tools recurse into themselves: {recursion}"
