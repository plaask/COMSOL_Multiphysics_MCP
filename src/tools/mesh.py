"""Mesh: Component ▸ Mesh.

A mesh sequence is bound to one geometry sequence and must be built after the
geometry is final, because meshing a stale geometry produces a mesh that does not
match the features.

``mesh_create`` both allocates a sequence (when none exists) and runs it, which is
what a modelling script normally wants; ``mesh_create_sequence`` only allocates,
for the case where the size and distribution features are added before the build.
"""

from __future__ import annotations

from typing import Optional

from mcp.server.fastmcp import FastMCP

from ._annotations import READ, WRITE
from ._common import fail, jtags, ok, require_model, resolve_component, resolve_geometry


def _safe_label(java_node):
    """Return a usable label, or None when COMSOL only returns replacement chars."""
    try:
        label = str(java_node.label())
        if label and "\ufffd" not in label:
            return label
    except Exception:
        pass
    return None


def _mesh_tags(component) -> list:
    """Return the tags of every mesh sequence in a component."""
    return jtags(component.mesh().tags())


def mesh_list_core(model, component_name: Optional[str] = None) -> dict:
    """List the mesh sequences, by tag, across one or all components."""
    java = model.java
    entries = []
    for component_tag in jtags(java.component().tags()):
        component = java.component(component_tag)
        if component_name and str(component.tag()) != component_name:
            continue
        for mesh_tag in _mesh_tags(component):
            mesh = component.mesh(mesh_tag)
            entry = {"tag": str(mesh.tag()), "component": str(component.tag())}
            label = _safe_label(mesh)
            if label:
                entry["label"] = label
            entries.append(entry)

    if component_name and not any(e["component"] == component_name for e in entries):
        if java.component(component_name) is None:
            return fail(
                f"Component not found: {component_name}. "
                f"Available: {jtags(java.component().tags())}"
            )
    return ok(meshes=entries, count=len(entries))


def mesh_create_sequence_core(model, mesh_name: str = "mesh1",
                              geometry_name: Optional[str] = None,
                              component_name: Optional[str] = None) -> dict:
    """Create a mesh sequence bound to a geometry."""
    try:
        component = resolve_component(model.java, component_name)
        geometry_tag = resolve_geometry(component, geometry_name)
    except ValueError as exc:
        return fail(str(exc))

    existing = _mesh_tags(component)
    if mesh_name in existing:
        return fail(
            f"Mesh sequence already exists: {mesh_name}.",
            available_meshes=existing,
        )
    try:
        mesh = component.mesh().create(mesh_name, geometry_tag)
    except Exception as exc:
        return fail(f"Failed to create mesh sequence '{mesh_name}': {exc}")
    return ok(mesh={
        "tag": str(mesh.tag()),
        "component": str(component.tag()),
        "geometry": geometry_tag,
    })


def mesh_create_core(model, mesh_name: Optional[str] = None,
                     geometry_name: Optional[str] = None,
                     component_name: Optional[str] = None,
                     auto_create: bool = True) -> dict:
    """Run one or all mesh sequences, creating a default one when needed."""
    try:
        component = resolve_component(model.java, component_name)
    except ValueError as exc:
        return fail(str(exc))

    existing = _mesh_tags(component)
    created = False

    if mesh_name:
        targets = [mesh_name]
        if mesh_name not in existing:
            if not auto_create:
                return fail(
                    f"Mesh sequence not found: {mesh_name}.",
                    available_meshes=existing,
                )
            try:
                geometry_tag = resolve_geometry(component, geometry_name)
                component.mesh().create(mesh_name, geometry_tag)
            except ValueError as exc:
                return fail(str(exc))
            created = True
    elif existing:
        targets = existing
    elif auto_create:
        try:
            geometry_tag = resolve_geometry(component, geometry_name)
            component.mesh().create("mesh1", geometry_tag)
        except ValueError as exc:
            return fail(str(exc))
        targets = ["mesh1"]
        created = True
    else:
        return fail(
            "No mesh sequences defined in the model. Call mesh_create_sequence or "
            "pass auto_create=True."
        )

    for target in targets:
        try:
            component.mesh(target).run()
        except Exception as exc:
            return fail(
                f"Mesh generation failed for '{target}': {exc}. Check the geometry "
                "build first (geometry_build), then the size features listed by "
                "mesh_info."
            )
    return ok(
        meshes=targets,
        component=str(component.tag()),
        auto_created=created,
        message=f"Mesh built: {', '.join(targets)}",
    )


def mesh_info_core(model, mesh_name: Optional[str] = None,
                   component_name: Optional[str] = None) -> dict:
    """Report one mesh sequence's features, geometry binding and statistics."""
    try:
        component = resolve_component(model.java, component_name)
    except ValueError as exc:
        return fail(str(exc))

    available = _mesh_tags(component)
    if not available:
        return fail("No mesh sequences in this component. Call mesh_create first.")

    target = mesh_name or available[0]
    if target not in available:
        return fail(f"Mesh not found: {target}.", available_meshes=available)

    mesh = component.mesh(target)
    features = []
    for feature_tag in jtags(mesh.feature().tags()):
        feature = mesh.feature(feature_tag)
        entry = {"tag": str(feature.tag())}
        try:
            entry["type"] = str(feature.getType())
        except Exception:
            pass
        label = _safe_label(feature)
        if label:
            entry["label"] = label
        features.append(entry)

    info = {
        "tag": target,
        "component": str(component.tag()),
        "features": features,
        "feature_count": len(features),
    }
    label = _safe_label(mesh)
    if label:
        info["label"] = label
    try:
        info["geometry"] = str(mesh.geom())
    except Exception:
        pass
    try:
        info["statistics"] = str(mesh.statistics())
    except Exception:
        pass
    return ok(mesh=info)


def register(mcp: FastMCP) -> None:
    """Register the mesh_* tools."""

    @mcp.tool(annotations=READ)
    def mesh_list(
        component_name: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """List mesh sequences by their COMSOL Java tag.

        Args:
            component_name: Component tag (default: every component)
            model_name: Model name (default: current model)

        Returns:
            Mesh tags with component and label.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return mesh_list_core(model, component_name=component_name)

    @mcp.tool(annotations=WRITE)
    def mesh_create_sequence(
        mesh_name: str = "mesh1",
        geometry_name: Optional[str] = None,
        component_name: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a mesh sequence without running it.

        Use this when size or distribution features must be configured before the
        mesh is built; otherwise ``mesh_create`` is the shorter path.

        Args:
            mesh_name: Mesh sequence tag (default 'mesh1')
            geometry_name: Geometry tag (default: first geometry)
            component_name: Component tag (default: first component)
            model_name: Model name (default: current model)

        Returns:
            Created mesh tag and the geometry it is bound to.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return mesh_create_sequence_core(model, mesh_name=mesh_name,
                                        geometry_name=geometry_name,
                                        component_name=component_name)

    @mcp.tool(annotations=WRITE)
    def mesh_create(
        mesh_name: Optional[str] = None,
        geometry_name: Optional[str] = None,
        component_name: Optional[str] = None,
        auto_create: bool = True,
        model_name: Optional[str] = None,
    ) -> dict:
        """Build a mesh, creating the sequence first when none exists.

        Args:
            mesh_name: Mesh sequence tag (default: every existing sequence, or
                'mesh1' when one has to be created)
            geometry_name: Geometry tag used when creating a sequence
            component_name: Component tag (default: first component)
            auto_create: Create a missing sequence instead of failing (default True)
            model_name: Model name (default: current model)

        Returns:
            The meshes that were built.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return mesh_create_core(model, mesh_name=mesh_name,
                                geometry_name=geometry_name,
                                component_name=component_name,
                                auto_create=auto_create)

    @mcp.tool(annotations=READ)
    def mesh_info(
        mesh_name: Optional[str] = None,
        component_name: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Report one mesh sequence: its features, geometry binding and statistics.

        Args:
            mesh_name: Mesh tag (default: first mesh)
            component_name: Component tag (default: first component)
            model_name: Model name (default: current model)

        Returns:
            Mesh tag, component, geometry, features and element statistics.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return mesh_info_core(model, mesh_name=mesh_name,
                              component_name=component_name)
