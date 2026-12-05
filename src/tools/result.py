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

from ._annotations import READ, WRITE
from ._common import (
    fail,
    jtags,
    ok,
    require_model,
)


# ---------------------------------------------------------------------------
# Derived values / data sets / exports / tables (result nodes)
# ---------------------------------------------------------------------------




def numerical_evaluate_core(model, numerical_tag: str,
                            unit: Optional[str] = None) -> dict:
    """Evaluate a Derived Values node."""
    numerical = model.java.result().numerical()
    # A Java listing resolves a tag with `.get(tag)`; it is not callable. Calling
    # it raised, which surfaced as "not found" while the error message listed the
    # very tag that was asked for.
    try:
        node = numerical.get(numerical_tag)
    except Exception:
        node = None
    if node is None:
        return fail(
            f"Numerical node not found: {numerical_tag}. "
            f"Available: {jtags(numerical.tags())}"
        )
    try:
        if unit:
            node.set("unit", unit)
        real = node.getReal()
        values = _java_doubles(real)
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


def _java_doubles(real) -> list:
    """Convert a COMSOL double[] (or a scalar) to a list of floats.

    JPype returns a Java array, which has no ``__len__`` and is not directly
    ``float()``-able — the old ``hasattr(real, "__len__")`` check therefore sent
    every array down the scalar path and raised "could not convert string to
    float: <java array 'double[]'>". ``len()`` on a JPype array works, so the
    conversion is driven by ``len`` and a per-element ``float``.
    """
    try:
        count = len(real)
    except TypeError:
        return [float(real)]
    return [float(real[i]) for i in range(count)]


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
            f"Call result_list(\"datasets\") to see the available dataset tags."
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
            f"Call result_list(\"datasets\") to see the available dataset tags."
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
            dataset_label = str(model.java.result().dataset().get(dataset).label())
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


def list_core(model, kind: str) -> dict:
    """List one kind of Results-domain node."""
    kind = (kind or "").strip().lower()
    if kind == "datasets":
        return datasets_list_core(model)
    if kind == "plots":
        return plots_list_core(model)
    if kind == "exports":
        return exports_list_core(model)
    return fail(
        f"kind must be 'datasets', 'plots' or 'exports', got '{kind}'."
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
        scalar: bool = False,
        model_name: Optional[str] = None,
    ) -> dict:
        """

        Evaluate an expression on a solution dataset.

        Field expressions return an array over the dataset's nodes; set
        ``scalar=True`` for an operator call or derived value that reduces to one
        number, e.g. ``intop1(T)``, ``maxop1(T)``, ``2*es.intWe/U^2``.

        Args:
            expression: Expression or list, e.g. "es.normE" or
                ["x", "y", "es.normE"]
            unit: Desired unit, e.g. "V/m", "pF"
            dataset: Dataset tag (default: the default dataset)
            inner: Time-dependent index: an int, 'first', 'last', or a list
            outer: Parametric-sweep index or list of indices
            scalar: Collapse the result to one float (default False)
        """
        model, error = require_model(model_name)
        if error:
            return error
        if scalar:
            return global_evaluate_core(model, expression, unit=unit,
                                        dataset=dataset)
        return evaluate_core(model, expression, unit=unit, dataset=dataset,
                             inner=inner, outer=outer)

    @mcp.tool(annotations=READ)
    def result_inner_values(
        dataset: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """

        Return inner solution indices and values (time steps, frequencies).

        Args:
            dataset: Dataset tag (default: the default dataset)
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
        """

        Return outer solution indices and values (parametric sweep cases).

        Args:
            dataset: Dataset tag (default: the default dataset)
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
        """

        Evaluate expressions at arbitrary coordinates (mphinterp equivalent).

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
        """

        Evaluate a Derived Values node and return its value(s).

        The node must reference a dataset that has a computed solution.

        Args:
            numerical_tag: Numerical node tag, e.g. 'gev1'
            unit: Output unit, e.g. 'A/m^2'
        """
        model, error = require_model(model_name)
        if error:
            return error
        return numerical_evaluate_core(model, numerical_tag, unit=unit)

    @mcp.tool(annotations=WRITE)
    def result_export(
        node_name: Optional[str] = None,
        file_path: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """

        Run an export node, or every export node.

        One tool covers data and image export: the export node's type decides what
        is written. Create an 'Image' export node with ``node_create`` to
        get a picture, or a 'Data' node to get numeric output.

        Args:
            node_name: Export node tag (omit to run all exports)
            file_path: Output path, overriding the node's own setting
        """
        model, error = require_model(model_name)
        if error:
            return error
        return export_core(model, node_name=node_name, file_path=file_path)

    @mcp.tool(annotations=READ)
    def result_list(kind: str = "datasets", model_name: Optional[str] = None) -> dict:
        """

        List one kind of Results node.

        Data sets hold the solution data that evaluation reads, so list them
        before ``result_evaluate`` when the ``dataset`` argument is unclear.

        Args:
            kind: "datasets", "plots" or "exports"
        """
        model, error = require_model(model_name)
        if error:
            return error
        return list_core(model, kind)
