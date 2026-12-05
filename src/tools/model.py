"""Model: the .mph document and its components.

This layer is the file and the top of the Model Builder tree — load, create, save,
clone, inspect, plus the components that everything else hangs off. It is not part
of the physics tree: parameters and functions live under ``global_``, everything
inside a component lives under ``geometry_`` / ``material_`` / ``physics_`` /
``mesh_``.

``model_inspect`` returns branch names only. Use ``audit_model`` when you need
properties, selections and nested features.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import mph
from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, READ, WRITE, WRITE_IDEMPOTENT
from ._common import fail, jtags, ok, require_model
from .session import session_manager
from ..utils.versioning import (
    generate_latest_path,
    generate_version_path,
    parse_version_info,
)


def _require_client():
    """Return ``(client, error)``."""
    if not session_manager.is_connected:
        return None, fail(
            "No active COMSOL session. Call session_start or session_connect first."
        )
    client = session_manager.client
    if client is None:
        return None, fail("The COMSOL client is not available; restart the session.")
    return client, None


def register(mcp: FastMCP) -> None:
    """Register the model_* tools."""

    @mcp.tool(annotations=WRITE)
    def model_load(file_path: str, set_current: bool = True) -> dict:
        """Load a COMSOL model from a .mph file.

        Args:
            file_path: Absolute or relative path to the .mph file
            set_current: Make the loaded model current (default True)

        Returns:
            Model name, absolute path and COMSOL version.
        """
        client, error = _require_client()
        if error:
            return error

        path = Path(file_path)
        if not path.exists():
            return fail(f"File not found: {file_path}")
        if path.suffix.lower() != ".mph":
            return fail(f"Not a .mph file: {file_path}")

        try:
            model = client.load(str(path.absolute()))
        except Exception as exc:
            return fail(
                f"Failed to load {file_path}: {exc}. The file may be corrupt, "
                "or built by a newer COMSOL version than the running session."
            )

        name = session_manager.add_model(model)
        if set_current:
            session_manager.set_current_model(name)

        return ok(model={
            "name": name,
            "file": str(path.absolute()),
            "comsol_version": model.version(),
            "is_versioned": parse_version_info(name) is not None,
            "version_info": parse_version_info(name),
        })

    @mcp.tool(annotations=WRITE)
    def model_create(name: Optional[str] = None,
                     set_current: bool = True) -> dict:
        """Create a new empty COMSOL model.

        The model has no component yet; ``model_create_component`` adds one and
        creates its geometry sequence in the same call.

        Args:
            name: Model name (auto-generated when omitted)
            set_current: Make the new model current (default True)

        Returns:
            Model name.
        """
        client, error = _require_client()
        if error:
            return error
        try:
            model = client.create(name)
        except Exception as exc:
            return fail(f"Failed to create model: {exc}")

        model_name = session_manager.add_model(model)
        if set_current:
            session_manager.set_current_model(model_name)
        return ok(model={"name": model_name, "is_new": True})

    @mcp.tool(annotations=WRITE)
    def model_create_component(
        component_name: str = "comp1",
        space_dimension: int = 3,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a component, together with its geometry sequence.

        A component is the container for geometry, materials, physics and mesh, and
        one must exist before any of those can be created. The space dimension is a
        property of the geometry sequence, which this tool creates and builds.

        Args:
            component_name: Component tag (default 'comp1')
            space_dimension: 1=1D, 2=2D, 3=3D, 20=2D axisymmetric
            model_name: Model name (default: current model)

        Returns:
            Component tag, geometry tag and space dimension.
        """
        model, error = require_model(model_name)
        if error:
            return error

        dimension_map = {1: (1, False), 2: (2, False), 3: (3, False), 20: (2, True)}
        if space_dimension not in dimension_map:
            return fail(
                f"Unsupported space dimension: {space_dimension}. "
                "Use 1, 2, 3, or 20 (2D axisymmetric)."
            )

        geom_dim, axisymmetric = dimension_map[space_dimension]
        try:
            java = model.java
            component = java.component().create(component_name, True)
            geometry_tag = f"{component_name}_geom"
            geometry = component.geom().create(geometry_tag, geom_dim)
            if axisymmetric:
                geometry.axisymmetric(True)
            geometry.run()
        except Exception as exc:
            return fail(
                f"Failed to create component '{component_name}': {exc}. "
                f"Existing components: {jtags(model.java.component().tags())}"
            )

        return ok(
            component=component_name,
            geometry=geometry_tag,
            space_dimension=space_dimension,
            axisymmetric=axisymmetric,
            model=model.name(),
        )

    @mcp.tool(annotations=WRITE)
    def model_save(
        model_name: Optional[str] = None,
        file_path: Optional[str] = None,
        format: Optional[str] = None,
    ) -> dict:
        """Save a model to disk.

        Args:
            model_name: Model name (default: current model)
            file_path: Target path (default: the model's own path)
            format: 'Comsol', 'Java', 'Matlab', or 'VBA' (default Comsol/.mph)

        Returns:
            Saved path and format.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            model.save(path=file_path, format=format)
        except Exception as exc:
            return fail(f"Failed to save model: {exc}")
        return ok(
            model=model.name(),
            saved_to=str(file_path or model.file()),
            format=format or "Comsol",
        )

    @mcp.tool(annotations=WRITE)
    def model_save_version(
        model_name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Save a timestamped version plus a ``_latest`` copy.

        Writes ``comsol_models/<model>/<model>_<timestamp>.mph`` and
        ``comsol_models/<model>/<model>_latest.mph``. Use this before a destructive
        or uncertain step.

        Args:
            model_name: Model name (default: current model)
            description: Optional note stored in the response

        Returns:
            Versioned path and latest path.
        """
        model, error = require_model(model_name)
        if error:
            return error
        name = model.name()
        try:
            versioned_path = generate_version_path(name)
            model.save(path=versioned_path)
            latest_path = generate_latest_path(name)
            model.save(path=latest_path)
        except Exception as exc:
            return fail(f"Failed to save version: {exc}")
        return ok(
            model=name,
            version_path=versioned_path,
            latest_path=latest_path,
            description=description,
        )

    @mcp.tool(annotations=READ)
    def model_list() -> dict:
        """List the models loaded in the COMSOL session.

        Returns:
            Models with name, file and COMSOL version, plus which is current.
        """
        if not session_manager.is_connected:
            return fail("No active COMSOL session.")
        current = session_manager.current_model
        entries = []
        for name, model in session_manager.models.items():
            entry = {"name": name, "is_current": name == current}
            try:
                entry["file"] = model.file()
                entry["comsol_version"] = model.version()
            except Exception:
                pass
            entries.append(entry)
        return ok(models=entries, count=len(entries), current_model=current)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def model_set_current(model_name: str) -> dict:
        """Make a loaded model current.

        Every tool that takes ``model_name`` defaults to the current model, so this
        is what switches the default target.

        Args:
            model_name: Model name

        Returns:
            The new current model.
        """
        if not session_manager.set_current_model(model_name):
            return fail(
                f"Model not found: {model_name}. "
                f"Loaded: {list(session_manager.models)}"
            )
        return ok(current_model=model_name)

    @mcp.tool(annotations=WRITE)
    def model_clone(
        model_name: Optional[str] = None,
        new_name: Optional[str] = None,
        set_current: bool = False,
    ) -> dict:
        """Clone a model for comparison or for a risky variant.

        Args:
            model_name: Model to clone (default: current model)
            new_name: Name for the clone (auto-generated when omitted)
            set_current: Make the clone current (default False)

        Returns:
            Original name, clone name and current model.
        """
        model, error = require_model(model_name)
        if error:
            return error
        client = session_manager.client
        if client is None:
            return fail("The COMSOL client is not available; restart the session.")
        try:
            java_model = model.java.createCopy()
            if new_name:
                java_model.label(new_name)
            cloned = mph.Model(java_model)
            clone_name = session_manager.add_model(cloned)
            if set_current:
                session_manager.set_current_model(clone_name)
        except Exception as exc:
            return fail(f"Failed to clone model: {exc}")
        return ok(
            original=model.name(),
            clone=clone_name,
            is_current=clone_name == session_manager.current_model,
        )

    @mcp.tool(annotations=DESTROY)
    def model_remove(model_name: str) -> dict:
        """Remove a model from memory.

        Unsaved changes are discarded. Call ``model_save`` first.

        Args:
            model_name: Model name

        Returns:
            Confirmation and the remaining current model.
        """
        if session_manager.remove_model(model_name):
            return ok(
                removed=model_name,
                current_model=session_manager.current_model,
            )
        return fail(
            f"Failed to remove model '{model_name}'. "
            f"Loaded: {list(session_manager.models)}"
        )

    @mcp.tool(annotations=READ)
    def model_list_components(model_name: Optional[str] = None) -> dict:
        """List the components in a model.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Component tags and labels.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            listing = model.java.component()
            components = [
                {
                    "name": str(component.tag()),
                    "label": str(component.label()),
                }
                for component in (
                    listing.get(i) for i in range(listing.size())
                )
                if component is not None
            ]
        except Exception as exc:
            return fail(f"Failed to list components: {exc}")
        return ok(components=components, count=len(components))

    @mcp.tool(annotations=READ)
    def model_inspect(model_name: Optional[str] = None) -> dict:
        """List every branch of a model's tree by name.

        Cheaper than ``audit_model`` because it reads names only. Use it to get
        oriented, then ``audit_model`` when you need properties and selections.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Branch names in Model Builder order, plus any reported problems.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            info = {
                "name": model.name(),
                "file": model.file(),
                "comsol_version": model.version(),
                "parameters": dict(model.parameters()) if model.parameters() else {},
                "functions": model.functions(),
                "components": model.components(),
                "geometries": model.geometries(),
                "selections": model.selections(),
                "physics": model.physics(),
                "multiphysics": model.multiphysics(),
                "materials": model.materials(),
                "meshes": model.meshes(),
                "studies": model.studies(),
                "solutions": model.solutions(),
                "datasets": model.datasets(),
                "plots": model.plots(),
                "exports": model.exports(),
                "modules": model.modules(),
            }
            problems = model.problems()
        except Exception as exc:
            return fail(f"Failed to inspect model: {exc}")
        result = ok(model=info)
        if problems:
            result["problems"] = problems
        return result
