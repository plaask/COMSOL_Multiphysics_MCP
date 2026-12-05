"""Study: study steps, parametric sweeps, solving and solver configurations.

The whole solve lifecycle sits in one layer because it is one Model Builder
branch: Study ▸ Step, Study ▸ Parametric Sweep, Study ▸ Solver Configurations.
Splitting "solve" from "solver" would put two thirds of a single branch in two
namespaces and make "which tool runs the solve" ambiguous.

A parametric sweep is created here, not with the parameters: the sweep is a study
feature, so ``study_sweep_setup`` creates a ``Parametric`` node under the study and
fills its ``pname`` / ``plistarr`` properties.
"""

from __future__ import annotations

from typing import Optional, Sequence, Union

from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, READ, WRITE
from ._common import (
    apply_properties,
    dump_node,
    fail,
    jtags,
    ok,
    readback,
    require_model,
    resolve_feature_path,
    unique_tag,
    walk_features,
)
from ..async_handler.solver import async_solver

# Study step types verified against the offline catalog's `study` layer. The tags
# are COMSOL's conventional ones, not part of the type name.
STEP_TYPES = {
    "stationary": ("stat", "Stationary"),
    "time dependent": ("time", "Transient"),
    "timedependent": ("time", "Transient"),
    "transient": ("time", "Transient"),
    "eigenfrequency": ("eig", "Eigenfrequency"),
    "frequency": ("freq", "Frequency"),
}


def resolve_step_type(study_type: str) -> Optional[tuple[str, str]]:
    """Map a user-facing study type to ``(step_tag, step_type)``."""
    return STEP_TYPES.get(study_type.strip().lower().replace("_", " "))


# ---------------------------------------------------------------------------
# Studies
# ---------------------------------------------------------------------------

def study_list_core(model) -> dict:
    """List the studies with their step tags."""
    try:
        names = model.studies()
    except Exception as exc:
        return fail(f"Failed to list studies: {exc}")

    entries = []
    for name in names:
        entry = {"name": name}
        try:
            node = model / "studies" / name
            entry["steps"] = [child.name() for child in node.children()]
        except Exception:
            pass
        entries.append(entry)
    return ok(studies=entries, count=len(entries))


def study_create_core(model, study_type: str = "Stationary",
                      study_name: Optional[str] = None,
                      step_properties: Optional[dict] = None) -> dict:
    """Create a study with one solution step."""
    resolved = resolve_step_type(study_type)
    if resolved is None:
        return fail(
            f"Unknown study type: {study_type}. Use one of: "
            f"{sorted({key.title() for key in STEP_TYPES})}. "
            'Call catalog_layer("study") for the full type list on this install.'
        )
    step_tag, step_type = resolved

    java = model.java
    tag = study_name or unique_tag(java.study(), "std")
    try:
        study = java.study().create(tag)
        # The label must equal the tag: MPh resolves model/"studies"/<name>
        # against the label, not the tag.
        study.label(tag)
        step = study.create(step_tag, step_type)
    except Exception as exc:
        return fail(f"Failed to create study '{tag}': {exc}")

    failures = {}
    if step_properties:
        for name, value in step_properties.items():
            try:
                step.set(name, value)
            except Exception as exc:
                failures[name] = str(exc)[:120]

    result = ok(study=tag, step={"tag": step_tag, "type": step_type})
    if failures:
        result["success"] = False
        result["property_errors"] = failures
        result["note"] = (
            "The study exists but some step properties were rejected. "
            f'Call catalog_properties("study", "{step_type}") for valid names.'
        )
    return result


def study_sweep_setup_core(model, study_name: str, parameter_name: str,
                           values: Sequence[Union[str, float]],
                           sweep_type: str = "sparse") -> dict:
    """Add a Parametric sweep node to an existing study."""
    java = model.java
    available = jtags(java.study().tags())
    if study_name not in available:
        return fail(f"Study not found: {study_name}. Available: {available}")

    study = java.study(study_name)
    tag = unique_tag(study, "param")
    try:
        # 'Parametric' is the study-feature type; tags are conventional.
        node = study.create(tag, "Parametric")
    except Exception as exc:
        return fail(
            f"Failed to create a Parametric sweep in study '{study_name}': {exc}. "
            'catalog_layer("study") lists the valid study feature types.'
        )

    plist = [str(value) for value in values]
    failures = {}
    for name, value in (
        ("sweeptype", sweep_type),
        ("pname", [parameter_name]),
        ("plistarr", plist),
    ):
        try:
            node.set(name, value)
        except Exception as exc:
            failures[name] = str(exc)

    result = ok(
        study=study_name,
        sweep_tag=tag,
        parameter=parameter_name,
        values=plist,
        sweep_type=sweep_type,
    )
    if failures:
        result["success"] = False
        result["property_errors"] = failures
        result["note"] = (
            'Call catalog_properties("study", "Parametric") for the property '
            "names this COMSOL version accepts."
        )
    return result


# ---------------------------------------------------------------------------
# Solving
# ---------------------------------------------------------------------------

def study_solve_core(model, study_name: Optional[str] = None,
                     wait: bool = True) -> dict:
    """Solve synchronously, or hand off to the background solver."""
    if async_solver.is_running:
        return fail(
            "Another solve is already running. Call study_progress to check it, "
            "or study_cancel to stop it."
        )
    if wait:
        try:
            model.solve(study_name)
        except Exception as exc:
            return fail(
                f"Solve failed: {exc}. Run audit_model to check the physics setup, "
                "verify the mesh built (mesh_info), and confirm the study step "
                "type matches the physics."
            )
        return ok(study=study_name, message="Solving completed.")

    if async_solver.start_solve(model, study_name):
        return ok(
            study=study_name,
            message="Solving started in the background. Poll study_progress.",
            async_=True,
        )
    return fail("Failed to start the background solver.")


def study_solve_async_core(model, study_name: Optional[str] = None) -> dict:
    """Start a background solve."""
    if async_solver.is_running:
        return fail(
            "Another solve is already running.",
            current_progress=async_solver.get_progress(),
        )
    if async_solver.start_solve(model, study_name):
        return ok(study=study_name, model=model.name(),
                  message="Solving started in the background.")
    return fail("Failed to start the background solver.")


# ---------------------------------------------------------------------------
# Solver configurations (Study ▸ Solver Configurations)
# ---------------------------------------------------------------------------

def _resolve_solution(model, solution_tag: str):
    """Return ``(solution_node, error)``."""
    java = model.java
    available = jtags(java.sol().tags())
    if solution_tag not in available:
        return None, fail(
            f"Solver configuration not found: {solution_tag}. Available: {available}"
        )
    return java.sol(solution_tag), None


def solver_list_core(model, solution_tag: str) -> dict:
    """Dump the solver tree of one configuration."""
    node, error = _resolve_solution(model, solution_tag)
    if error:
        return error
    errors: list = []
    data = dump_node(node, "solution", with_selection=False)
    data["features"] = walk_features(node, errors)
    result = ok(solution=solution_tag, tree=data)
    if errors:
        result["read_errors"] = errors
    return result


def solver_set_core(model, solution_tag: str, feature_path: str,
                    properties: dict) -> dict:
    """Set properties on a solver-tree feature."""
    node, error = _resolve_solution(model, solution_tag)
    if error:
        return error
    target, _, _, error = resolve_feature_path(node, feature_path)
    if error:
        return error

    report = apply_properties(target, properties)
    report["success"] = not report["failed"]
    report["path"] = f"{solution_tag}/{feature_path}"
    if report["failed"]:
        report["property_errors"] = report["failed"]
    values = readback(target, report["applied"])
    if values:
        report["readback"] = values
    return report


def solver_toggle_core(model, solution_tag: str, feature_path: str,
                       enabled: bool) -> dict:
    """Enable or disable a solver-tree feature."""
    node, error = _resolve_solution(model, solution_tag)
    if error:
        return error
    target, _, _, error = resolve_feature_path(node, feature_path)
    if error:
        return error
    try:
        target.active(bool(enabled))
        return ok(path=f"{solution_tag}/{feature_path}",
                  active=bool(target.isActive()))
    except Exception as exc:
        return fail(f"Failed to toggle '{feature_path}': {exc}")


def solutions_list_core(model) -> dict:
    """List the solver configurations, which hold each computed solution."""
    try:
        solutions = model.solutions()
    except Exception as exc:
        return fail(f"Failed to list solutions: {exc}")
    return ok(solutions=solutions, count=len(solutions))


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the study_* tools."""

    @mcp.tool(annotations=READ)
    def study_list(model_name: Optional[str] = None) -> dict:
        """List the studies in a model, with their step tags.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Studies with their step tags.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return study_list_core(model)

    @mcp.tool(annotations=WRITE)
    def study_create(
        study_type: str = "Stationary",
        study_name: Optional[str] = None,
        step_properties: Optional[dict] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a study together with its solution step.

        Args:
            study_type: Stationary, TimeDependent (or Transient), Eigenfrequency,
                or Frequency
            study_name: Study tag (auto-generated when omitted)
            step_properties: Properties set on the study step, e.g.
                ``{"tlist": "range(0,60[s],3600[s])"}`` for a transient study or
                ``{"freq": "range(1[kHz],1[kHz],10[kHz])"}`` for frequency domain
            model_name: Model name (default: current model)

        Returns:
            Created study and step.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return study_create_core(model, study_type=study_type,
                                 study_name=study_name,
                                 step_properties=step_properties)

    @mcp.tool(annotations=WRITE)
    def study_sweep_setup(
        study_name: str,
        parameter_name: str,
        values: Sequence[Union[str, float]],
        sweep_type: str = "sparse",
        model_name: Optional[str] = None,
    ) -> dict:
        """Add a Parametric Sweep to an existing study.

        This is a Study ▸ Parametric Sweep feature, not a parameter edit: it
        creates the sweep node that re-solves the study once per value. Define the
        parameter first with ``global_parameter_set``.

        After solving, ``result_outer_values`` returns the swept values and the
        ``outer`` argument of ``result_evaluate`` selects one case.

        Args:
            study_name: Study to attach the sweep to
            parameter_name: Parameter to sweep, e.g. 'U0'
            values: Values to sweep through; strings may carry units
            sweep_type: 'sparse' (default) or 'all' for a combinatorial sweep
            model_name: Model name (default: current model)

        Returns:
            Created sweep node with its property readback.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return study_sweep_setup_core(
            model, study_name, parameter_name, values, sweep_type=sweep_type
        )

    @mcp.tool(annotations=WRITE)
    def study_solve(
        study_name: Optional[str] = None,
        model_name: Optional[str] = None,
        wait: bool = True,
    ) -> dict:
        """Solve a study.

        Args:
            study_name: Study to solve (omit to solve all studies)
            model_name: Model name (default: current model)
            wait: Block until the solve finishes (default True). False hands the
                solve to the background solver — poll with ``study_progress``.

        Returns:
            Solve status.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return study_solve_core(model, study_name=study_name, wait=wait)

    @mcp.tool(annotations=WRITE)
    def study_solve_async(
        study_name: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Start a background solve.

        Use this for long solves: the call returns immediately and the solver
        thread reports through ``study_progress``. ``study_cancel`` requests a
        stop, which takes effect at the next solver checkpoint.

        Args:
            study_name: Study to solve (omit to solve all studies)
            model_name: Model name (default: current model)

        Returns:
            Confirmation that the solve started.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return study_solve_async_core(model, study_name=study_name)

    @mcp.tool(annotations=READ)
    def study_progress() -> dict:
        """Report the background solver's status.

        Returns:
            Status, percentage, message, elapsed seconds and any error.
        """
        return ok(progress=async_solver.get_progress())

    @mcp.tool(annotations=DESTROY)
    def study_cancel() -> dict:
        """Request cancellation of the running solve.

        The flag is checked at solver checkpoints, so COMSOL may keep working for
        a while; full cancellation depends on the version and solver type.

        Returns:
            Whether a cancellation was requested.
        """
        if async_solver.cancel():
            return ok(
                message="Cancellation requested. The solver stops at its next "
                        "checkpoint."
            )
        return fail("No solve is running, so there is nothing to cancel.")

    @mcp.tool(annotations=WRITE)
    def study_wait(timeout: Optional[float] = None) -> dict:
        """Wait for the background solve to finish.

        Args:
            timeout: Maximum seconds to wait (default: wait indefinitely)

        Returns:
            Whether it completed, plus the final progress record.
        """
        completed = async_solver.wait(timeout=timeout)
        result = ok(completed=completed, progress=async_solver.get_progress())
        if not completed:
            result["success"] = False
            result["error"] = (
                f"The solve did not finish within {timeout} s. It is still "
                "running; call study_progress to check it."
            )
        return result

    @mcp.tool(annotations=READ)
    def study_solver_list(
        solution_tag: str,
        model_name: Optional[str] = None,
    ) -> dict:
        """Dump the solver configuration tree of one solution.

        Shows time stepping, tolerances, linear solvers and continuation chains
        with all their properties. Read-only; the same data appears under
        ``solvers`` in ``audit_model``.

        Args:
            solution_tag: Solver configuration tag, e.g. 'sol1'
            model_name: Model name (default: current model)

        Returns:
            Recursive solver feature tree.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return solver_list_core(model, solution_tag)

    @mcp.tool(annotations=WRITE)
    def study_solver_set(
        solution_tag: str,
        feature_path: str,
        properties: dict,
        model_name: Optional[str] = None,
    ) -> dict:
        """Set properties on a solver-tree feature.

        For example the time-step list and tolerances of ``sol1/t1``. Applied
        values are read back. Keep a saved version before changing solver
        settings: a bad solver configuration is hard to diagnose after the fact.

        Args:
            solution_tag: Solver configuration tag, e.g. 'sol1'
            feature_path: Feature path ('t1' or nested 't1/direct1')
            properties: ``{property: value}`` dict
            model_name: Model name (default: current model)

        Returns:
            applied/failed lists plus readback values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return solver_set_core(model, solution_tag, feature_path, properties)

    @mcp.tool(annotations=WRITE)
    def study_solver_toggle(
        solution_tag: str,
        feature_path: str,
        enabled: bool,
        model_name: Optional[str] = None,
    ) -> dict:
        """Enable or disable a solver-tree feature.

        Args:
            solution_tag: Solver configuration tag, e.g. 'sol1'
            feature_path: Feature path
            enabled: True to enable, False to disable
            model_name: Model name (default: current model)

        Returns:
            The new active state.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return solver_toggle_core(model, solution_tag, feature_path, enabled)

    @mcp.tool(annotations=READ)
    def study_solutions(model_name: Optional[str] = None) -> dict:
        """List the solver configurations, one per computed solution.

        Solver Configurations live under Study in the Model Builder, which is why
        this tool is here and not in the results layer.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Solver configuration tags.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return solutions_list_core(model)
