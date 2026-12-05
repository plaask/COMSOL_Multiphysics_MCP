"""The node kernel: create, read, write and delete any Model Builder node by path.

Why this is a layer of its own
------------------------------
Every branch of the Model Builder tree offers the same four operations on the
nodes inside it. Done as one tool per branch, that is 22 tools that differ only
in how the path is walked — the bodies were already identical calls into
``_common`` (``apply_properties``, ``readback``, ``dump_node``,
``resolve_feature_path``). This module is the single implementation, and the
layer is named ``node`` rather than after a branch because it owns the action
axis that all branches share.

The path's first segment selects the branch, and the branch decides how the rest
of the path is walked:

    geometry/<geom>/<feature>/<sub>     Component ▸ Geometry
    physics/<iface>/<feature>/<sub>     Component ▸ Physics (and Multiphysics)
    result/<group>/<tag>                Results ▸ numerical|dataset|export|table
    solver/<sol>/<feature>/<sub>        Study ▸ Solver Configurations

A physics interface or a solver configuration can be addressed on its own, with
an empty remainder: ``physics/lb``, ``solver/sol1``.

Two things the branch layer still owns, because they are about *creating* rather
than addressing:

* ``physics_add`` — the geometry tag is required at create time, without it the
  interface is made at space dimension 0 and never initialises.
* ``physics_boundary_create`` — a batch of conditions with per-item selection,
  which is the shape a set of boundary conditions actually arrives in.

Both could be expressed as loops over ``node_create``; they stay because they
encode when *not* to use the node tools.
"""

from __future__ import annotations

from typing import Optional, Sequence, Union

from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, READ, WRITE, WRITE_IDEMPOTENT
from ._common import (
    apply_properties,
    apply_selection as _apply_selection,
    dump_node,
    fail,
    find_physics,
    jtags,
    ok,
    readback,
    require_model,
    resolve_feature_path,
    resolve_geometry_node,
    resolve_result_group,
    set_properties,
    unique_tag,
)
from . import physics_registry
BRANCHES = ("geometry", "physics", "result", "solver")

_PATH_DOC = """\
Path grammar — the first segment picks the branch:

  geometry/<geom>/<feature>       geometry/geom1/blk1
  physics/<iface>/<feature>/<sub> physics/lb/es2/er1
  result/<group>/<tag>            result/numerical/gev1
  solver/<sol>/<feature>          solver/sol1/t1

`<group>` is numerical, dataset, export or table. Leave the remainder empty to
address the container itself: physics/lb, solver/sol1, result/numerical."""


# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def _split(path: str) -> list:
    """Split a node path into its segments."""
    return [part.strip() for part in (path or "").split("/") if part.strip()]


def _container(model, segments: list):
    """Return ``(branch, container, rest, error)`` for a path.

    `container` is the branch's root node and `rest` the segments below it. The
    caller walks `rest` with `resolve_feature_path`, which already reports the
    siblings at whichever step failed.
    """
    if not segments:
        return None, None, None, fail(
            f"Empty path. {_PATH_DOC}"
        )

    branch = segments[0].lower()
    if branch not in BRANCHES:
        return None, None, None, fail(
            f"Unknown branch '{segments[0]}'. Use one of: {', '.join(BRANCHES)}."
        )

    if len(segments) < 2:
        return None, None, None, fail(
            f"Path '{'/'.join(segments)}' names a branch but no node. {_PATH_DOC}"
        )

    if branch == "geometry":
        geometry, error = resolve_geometry_node(model)
        if error:
            return None, None, None, error
        return branch, geometry, segments[2:], None

    if branch == "physics":
        context, available = find_physics(model.java, segments[1])
        if context is None:
            return None, None, None, fail(
                f"Physics interface not found: {segments[1]}. "
                f"Available: {available}. Call physics_list to see the interfaces."
            )
        _, physics = context
        return branch, physics, segments[2:], None

    if branch == "result":
        listing, error = resolve_result_group(model, segments[1])
        if error:
            return None, None, None, error
        return branch, listing, segments[2:], None

    # solver
    java = model.java
    available = jtags(java.sol().tags())
    if segments[1] not in available:
        return None, None, None, fail(
            f"Solver configuration not found: {segments[1]}. "
            f"Available: {available}. Call study_solutions to list them."
        )
    return branch, java.sol(segments[1]), segments[2:], None


def _walk(branch: str, container, rest: list):
    """Return ``(node, error)`` for the node a remainder addresses."""
    if not rest:
        return container, None
    if branch == "result":
        # A Results group is a flat listing; its nodes do not nest by tag path.
        tag = "/".join(rest)
        try:
            node = container.get(tag)
        except Exception:
            node = None
        if node is None:
            return None, fail(
                f"Result node not found: {tag}. Available: {jtags(container.tags())}"
            )
        return node, None
    node, _, _, error = resolve_feature_path(container, "/".join(rest))
    if error:
        return None, error
    return node, None


def _create_target(model, path: str):
    """Return ``(branch, owner, listing, error)`` for a create.

    `owner` is what COMSOL creates the node on, `listing` is what allocates a
    unique tag. Unlike a delete, an empty remainder is legal: it means "put the
    new node at this container's own level", which is how a feature is added to
    an interface — ``node_create("physics/cd1", node_type="ElectrodeSurface")``.
    """
    segments = _split(path)
    branch, root, rest, error = _container(model, segments)
    if error:
        return None, None, None, error
    if branch == "result":
        if len(rest) > 1:
            return None, None, None, fail(
                f"Results nodes are a flat listing: '{path}' has more than one "
                "segment below the group."
            )
        if rest:
            return None, None, None, fail(
                f"'{path}' names a Results node, not the group it lives in. "
                f"Create into the group: {segments[0]}/{segments[1]}."
            )
        return branch, root, root, None
    if not rest:
        return branch, root, root.feature(), None
    holder, _, _, path_error = resolve_feature_path(root, "/".join(rest))
    if path_error:
        return None, None, None, path_error
    return branch, holder, holder.feature(), None


def _delete_target(model, path: str):
    """Return ``(branch, listing, last_tag, error)`` for a delete.

    An empty remainder is an error: removing the container itself is
    ``physics_remove`` or ``result_node`` management, not a node deletion.
    """
    segments = _split(path)
    if not segments:
        return None, None, None, fail(f"Empty path. {_PATH_DOC}")
    branch, root, rest, error = _container(model, segments)
    if error:
        return None, None, None, error

    if not rest:
        return None, None, None, fail(
            f"Path '{path}' names a container, not a node. Append a tag: "
            f"{path}/<tag>."
        )

    if branch == "result":
        if len(rest) > 1:
            return None, None, None, fail(
                f"Results nodes are a flat listing: '{path}' has more than one "
                "segment below the group."
            )
        return branch, root, rest[0], None

    if len(rest) == 1:
        return branch, root.feature(), rest[0], None
    holder, _, _, path_error = resolve_feature_path(root, "/".join(rest[:-1]))
    if path_error:
        return None, None, None, path_error
    return branch, holder.feature(), rest[-1], None


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------

def _interface_type(branch: str, root, rest: list) -> Optional[str]:
    """The catalog id of a physics interface, for dimension resolution.

    COMSOL reports the interface type on the interface node itself, which is what
    the catalog keys on, so no caller argument is needed in the common case.
    """
    if branch != "physics":
        return None
    try:
        return str(root.getType())
    except Exception:
        return None


def create_core(model, path: str, node_type: str, tag: Optional[str] = None,
                properties: Optional[dict] = None,
                selection: Optional[Union[list, str]] = None,
                label: Optional[str] = None,
                type_hint: Optional[str] = None,
                dimension: Optional[int] = None) -> dict:
    """Create a node at a path and configure it."""
    branch, owner, listing, error = _create_target(model, path)
    if error:
        return error

    if branch == "physics":
        # The tag is allocated *after* the singleton check: a singleton returns
        # the instance COMSOL already made, and allocating first would leave a
        # gap in the numbering and misreport which node was reused.
        created, used_dim, used_tag, errors = _create_physics_node(
            model, owner, tag, node_type, type_hint, dimension, properties,
        )
        if created is None:
            schema = physics_registry.feature_schema(type_hint, node_type)
            if schema:
                hint = (
                    f"Catalog says '{node_type}' is a "
                    f"{schema.get('domainlevels') or '?'} feature "
                    f"(singleton={schema.get('singleton')}). "
                    f"Call catalog_features('{type_hint}') for its full entry."
                )
            elif type_hint:
                hint = (
                    f"'{node_type}' is not listed as a feature of '{type_hint}'. "
                    f"Call catalog_features('{type_hint}') to see the valid ids."
                )
            else:
                hint = (
                    f"No catalog entry for '{node_type}'. Call catalog_features "
                    "on the interface to see the valid feature ids."
                )
            return fail(
                f"Could not create '{node_type}' under '{path}'. "
                f"Errors: {'; '.join(errors)}",
                hint=hint,
            )
        return _finish_create(branch, path, used_tag, node_type, created,
                              used_dim, selection, label, properties)

    new_tag = tag or unique_tag(listing, node_type[:3].lower() or "node")
    try:
        if branch == "geometry":
            created = owner.feature().create(new_tag, node_type)
        else:
            created = owner.create(new_tag, node_type)
    except Exception as exc:
        return fail(
            f"Failed to create {node_type} as {new_tag} under '{path}': {exc}. "
            "Call catalog_layer with the branch's layer name for its type list."
        )
    return _finish_create(branch, path, new_tag, node_type, created, None,
                          selection, label, properties)


def _create_physics_node(model, physics, tag: Optional[str], node_type: str,
                         type_hint: Optional[str],
                         dimension: Optional[int],
                         properties: Optional[dict]):
    """Create a physics feature at the dimension the catalog says it needs.

    Many features only create at one specific entity dimension and COMSOL's error
    for the wrong one is opaque, so the catalog's answer is tried first and the
    remaining candidates are tried in turn.

    Returns ``(node, dimension, tag, errors)``.
    """
    interface_type = type_hint or _interface_type("physics", physics, [])

    if physics_registry.is_singleton(interface_type, node_type):
        for candidate in jtags(physics.feature().tags()):
            existing = physics.feature(candidate)
            try:
                if str(existing.getType()) == node_type:
                    if properties:
                        set_properties(existing, properties)
                    return existing, "reused", candidate, []
            except Exception:
                continue

    if dimension is not None:
        candidates = [int(dimension)]
    else:
        try:
            component_tag = jtags(model.java.component().tags())[0]
            component = model.java.component(component_tag)
            geometry_tag = jtags(component.geom().tags())[0]
            space_dim = int(component.geom(geometry_tag).getSDim())
            base_dim = space_dim - 1
        except Exception:
            space_dim, base_dim = 3, 2
        candidates = physics_registry.candidate_dimensions(
            interface_type, node_type, base_dim=base_dim, space_dim=space_dim,
        )

    new_tag = tag or unique_tag(physics.feature(), node_type[:3].lower())
    errors = []
    for candidate in candidates:
        try:
            created = physics.create(new_tag, node_type, int(candidate))
            return created, candidate, new_tag, []
        except Exception as exc:
            errors.append(f"dim {candidate}: {str(exc).splitlines()[0][:110]}")

    if dimension is None:
        try:
            return physics.create(new_tag, node_type), "global", new_tag, []
        except Exception as exc:
            errors.append(f"global: {str(exc).splitlines()[0][:110]}")
    return None, None, None, errors


def _finish_create(branch: str, path: str, tag: str, node_type: str, created,
                   dimension, selection, label, properties) -> dict:
    """Apply the selection and label, then read the node back."""
    report = {"success": True, "path": f"{path}/{tag}", "tag": tag,
              "type": node_type}
    if dimension is not None:
        report["dimension"] = dimension

    if selection is not None:
        applied = _apply_selection(created, selection)
        if "selection_error" in applied:
            report["selection_error"] = applied["selection_error"]
            report["success"] = False
        else:
            report["selection"] = applied.get("selection")
    if label:
        created.label(str(label))

    failures = set_properties(created, properties) if properties else {}
    if failures:
        report["success"] = False
        report["property_errors"] = failures
        report["hint"] = (
            "Some properties were rejected. Call node_get with "
            "properties_only=True to list the names this feature accepts."
        )
    report["node"] = dump_node(created, branch, with_selection=True)
    return report


def get_core(model, path: str, deep: bool = False,
             property_group: Optional[str] = None,
             properties_only: bool = False) -> dict:
    """Read one node, its interface property group, or its property names."""
    segments = _split(path)
    branch, root, rest, error = _container(model, segments)
    if error:
        return error

    if property_group is not None:
        group, error = _property_group(root, property_group, path)
        if error:
            return error
        values, count = _group_values(group)
        return ok(path=path, property_group=property_group,
                  properties=values, count=count)

    node, error = _walk(branch, root, rest)
    if error:
        return error

    if properties_only:
        try:
            names = sorted(str(name) for name in node.properties())
        except Exception as exc:
            return fail(
                f"Failed to list properties of '{path}': {exc}. "
                "Call catalog_features on the interface for the schema."
            )
        return ok(path=path, properties=names, count=len(names))

    data = dump_node(node, branch, with_selection=True)
    result = ok(path=path, node=data)
    if deep:
        children, errors = _walk_children(node, branch)
        if children:
            result["node"]["children"] = children
        if errors:
            result["read_errors"] = errors
    return result


def _walk_children(node, branch: str) -> tuple[list, list]:
    """Read every nested feature of a node."""
    from ._common import walk_features

    errors: list = []
    if not hasattr(node, "feature"):
        return [], errors
    return walk_features(node, errors), errors


def _property_group(root, group_name: str, path: str):
    """Return ``(group_node, error)`` for an interface-level property group."""
    try:
        group = root.prop(group_name)
        if group is None:
            raise ValueError("no such group")
    except Exception as exc:
        available = []
        try:
            available = jtags(root.prop().tags())
        except Exception:
            pass
        return None, fail(
            f"Property group '{group_name}' not found on '{path}': {exc}. "
            f"Available groups: {available}"
        )
    return group, None


def _group_values(group) -> tuple[dict, int]:
    """Read the setable properties of a property group."""
    skipped = ("minput_", "showPhysics", "StudyStep", "pairContrib", "constraint",
               "item.")
    values = {}
    for name in (str(n) for n in group.properties()):
        if name.startswith(skipped):
            continue
        try:
            values[name] = str(group.getString(name))
        except Exception:
            values[name] = None
    return values, len(values)


def set_core(model, path: str, properties: Optional[dict] = None,
             selection: Optional[Union[list, str]] = None,
             selection_group: Optional[str] = None,
             enabled: Optional[bool] = None,
             property_group: Optional[str] = None) -> dict:
    """Write properties, a selection, an active flag, or a property group."""
    segments = _split(path)
    branch, root, rest, error = _container(model, segments)
    if error:
        return error

    if property_group is not None:
        return _set_group(root, property_group, path, properties, selection,
                          enabled)

    target, error = _walk(branch, root, rest)
    if error:
        return error

    report: dict = {"success": True, "path": path}
    wrote = False

    if selection is not None:
        applied = _apply_selection(target, selection, selection_group)
        if "selection_error" in applied:
            return fail(
                f"Failed to set the selection of '{path}': "
                f"{applied['selection_error']}. Check the entity numbers with "
                "geometry_boundary_info."
            )
        report["selection"] = applied.get("selection")
        if selection_group:
            report["selection_group"] = selection_group
        wrote = True

    if enabled is not None:
        try:
            target.active(bool(enabled))
            report["active"] = bool(target.isActive())
        except Exception as exc:
            return fail(f"Failed to set the active flag of '{path}': {exc}")
        wrote = True

    if properties:
        written = apply_properties(target, properties)
        report["applied"] = written["applied"]
        if written["failed"]:
            report["failed"] = written["failed"]
            report["property_errors"] = written["failed"]
            report["success"] = False
            report["hint"] = (
                "Some properties were rejected. Call node_get with "
                "properties_only=True to list the names this node accepts."
            )
        values = readback(target, written["applied"])
        if values:
            report["readback"] = values
        wrote = True

    if not wrote:
        return fail(
            f"Nothing to set on '{path}'. Pass properties, selection, enabled, "
            "or property_group."
        )
    return report


def _set_group(root, group_name: str, path: str, properties: Optional[dict],
               selection, enabled) -> dict:
    """Write an interface-level property group.

    A group is not a node: it is written with its own ``set`` and read back with
    ``getString``, and neither a selection nor an active flag applies to it.
    """
    group, error = _property_group(root, group_name, path)
    if error:
        return error

    if selection is not None or enabled is not None:
        return fail(
            f"'{path}' addresses the property group '{group_name}', which takes "
            "neither a selection nor an active flag. Address the feature itself "
            "for those."
        )
    if not properties:
        return fail(
            f"Nothing to set on group '{group_name}'. Pass properties."
        )

    failures = set_properties(group, properties)
    updated = {}
    for name in properties:
        try:
            updated[name] = str(group.getString(name))
        except Exception:
            updated[name] = None

    report = ok(path=path, property_group=group_name, requested=properties,
                readback=updated)
    if failures:
        report["success"] = False
        report["property_errors"] = failures
        report["hint"] = (
            f"Some names were rejected. Read the group with "
            f'node_get("{path}", property_group="{group_name}") to list them.'
        )
    return report


def delete_core(model, path: str) -> dict:
    """Remove a node from its listing."""
    branch, listing, last_tag, error = _delete_target(model, path)
    if error:
        return error

    try:
        listing.remove(last_tag)
    except Exception as exc:
        return fail(
            f"Failed to remove '{path}': {exc}. "
            f"Available here: {jtags(listing.tags())}"
        )

    remaining = jtags(listing.tags())
    result = ok(removed=path, remaining=remaining)
    if branch == "geometry":
        result["note"] = (
            "The sequence rebuilds on geometry_build; boundary numbers may change, "
            "so re-check them with geometry_boundary_info before reusing a "
            "numeric selection."
        )
    return result


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the node_* tools."""

    @mcp.tool(annotations=WRITE)
    def node_create(
        path: str,
        node_type: str,
        tag: Optional[str] = None,
        properties: Optional[dict] = None,
        selection: Optional[Union[list, str]] = None,
        label: Optional[str] = None,
        type_hint: Optional[str] = None,
        dimension: Optional[int] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """

        Create a node at a path.

        The path names the parent; the new node goes inside it.

            node_create(path="geometry/geom1", node_type="Block",
                        properties={"size": ["1", "2", "3"]})
            node_create(path="physics/lb", node_type="ElectrodeSurface",
                        selection=[2, 3])
            node_create(path="result/numerical", node_type="Global",
                        properties={"expr": "T"})

        For the physics branch the entity dimension is taken from the offline
        catalog — many features only create at one dimension and COMSOL's error
        for the wrong one is opaque — and a singleton feature reuses the default
        instance the interface already ships instead of failing on a duplicate.

        Args:
            path: Parent path, i.e. a branch and the container, not the new node
            node_type: COMSOL type name, e.g. "Block", "ElectrodeReaction",
                "Global"
            tag: New node's tag (auto-generated when omitted)
            properties: ``{property: value}`` written after creation
            selection: Entity numbers, "all", or a named-selection tag
            label: Display label
            type_hint: Physics interface id, for dimension and singleton lookup
                when the interface's own type cannot be read
            dimension: Entity dimension override; normally left to the catalog
        """
        model, error = require_model(model_name)
        if error:
            return error
        return create_core(model, path, node_type, tag=tag,
                           properties=properties, selection=selection,
                           label=label, type_hint=type_hint,
                           dimension=dimension)

    @mcp.tool(annotations=READ)
    def node_get(
        path: str,
        deep: bool = False,
        properties_only: bool = False,
        property_group: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """

        Read a node: its state, its children, its property names or a group.

        Four reads in one because they differ only in how much of the same node
        is returned. ``deep`` walks the nested features — this is what shows a
        disabled boundary condition, the usual reason one "has no effect".
        ``properties_only`` returns just the accepted property names, which is
        what a caller needs before writing to an unfamiliar feature.
        ``property_group`` reads an interface-level group instead of a feature,
        e.g. ``node_get("physics/lb", property_group="BatterySettings")``.

        Args:
            path: Node path, or any container path to read the container itself
            deep: Walk nested features (default False)
            properties_only: Return only the sorted property names
            property_group: Read this interface-level property group instead
        """
        model, error = require_model(model_name)
        if error:
            return error
        return get_core(model, path, deep=deep,
                        property_group=property_group,
                        properties_only=properties_only)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def node_set(
        path: str,
        properties: Optional[dict] = None,
        selection: Optional[Union[list, str]] = None,
        selection_group: Optional[str] = None,
        enabled: Optional[bool] = None,
        property_group: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """

        Write a node: properties, a selection, an active flag or a group.

        Every written property is read back. Rejected names are always reported
        rather than swallowed — a node that exists but silently ignored its value
        is worse than a failed call.

        A selection replaces the node's entity set; a node whose selection no
        longer covers its solve domain stops contributing to the solution, and
        ``enabled=False`` takes it out of the solve without deleting it.

        Args:
            path: Node path
            properties: ``{property: value}``; the key "label" renames the node
            selection: Entity numbers, "all", or a named-selection tag
            selection_group: Write into this selection group instead of the
                node's default; Chamfer and Fillet take "point", booleans take
                "input"/"input2"
            enabled: False to exclude the node from the solve, True to include it
            property_group: Write into this interface-level property group
        """
        model, error = require_model(model_name)
        if error:
            return error
        return set_core(model, path, properties=properties,
                        selection=selection, selection_group=selection_group,
                        enabled=enabled, property_group=property_group)

    @mcp.tool(annotations=DESTROY)
    def node_delete(path: str, model_name: Optional[str] = None) -> dict:
        """

        Remove a node, which is destructive to the in-memory model.

        Save a version first when the node is not reproducible from a script.
        Deleting a geometry feature leaves the built geometry stale until
        ``geometry_build`` runs again, and that rebuild can renumber boundaries.

        Args:
            path: Node path
        """
        model, error = require_model(model_name)
        if error:
            return error
        return delete_core(model, path)
