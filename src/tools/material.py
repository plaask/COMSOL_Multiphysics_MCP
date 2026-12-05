"""Materials: Component ▸ Materials.

A material node carries property groups; group ``def`` exists from creation, other
groups are made on demand. Values are COMSOL expressions, so they may reference
interpolation functions (OCV curves, concentration-dependent diffusivities, ...),
which is what lets a battery model be built from scratch instead of from an
Application Library skeleton.

``material_assign`` is the shortcut: it creates a material node and fills it with
the built-in property values for a named engineering material, for models where
exact sourced values do not matter.
"""

from __future__ import annotations

from typing import Optional, Union

from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, WRITE, WRITE_IDEMPOTENT
from ._common import (
    apply_selection,
    fail,
    jtags,
    ok,
    require_model,
    resolve_component,
    unique_tag,
)

# The COMSOL client API exposes no loadLibraryMaterial(), so a material node
# created as "Common" comes up with no physical properties. These `def`-group
# values let common interfaces (heat transfer etc.) resolve k / rho / Cp / sigma.
BUILTIN_MATERIALS = {
    "copper": {
        "thermalconductivity": "400[W/(m*K)]", "density": "8960[kg/m^3]",
        "heatcapacity": "385[J/(kg*K)]", "electricconductivity": "5.998e7[S/m]",
        "youngsmodulus": "110e9[Pa]", "poissonsratio": "0.35",
        "relpermittivity": "1", "relpermeability": "1",
    },
    "aluminum": {
        "thermalconductivity": "237[W/(m*K)]", "density": "2700[kg/m^3]",
        "heatcapacity": "900[J/(kg*K)]", "electricconductivity": "3.774e7[S/m]",
        "youngsmodulus": "70e9[Pa]", "poissonsratio": "0.33",
        "relpermittivity": "1", "relpermeability": "1",
    },
    "steel": {
        "thermalconductivity": "44.5[W/(m*K)]", "density": "7850[kg/m^3]",
        "heatcapacity": "475[J/(kg*K)]", "electricconductivity": "4.032e6[S/m]",
        "youngsmodulus": "205e9[Pa]", "poissonsratio": "0.28",
    },
    "steel aisi 4340": {
        "thermalconductivity": "44.5[W/(m*K)]", "density": "7850[kg/m^3]",
        "heatcapacity": "475[J/(kg*K)]", "electricconductivity": "4.032e6[S/m]",
        "youngsmodulus": "205e9[Pa]", "poissonsratio": "0.28",
    },
    "structural steel": {
        "thermalconductivity": "44.5[W/(m*K)]", "density": "7850[kg/m^3]",
        "heatcapacity": "475[J/(kg*K)]", "electricconductivity": "4.032e6[S/m]",
        "youngsmodulus": "200e9[Pa]", "poissonsratio": "0.30",
    },
    "iron": {
        "thermalconductivity": "76.2[W/(m*K)]", "density": "7870[kg/m^3]",
        "heatcapacity": "440[J/(kg*K)]", "electricconductivity": "1.12e7[S/m]",
        "youngsmodulus": "200e9[Pa]", "poissonsratio": "0.29",
    },
    "titanium": {
        "thermalconductivity": "21.9[W/(m*K)]", "density": "4500[kg/m^3]",
        "heatcapacity": "520[J/(kg*K)]", "electricconductivity": "2.38e6[S/m]",
        "youngsmodulus": "116e9[Pa]", "poissonsratio": "0.32",
    },
    "brass": {
        "thermalconductivity": "120[W/(m*K)]", "density": "8500[kg/m^3]",
        "heatcapacity": "380[J/(kg*K)]", "electricconductivity": "1.5e7[S/m]",
        "youngsmodulus": "100e9[Pa]", "poissonsratio": "0.34",
    },
    "silicon": {
        "thermalconductivity": "130[W/(m*K)]", "density": "2329[kg/m^3]",
        "heatcapacity": "700[J/(kg*K)]", "electricconductivity": "1e-12[S/m]",
        "youngsmodulus": "170e9[Pa]", "poissonsratio": "0.28",
        "relpermittivity": "11.7",
    },
    "glass": {
        "thermalconductivity": "1.4[W/(m*K)]", "density": "2500[kg/m^3]",
        "heatcapacity": "840[J/(kg*K)]", "youngsmodulus": "70e9[Pa]",
        "poissonsratio": "0.22",
    },
    "water": {
        "thermalconductivity": "0.6[W/(m*K)]", "density": "1000[kg/m^3]",
        "heatcapacity": "4180[J/(kg*K)]", "dynamicviscosity": "1e-3[Pa*s]",
        "electricconductivity": "5.5e-6[S/m]", "relpermittivity": "80",
    },
    "air": {
        "thermalconductivity": "0.026[W/(m*K)]", "density": "1.225[kg/m^3]",
        "heatcapacity": "1005[J/(kg*K)]", "dynamicviscosity": "1.8e-5[Pa*s]",
        "relpermittivity": "1",
    },
}


# ---------------------------------------------------------------------------
# Core (importable without an MCP round trip)
# ---------------------------------------------------------------------------

def _material_listing(model, component_tag: Optional[str]):
    """Return ``(component, material_listing, error)``."""
    try:
        component = resolve_component(model.java, component_tag)
    except ValueError as exc:
        return None, None, fail(str(exc))
    if component is None:
        return None, None, fail(
            f"Component not found: {component_tag}. Call model_create_component first."
        )
    return component, component.material(), None


def _apply_property_groups(material, property_groups: dict) -> dict:
    """Write ``{group_tag: {property: value}}``, creating missing groups."""
    applied, failed = [], []
    for group, props in property_groups.items():
        try:
            try:
                handle = material.propertyGroup(group)
            except Exception:
                handle = material.propertyGroup().create(group, "User defined")
            for prop, value in props.items():
                try:
                    handle.set(prop, value)
                    applied.append(f"{group}:{prop}")
                except Exception as exc:
                    failed.append(f"{group}:{prop}: {exc}")
        except Exception as exc:
            failed.append(f"group {group}: {exc}")
    return {"applied": applied, "failed": failed}


def _dump_material(material) -> dict:
    """Read group tags and every group's string properties."""
    groups = jtags(material.propertyGroup().tags())
    values = {}
    for group in groups:
        try:
            handle = material.propertyGroup(group)
            values[group] = {
                name: str(handle.getString(name))
                for name in jtags(handle.properties())
                if name != "info"
            }
        except Exception:
            continue
    return {"property_groups": groups, "readback": values}


def material_create_core(model, tag: Optional[str] = None,
                         label: Optional[str] = None,
                         component_tag: Optional[str] = None,
                         selection: Optional[list] = None,
                         selection_all: bool = True,
                         property_groups: Optional[dict] = None) -> dict:
    """Create a material node with property groups on a component."""
    _, listing, error = _material_listing(model, component_tag)
    if error:
        return error

    tag = tag or unique_tag(listing, "mat")
    try:
        # Two-argument create only: the client API rejects create(tag, type, ...).
        listing.create(tag, "Common")
        material = listing.get(tag)
    except Exception as exc:
        return fail(
            f"Failed to create material {tag}: {exc}. The client API accepts "
            'only create(tag, "Common").'
        )

    report = ok(tag=tag)
    if label:
        material.label(label)
    if selection_all:
        try:
            material.selection().all()
            report["selection"] = "all"
        except Exception:
            pass
    elif selection:
        report.update(apply_selection(material, selection))
    if property_groups:
        report["set"] = _apply_property_groups(material, property_groups)
        if report["set"]["failed"]:
            report["success"] = False
            report["property_errors"] = report["set"]["failed"]
    report.update(_dump_material(material))
    return report


def material_set_core(model, material_tag: str,
                      label: Optional[str] = None,
                      component_tag: Optional[str] = None,
                      selection: Optional[Union[list, str]] = None,
                      property_groups: Optional[dict] = None) -> dict:
    """Set label/selection/property groups on an existing material."""
    component, listing, error = _material_listing(model, component_tag)
    if error:
        return error
    try:
        material = component.material(material_tag)
    except Exception:
        return fail(
            f"Material not found: {material_tag}. "
            f"Available: {jtags(listing.tags())}"
        )

    report = {"path": material_tag}
    if label:
        material.label(label)
    if selection is not None:
        report.update(apply_selection(material, selection))
    if property_groups:
        report["set"] = _apply_property_groups(material, property_groups)
        report["success"] = not report["set"]["failed"]
        if report["set"]["failed"]:
            report["property_errors"] = report["set"]["failed"]
    else:
        report["success"] = True
    report.update(_dump_material(material))
    return report


def material_delete_core(model, material_tag: str,
                         component_tag: Optional[str] = None) -> dict:
    """Remove a material node from a component."""
    component, listing, error = _material_listing(model, component_tag)
    if error:
        return error
    try:
        component.material().remove(material_tag)
        return ok(removed=material_tag)
    except Exception as exc:
        return fail(
            f"Failed to remove '{material_tag}': {exc}. "
            f"Available: {jtags(listing.tags())}"
        )


def material_assign_core(model, material_name: str,
                         component_tag: Optional[str] = None,
                         geometry_name: Optional[str] = None,
                         domain_selection: Optional[list] = None) -> dict:
    """Create a material node and fill it with the built-in property values."""
    component, listing, error = _material_listing(model, component_tag)
    if error:
        return error

    tag = material_name.replace(" ", "_").replace("-", "_")
    existing = jtags(listing.tags())
    if tag not in existing:
        try:
            material = listing.create(tag, "Common")
            material.label(material_name)
        except Exception as exc:
            return fail(f"Could not create material node '{tag}': {exc}")
    else:
        material = component.material(tag)

    if domain_selection:
        material.selection().set([int(d) for d in domain_selection])

    builtin = BUILTIN_MATERIALS.get((material_name or "").strip().lower(), {})
    applied = {}
    for prop, value in builtin.items():
        try:
            material.propertyGroup("def").set(prop, value)
            applied[prop] = value
        except Exception:
            continue

    result = ok(
        material=material_name,
        tag=tag,
        component=str(component.tag()),
        domain_selection=list(domain_selection) if domain_selection else "all",
        properties_applied=applied,
    )
    if not builtin:
        result["warning"] = (
            f"No built-in values for '{material_name}'. Known names: "
            f"{sorted(BUILTIN_MATERIALS)}. Use material_set with property_groups "
            "to supply values, or open a GUI model and use audit_export_java to "
            "find the exact group/property names."
        )
    elif not applied:
        result["warning"] = (
            "Material node created but every def-group property was rejected. "
            "The interface may need properties under a different group."
        )
    return result


def material_assign_interface_core(model, physics_name: str,
                                   material_name: str,
                                   domain_selection: Optional[list] = None) -> dict:
    """Create/fill a material node and restrict it to one physics domain set."""
    from ._common import find_physics

    material_result = material_assign_core(
        model, material_name, domain_selection=domain_selection
    )
    if not material_result.get("success"):
        return material_result

    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    return ok(
        material=material_name,
        tag=material_result["tag"],
        physics=str(physics.label()),
        domain_selection=(
            list(domain_selection) if domain_selection else "all"
        ),
        properties_applied=material_result["properties_applied"],
        warning=material_result.get("warning"),
    )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the material_* tools."""

    @mcp.tool(annotations=WRITE)
    def material_create(
        tag: Optional[str] = None,
        label: Optional[str] = None,
        component_tag: Optional[str] = None,
        selection: Optional[list] = None,
        selection_all: bool = True,
        property_groups: Optional[dict] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a material with property groups.

        This is what removes the need to start a battery model from an
        Application Library skeleton. Group values are COMSOL expressions and may
        reference model functions, e.g.
        ``{'def': {'density': '2260[kg/m^3]'}, 'pgliion': {'Ds': 'Ds_neg(cse)'}}``.
        Group ``def`` exists from creation; other groups are created as
        "User defined". For liion interface groups, mirror the group and property
        names from a GUI-built model's ``audit_export_java`` output.

        Args:
            tag: Material tag (auto-generated from the listing when omitted)
            label: Display label, e.g. 'NMC111 (Chen2020)'
            component_tag: Component tag (default: first component)
            selection: Domain numbers; when omitted all domains are selected
            selection_all: Select every domain (default True)
            property_groups: ``{group_tag: {property: value}}``
            model_name: Model name (default: current model)

        Returns:
            Created material with its groups and value readback.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            return material_create_core(
                model, tag=tag, label=label, component_tag=component_tag,
                selection=selection, selection_all=selection_all,
                property_groups=property_groups,
            )
        except Exception as exc:
            return fail(f"Failed to create material: {exc}")

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def material_set(
        material_tag: str,
        label: Optional[str] = None,
        component_tag: Optional[str] = None,
        selection: Optional[Union[list, str]] = None,
        property_groups: Optional[dict] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Set label, selection or property groups on an existing material.

        Missing property groups are created automatically. ``selection`` accepts
        entity numbers, ``'all'``, or a named-selection tag. Use
        ``audit_export_java`` on a GUI material to find exact group and property
        names.

        Args:
            material_tag: Material tag, e.g. 'mat2'
            label: New label
            component_tag: Component tag (default: first component)
            selection: Domain numbers, 'all', or a named-selection tag
            property_groups: ``{group_tag: {property: value}}``
            model_name: Model name (default: current model)

        Returns:
            applied/failed lists plus group value readback.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            return material_set_core(
                model, material_tag, label=label, component_tag=component_tag,
                selection=selection, property_groups=property_groups,
            )
        except Exception as exc:
            return fail(f"Failed to set material: {exc}")

    @mcp.tool(annotations=WRITE)
    def material_assign(
        material_name: str,
        component_tag: Optional[str] = None,
        geometry_name: Optional[str] = None,
        domain_selection: Optional[list] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a material node pre-filled with built-in property values.

        Use this when approximate handbook values are enough and you do not want
        to write property groups by hand. Known names: copper, aluminum, steel,
        steel aisi 4340, structural steel, iron, titanium, brass, silicon, glass,
        water, air.

        The COMSOL client API has no loadLibraryMaterial(), so a material node
        created as "Common" comes up empty — this tool fills the ``def`` group
        explicitly. For any other material use ``material_create`` with
        ``property_groups``.

        Args:
            material_name: One of the built-in names above
            component_tag: Component tag (default: first component)
            geometry_name: Unused, kept for signature symmetry
            domain_selection: Domain numbers (default: all domains)
            model_name: Model name (default: current model)

        Returns:
            Created material tag and the properties that were accepted.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            return material_assign_core(
                model, material_name, component_tag=component_tag,
                geometry_name=geometry_name, domain_selection=domain_selection,
            )
        except Exception as exc:
            return fail(f"Failed to assign material: {exc}")

    @mcp.tool(annotations=DESTROY)
    def material_delete(
        material_tag: str,
        component_tag: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Delete a material from a component.

        Destructive to the in-memory model; call ``model_save_version`` first if
        the material is not reproducible from a script.

        Args:
            material_tag: Material tag
            component_tag: Component tag (default: first component)
            model_name: Model name (default: current model)

        Returns:
            Confirmation of removal.
        """
        model, error = require_model(model_name)
        if error:
            return error
        try:
            return material_delete_core(
                model, material_tag, component_tag=component_tag
            )
        except Exception as exc:
            return fail(f"Failed to delete material: {exc}")
