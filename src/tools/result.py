"""Results: Data Sets, Derived Values, Plots and Export.

Everything here reads or manipulates the Results branch of the Model Builder tree.
Nothing in this layer changes the physics, the mesh or the solution — the worst a
tool here can do is delete a postprocessing node.

A "result node" is a child of one of four group listings:

    numerical   Derived Values (Global, IntSurface, AveBoundary, MaxLine, ...)
    dataset     Data Sets (Surface, Mirror, Clip3D, Revolution2D, ...)
    export      Export (Data, Image, Animation)
    table       Tables

Evaluation and export operate on those nodes: an export node decides what is
written and in which format, so a single ``result_export`` covers data files and
images alike.
"""

from __future__ import annotations

from typing import Optional, Union

from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, READ, WRITE, WRITE_IDEMPOTENT
from ._common import (
    apply_properties,
    apply_selection,
    dump_node,
    fail,
    jtags,
    ok,
    readback,
    require_model,
    resolve_result_group,
    unique_tag,
)


# ---------------------------------------------------------------------------
# Derived values / data sets / exports / tables (result nodes)
# ---------------------------------------------------------------------------

def node_create_core(model, group: str, node_type: str,
                     tag: Optional[str] = None,
                     properties: Optional[dict] = None,
                     selection: Optional[Union[list, str]] = None) -> dict:
    """Create one node under a Results group."""
    listing, error = resolve_result_group(model, group)
    if error:
        return error

    tag = tag or unique_tag(listing, node_type[:3].lower())
    try:
        listing.create(tag, node_type)
    except Exception as exc:
        return fail(
            f"Failed to create {group}/{tag} of type {node_type}: {exc}. "
            f'Call catalog_layer("{group}") for this install\'s node types.'
        )

    report = ok(group=group, tag=tag, type=node_type)
    try:
        node = listing.get(tag)
        if selection is not None:
            report.update(apply_selection(node, selection))
        if properties:
            report["set"] = apply_properties(node, properties)
            if report["set"]["failed"]:
                report["success"] = False
                report["property_errors"] = report["set"]["failed"]
        report["node"] = dump_node(node, group, with_selection=True)
    except Exception as exc:
        report["warning"] = f"Created, but the post-create read failed: {exc}"
    return report


def node_set_core(model, group: str, tag: str, properties: dict) -> dict:
    """Set properties on an existing Results node."""
    listing, error = resolve_result_group(model, group)
    if error:
        return error
    try:
        node = listing.get(tag)
    except Exception:
        return fail(
            f"Node not found: {group}/{tag}. "
            f"Available: {jtags(listing.tags())}"
        )
    report = apply_properties(node, properties)
    report["success"] = not report["failed"]
    report["path"] = f"{group}/{tag}"
    if report["failed"]:
        report["property_errors"] = report["failed"]
    values = readback(node, report["applied"])
    if values:
        report["readback"] = values
    return report


def node_delete_core(model, group: str, tag: str) -> dict:
    """Remove a Results node."""
    listing, error = resolve_result_group(model, group)
    if error:
        return error
    try:
        listing.remove(tag)
        return ok(removed=f"{group}/{tag}")
    except Exception as exc:
        return fail(
            f"Failed to remove {group}/{tag}: {exc}. "
            f"Available: {jtags(listing.tags())}"
        )


def numerical_evaluate_core(model, numerical_tag: str,
                            unit: Optional[str] = None) -> dict:
    """Evaluate a Derived Values node."""
    numerical = model.java.result().numerical()
    try:
        node = numerical(numerical_tag)
    except Exception:
        return fail(
            f"Numerical node not found: {numerical_tag}. "
            f"Available: {jtags(numerical.tags())}"
        )
    try:
        if unit:
            node.set("unit", unit)
        real = node.getReal()
        values = (
            [float(real[i]) for i in range(len(real))]
            if hasattr(real, "__len__") else [float(real)]
        )
    except Exception as exc:
        return fail(
            f"Evaluation failed: {exc}. A missing solution is the usual cause — "
            "call study_solve first."
        )

    result = ok(tag=numerical_tag, values=values, unit=unit or None)
    if not values:
        result["note"] = (
            "Empty result: the referenced dataset has no computed solution. "
            "Call study_solve first."
        )
    return result


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def evaluate_core(model, expression, unit: Optional[str] = None,
                  dataset: Optional[str] = None, inner=None, outer=None) -> dict:
    """Evaluate expressions on a solution dataset."""
    import numpy as np

    try:
        result = model.evaluate(
            expression, unit=unit, dataset=dataset, inner=inner, outer=outer
        )
    except Exception as exc:
        return fail(
            f"Failed to evaluate {expression!r}: {exc}. "
            "Check the expression names with catalog_variables and that a study "
            "has been solved."
        )

    if isinstance(result, np.ndarray):
        value = float(result) if result.ndim == 0 else result.tolist()
    elif isinstance(result, (list, tuple)):
        value = [v.tolist() if hasattr(v, "tolist") else v for v in result]
    else:
        value = result

    return ok(
        expression=expression,
        unit=unit,
        dataset=dataset,
        value=value,
        shape=getattr(result, "shape", None),
    )


def global_evaluate_core(model, expression: str, unit: Optional[str] = None,
                        dataset: Optional[str] = None) -> dict:
    """Evaluate a global expression to a single scalar."""
    import numpy as np

    try:
        result = model.evaluate(expression, unit=unit, dataset=dataset)
    except Exception as exc:
        return fail(
            f"Failed to evaluate {expression!r}: {exc}. Global expressions "
            "include intop1(T), maxop1(T), and derived values such as "
            "2*es.intWe/U^2."
        )

    if isinstance(result, np.ndarray):
        value = float(result.flatten()[0])
    else:
        value = float(result)
    return ok(expression=expression, unit=unit, value=value)


def inner_values_core(model, dataset: Optional[str] = None) -> dict:
    """Return inner solution indices and values (time steps, frequency, ...)."""
    try:
        indices, values = model.inner(dataset)
    except Exception as exc:
        return fail(
            f"Failed to read inner values: {exc}. "
            "Call result_datasets to see the available dataset tags."
        )
    return ok(
        dataset=dataset,
        indices=indices.tolist() if hasattr(indices, "tolist") else list(indices),
        values=values.tolist() if hasattr(values, "tolist") else list(values),
        count=len(values),
    )


def outer_values_core(model, dataset: Optional[str] = None) -> dict:
    """Return outer solution indices and values (parametric sweep cases)."""
    try:
        indices, values = model.outer(dataset)
    except Exception as exc:
        return fail(
            f"Failed to read outer values: {exc}. "
            "Call result_datasets to see the available dataset tags."
        )
    return ok(
        dataset=dataset,
        indices=indices.tolist() if hasattr(indices, "tolist") else list(indices),
        values=values.tolist() if hasattr(values, "tolist") else list(values),
        count=len(values),
    )


def interpolate_core(model, expressions, coords, dataset: Optional[str] = None,
                     unit: Optional[str] = None, inner=None) -> dict:
    """Evaluate expressions at arbitrary coordinates (mphinterp equivalent).

    Implementation note: the full field is pulled via model.evaluate (mesh nodes,
    reliable) and interpolated client-side with scipy. Server-side at()/Interp
    node approaches break on some frames; this does not.
    """
    import numpy as np
    from scipy.interpolate import LinearNDInterpolator

    if isinstance(expressions, str):
        expressions = [expressions]

    try:
        component_tag = str(model.java.component().tags()[0])
        geometry_tag = str(model.java.component(component_tag).geom().tags()[0])
        geometry = model.java.component(component_tag).geom(geometry_tag)
        space_dim = int(geometry.getSDim())
        try:
            length_unit = str(geometry.lengthUnit())
        except Exception:
            length_unit = "m"
    except Exception:
        space_dim, length_unit = 2, "m"

    factor = {
        "mm": 1e-3, "cm": 1e-2, "m": 1.0, "um": 1e-6,
        "dm": 1e-1, "nm": 1e-9, "in": 0.0254,
    }.get(length_unit, 1.0)

    if coords and len(coords[0]) != space_dim:
        return fail(
            f"Each point needs {space_dim} coordinates (the model space "
            f"dimension), got {len(coords[0])}."
        )

    dataset_label = None
    if dataset is not None:
        try:
            dataset_label = str(model.java.result().dataset(dataset).label())
        except Exception:
            return fail(f"Dataset not found: {dataset}")

    extra = {} if inner is None else {"inner": inner}
    dataset_kw = {"dataset": dataset_label} if dataset_label else {}

    try:
        axes = []
        for axis in ("x", "y", "z")[:space_dim]:
            values = np.asarray(model.evaluate(axis, **dataset_kw, **extra)).ravel()
            axes.append(values / factor)  # geometry-unit numbers -> SI meters
        mesh_points = np.column_stack(axes)

        fields = {}
        for expression in expressions:
            values = np.asarray(
                model.evaluate(expression, **dataset_kw, **extra)
            ).ravel()
            if unit:
                try:
                    values = np.asarray(
                        model.evaluate(expression, unit, **dataset_kw, **extra)
                    ).ravel()
                except Exception:
                    pass
            fields[expression] = values

        query_points = np.asarray(coords, dtype=float)
        output = {}
        for expression, values in fields.items():
            interpolator = LinearNDInterpolator(mesh_points, values)
            sampled = interpolator(query_points)
            output[expression] = [
                None if (isinstance(v, float) and np.isnan(v)) else float(v)
                for v in sampled
            ]
    except Exception as exc:
        return fail(
            f"Interpolation failed: {exc}. Check that the dataset has computed "
            "solution data (call study_solve first) and that the expression names "
            "exist."
        )

    return ok(
        dataset=dataset or "default",
        length_unit=length_unit,
        space_dim=space_dim,
        n_points=len(coords),
        values=output,
        note="coordinates are SI meters; null means the point is outside the mesh",
    )


# ---------------------------------------------------------------------------
# Export, listings
# ---------------------------------------------------------------------------

def export_core(model, node_name: Optional[str] = None,
                file_path: Optional[str] = None) -> dict:
    """Run one export node, or all of them."""
    try:
        model.export(node_name, file_path)
    except Exception as exc:
        return fail(
            f"Export failed for node '{node_name or 'all'}': {exc}. "
            "Call result_exports_list to see the export nodes; the node type "
            "decides whether data or an image is written."
        )
    return ok(
        node=node_name,
        file=file_path,
        message=f"Export completed: {node_name or 'all exports'}",
    )


def exports_list_core(model) -> dict:
    """List the export nodes defined in the model."""
    try:
        exports = model.exports()
    except Exception as exc:
        return fail(f"Failed to list exports: {exc}")
    return ok(exports=exports, count=len(exports))


def plots_list_core(model) -> dict:
    """List the plot nodes defined in the model."""
    try:
        plots = model.plots()
    except Exception as exc:
        return fail(f"Failed to list plots: {exc}")
    return ok(plots=plots, count=len(plots))


def datasets_list_core(model) -> dict:
    """List the data sets defined in the model."""
    try:
        datasets = model.datasets()
    except Exception as exc:
        return fail(f"Failed to list datasets: {exc}")
    return ok(datasets=datasets, count=len(datasets))


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the result_* tools."""

    @mcp.tool(annotations=READ)
    def result_evaluate(
        expression: Union[str, list],
        unit: Optional[str] = None,
        dataset: Optional[str] = None,
        inner: Optional[Union[int, str, list]] = None,
        outer: Optional[Union[int, list]] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Evaluate an expression on a solution dataset.

        Args:
            expression: Expression or list, e.g. "es.normE" or
                ["x", "y", "es.normE"]
            unit: Desired unit, e.g. "V/m", "pF"
            dataset: Dataset tag (default: the default dataset)
            inner: Time-dependent index: an int, 'first', 'last', or a list
            outer: Parametric-sweep index or list of indices
            model_name: Model name (default: current model)

        Returns:
            Evaluated values with the result shape.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return evaluate_core(model, expression, unit=unit, dataset=dataset,
                             inner=inner, outer=outer)

    @mcp.tool(annotations=READ)
    def result_global_evaluate(
        expression: str,
        unit: Optional[str] = None,
        dataset: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Evaluate a global expression and return one scalar.

        Typical expressions are operator calls and derived values:
        ``intop1(T)``, ``maxop1(T)``, ``2*es.intWe/U^2``.

        Args:
            expression: Global expression
            unit: Desired unit
            dataset: Dataset tag
            model_name: Model name (default: current model)

        Returns:
            The single resulting value.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return global_evaluate_core(model, expression, unit=unit, dataset=dataset)

    @mcp.tool(annotations=READ)
    def result_inner_values(
        dataset: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Return inner solution indices and values (time steps, frequencies).

        Args:
            dataset: Dataset tag (default: the default dataset)
            model_name: Model name (default: current model)

        Returns:
            Indices and values, e.g. the solved time points.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return inner_values_core(model, dataset=dataset)

    @mcp.tool(annotations=READ)
    def result_outer_values(
        dataset: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Return outer solution indices and values (parametric sweep cases).

        Args:
            dataset: Dataset tag (default: the default dataset)
            model_name: Model name (default: current model)

        Returns:
            Indices and values, e.g. the swept parameter values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return outer_values_core(model, dataset=dataset)

    @mcp.tool(annotations=READ)
    def result_interpolate(
        expressions: list,
        coords: list,
        dataset: Optional[str] = None,
        unit: Optional[str] = None,
        inner: Optional[Union[int, str]] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Evaluate expressions at arbitrary coordinates (mphinterp equivalent).

        Use this for point probes and profile sampling, which
        ``result_evaluate`` cannot do because it evaluates whole datasets.
        Coordinates are SI meters, not the geometry's length unit: a geometry
        spanning -1361..1361 mm is addressed as -1.361..1.361.

        Args:
            expressions: Expression or list, e.g. ['cCu', 'phil']
            coords: Points in SI METERS, each a list matching the space
                dimension, e.g. [[0.001, 0], [0.002, 0]] for 2D
            dataset: Dataset tag (default: the first dataset)
            unit: Output unit applied to every expression
            inner: Time-dependent solution selector: 'first', 'last', or an index
            model_name: Model name (default: current model)

        Returns:
            Values per expression, aligned with the input point order.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return interpolate_core(model, expressions, coords, dataset=dataset,
                                unit=unit, inner=inner)

    @mcp.tool(annotations=READ)
    def result_numerical_evaluate(
        numerical_tag: str,
        unit: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Evaluate a Derived Values node and return its value(s).

        The node must reference a dataset that has a computed solution.

        Args:
            numerical_tag: Numerical node tag, e.g. 'gev1'
            unit: Output unit, e.g. 'A/m^2'
            model_name: Model name (default: current model)

        Returns:
            Evaluated values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return numerical_evaluate_core(model, numerical_tag, unit=unit)

    @mcp.tool(annotations=WRITE)
    def result_node_create(
        group: str,
        node_type: str,
        tag: Optional[str] = None,
        properties: Optional[dict] = None,
        selection: Optional[Union[list, str]] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a Results node.

        ``group`` selects the branch:

        * ``numerical`` — Derived Values: Global, IntSurface, AveBoundary,
          MaxLine, IntLine. Set ``expr`` in properties.
        * ``dataset`` — Data Sets: Surface, Mirror, Clip3D, Revolution2D.
        * ``export`` — Export: Data, Image, Animation.
        * ``table`` — Tables.

        Args:
            group: numerical, dataset, export, or table
            node_type: Node type, e.g. 'Global' or 'AveBoundary'
            tag: Node tag (auto-generated when omitted)
            properties: ``{property: value}``, e.g. {'expr': 'Itot'}
            selection: Entity numbers, 'all', or a named-selection tag
            model_name: Model name (default: current model)

        Returns:
            Created node with its read-back state.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return node_create_core(model, group, node_type, tag=tag,
                                properties=properties, selection=selection)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def result_node_set(
        group: str,
        tag: str,
        properties: dict,
        model_name: Optional[str] = None,
    ) -> dict:
        """Set properties on an existing Results node.

        Args:
            group: numerical, dataset, export, or table
            tag: Node tag
            properties: ``{property: value}`` dict
            model_name: Model name (default: current model)

        Returns:
            applied/failed lists plus readback values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return node_set_core(model, group, tag, properties)

    @mcp.tool(annotations=DESTROY)
    def result_node_delete(
        group: str,
        tag: str,
        model_name: Optional[str] = None,
    ) -> dict:
        """Delete a Results node.

        Only affects postprocessing; the solution and physics are untouched.

        Args:
            group: numerical, dataset, export, or table
            tag: Node tag
            model_name: Model name (default: current model)

        Returns:
            Confirmation of removal.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return node_delete_core(model, group, tag)

    @mcp.tool(annotations=WRITE)
    def result_export(
        node_name: Optional[str] = None,
        file_path: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Run an export node, or every export node.

        One tool covers data and image export: the export node's type decides what
        is written. Create an 'Image' export node with ``result_node_create`` to
        get a picture, or a 'Data' node to get numeric output.

        Args:
            node_name: Export node tag (omit to run all exports)
            file_path: Output path, overriding the node's own setting
            model_name: Model name (default: current model)

        Returns:
            Confirmation with the target path.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return export_core(model, node_name=node_name, file_path=file_path)

    @mcp.tool(annotations=READ)
    def result_exports_list(model_name: Optional[str] = None) -> dict:
        """List the export nodes defined in the model.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Export node names.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return exports_list_core(model)

    @mcp.tool(annotations=READ)
    def result_plots_list(model_name: Optional[str] = None) -> dict:
        """List the plot nodes defined in the model.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Plot node names.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return plots_list_core(model)

    @mcp.tool(annotations=READ)
    def result_datasets(model_name: Optional[str] = None) -> dict:
        """List the Data Sets in the Results branch.

        Datasets hold the solution data that evaluation reads, so call this before
        ``result_evaluate`` when the ``dataset`` argument is unclear.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Dataset names.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return datasets_list_core(model)
