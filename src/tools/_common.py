"""Shared helpers for the tool layers.

Nothing here registers an MCP tool: this module is the single place for the
lookup, selection and response-envelope plumbing that the layer modules all need.
It depends only on `session_manager` and `mph`, never on a layer module, so any
layer can import it without creating a cycle.

Naming convention used across the package
-----------------------------------------
A tool name is `<layer>_<object>_<action>`. The first segment names the COMSOL
Model Builder branch the tool acts on. Topics (heat transfer, acoustics, PDE,
electrochemistry, ...) are parameter *values*, never name segments.

Response envelope
-----------------
Every tool returns the same shape:

    success            bool, required
    error              str, present iff success is False
    ...payload         layer-specific keys

Partially successful batch operations set success=False and add the per-item
detail under `failed` / `property_errors`. Build these with :func:`ok` and
:func:`fail` rather than writing the dicts by hand; ``fail`` rejects a call
without an actionable message.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Optional

from mph.node import cast as _mph_cast
from mph.node import get as _mph_get

from ._envelope import fail, ok
from .session import session_manager

__all__ = [
    # envelope (re-exported so layers import from one place)
    "ok",
    "fail",
    # model / node resolution
    "require_model",
    "resolve_component",
    "resolve_geometry",
    "resolve_geometry_node",
    "find_physics",
    "find_feature",
    "resolve_feature_path",
    "resolve_result_group",
    # selections
    "apply_selection",
    # java inspection
    "jtags",
    "jprops",
    "selection_info",
    "dump_node",
    "walk_features",
    "set_properties",
    "set_feature_properties",
    "apply_properties",
    "unique_tag",
    "readback",
]


# ---------------------------------------------------------------------------
# Response envelope
# ---------------------------------------------------------------------------

def ok(**payload: Any) -> dict:
    """Build a success envelope."""
    return {"success": True, **payload}


def fail(message: str, **payload: Any) -> dict:
    """Build a failure envelope.

    ``message`` must say what failed and what to do next; a bare exception
    repr is not actionable.
    """
    if not message or not str(message).strip():
        raise ValueError("fail() requires a non-empty error message")
    return {"success": False, "error": str(message), **payload}


# ---------------------------------------------------------------------------
# Model / node resolution
# ---------------------------------------------------------------------------

def require_model(model_name: Optional[str] = None):
    """Return ``(model, error)``; exactly one of the two is None."""
    model = session_manager.get_model(model_name)
    if model is None:
        return None, fail(
            f"Model not found: {model_name or 'no current model'}. "
            "Call model_load or model_create first, or model_list to see "
            "what is loaded."
        )
    return model, None


def resolve_component(java_model, component_name: Optional[str] = None):
    """Return an explicit component or the model's first component by tag."""
    if component_name:
        return java_model.component(component_name)
    components = java_model.component()
    if components.size() == 0:
        raise ValueError("No components defined in the model.")
    return java_model.component(str(components.tags()[0]))


def resolve_geometry(component, geometry_name: Optional[str] = None) -> str:
    """Return an explicit geometry tag or the component's first geometry."""
    if geometry_name:
        return geometry_name
    geometries = component.geom()
    if geometries.size() == 0:
        raise ValueError("No geometry found in component.")
    return str(geometries.tags()[0])


def resolve_geometry_node(model, geometry_name: Optional[str] = None,
                          component_name: Optional[str] = None):
    """Return ``(geometry_node, error)`` for the named or first geometry."""
    java_model = model.java
    try:
        component = resolve_component(java_model, component_name)
    except ValueError as exc:
        return None, fail(str(exc))
    if component is None:
        return None, fail(
            f"Component not found: {component_name}. "
            "Call model_create_component first."
        )

    if geometry_name:
        try:
            geometry = component.geom(geometry_name)
        except Exception:
            return None, fail(
                f"Geometry '{geometry_name}' not found in component "
                f"'{component.tag()}'. Available: {jtags(component.geom().tags())}"
            )
        if geometry is None:
            return None, fail(
                f"Geometry '{geometry_name}' not found in component "
                f"'{component.tag()}'."
            )
        return geometry, None

    tags = jtags(component.geom().tags())
    if not tags:
        return None, fail(
            "No geometry sequences in this component. Call geometry_create first."
        )
    return component.geom(tags[0]), None


def find_physics(java_model, physics_name: str):
    """Locate a physics interface by tag or (localized) label.

    Returns ``((component, physics) or None, available_labels)``.
    """
    available = []
    for component_tag in jtags(java_model.component().tags()):
        component = java_model.component(component_tag)
        for physics_tag in jtags(component.physics().tags()):
            node = component.physics(physics_tag)
            label = str(node.label())
            available.append(label)
            if str(node.tag()) == physics_name or label == physics_name:
                return (component, node), available
    return None, available


def find_feature(owner, ref: str):
    """Find a feature on an interface or parent feature by tag or label."""
    for tag in jtags(owner.feature().tags()):
        feature = owner.feature(tag)
        if tag == ref or str(feature.label()) == ref:
            return feature
    return None


def resolve_feature_path(container, path: str):
    """Walk a container down a ``a/b/c`` feature-tag path.

    Returns ``(node, parent_container, last_tag, error)``.
    """
    parts = [part.strip() for part in path.split("/") if part.strip()]
    if not parts:
        return None, None, None, fail("Empty feature path.")

    node = None
    listing = container.feature()
    for index, tag in enumerate(parts):
        try:
            node = listing.get(tag)
        except Exception:
            node = None
        if node is None:
            # `get` may raise or may return None depending on the node type; both
            # mean "not here", and neither may leak as an AttributeError below.
            try:
                siblings = jtags(listing.tags())
            except Exception:
                siblings = []
            walked = "/".join(parts[: index + 1])
            return None, None, None, fail(
                f"Feature '{tag}' not found at path '{walked}'. "
                f"Available here: {siblings}"
            )
        # Only descend when another segment follows. A leaf feature need not
        # expose feature() at all, and asking it for children on the last segment
        # raised AttributeError before this check existed.
        if index + 1 < len(parts):
            listing = node.feature()
    return node, container, parts[-1], None


_RESULT_GROUPS = {
    "numerical": lambda result: result.numerical(),
    "dataset": lambda result: result.dataset(),
    "export": lambda result: result.export(),
    "table": lambda result: result.table(),
}


def resolve_result_group(model, group: str):
    """Return ``(result_group_node, error)`` for a Results sub-branch."""
    if group not in _RESULT_GROUPS:
        return None, fail(
            f"group must be one of {sorted(_RESULT_GROUPS)}, got '{group}'."
        )
    return _RESULT_GROUPS[group](model.java.result()), None


# ---------------------------------------------------------------------------
# Selections
# ---------------------------------------------------------------------------

def apply_selection(java_node, selection, group: Optional[str] = None):
    """Apply a selection of entity numbers, ``'all'``, or a named selection.

    `group` picks one of a node's selection groups. Chamfer and Fillet take a
    ``point`` group and booleans take ``input`` / ``input2``; without a group the
    node's default selection is written.

    Returns ``{'selection': ...}`` on success or ``{'selection_error': str}``.
    """
    try:
        handle = java_node.selection(group) if group else java_node.selection()
        if selection == "all":
            handle.all()
            return {"selection": "all"}
        if isinstance(selection, str):
            handle.named(selection)
            return {"selection": f"named:{selection}"}
        entities = [int(x) for x in selection]
        handle.set(entities)
        return {"selection": entities}
    except Exception as exc:
        hint = ""
        if group:
            hint = (f" Group '{group}' may not exist on this node; Chamfer and "
                    "Fillet take 'point', booleans take 'input'/'input2'.")
        return {"selection_error": str(exc) + hint}


def apply_entity_selection(java_node, boundaries=None, domains=None,
                           edges=None, points=None, selection_name=None):
    """Apply an explicit per-level selection; returns ``(mode, value)``."""
    if selection_name:
        java_node.selection().named(selection_name)
        return "named", selection_name
    for mode, values in (
        ("domains", domains),
        ("boundaries", boundaries),
        ("edges", edges),
        ("points", points),
    ):
        if values:
            java_node.selection().set([int(v) for v in values])
            return mode, list(values)
    try:
        java_node.selection().all()
    except Exception:
        pass
    return "all", None


# ---------------------------------------------------------------------------
# Java node inspection
# ---------------------------------------------------------------------------

def jtags(arr) -> list:
    """Java ``String[]`` -> ``list[str]``."""
    return [str(arr[i]) for i in range(len(arr))]


def jprops(java) -> tuple[dict, list]:
    """Read every property of a node. Single failures are collected, not raised."""
    props: dict = {}
    failed: list = []
    if not hasattr(java, "properties"):
        return props, failed
    try:
        names = jtags(java.properties())
    except Exception as exc:
        return props, [f"properties(): {exc}"]
    for name in names:
        try:
            value = _mph_get(java, name)
            encoded = json.dumps(value, ensure_ascii=False, default=str)
            if len(encoded) > 400:  # truncate huge arrays (mesh coords etc.)
                value = f"<{len(encoded)} chars truncated>"
            props[name] = value
        except Exception as exc:
            failed.append(f"{name}: {exc}")
    return props, failed


def selection_info(java):
    """Resolve a node selection: named selection or manual entity numbers."""
    try:
        handle = java.selection()
    except Exception:
        return None
    try:
        named = str(handle.named())
        if named:
            return {"named": named}
    except Exception:
        pass
    for dim in (3, 2, 1, 0):
        try:
            entities = handle.entities(dim)
            if entities is not None and len(entities):
                return {"dim": dim, "entities": [int(x) for x in entities]}
        except Exception:
            continue
    return None


def dump_node(java, kind: str, with_selection: bool = True) -> dict:
    """Read tag/label/type/active/properties (and selection) of one node."""
    data: dict = {"kind": kind}
    try:
        data["tag"] = str(java.tag())
    except Exception:
        data["tag"] = "?"
    try:
        data["label"] = str(java.label())
    except Exception:
        data["label"] = "?"
    try:
        data["type"] = str(java.getType())
    except Exception:
        pass
    try:
        data["active"] = bool(java.isActive())
    except Exception:
        pass
    props, prop_failures = jprops(java)
    if props:
        data["props"] = props
    if prop_failures:
        data["prop_read_failures"] = prop_failures
    if with_selection:
        info = selection_info(java)
        if info:
            data["selection"] = info
    return data


def walk_features(container, errors: list) -> list:
    """Recursively walk a feature tree, collecting failures instead of raising."""
    output = []
    try:
        tags = jtags(container.feature().tags())
    except Exception as exc:
        errors.append(f"feature().tags(): {exc}")
        return output
    for tag in tags:
        try:
            feature = container.feature(tag)
            data = dump_node(feature, "feature")
            nested = walk_features(feature, errors)
            if nested:
                data["features"] = nested
            output.append(data)
        except Exception as exc:
            errors.append(f"feature {tag}: {exc}")
    return output


# ---------------------------------------------------------------------------
# Property writing
# ---------------------------------------------------------------------------

def set_properties(java, properties: dict) -> dict:
    """Set properties and report every rejection instead of swallowing it."""
    failures = {}
    for name, value in properties.items():
        try:
            java.set(name, value)
        except Exception as exc:
            failures[name] = str(exc)
    return failures


def apply_properties(java, properties: dict) -> dict:
    """Set properties; ``label`` is special-cased. Returns an applied/failed report."""
    applied, failed = [], []
    for name, value in properties.items():
        try:
            if name == "label":
                java.label(str(value))
            else:
                java.set(name, _mph_cast(value))
            applied.append(name)
        except Exception as exc:
            failed.append({"property": name, "error": str(exc)})
    return {"applied": applied, "failed": failed}


def readback(java, names: Iterable[str]) -> dict:
    """Read back the given property names for post-write verification."""
    values = {}
    for name in names:
        if name == "label":
            try:
                values["label"] = str(java.label())
            except Exception:
                pass
            continue
        try:
            values[name] = _mph_get(java, name)
        except Exception:
            pass
    return values


def unique_tag(listing, prefix: str) -> str:
    """Allocate a tag unique within a COMSOL feature listing."""
    try:
        return str(listing.uniqueTag(prefix))
    except Exception:
        existing = set(jtags(listing.tags()))
        index = 1
        while f"{prefix}{index}" in existing:
            index += 1
        return f"{prefix}{index}"


# Backwards-compatible aliases: the pre-refactor modules used these names.
set_feature_properties = set_properties
