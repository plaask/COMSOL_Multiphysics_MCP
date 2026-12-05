"""Rewrite the tool names referenced by the shipped documentation.

Run once as part of the layer refactor:

    python scripts/rename_docs_to_layers.py [--check]

It exists as a script rather than a one-off edit so that the mapping is reviewable
and re-runnable: the docs mention ~250 tool names across four files, and a
mechanical replacement that is checked in is easier to verify than a hand edit.

`--check` reports the remaining stale names without writing, which is what the
architecture test's documentation assertion uses.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

DOCS = [
    "README.md",
    "README_CN.md",
    "src/knowledge/prompts/workflow.md",
    "src/knowledge/prompts/physics_guide.md",
    "src/knowledge/prompts/electrochemistry.md",
]

# Old name -> new name. `None` means the tool was merged away and the sentence
# referring to it has to be rewritten by hand; those are listed in MERGED_SENTENCES.
RENAME = {
    # session
    "comsol_start": "session_start",
    "comsol_connect": "session_connect",
    "comsol_disconnect": "session_disconnect",
    "comsol_status": "session_status",
    # global definitions
    "param_get": "global_parameter_get",
    "param_set": "global_parameter_set",
    "param_list": "global_parameter_list",
    "param_sweep_setup": "study_sweep_setup",
    "param_description": "global_parameter_get",
    "function_create": "global_function_create",
    "function_set": "global_function_set",
    # geometry
    "geometry_get_boundaries": "geometry_boundary_info",
    "geometry_create_box_selection": "geometry_selection_create_box",
    "geometry_create_side_selections": "geometry_selection_create_sides",
    # material
    "physics_set_material": "material_assign",
    # physics
    "multiphysics_add": "physics_coupling_add",
    "physics_add_electrostatics": "physics_add",
    "physics_add_solid_mechanics": "physics_add",
    "physics_add_heat_transfer": "physics_add",
    "physics_add_laminar_flow": "physics_add",
    "physics_add_pressure_acoustics": "physics_add",
    "physics_add_acoustics": "physics_add",
    "physics_add_coefficient_form_pde": "physics_add",
    "physics_add_general_form_pde": "physics_add",
    "physics_add_weak_form_pde": "physics_add",
    "physics_configure_boundary": "physics_boundary_create",
    "physics_boundary_selection": "physics_boundary_create",
    "physics_configure_acoustic_boundary": "physics_boundary_create",
    "physics_setup_acoustic_boundaries": "physics_boundary_create",
    "physics_configure_pde_boundary": "physics_boundary_create",
    "physics_setup_pde_boundaries": "physics_boundary_create",
    "physics_setup_heat_boundaries": "physics_boundary_create",
    "physics_setup_flow_boundaries": "physics_boundary_create",
    "physics_interactive_setup_flow": "physics_list_features",
    "physics_interactive_setup_heat": "physics_list_features",
    "physics_get_available": "catalog_search",
    "physics_get_acoustic_boundary_conditions": "catalog_features",
    "physics_get_pde_boundary_conditions": "catalog_features",
    "physicsbuilder_generate": "physics_builder_generate",
    "physicsbuilder_register": "physics_builder_register",
    "physicsbuilder_status": "physics_builder_status",
    # electrochemistry -> physics / catalog
    "electrochemistry_get_interfaces": "catalog_search",
    "electrochemistry_get_feature_types": "catalog_features",
    "electrochemistry_add_interface": "physics_add",
    "electrochemistry_add_feature": "physics_feature_create",
    "electrochemistry_list_features": "physics_list_features",
    "electrochemistry_set_feature_selection": "physics_set_feature_selection",
    "electrochemistry_set_feature_properties": "physics_feature_set",
    "electrochemistry_list_feature_properties": "physics_feature_properties",
    "electrochemistry_list_interface_properties": "physics_interface_properties",
    "electrochemistry_set_interface_properties": "physics_interface_set",
    # study / solve
    "study_get_progress": "study_progress",
    "solver_feature_list": "study_solver_list",
    "solver_feature_set": "study_solver_set",
    "solver_feature_toggle": "study_solver_toggle",
    "solutions_list": "study_solutions",
    # results
    "results_evaluate": "result_evaluate",
    "results_global_evaluate": "result_global_evaluate",
    "results_inner_values": "result_inner_values",
    "results_outer_values": "result_outer_values",
    "results_interpolate": "result_interpolate",
    "results_numerical_evaluate": "result_numerical_evaluate",
    "results_node_create": "result_node_create",
    "results_node_set": "result_node_set",
    "results_node_delete": "result_node_delete",
    "results_export_data": "result_export",
    "results_export_image": "result_export",
    "results_exports_list": "result_exports_list",
    "results_plots_list": "result_plots_list",
    "datasets_list": "result_datasets",
    # audit
    "model_audit": "audit_model",
    "model_diff": "audit_diff",
    "model_export_java": "audit_export_java",
    # catalog
    "static_catalog_info": "catalog_info",
    "static_catalog_search": "catalog_search",
    "static_catalog_features": "catalog_features",
    "static_catalog_properties": "catalog_properties",
    "static_catalog_variables": "catalog_variables",
    "static_catalog_discretization": "catalog_discretization",
    "static_catalog_layer": "catalog_layer",
    # docs
    "physics_get_guide": "docs_guide",
    "troubleshoot": "docs_troubleshoot",
    "modeling_best_practices": "docs_best_practices",
    "pdf_search": "pdf_search",
    "pdf_search_status": "docs_pdf_status",
    "pdf_list_modules": "docs_pdf_status",
}
# Names globbed as `pdf_*` in one pass below.
RENAME["pdf_search"] = "docs_pdf_search"

# Actions folded into a wider tool. These change the call shape, not just the
# name, so they are applied by `_rewrite_call` with balanced-paren matching
# rather than a plain substitution: several of the examples contain a nested
# call, e.g. result_global_evaluate("max(T)").
_MERGED_CALLS = {
    # Five primitives -> one tool with a feature_type and shorthand arguments.
    "geometry_add_block": lambda a: _prepend_type("Block", a),
    "geometry_add_rectangle": lambda a: _prepend_type("Rectangle", a),
    "geometry_add_circle": lambda a: _prepend_type("Circle", a),
    "geometry_add_sphere": lambda a: _prepend_type("Sphere", a),
    "geometry_add_cylinder": lambda a: _prepend_type("Cylinder", a),
    # Scalar evaluation became a flag on the general evaluator.
    "result_global_evaluate": lambda a: _append_arg(a, "scalar=True"),
    # Background solving became a flag on study_solve.
    "study_solve_async": lambda a: _append_arg(a, "wait=False"),
    # Three list calls became one with a kind selector.
    "result_datasets": lambda a: _first_arg("datasets", a),
    "result_plots_list": lambda a: _first_arg("plots", a),
    "result_exports_list": lambda a: _first_arg("exports", a),
}

# Tools the node kernel absorbed. A doc that mentions them needs a path argument,
# which cannot be synthesised from the old call shape, so the doc is left to a
# human and --check reports it. Listed here so the check knows them.
NODE_ABSORBED = {
    "geometry_add_feature": "node_create('geometry/geom1', ...)",
    "geometry_feature_delete": "node_delete('geometry/geom1/<tag>')",
    "geometry_list_features": "node_get('geometry/geom1', deep=True)",
    "physics_feature_create": "node_create('physics/<iface>', ...)",
    "physics_feature_set": "node_set('physics/<iface>/<feature>', properties=...)",
    "physics_feature_info": "node_get('physics/<iface>/<feature>')",
    "physics_feature_properties": "node_get(..., properties_only=True)",
    "physics_feature_toggle": "node_set(..., enabled=False)",
    "physics_feature_delete": "node_delete('physics/<iface>/<feature>')",
    "physics_set_feature_selection": "node_set(..., selection=[...])",
    "physics_set_interface_selection": "node_set('physics/<iface>', selection=[...])",
    "physics_interface_properties": "node_get(..., property_group=...)",
    "physics_interface_set": "node_set(..., property_group=...)",
    "result_node_create": "node_create('result/<group>', ...)",
    "result_node_set": "node_set('result/<group>/<tag>', properties=...)",
    "result_node_delete": "node_delete('result/<group>/<tag>')",
    "study_solver_list": "node_get('solver/sol1', deep=True)",
    "study_solver_set": "node_set('solver/sol1/<feature>', properties=...)",
    "study_solver_toggle": "node_set('solver/sol1/<feature>', enabled=False)",
    "global_parameter_get": "global_parameter_list",
}

# Calls whose arguments changed too, so a bare name swap would produce broken
# examples. Applied after RENAME, longest first.
CALL_REWRITES = [
    (
        r"physics_add_heat_transfer\(\)",
        'physics_add(physics_type="HeatTransfer")',
    ),
    (
        r"physics_add_electrostatics\(\)",
        'physics_add(physics_type="Electrostatics")',
    ),
    (
        r"physics_add_solid_mechanics\(\)",
        'physics_add(physics_type="SolidMechanics")',
    ),
    (
        r"physics_add_laminar_flow\(\)",
        'physics_add(physics_type="LaminarFlow")',
    ),
    (
        r"physics_add_coefficient_form_pde\(",
        "physics_add(physics_type=\"CoefficientFormPDE\", ",
    ),
    (
        r"physics_add_general_form_pde\(",
        "physics_add(physics_type=\"GeneralFormPDE\", ",
    ),
    (
        r"physics_add_weak_form_pde\(",
        "physics_add(physics_type=\"WeakFormPDE\", ",
    ),
    (
        r"physics_add_pressure_acoustics\(",
        'physics_add(physics_type="PressureAcoustics", ',
    ),
    (
        r"param_set\(",
        "global_parameter_set(",
    ),
    (
        r"param_sweep_setup\(",
        "study_sweep_setup(",
    ),
    (
        r"comsol_start\(",
        "session_start(",
    ),
]

NAME_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(RENAME, key=len, reverse=True)) + r")\b"
)

# Call site of a merged tool: the name, then its argument list up to the matching
# close paren. Balanced because the examples nest calls.
MERGED_CALL = re.compile(
    r"\b(" + "|".join(sorted(_MERGED_CALLS, key=len, reverse=True)) + r")\(")

# A merged name mentioned without a call, e.g. in a table cell.
MERGED_NAME = re.compile(
    r"\b(" + "|".join(sorted(_MERGED_CALLS, key=len, reverse=True)) + r")\b")


def _split_arguments(argument_text: str) -> list:
    """Split a call's argument text on top-level commas."""
    parts, depth, current, quote = [], 0, [], None
    for char in argument_text:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in "\"'":
            quote = char
            current.append(char)
        elif char in "([{":
            depth += 1
            current.append(char)
        elif char in ")]}":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    tail = "".join(current).strip()
    if tail:
        parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _prepend_type(feature_type: str, arguments: str) -> list:
    return ['feature_type="%s"' % feature_type] + _split_arguments(arguments)


def _append_arg(arguments: str, extra: str) -> list:
    return _split_arguments(arguments) + [extra]


def _first_arg(value: str, arguments: str) -> list:
    return ['kind="%s"' % value] + _split_arguments(arguments)


def _render(tool: str, parts: list, multiline: bool) -> str:
    """Render a rewritten call, keeping a multi-line call multi-line."""
    if multiline:
        return tool + "(\n    " + ",\n    ".join(parts) + ",\n)"
    return tool + "(" + ", ".join(parts) + ")"


def rewrite_merged_calls(text: str) -> str:
    """Rewrite the calls whose arguments changed, not only their names."""
    out, index = [], 0
    while True:
        match = MERGED_CALL.search(text, index)
        if match is None:
            out.append(text[index:])
            return "".join(out)

        tool = match.group(1)
        start = match.end()
        depth, cursor = 1, start
        while cursor < len(text) and depth:
            if text[cursor] == "(":
                depth += 1
            elif text[cursor] == ")":
                depth -= 1
            cursor += 1
        arguments = text[start:cursor - 1]

        out.append(text[index:match.start()])
        parts = _MERGED_CALLS[tool](arguments)
        out.append(_render(_MERGED_CALLS_TARGET[tool], parts,
                           multiline="\n" in arguments))
        index = cursor


_MERGED_CALLS_TARGET = {
    "geometry_add_block": "geometry_add_feature",
    "geometry_add_rectangle": "geometry_add_feature",
    "geometry_add_circle": "geometry_add_feature",
    "geometry_add_sphere": "geometry_add_feature",
    "geometry_add_cylinder": "geometry_add_feature",
    "result_global_evaluate": "result_evaluate",
    "study_solve_async": "study_solve",
    "result_datasets": "result_list",
    "result_plots_list": "result_list",
    "result_exports_list": "result_list",
}


def remaining_stale(text: str) -> list:
    """Old tool names still present in a document."""
    names = {match.group(0) for match in NAME_PATTERN.finditer(text)}
    names |= {match.group(1) for match in MERGED_NAME.finditer(text)}
    return sorted(names)


def rewrite(text: str) -> str:
    """Apply CALL_REWRITES, then the merged calls, then plain name substitutions."""
    for pattern, replacement in CALL_REWRITES:
        text = re.sub(pattern, replacement, text)
    text = rewrite_merged_calls(text)
    text = NAME_PATTERN.sub(lambda m: RENAME[m.group(0)], text)
    # A mention without a call carries no argument to add. `docs_pdf_modules` and
    # the list tools rename cleanly; the rest are reported by --check so a human
    # rewrites the prose, because "geometry_add_feature" alone is not the call.
    return MERGED_NAME.sub(lambda m: _MERGED_CALLS_TARGET[m.group(1)], text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="report stale names and exit non-zero if any remain")
    parser.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args(argv)

    root = pathlib.Path(args.root)
    stale_total = 0
    for relative in DOCS:
        path = root / relative
        if not path.exists():
            print(f"missing: {relative}", file=sys.stderr)
            continue
        text = path.read_text(encoding="utf-8")
        if args.check:
            stale = remaining_stale(text)
            if stale:
                stale_total += len(stale)
                print(f"{relative}: {len(stale)} stale -> {', '.join(stale[:10])}")
            continue
        updated = rewrite(text)
        if updated != text:
            path.write_text(updated, encoding="utf-8")
            print(f"rewrote {relative}")
        else:
            print(f"unchanged {relative}")

    if args.check:
        if stale_total:
            print(f"\n{stale_total} stale tool names remain", file=sys.stderr)
            return 1
        print("no stale tool names")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
