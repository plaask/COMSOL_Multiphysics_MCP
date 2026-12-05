"""Offline reference catalog: what this COMSOL install actually accepts.

None of these tools need a running COMSOL session. They answer the questions that
otherwise cost a failed ``create`` call: is this interface id real for this
version, which feature types does it expose, what property names does a feature
take, what element order does it default to.

Two data sources are layered:

1. ``src/resources/static_catalog/*.json`` — extracted offline from the install's
   ``plugins/com.comsol.*.jar`` (plugin.xml OSGi extension points) and
   ``data/completion/*.xml``. Covers 291 interfaces, 14 211 registry features and
   117 640 resolved property rows across 25 modules.
2. ``src/tools/electrochemistry_data.py`` — 26 interfaces and 688 features that
   were verified against a live COMSOL 6.3 session. Layered on top because it
   knows things the static extraction does not: six corrosion and
   electrodeposition interfaces that are absent from the static registry, the
   correct entity dimension for shell features, plus English/Chinese labels and a
   category grouping.

The overlay is applied at load time rather than baked into the JSON files: the
static extraction needs the COMSOL install directory, which is not part of this
repository.
"""

from __future__ import annotations

import json
import os
from typing import Optional

from mcp.server.fastmcp import FastMCP

from ._annotations import READ
from ._common import fail, ok

_DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "resources", "static_catalog",
)

_LAYER_DOC = {
    "geometry": "geometry feature types (geom.xml)",
    "mesh": "mesh feature types (mesh.xml)",
    "solver": "top-level solver feature types (sol.xml)",
    "solver_sub": "solver sub-feature types (linear/nonlinear solvers, adaption, ...)",
    "study": "study step and study feature types (study.xml)",
    "function": "function types incl. DNN/GaussianProcess/PolynomialChaosExpansion (func.xml)",
    "plot": "plot types (result.xml)",
    "numerical": "derived-value node types (numerical.xml)",
    "dataset": "dataset types (dataset.xml)",
    "export": "export types (export.xml)",
}

# Entity-level name -> COMSOL entity dimension, used when the static registry's
# `domainlevels` naming has to be normalised (it mixes `domain`, `domainRel`,
# `boundary`, `boundaryRel`, `edgeRel`, `point` and combinations of those).
_LEVEL_TO_DIM = {"domain": 3, "boundary": 2, "edge": 1, "point": 0}

_cache: dict = {}


# ---------------------------------------------------------------------------
# Raw data access
# ---------------------------------------------------------------------------

def _load(name: str):
    """Load one static catalog JSON file (cached per process)."""
    if name not in _cache:
        with open(os.path.join(_DATA_DIR, name + ".json"), encoding="utf-8") as handle:
            _cache[name] = json.load(handle)
    return _cache[name]


def _registry():
    """The verified-overlay registry, or an empty dict when unavailable."""
    if "_registry" not in _cache:
        try:
            from .electrochemistry_data import ELECTROCHEMISTRY_INTERFACES
            _cache["_registry"] = ELECTROCHEMISTRY_INTERFACES
        except Exception:
            _cache["_registry"] = {}
    return _cache["_registry"]


def _interfaces() -> list:
    """Static interfaces, extended with the interfaces only the overlay knows."""
    interfaces = _load("physics_interfaces")
    known = {entry["id"] for entry in interfaces}
    extra = []
    for interface_id, entry in _registry().items():
        if interface_id in known:
            continue
        extra.append({
            "id": interface_id,
            "shortname": entry.get("label_en") or interface_id,
            "sdimtypes": None,
            "license": None,
            "module": "verified-registry",
            "features": [
                {
                    "id": name,
                    "depth": 1,
                    "parent": interface_id,
                    "domainlevels": _feature_levels(feature),
                    "singleton": bool(feature.get("singleton")) or None,
                }
                for name, feature in (entry.get("features") or {}).items()
            ],
        })
    return interfaces + extra


def _feature_levels(feature: dict) -> Optional[str]:
    """Best-effort entity-level string for an overlay-only feature."""
    levels = feature.get("levels")
    if levels:
        return str(levels)
    dim = feature.get("dim_3d")
    if dim is None:
        return None
    return {3: "domain", 2: "boundary", 1: "edge", 0: "point"}.get(int(dim))


def _normalise_levels(domainlevels: Optional[str]) -> Optional[list]:
    """Turn a static `domainlevels` string into a list of entity-level names."""
    if not domainlevels:
        return None
    levels = []
    for part in domainlevels.split(","):
        cleaned = part.strip().replace("Rel", "").replace("Below", "")
        if cleaned and cleaned != "parent" and cleaned not in levels:
            levels.append(cleaned)
    return levels or None


def _derived_dim(domainlevels: Optional[str]) -> Optional[int]:
    """Entity dimension implied by a static `domainlevels` string, if unambiguous."""
    levels = _normalise_levels(domainlevels)
    if not levels or len(levels) != 1:
        return None
    return _LEVEL_TO_DIM.get(levels[0])


# ---------------------------------------------------------------------------
# Interfaces and couplings
# ---------------------------------------------------------------------------

def search_interfaces(query: str) -> list:
    """Match interface id / shortname / module against a substring."""
    needle = (query or "").lower()
    registry = _registry()
    output = []
    for entry in _interfaces():
        haystack = " ".join(filter(None, [
            entry.get("id"), entry.get("shortname"), entry.get("module"),
        ])).lower()
        if needle and needle not in haystack:
            continue
        item = {
            "id": entry["id"],
            "shortname": entry.get("shortname"),
            "module": entry["module"],
            "sdimtypes": entry.get("sdimtypes"),
            "license": entry.get("license"),
            "n_features": len(entry["features"]),
        }
        verified = registry.get(entry["id"])
        if verified:
            item["verified"] = True
            item["label_en"] = verified.get("label_en")
            item["label_zh"] = verified.get("label_zh")
            item["category"] = verified.get("category")
        output.append(item)
    return output


def search_couplings(query: str) -> list:
    """Match multiphysics coupling id / description / module."""
    needle = (query or "").lower()
    output = []
    for coupling in _load("couplings"):
        haystack = " ".join(filter(None, [
            coupling.get("id"), coupling.get("descr"), coupling.get("module"),
        ])).lower()
        if needle and needle not in haystack:
            continue
        output.append(coupling)
    return output


def interface_features(interface_id: str) -> Optional[dict]:
    """Registry entry (plugin.xml tree) merged with resolved property schemas."""
    target = None
    for entry in _interfaces():
        if entry["id"].lower() == interface_id.lower():
            target = dict(entry)
            target["features"] = [dict(f) for f in entry["features"]]
            break
    if target is None:
        return None

    schema = physics_schema(target["id"])
    if schema is not None:
        target["interface_props"] = schema.get("interface_props", {})
        by_name = {
            feature["name"]: feature
            for feature in schema.get("features", [])
            if "name" in feature
        }
        for feature in target["features"]:
            resolved = by_name.get(feature["id"])
            if not resolved:
                continue
            if resolved.get("props"):
                feature["props"] = resolved["props"]
            if resolved.get("subfeatures"):
                feature["subfeatures"] = resolved["subfeatures"]
        extra = [
            feature for feature in schema.get("features", [])
            if feature.get("name") not in {f["id"] for f in target["features"]}
        ]
        if extra:
            target["completion_only_features"] = extra

    verified = _registry().get(target["id"])
    if verified:
        target["verified"] = True
        target["label_en"] = verified.get("label_en")
        target["label_zh"] = verified.get("label_zh")
        target["category"] = verified.get("category")
        target["design_only_types"] = verified.get("design_only_types") or []
        overlay = verified.get("features") or {}
        for feature in target["features"]:
            extra = overlay.get(feature["id"])
            if not extra:
                continue
            if extra.get("description"):
                feature["description"] = extra["description"]
            if extra.get("dim_3d") is not None:
                feature["dim_3d"] = extra["dim_3d"]
            if extra.get("singleton"):
                feature["singleton"] = True
            if extra.get("subfeatures"):
                feature["subfeatures"] = extra["subfeatures"]
            if extra.get("default_children"):
                feature["default_children"] = extra["default_children"]
    return target


# ---------------------------------------------------------------------------
# Property schemas, variables, discretisation, layers
# ---------------------------------------------------------------------------

def physics_schema(interface_id: str) -> Optional[dict]:
    """Resolved per-feature property schemas for one physics interface."""
    schemas = _load("physics_schemas")
    if interface_id in schemas:
        return schemas[interface_id]
    lowered = interface_id.lower()
    for key, value in schemas.items():
        if key.lower() == lowered:
            return value
    return None


def layer_schema(layer: str, type_name: str) -> Optional[list]:
    """Resolved property schema for one feature type of a modelling layer."""
    schemas = (_load("layer_property_schemas") or {}).get(layer)
    if not schemas:
        return None
    if type_name in schemas:
        return schemas[type_name]
    lowered = type_name.lower()
    for key, value in schemas.items():
        if key.lower() == lowered:
            return value
    return None


def layer_types(layer: str) -> Optional[list]:
    """Valid type names for one modelling layer."""
    return (_load("layer_types") or {}).get(layer)


def variables_search(query: str, module: Optional[str] = None,
                     name_only: bool = False, limit: int = 50) -> list:
    """Search the extracted physics variable dictionary."""
    database = _load("physics_variables")
    needle = (query or "").lower()
    output = []
    for class_path, data in database.items():
        class_module = class_path.split("/")[2] if class_path.count("/") >= 2 else ""
        if module and module.lower() not in class_module:
            continue
        class_name = class_path.split("/")[-1]
        for variable in data.get("variables", []):
            if name_only:
                haystack = variable["name"].lower()
            else:
                haystack = " ".join([
                    variable["name"],
                    variable.get("expression") or "",
                    variable.get("descr") or "",
                ]).lower()
            if needle and needle not in haystack:
                continue
            output.append({
                "class": class_name,
                "module": class_module,
                "name": variable["name"],
                "expression": (variable.get("expression") or "")[:160],
                "statevar": variable.get("label") == "STATEVAR",
            })
            if len(output) >= limit:
                return output
    return output


def discretization(interface_id: str) -> Optional[dict]:
    """Default element orders and boundary-flux switches for an interface."""
    index = _load("discretization_index")
    if interface_id in index:
        return index[interface_id]
    lowered = interface_id.lower()
    for key, value in index.items():
        if key.lower() == lowered:
            return value
    return None


def coverage_summary() -> dict:
    """Coverage summary: what the offline catalog knows and where it came from."""
    meta = dict(_load("meta"))
    counts = dict(meta.get("counts") or {})
    counts["verified_registry_interfaces"] = len(_registry())
    counts["verified_registry_features"] = sum(
        len(entry.get("features") or {}) for entry in _registry().values()
    )
    meta["counts"] = counts
    meta["layers"] = _LAYER_DOC
    meta["note"] = (
        "Static extraction covers the installed modules. The verified registry "
        "adds six corrosion/electrodeposition interfaces that the static "
        "registry lacks, plus labels, categories and corrected entity dimensions."
    )
    return meta


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the catalog_* tools."""

    @mcp.tool(annotations=READ)
    def catalog_info() -> dict:
        """Show what the offline catalog covers: version, counts, provenance.

        Works without a running COMSOL session.

        Returns:
            Coverage summary plus the meaning of each modelling layer.
        """
        return coverage_summary()

    @mcp.tool(annotations=READ)
    def catalog_search(query: str = "", kind: Optional[str] = None,
                       category: Optional[str] = None) -> dict:
        """Search physics interfaces and multiphysics couplings offline.

        Call this before ``physics_add`` or ``physics_coupling_add`` to confirm a
        type name exists on this install and to see its license requirement. An
        empty ``query`` lists everything.

        ``category`` filters the verified registry, which groups battery, fuel
        cell, corrosion, electrodeposition and current-distribution interfaces.
        Values: battery, corrosion, current_distribution, electroanalysis,
        electrodeposition, fuel_cell_electrolyzer, shell_bem_pipe, transport.

        Args:
            query: Substring of interface id / shortname / module, or a coupling
                id. Empty matches all.
            kind: "interface", "coupling", or None for both
            category: Verified-registry category filter (interfaces only)

        Returns:
            Matching interfaces and/or couplings with license and feature counts.
        """
        kind = (kind or "both").lower()
        result = {}
        if kind in ("interface", "both"):
            matches = search_interfaces(query)
            if category:
                matches = [m for m in matches if m.get("category") == category]
            result["interfaces"] = matches[:50]
            result["interface_count"] = len(matches)
        if kind in ("coupling", "both"):
            matches = search_couplings(query)
            result["couplings"] = matches[:50]
            result["coupling_count"] = len(matches)
        return ok(**result)

    @mcp.tool(annotations=READ)
    def catalog_features(interface_id: str) -> dict:
        """List an interface's feature types with their property schemas.

        Returns feature names, nesting (parent/depth), entity levels, singleton
        flags and the RESOLVED property list per feature (name/type/default).
        This is the authoritative answer to "what may I put in
        ``physics_feature_create`` / ``physics_feature_set``".

        Example: ``interface_id="LithiumIonBatteryMPH"`` shows PorousElectrode
        with its 80+ properties (sigmal, Dl, taul, epsl, ...).

        Args:
            interface_id: Interface id from catalog_search

        Returns:
            Interface metadata, its features and the interface-level properties.
        """
        entry = interface_features(interface_id)
        if entry is None:
            return fail(
                f"Interface '{interface_id}' not found. "
                "Call catalog_search to discover valid ids."
            )
        return ok(**entry)

    @mcp.tool(annotations=READ)
    def catalog_properties(layer: str, type_name: str) -> dict:
        """Resolved property schema for one feature type of a modelling layer.

        Layers: geometry, mesh, solver, solver_sub, study, function, plot,
        numerical, dataset, export.

        Example: ``layer="mesh", type_name="Size"`` returns
        hmax/hmin/hcurve/hgrad/hnarrow/hauto/custom with types and defaults.

        Args:
            layer: Modelling layer name
            type_name: Feature type within that layer

        Returns:
            Property names with types and defaults.
        """
        properties = layer_schema(layer, type_name)
        if properties is None:
            available = sorted((_load("layer_property_schemas") or {}).get(layer, {}))
            return fail(
                f"No schema for '{type_name}' in layer '{layer}'.",
                layer=layer,
                layer_types_with_schema=available[:80],
            )
        return ok(layer=layer, type=type_name, properties=properties,
                  note=_LAYER_DOC.get(layer, ""))

    @mcp.tool(annotations=READ)
    def catalog_variables(query: str, module: Optional[str] = None,
                          name_only: bool = False) -> dict:
        """Search the offline physics variable dictionary.

        About 19 000 variables with their defining expressions, extracted from the
        decompiled physics-builder classes across all modules. Use it before
        writing postprocessing expressions, to discover what an interface
        actually defines.

        Examples: ``query="eta", module="bfc"`` finds overpotential definitions
        (eta = Ect-item.Eeq); ``query="itotavg"`` finds averaged current density.
        ``statevar`` marks state variables (initial/update expressions).

        Args:
            query: Substring to match against variable names (and expressions)
            module: Restrict to one module, e.g. "bfc", "cfd", "heat"
            name_only: Match variable names only, ignoring expressions

        Returns:
            Matching variables with defining expressions.
        """
        hits = variables_search(query, module, name_only)
        return ok(query=query, module=module, n_hits=len(hits), variables=hits)

    @mcp.tool(annotations=READ)
    def catalog_discretization(interface_id: str) -> dict:
        """Default discretisation (element order per field, boundary-flux switches).

        Explains behaviour such as why Laminar Flow needs stabilisation
        (equal-order P1P1).

        Example: ``interface_id="LithiumIonBatteryMPH"`` returns
        order_concentration=2, order_electricpotential=2.

        Args:
            interface_id: Interface id from catalog_search

        Returns:
            Element orders and discretisation switches.
        """
        entry = discretization(interface_id)
        if entry is None:
            return fail(
                f"No discretisation entry for '{interface_id}'.",
                n_known=len(_load("discretization_index")),
            )
        return ok(interface=interface_id, **entry)

    @mcp.tool(annotations=READ)
    def catalog_layer(layer: str) -> dict:
        """List the valid type names for one modelling layer.

        Layers: geometry, mesh, solver, solver_sub, study, function, plot,
        numerical, dataset, export. Validate type strings here before creating
        anything: ``study_create`` only accepts study step types, and
        ``global_function_create`` only accepts function types, both of which are
        listed here.

        Args:
            layer: Modelling layer name

        Returns:
            Type names valid for that layer on this install.
        """
        types = layer_types(layer)
        if types is None:
            return fail(
                f"Unknown layer '{layer}'.",
                available=sorted(_LAYER_DOC),
            )
        return ok(layer=layer, types=types, note=_LAYER_DOC.get(layer, ""))
