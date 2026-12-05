"""Global Definitions: Parameters and Functions.

These live at model scope, above every component, which is why they are their own
layer rather than part of ``model_*`` (document lifecycle) or ``geometry_*``.

Parameter *sweeps* are not here: a sweep is a Study feature (Study ▸ Parametric
Sweep), so it belongs to ``study_sweep_setup``.

Functions cover Interpolation (OCV curves), Analytic, Step, Piecewise, Wave and
the rest of COMSOL's function-type list. The exact value for ``func_type`` is
validated by COMSOL, and ``catalog_layer("function")`` lists what this install
accepts.
"""

from __future__ import annotations

from typing import Optional

from mcp.server.fastmcp import FastMCP

from ._annotations import READ, WRITE, WRITE_IDEMPOTENT
from ._common import (
    apply_properties,
    fail,
    jtags,
    ok,
    readback,
    require_model,
    unique_tag,
)


# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------

def parameter_get_core(model, name: str, evaluate: bool = False) -> dict:
    """Read one parameter's value and description."""
    try:
        value = model.parameter(name, evaluate=evaluate)
    except Exception as exc:
        return fail(
            f"Parameter not found: {name}. "
            f"Call global_parameter_list to see the defined names. ({exc})"
        )
    try:
        description = model.description(name)
    except Exception:
        description = None
    return ok(parameter=name, value=value, description=description,
              evaluated=evaluate)


def parameter_set_core(model, name: str, value: str,
                       description: Optional[str] = None) -> dict:
    """Set a parameter's value and optionally its description."""
    try:
        model.parameter(name, value)
    except Exception as exc:
        return fail(f"Failed to set parameter '{name}' to '{value}': {exc}")
    if description is not None:
        try:
            model.description(name, description)
        except Exception as exc:
            return fail(
                f"Parameter '{name}' was set to '{value}' but its description "
                f"was rejected: {exc}"
            )
    return ok(parameter=name, value=value, description=description)


def parameter_list_core(model, evaluate: bool = False) -> dict:
    """List every parameter with its value and description."""
    try:
        params = model.parameters(evaluate=evaluate)
    except Exception as exc:
        return fail(f"Failed to list parameters: {exc}")
    try:
        descriptions = model.descriptions()
    except Exception:
        descriptions = {}
    entries = [
        {"name": name, "value": value, "description": descriptions.get(name, "")}
        for name, value in params.items()
    ]
    return ok(parameters=entries, count=len(entries), evaluated=evaluate)


# ---------------------------------------------------------------------------
# Functions
# ---------------------------------------------------------------------------

def _apply_table(java, table: list) -> dict:
    """Write a 2D table (list of rows) into an Interpolation function."""
    for row, values in enumerate(table):
        for column, value in enumerate(values):
            java.setIndex("table", str(value), row, column)
    return {
        "table_rows": len(table),
        "table_cols": len(table[0]) if table else 0,
    }


def function_create_core(model, func_type: str = "Interpolation",
                         tag: Optional[str] = None,
                         funcname: Optional[str] = None,
                         table: Optional[list] = None,
                         properties: Optional[dict] = None) -> dict:
    """Create a model-level function."""
    listing = model.java.func()
    tag = tag or unique_tag(listing, "func")
    try:
        listing.create(tag, func_type)
        node = listing.get(tag)
    except Exception as exc:
        return fail(
            f"Failed to create function {func_type} as {tag}: {exc}. "
            'Call catalog_layer("function") for this install\'s type list; '
            "common ones are Interpolation, Analytic, Step, Piecewise, Wave, Image."
        )

    report = ok(tag=tag, type=func_type)
    try:
        if funcname:
            node.set("funcname", funcname)
            report["funcname"] = funcname
        if func_type == "Interpolation" and table:
            node.set("source", "table")
            report.update(_apply_table(node, table))
        if properties:
            report["set"] = apply_properties(node, properties)
            if report["set"]["failed"]:
                report["success"] = False
                report["property_errors"] = report["set"]["failed"]
    except Exception as exc:
        report["warning"] = f"Created, but setup failed: {exc}"

    try:
        from ._common import jprops
        props, prop_failures = jprops(node)
        report["function"] = {
            "tag": str(node.tag()),
            "props": dict(list(props.items())[:30]),
        }
        if prop_failures:
            report["function"]["prop_read_failures"] = prop_failures
    except Exception:
        pass
    return report


def function_set_core(model, tag: str, properties: Optional[dict] = None,
                      table: Optional[list] = None,
                      funcname: Optional[str] = None) -> dict:
    """Update an existing model-level function."""
    try:
        node = model.java.func(tag)
    except Exception:
        return fail(
            f"Function not found: {tag}. "
            f"Available: {jtags(model.java.func().tags())}"
        )

    report = {"path": tag}
    if funcname:
        node.set("funcname", funcname)
    if table:
        node.set("source", "table")
        report.update(_apply_table(node, table))
    if properties:
        report["set"] = apply_properties(node, properties)
        report["success"] = not report["set"]["failed"]
        if report["set"]["failed"]:
            report["property_errors"] = report["set"]["failed"]
    else:
        report["success"] = True

    values = readback(node, report.get("set", {}).get("applied", []) or [])
    if values:
        report["readback"] = values
    return report


def function_delete_core(model, tag: str) -> dict:
    """Remove a model-level function."""
    try:
        model.java.func().remove(tag)
        return ok(removed=tag)
    except Exception as exc:
        return fail(
            f"Failed to remove function '{tag}': {exc}. "
            f"Available: {jtags(model.java.func().tags())}"
        )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the global_* tools."""

    @mcp.tool(annotations=READ)
    def global_parameter_get(
        name: str,
        model_name: Optional[str] = None,
        evaluate: bool = False,
    ) -> dict:
        """Read one Global Definitions parameter.

        Returns the value, the expression (when ``evaluate`` is False) and the
        description, so a separate description-lookup tool is unnecessary.

        Args:
            name: Parameter name
            model_name: Model name (default: current model)
            evaluate: True returns the numerical value, False the expression

        Returns:
            Parameter value with description.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return parameter_get_core(model, name, evaluate=evaluate)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def global_parameter_set(
        name: str,
        value: str,
        model_name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> dict:
        """Set a Global Definitions parameter, creating it when absent.

        ``description`` also replaces the old separate description-setting tool:
        omitting it leaves the existing description untouched.

        Args:
            name: Parameter name
            value: Value with optional unit, e.g. "5[V]", "1.5[mm]"
            model_name: Model name (default: current model)
            description: Optional new description; omit to keep the current one

        Returns:
            Confirmation with the new value.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return parameter_set_core(model, name, value, description=description)

    @mcp.tool(annotations=READ)
    def global_parameter_list(
        model_name: Optional[str] = None,
        evaluate: bool = False,
    ) -> dict:
        """List every Global Definitions parameter with values and descriptions.

        Args:
            model_name: Model name (default: current model)
            evaluate: True returns numerical values, False the expressions

        Returns:
            All parameters with values and descriptions.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return parameter_list_core(model, evaluate=evaluate)

    @mcp.tool(annotations=WRITE)
    def global_function_create(
        func_type: str = "Interpolation",
        tag: Optional[str] = None,
        funcname: Optional[str] = None,
        table: Optional[list] = None,
        properties: Optional[dict] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a Global Definitions function.

        This is the missing piece for from-scratch battery models: OCV curves are
        Interpolation functions, not analytic expressions. Pass
        ``table=[[x0,y0],[x1,y1],...]`` in ascending x and
        ``properties={'fununit': '1[V]', 'interp': 'cubicspline'}`` for a
        C2-continuous curve; ``interp='linear'`` gives a piecewise-constant slope
        and is almost never what an OCV needs.

        Analytic functions take ``properties={'expr': ..., 'args': ...}``.

        Args:
            func_type: Function type; validate against
                ``catalog_layer("function")``. Common: Interpolation, Analytic,
                Step, Piecewise, Wave, Image.
            tag: Function tag (auto-generated when omitted)
            funcname: Name callable in expressions, e.g. 'U_neg' -> U_neg(x)
            table: Data rows ``[[x0,y0],[x1,y1],...]`` for Interpolation
            properties: Extra properties (fununit, interp, expr, args, ...)
            model_name: Model name (default: current model)

        Returns:
            Created function with property readback.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            return function_create_core(
                model, func_type, tag=tag, funcname=funcname,
                table=table, properties=properties,
            )
        except Exception as exc:
            return fail(f"Failed to create function: {exc}")

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def global_function_set(
        tag: str,
        properties: Optional[dict] = None,
        table: Optional[list] = None,
        funcname: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Update an existing Global Definitions function.

        Args:
            tag: Function tag, e.g. 'int1'
            properties: ``{property: value}`` dict
            table: New data rows for Interpolation functions
            funcname: New callable name
            model_name: Model name (default: current model)

        Returns:
            applied/failed lists plus readback values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            return function_set_core(
                model, tag, properties=properties, table=table, funcname=funcname
            )
        except Exception as exc:
            return fail(f"Failed to set function: {exc}")
