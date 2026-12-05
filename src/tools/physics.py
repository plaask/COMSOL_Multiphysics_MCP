"""Physics: Component ▸ Physics, Multiphysics and the Physics Builder.

One layer holds everything that describes the equations, because in the Model
Builder it is one branch. A topic — electrostatics, heat transfer, acoustics, a
PDE form, a battery interface — is a value of ``physics_type``, not a tool name:
``physics_add(physics_type="HeatTransfer")`` replaces nine near-identical
``physics_add_*`` wrappers, and ``physics_add_interface`` covers the interfaces
whose feature trees were verified against a live session.

Boundary and domain conditions are created through one tool,
``physics_boundary_create``, because every COMSOL condition is the same three
calls: create a feature of a type, select entities, set properties. The eight
former boundary tools differed only in which property names they hardcoded
(``q0``, ``T0``, ``h``, ``U0``, ``p0``) and in whether they reported rejected
properties; here those names are just entries in ``properties``, and rejections
are always reported.
"""

from __future__ import annotations

from typing import Optional, Sequence, Union

from mcp.server.fastmcp import FastMCP

from ._annotations import DESTROY, READ, WRITE, WRITE_IDEMPOTENT
from ._common import (
    apply_entity_selection,
    apply_properties,
    apply_selection,
    dump_node,
    fail,
    find_feature,
    find_physics,
    jtags,
    ok,
    readback,
    require_model,
    resolve_component,
    resolve_feature_path,
    resolve_geometry,
    set_properties,
    unique_tag,
    walk_features,
)
from . import physics_registry
from .physicsbuilder import (
    generate_mphphb,
    physicsbuilder_status as _builder_status,
    register_mphphb,
)

# What every interface needs to know about its geometry. COMSOL 6.x requires the
# geometry tag at create time; without it the interface is created at space
# dimension 0D and fails to initialise. This is the single most common cause of
# "physics_add silently produced an unusable interface".
GEOMETRY_TAG_REQUIRED = (
    "COMSOL 6.x requires the geometry tag when creating a physics interface; "
    "without it the interface is created at 0D and never initialises."
)


# ---------------------------------------------------------------------------
# Interface management
# ---------------------------------------------------------------------------

def physics_list_core(model) -> dict:
    """List physics interfaces and multiphysics couplings."""
    try:
        physics = model.physics()
        multiphysics = model.multiphysics()
    except Exception as exc:
        return fail(f"Failed to list physics: {exc}")
    return ok(
        physics=physics,
        multiphysics=multiphysics,
        physics_count=len(physics),
        multiphysics_count=len(multiphysics),
    )


def _geometry_dimension(component, geometry_name: Optional[str] = None) -> int:
    """Space dimension of a component's geometry."""
    geometry_tag = resolve_geometry(component, geometry_name)
    return int(component.geom(geometry_tag).getSDim())


def physics_add_core(model, physics_type: str,
                     physics_tag: Optional[str] = None,
                     domain_selection: Optional[Sequence[int]] = None,
                     component_name: Optional[str] = None,
                     geometry_name: Optional[str] = None,
                     dependent_variables: Optional[Sequence[str]] = None,
                     equation_properties: Optional[dict] = None) -> dict:
    """Create a physics interface of any type."""
    try:
        component = resolve_component(model.java, component_name)
        geometry_tag = resolve_geometry(component, geometry_name)
    except ValueError as exc:
        return fail(str(exc))

    tag = physics_tag or unique_tag(component.physics(), physics_type[:4].lower())

    # PDE interfaces take the dependent variables in the create call; everything
    # else takes the geometry tag. Distinguishing them here is what lets one tool
    # cover the three former physics_add_*_form_pde wrappers.
    is_pde = "formpde" in physics_type.lower()
    try:
        if is_pde:
            variables = list(dependent_variables) if dependent_variables else ["u"]
            physics = component.physics().create(tag, physics_type, variables)
        else:
            physics = component.physics().create(tag, physics_type, geometry_tag)
    except Exception as exc:
        return fail(
            f"Failed to add physics '{physics_type}' as '{tag}': {exc}. "
            f"{GEOMETRY_TAG_REQUIRED if not is_pde else ''} "
            'Call catalog_search to confirm the type name exists on this install '
            "and check its license."
        )

    if domain_selection:
        try:
            physics.selection().set([int(d) for d in domain_selection])
        except Exception as exc:
            return fail(
                f"Interface '{tag}' was created but its domain selection was "
                f"rejected: {exc}. Set it with physics_set_interface_selection."
            )

    payload = {
        "name": str(physics.label()),
        "type": physics_type,
        "tag": tag,
        "component": str(component.tag()),
        "geometry": geometry_tag,
        "domain_selection": (
            list(domain_selection) if domain_selection else "all"
        ),
    }

    if is_pde:
        variables = list(dependent_variables) if dependent_variables else ["u"]
        payload["dependent_variables"] = variables
        property_failures = {}
        if equation_properties:
            equation_tags = jtags(physics.feature().tags())
            if equation_tags:
                property_failures = set_properties(
                    physics.feature(equation_tags[0]), equation_properties
                )
            else:
                property_failures = {
                    "_": "no equation feature was created for this interface"
                }
        payload["equation_properties"] = equation_properties or {}
        result = ok(physics=payload)
        if property_failures:
            result["success"] = False
            result["property_errors"] = property_failures
        return result

    defaults = {}
    try:
        for feature_tag in jtags(physics.feature().tags()):
            try:
                defaults[feature_tag] = str(physics.feature(feature_tag).getType())
            except Exception:
                defaults[feature_tag] = None
    except Exception:
        pass
    payload["default_features"] = defaults
    return ok(physics=payload)


def physics_remove_core(model, physics_name: str) -> dict:
    """Remove a physics interface."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    component, physics = context
    try:
        component.physics().remove(str(physics.tag()))
    except Exception as exc:
        return fail(f"Failed to remove physics '{physics_name}': {exc}")
    return ok(removed=physics_name, remaining=jtags(component.physics().tags()))


def physics_list_features_core(model, physics_name: str,
                               include_details: bool = False,
                               recursive: bool = True) -> dict:
    """List the features of a physics interface, with selections and state."""
    java = model.java
    found = None
    for component_tag in jtags(java.component().tags()):
        component = java.component(component_tag)
        for physics_tag in jtags(component.physics().tags()):
            node = component.physics(physics_tag)
            if str(node.label()) == physics_name or physics_tag == physics_name:
                found = (component_tag, physics_tag, node)
                break
        if found:
            break
    if found is None:
        available = [
            str(java.component(ct).physics(pt).label())
            for ct in jtags(java.component().tags())
            for pt in jtags(java.component(ct).physics().tags())
        ]
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )

    component_tag, physics_tag, physics = found
    errors: list = []

    def describe(feature, prefix: str) -> dict:
        data = dump_node(feature, "feature")
        if include_details:
            data.pop("props", None)
            props, failures = _detailed_props(feature)
            if props:
                data["props"] = props
            if failures:
                data["prop_read_failures"] = failures
        else:
            data.pop("props", None)
        path = f"{prefix}/{feature.tag()}"
        nested = []
        try:
            for sub_tag in jtags(feature.feature().tags()):
                nested.append(describe(feature.feature(sub_tag), path))
        except Exception:
            pass
        if nested:
            data["features"] = nested
        return data

    prop_nodes = []
    try:
        for prop_tag in jtags(physics.prop().tags()):
            prop_node = physics.prop(prop_tag)
            entry = {"tag": str(prop_node.tag()), "label": str(prop_node.label())}
            try:
                entry["type"] = str(prop_node.getType())
            except Exception:
                pass
            if include_details:
                props, _ = _detailed_props(prop_node)
                if props:
                    entry["props"] = props
            prop_nodes.append(entry)
    except Exception:
        prop_nodes = []

    features = [
        describe(physics.feature(tag), f"{component_tag}/physics/{physics_tag}")
        for tag in jtags(physics.feature().tags())
    ]
    for feature in features:
        feature["name"] = feature.get("label")

    if not recursive:
        for feature in features:
            feature.pop("features", None)

    result = ok(
        component=component_tag,
        tag=physics_tag,
        physics=str(physics.label()),
        features=features,
        prop_nodes=prop_nodes,
        count=len(features),
    )
    if errors:
        result["read_errors"] = errors
    return result


def _detailed_props(java) -> tuple[dict, list]:
    """Read a node's properties, truncating oversized values."""
    from ._common import jprops
    return jprops(java)


# ---------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------

def feature_info_core(model, physics_name: str, feature_path: str) -> dict:
    """Read one feature at any nesting depth."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    node, _, _, error = resolve_feature_path(physics, feature_path)
    if error:
        return error
    data = dump_node(node, "feature")
    errors: list = []
    nested = walk_features(node, errors)
    if nested:
        data["features"] = nested
    data["path"] = f"{physics_name}/{feature_path}"
    result = ok(feature=data)
    if errors:
        result["read_errors"] = errors
    return result


def feature_create_core(model, physics_name: str, feature_type: str,
                        tag: Optional[str] = None,
                        parent: Optional[str] = None,
                        dim: Optional[int] = None,
                        selection=None,
                        selection_all: bool = False,
                        properties: Optional[dict] = None,
                        label: Optional[str] = None,
                        physics_type_hint: Optional[str] = None,
                        entity_selection: Optional[dict] = None) -> dict:
    """Create a physics feature, optionally nested, with selection and properties."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    component, physics = context

    # Registry-driven singleton reuse: several interfaces ship one instance of a
    # feature and COMSOL refuses a second one.
    if physics_type_hint and physics_registry.is_singleton(physics_type_hint,
                                                           feature_type):
        owner = find_feature(physics, parent) if parent else physics
        if owner is not None:
            for candidate in jtags(owner.feature().tags()):
                existing = owner.feature(candidate)
                try:
                    if str(existing.getType()) == feature_type:
                        failures = (
                            set_properties(existing, properties)
                            if properties else {}
                        )
                        result = ok(feature={
                            "tag": str(existing.tag()),
                            "type": feature_type,
                            "reused_default_instance": True,
                            "parent_feature": parent,
                            "properties": properties or {},
                        })
                        if failures:
                            result["success"] = False
                            result["property_errors"] = failures
                        result["note"] = (
                            f"'{feature_type}' is a singleton; the existing default "
                            "instance was reused because COMSOL does not allow a "
                            "second one."
                        )
                        return result
                except Exception:
                    continue

    # Resolve the nesting owner.
    holder, listing = physics, physics.feature()
    if parent:
        holder, _, _, error = resolve_feature_path(physics, parent)
        if error:
            return error
        listing = holder.feature()

    # Resolve the dimension: catalog-derived candidates, or an explicit override.
    if dim is not None:
        dimensions = [int(dim)]
    else:
        try:
            geometry_tag = resolve_geometry(component)
            space_dim = int(component.geom(geometry_tag).getSDim())
            base_dim = space_dim - 1
        except Exception:
            space_dim, base_dim = 3, 2
        dimensions = physics_registry.candidate_dimensions(
            physics_type_hint, feature_type,
            base_dim=base_dim, space_dim=space_dim,
        )
        if parent is not None:
            try:
                parent_dim = int(holder.selection().dim())
                dimensions = [parent_dim] + [d for d in dimensions
                                             if d != parent_dim]
            except Exception:
                pass

    tag = tag or unique_tag(listing, feature_type[:3].lower())
    created = None
    used_dim = None
    errors = []
    for candidate_dim in dimensions:
        try:
            if parent is not None:
                created = holder.create(tag, feature_type, int(candidate_dim))
            else:
                created = physics.create(tag, feature_type, int(candidate_dim))
            used_dim = candidate_dim
            break
        except Exception as exc:
            errors.append(f"dim {candidate_dim}: {str(exc).splitlines()[0][:110]}")

    if created is None and parent is None and dim is None:
        try:
            created = physics.create(tag, feature_type)
            used_dim = "global"
        except Exception as exc:
            errors.append(f"global: {str(exc).splitlines()[0][:110]}")

    if created is None:
        schema = physics_registry.feature_schema(physics_type_hint, feature_type)
        hint = ""
        if schema:
            hint = (f"Catalog says '{feature_type}' is a "
                    f"{schema.get('domainlevels') or '?'} feature "
                    f"(singleton={schema.get('singleton')}). Call "
                    f"catalog_features('{physics_type_hint}') for its full entry.")
        else:
            hint = (f"'{feature_type}' is not listed as a feature of "
                    f"'{physics_type_hint}'. Call catalog_features on the "
                    "interface to see the valid feature ids.")
        return fail(
            f"Could not create '{feature_type}'. Tried dimensions "
            f"{dimensions}. Errors: {'; '.join(errors)}",
            hint=hint,
        )

    if entity_selection:
        mode, value = apply_entity_selection(created, **entity_selection)
        selection_report = {"selection_mode": mode, "selection": value}
    elif selection_all:
        created.selection().all()
        selection_report = {"selection_mode": "all", "selection": "all"}
    elif selection is not None:
        applied = apply_selection(created, selection)
        if "selection_error" in applied:
            selection_report = {"selection_error": applied["selection_error"]}
        else:
            selection_report = {"selection_mode": "explicit",
                                "selection": applied["selection"]}
    else:
        selection_report = {}

    failures = set_properties(created, properties) if properties else {}
    if label:
        created.label(label)

    try:
        type_readback = str(created.getType())
    except Exception:
        type_readback = None

    feature = {
        "tag": tag,
        "type": feature_type,
        "dimension": used_dim,
        "parent_feature": parent,
        "properties": properties or {},
        "type_readback": type_readback,
        **selection_report,
    }
    result = ok(feature=feature)
    if failures:
        result["success"] = False
        result["property_errors"] = failures
        result["hint"] = (
            "Some properties were rejected. Call physics_feature_properties to "
            "list the valid names for this feature."
        )
    return result


def feature_set_core(model, physics_name: str, feature_path: str,
                     properties: dict) -> dict:
    """Set properties on an existing physics feature."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    node, _, _, error = resolve_feature_path(physics, feature_path)
    if error:
        return error

    report = apply_properties(node, properties)
    report["success"] = not report["failed"]
    report["path"] = f"{physics_name}/{feature_path}"
    if report["failed"]:
        report["property_errors"] = report["failed"]
    values = readback(node, report["applied"])
    if values:
        report["readback"] = values
    return report


def feature_toggle_core(model, physics_name: str, feature_path: str,
                        enabled: bool) -> dict:
    """Enable or disable a physics feature."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    node, _, _, error = resolve_feature_path(physics, feature_path)
    if error:
        return error
    try:
        node.active(bool(enabled))
        return ok(path=f"{physics_name}/{feature_path}",
                  active=bool(node.isActive()))
    except Exception as exc:
        return fail(f"Failed to toggle '{feature_path}': {exc}")


def feature_delete_core(model, physics_name: str, feature_path: str) -> dict:
    """Delete a physics feature."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context

    parts = [part.strip() for part in feature_path.split("/") if part.strip()]
    if not parts:
        return fail("Empty feature path.")
    if len(parts) == 1:
        listing = physics.feature()
    else:
        holder, _, _, error = resolve_feature_path(physics, "/".join(parts[:-1]))
        if error:
            return error
        listing = holder.feature()
    try:
        listing.remove(parts[-1])
    except Exception as exc:
        return fail(
            f"Failed to remove '{feature_path}': {exc}. "
            f"Available here: {jtags(listing.tags())}"
        )
    return ok(removed=f"{physics_name}/{feature_path}")


def feature_properties_core(model, physics_name: str, feature_tag: str,
                            parent_tag: Optional[str] = None) -> dict:
    """List the property names COMSOL accepts for a feature."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context

    owner = physics
    if parent_tag:
        owner = find_feature(physics, parent_tag)
        if owner is None:
            return fail(
                f"Parent feature not found: {parent_tag}. "
                f"Available: {jtags(physics.feature().tags())}"
            )
    target = find_feature(owner, feature_tag)
    if target is None:
        return fail(
            f"Feature not found: {feature_tag}. "
            f"Available: {jtags(owner.feature().tags())}"
        )
    try:
        names = [str(name) for name in target.properties()]
    except Exception as exc:
        return fail(f"Failed to list properties: {exc}")

    try:
        feature_type = str(target.getType())
    except Exception:
        feature_type = None
    return ok(feature=feature_tag, type=feature_type,
              properties=sorted(names), count=len(names))


def set_feature_selection_core(model, physics_name: str, feature_path: str,
                               selection) -> dict:
    """Change the geometric selection of an existing physics feature."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    node, _, _, error = resolve_feature_path(physics, feature_path)
    if error:
        return error

    applied = apply_selection(node, selection)
    if "selection_error" in applied:
        return fail(
            f"Failed to set the selection of '{feature_path}': "
            f"{applied['selection_error']}. Check the entity numbers against "
            "geometry_boundary_info."
        )
    data = dump_node(node, "feature", with_selection=True)
    return ok(path=f"{physics_name}/{feature_path}", applied=applied,
              selection=data.get("selection"))


def set_interface_selection_core(model, physics_name: str, selection) -> dict:
    """Set the domain selection of a physics interface itself."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    applied = apply_selection(physics, selection)
    if "selection_error" in applied:
        return fail(
            f"Failed to set the interface selection of '{physics_name}': "
            f"{applied['selection_error']}"
        )
    data = dump_node(physics, "feature", with_selection=True)
    return ok(physics=physics_name, applied=applied,
              selection=data.get("selection"))


# ---------------------------------------------------------------------------
# Interface-level property groups
# ---------------------------------------------------------------------------

def interface_properties_core(model, physics_name: str,
                              property_group: str) -> dict:
    """Read an interface-level property group."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    try:
        group = physics.prop(property_group)
        names = [str(name) for name in group.properties()]
    except Exception as exc:
        return fail(
            f"Failed to read property group '{property_group}' on "
            f"'{physics_name}': {exc}. "
            f"Available groups: {jtags(physics.prop().tags())}"
        )

    skipped = ("minput_", "showPhysics", "StudyStep", "pairContrib", "constraint",
               "item.")
    values = {}
    for name in names:
        if name.startswith(skipped):
            continue
        try:
            values[name] = str(group.getString(name))
        except Exception:
            values[name] = None
    return ok(physics=physics_name, property_group=property_group,
              properties=values, count=len(values))


def interface_set_core(model, physics_name: str, property_group: str,
                       properties: dict) -> dict:
    """Write an interface-level property group and read it back."""
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    _, physics = context
    try:
        group = physics.prop(property_group)
    except Exception as exc:
        return fail(
            f"Failed to access property group '{property_group}' on "
            f"'{physics_name}': {exc}. "
            f"Available groups: {jtags(physics.prop().tags())}"
        )

    failures = set_properties(group, properties)
    updated = {}
    for name in properties:
        try:
            updated[name] = str(group.getString(name))
        except Exception:
            updated[name] = None

    result = ok(physics=physics_name, property_group=property_group,
                requested=properties, updated_values=updated)
    if failures:
        result["success"] = False
        result["property_errors"] = failures
        result["hint"] = (
            "Call physics_interface_properties to list the valid property names "
            "for this group."
        )
    return result


# ---------------------------------------------------------------------------
# Boundary conditions
# ---------------------------------------------------------------------------

def boundary_create_core(model, physics_name: str, conditions,
                         dimension: Optional[int] = None) -> dict:
    """Create boundary/domain conditions from one item or a list of items.

    Each item accepts: type (required), boundaries, domains, edges, points,
    selection_name, properties, dimension, tag, label.
    """
    context, available = find_physics(model.java, physics_name)
    if context is None:
        return fail(
            f"Physics interface not found: {physics_name}. Available: {available}"
        )
    component, physics = context

    items = [conditions] if isinstance(conditions, dict) else list(conditions)
    if not items:
        return fail("No conditions were given.")

    default_dim = dimension
    if default_dim is None:
        try:
            geometry_tag = resolve_geometry(component)
            default_dim = int(component.geom(geometry_tag).getSDim()) - 1
        except Exception:
            default_dim = 2

    created, failed = [], []
    for index, item in enumerate(items):
        condition_type = item.get("type") or item.get("boundary_condition")
        if not condition_type:
            failed.append({"index": index, "error": "missing 'type'"})
            continue

        boundaries = item.get("boundaries") or item.get("boundary_selection")
        domains = item.get("domains")
        edges = item.get("edges")
        points = item.get("points")
        selection_name = item.get("selection_name")
        if not any((boundaries, domains, edges, points, selection_name)):
            failed.append({
                "index": index, "type": condition_type,
                "error": "no selection: give boundaries/domains/edges/points or "
                         "selection_name",
            })
            continue

        item_dim = item.get("dimension", default_dim)
        tag = item.get("tag") or unique_tag(physics.feature(),
                                            condition_type[:3].lower())
        try:
            feature = physics.create(tag, condition_type, int(item_dim))
        except Exception as exc:
            failed.append({
                "index": index, "type": condition_type, "tag": tag,
                "dimension": int(item_dim),
                "error": str(exc).splitlines()[0][:160],
            })
            continue

        try:
            if selection_name:
                feature.selection().named(selection_name)
            elif domains:
                feature.selection().set([int(d) for d in domains])
            elif boundaries:
                feature.selection().set([int(b) for b in boundaries])
            elif edges:
                feature.selection().set([int(e) for e in edges])
            elif points:
                feature.selection().set([int(p) for p in points])
        except Exception as exc:
            failed.append({
                "index": index, "type": condition_type, "tag": tag,
                "error": f"selection rejected: {exc}",
            })
            continue

        property_failures = set_properties(feature, item.get("properties") or {})
        if item.get("label"):
            feature.label(item["label"])
        elif selection_name:
            feature.label(f"{condition_type} (Selection {selection_name})")
        elif boundaries:
            feature.label(f"{condition_type} (Boundaries {list(boundaries)})")

        entry = {
            "tag": tag,
            "type": condition_type,
            "dimension": int(item_dim),
            "properties": item.get("properties") or {},
        }
        if selection_name:
            entry["selection_name"] = selection_name
        else:
            entry["entities"] = {
                key: list(value) for key, value in (
                    ("boundaries", boundaries), ("domains", domains),
                    ("edges", edges), ("points", points),
                ) if value
            }
        if property_failures:
            entry["property_errors"] = property_failures
            failed.append(entry)
        else:
            created.append(entry)

    result = {
        "physics": physics_name,
        "created": created,
        "created_count": len(created),
        "failed_count": len(failed),
    }
    if failed:
        result["success"] = False
        result["failed"] = failed
        result["error"] = (
            f"{len(failed)} of {len(items)} condition(s) were not created or had "
            "properties rejected; see 'failed'."
        )
    else:
        result["success"] = True
    return result


# ---------------------------------------------------------------------------
# Multiphysics couplings
# ---------------------------------------------------------------------------

def coupling_add_core(model, coupling_type: str,
                      physics_list: Sequence[str]) -> dict:
    """Create a multiphysics coupling."""
    java = model.java
    context = None
    for name in physics_list:
        context, _ = find_physics(java, name)
        if context:
            break
    if context:
        component = context[0]
    else:
        try:
            component = resolve_component(java)
        except ValueError as exc:
            return fail(str(exc))

    try:
        geometry_tag = resolve_geometry(component)
        coupling = java.multiphysics().create(
            unique_tag(java.multiphysics(), "mp"), coupling_type, geometry_tag
        )
    except Exception as exc:
        return fail(
            f"Failed to add coupling '{coupling_type}': {exc}. The type id must "
            "be a COMSOL coupling id, not a display name; call catalog_search "
            "with kind='coupling' for the valid ids on this install."
        )
    return ok(coupling={
        "name": str(coupling.label()),
        "tag": str(coupling.tag()),
        "type": coupling_type,
        "physics": list(physics_list),
    })


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register(mcp: FastMCP) -> None:
    """Register the physics_* tools."""

    @mcp.tool(annotations=READ)
    def physics_list(model_name: Optional[str] = None) -> dict:
        """List physics interfaces and multiphysics couplings.

        Args:
            model_name: Model name (default: current model)

        Returns:
            Interface and coupling names.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return physics_list_core(model)

    @mcp.tool(annotations=WRITE)
    def physics_add(
        physics_type: str,
        physics_tag: Optional[str] = None,
        domain_selection: Optional[Sequence[int]] = None,
        component_name: Optional[str] = None,
        geometry_name: Optional[str] = None,
        dependent_variables: Optional[Sequence[str]] = None,
        equation_properties: Optional[dict] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Add a physics interface of any type.

        Covers every interface on this install, including the battery, fuel-cell,
        corrosion and electrodeposition interfaces whose feature trees are known
        to ``catalog_features``. Call ``catalog_search`` first when the exact type
        string or its license is uncertain.

        Args:
            physics_type: COMSOL interface type, e.g. "Electrostatics",
                "HeatTransfer", "LaminarFlow", "CoefficientFormPDE",
                "LithiumIonBatteryMPH"
            physics_tag: Interface tag (auto-generated when omitted; pass one to
                make later references stable)
            domain_selection: Domain numbers the interface applies to
            component_name: Component tag (default: first component)
            geometry_name: Geometry tag (default: first geometry)
            dependent_variables: PDE interfaces only — dependent variable names
            equation_properties: PDE interfaces only — properties set on the
                equation feature, e.g. {"c": "1", "a": "0", "f": "1"}
            model_name: Model name (default: current model)

        Returns:
            Created interface, its defaults and any rejected equation properties.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return physics_add_core(
            model, physics_type, physics_tag=physics_tag,
            domain_selection=domain_selection, component_name=component_name,
            geometry_name=geometry_name, dependent_variables=dependent_variables,
            equation_properties=equation_properties,
        )

    @mcp.tool(annotations=WRITE)
    def physics_coupling_add(
        coupling_type: str,
        physics_list: Sequence[str],
        model_name: Optional[str] = None,
    ) -> dict:
        """Add a multiphysics coupling between interfaces.

        ``coupling_type`` is a COMSOL coupling *id*, not a display name. Ids
        registered by the Multiphysics module include ThermalExpansion,
        ElectromagneticHeating, ElectromechanicalForces, PiezoelectricEffect,
        FluidStructureInteractionPair and NonIsothermalFlow; anything else raises
        "Unknown multiphysics coupling". ``catalog_search(kind='coupling')`` lists
        the ids for this install.

        Args:
            coupling_type: COMSOL coupling id
            physics_list: Interfaces to couple; the first entry decides which
                component the coupling is created in
            model_name: Model name (default: current model)

        Returns:
            Created coupling.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return coupling_add_core(model, coupling_type, physics_list)

    @mcp.tool(annotations=DESTROY)
    def physics_remove(
        physics_name: str,
        model_name: Optional[str] = None,
    ) -> dict:
        """Remove a physics interface.

        Destructive to the in-memory model; save a version first.

        Args:
            physics_name: Interface tag or label
            model_name: Model name (default: current model)

        Returns:
            Confirmation and the remaining interfaces.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return physics_remove_core(model, physics_name)

    @mcp.tool(annotations=READ)
    def physics_list_features(
        physics_name: str,
        model_name: Optional[str] = None,
        recursive: bool = True,
        include_details: bool = False,
    ) -> dict:
        """List a physics interface's features, including nested sub-features.

        Returns every feature with its tag, label, COMSOL type, selection and
        enabled state. This is what surfaces a disabled boundary condition — the
        classic reason a condition "has no effect".

        Args:
            physics_name: Interface tag ('tcd') or label ('三次电流分布，Nernst-Planck')
            model_name: Model name (default: current model)
            recursive: Include nested sub-features (default True)
            include_details: Include every property value per feature (default
                False — the output is large; use audit_model for a full dump)

        Returns:
            Features with selection and active state, plus interface prop groups.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return physics_list_features_core(
            model, physics_name, include_details=include_details,
            recursive=recursive,
        )

    @mcp.tool(annotations=READ)
    def physics_feature_info(
        physics_name: str,
        feature_path: str,
        model_name: Optional[str] = None,
    ) -> dict:
        """Read one physics feature at any nesting depth.

        Cheaper than ``audit_model`` when one feature is all you need.

        Args:
            physics_name: Interface tag or label
            feature_path: '/'-separated tag path, e.g. 'es2' or 'es2/er1'
            model_name: Model name (default: current model)

        Returns:
            Feature tag/label/type/active, selection, properties and sub-features.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return feature_info_core(model, physics_name, feature_path)

    @mcp.tool(annotations=WRITE)
    def physics_feature_create(
        physics_name: str,
        feature_type: str,
        tag: Optional[str] = None,
        parent: Optional[str] = None,
        dim: Optional[int] = None,
        selection=None,
        selection_all: bool = False,
        properties: Optional[dict] = None,
        label: Optional[str] = None,
        physics_type_hint: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create a physics feature, optionally nested under a parent.

        Nesting is what electrochemical reactions need: an ElectrodeReaction lives
        under an ElectrodeSurface, not at interface level.

        Two things make creation reliable:

        * ``physics_type_hint`` enables registry-driven dimension resolution. Many
          features only create at one specific entity dimension, and the wrong one
          raises an opaque COMSOL error. With the hint the verified dimension is
          tried first, and singleton features reuse their existing instance
          instead of failing on a duplicate.
        * ``dim`` overrides that when you know better.

        Without either, the tool tries geometric dimension, then one lower, then 1
        and 0, and reports every error it hit.

        Args:
            physics_name: Interface tag or label
            feature_type: COMSOL feature type, e.g. 'ElectrodeReaction', 'Wall',
                'Inflow', 'Ground'
            tag: Feature tag (auto-generated when omitted)
            parent: Parent feature path for nesting, e.g. 'es2'
            dim: Entity dimension override (1 = boundary in 2D, 2 = domain)
            selection: Entity numbers, 'all', or a named-selection tag
            selection_all: Select every entity (default False)
            properties: ``{property: value}`` applied after creation
            label: Display label
            physics_type_hint: Interface type, e.g. 'LithiumIonBatteryMPH', for
                registry-driven dimension and singleton handling
            model_name: Model name (default: current model)

        Returns:
            Created feature with type readback; rejected properties are reported.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return feature_create_core(
            model, physics_name, feature_type, tag=tag, parent=parent, dim=dim,
            selection=selection, selection_all=selection_all,
            properties=properties, label=label,
            physics_type_hint=physics_type_hint,
        )

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def physics_feature_set(
        physics_name: str,
        feature_path: str,
        properties: dict,
        model_name: Optional[str] = None,
    ) -> dict:
        """Set properties on an existing physics feature at any nesting depth.

        Values may be strings, numbers, or lists for array properties. The special
        key ``label`` renames the feature. Every applied value is read back.

        Args:
            physics_name: Interface tag or label
            feature_path: '/'-separated tag path ('es2' or nested 'es2/er1')
            properties: ``{property: value}`` dict
            model_name: Model name (default: current model)

        Returns:
            applied/failed lists plus readback values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return feature_set_core(model, physics_name, feature_path, properties)

    @mcp.tool(annotations=READ)
    def physics_feature_properties(
        physics_name: str,
        feature_tag: str,
        parent_tag: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """List the property names COMSOL accepts for one feature.

        Ask this before setting properties on an unfamiliar feature rather than
        guessing names. ``catalog_features`` gives the same information offline,
        without a running session.

        Args:
            physics_name: Interface tag or label
            feature_tag: Feature tag or label
            parent_tag: Parent feature tag, when the feature is nested
            model_name: Model name (default: current model)

        Returns:
            Sorted property names.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return feature_properties_core(model, physics_name, feature_tag,
                                       parent_tag=parent_tag)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def physics_feature_toggle(
        physics_name: str,
        feature_path: str,
        enabled: bool,
        model_name: Optional[str] = None,
    ) -> dict:
        """Enable or disable a physics feature.

        A disabled feature stays in the model but is excluded from the solve, which
        is the usual explanation for "why is this boundary condition not active".

        Args:
            physics_name: Interface tag or label
            feature_path: Feature tag path
            enabled: True to enable, False to disable
            model_name: Model name (default: current model)

        Returns:
            The new active state.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return feature_toggle_core(model, physics_name, feature_path, enabled)

    @mcp.tool(annotations=DESTROY)
    def physics_feature_delete(
        physics_name: str,
        feature_path: str,
        model_name: Optional[str] = None,
    ) -> dict:
        """Delete a physics feature, including nested ones.

        Destructive to the in-memory model; save a version first if the feature is
        not reproducible from a script.

        Args:
            physics_name: Interface tag or label
            feature_path: Feature tag path; 'es2/er1' deletes only er1
            model_name: Model name (default: current model)

        Returns:
            Confirmation of removal.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return feature_delete_core(model, physics_name, feature_path)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def physics_set_feature_selection(
        physics_name: str,
        feature_path: str,
        selection: Union[list, str],
        model_name: Optional[str] = None,
    ) -> dict:
        """Change the geometric selection of an existing physics feature.

        COMSOL's default features ship with a selection that usually has to be
        corrected — a default Wall on the wrong boundaries, an Outlet on all of
        them. This is that write path.

        Args:
            physics_name: Interface tag or label
            feature_path: Feature tag path ('wallbc1' or nested 'es2/er1')
            selection: Entity numbers, 'all', or a named-selection tag
            model_name: Model name (default: current model)

        Returns:
            The applied selection plus a readback.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return set_feature_selection_core(model, physics_name, feature_path,
                                          selection)

    @mcp.tool(annotations=WRITE_IDEMPOTENT)
    def physics_set_interface_selection(
        physics_name: str,
        selection: Union[list, str],
        model_name: Optional[str] = None,
    ) -> dict:
        """Set the domain selection of a physics interface itself.

        This decides where the interface is solved at all — restricting Laminar
        Flow to the fluid domain keeps it from being solved inside solid
        electrodes. Feature-level selections cannot do that; this can.

        Args:
            physics_name: Interface tag or label
            selection: Domain numbers, 'all', or a named-selection tag
            model_name: Model name (default: current model)

        Returns:
            The applied selection plus a readback.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return set_interface_selection_core(model, physics_name, selection)

    @mcp.tool(annotations=READ)
    def physics_interface_properties(
        physics_name: str,
        property_group: str,
        model_name: Optional[str] = None,
    ) -> dict:
        """Read an interface-level property group.

        Some interfaces keep their main settings outside any feature, in property
        groups on the interface node itself — a lumped battery keeps its capacity,
        initial state of charge, applied current and cycling settings in
        ``BatterySettings``, and its equilibrium-potential model in
        ``CellEquilibriumPotentialProp``.

        Args:
            physics_name: Interface tag or label
            property_group: Group tag, e.g. "BatterySettings"
            model_name: Model name (default: current model)

        Returns:
            Property names and current values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return interface_properties_core(model, physics_name, property_group)

    @mcp.tool(annotations=WRITE)
    def physics_interface_set(
        physics_name: str,
        property_group: str,
        properties: dict,
        model_name: Optional[str] = None,
    ) -> dict:
        """Write an interface-level property group.

        This is how the main settings of a battery interface are configured — they
        are not feature properties. For ``LumpedBattery``'s ``BatterySettings``:

            {"Q_cell0": "2.3[A*h]", "SOC_cell0": "1.0",
             "I_app": "-2.3[A]", "AddFormationLoss": "0"}

        ``I_app`` negative discharges. ``AddFormationLoss: "0"`` disables the 5 %
        formation loss COMSOL adds by default.

        Args:
            physics_name: Interface tag or label
            property_group: Group tag, e.g. "BatterySettings"
            properties: ``{property: value}`` dict
            model_name: Model name (default: current model)

        Returns:
            Per-property acceptance report with the new values.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return interface_set_core(model, physics_name, property_group, properties)

    @mcp.tool(annotations=WRITE)
    def physics_boundary_create(
        physics_name: str,
        conditions,
        dimension: Optional[int] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Create boundary or domain conditions on a physics interface.

        One tool for every condition type: a COMSOL condition is always the same
        three steps — create a feature of a type, select entities, set properties.
        Pass a single dict for one condition or a list for a batch.

        Each item accepts:

        * ``type`` (required) — COMSOL feature type, e.g. 'Temperature',
          'HeatFlux', 'Ground', 'ElectricPotential', 'InletBoundary',
          'OutletBoundary', 'Wall', 'SoundHard', 'DirichletBoundary'
        * ``boundaries`` / ``domains`` / ``edges`` / ``points`` — entity numbers
        * ``selection_name`` — a named selection instead of numbers
        * ``properties`` — the condition's property values
        * ``dimension``, ``tag``, ``label`` — optional overrides

        Property names are passed through, not hardcoded: heat flux is
        ``{"q0": "1e6[W/m^2]"}``, fixed temperature ``{"T0": "293.15[K]"}``,
        convection ``{"h": "10[W/(m^2*K)]", "Text": "293.15[K]"}``, an inlet
        ``{"U0": "1[mm/s]"}``, an outlet ``{"p0": "0"}``. Use
        ``catalog_features(interface_id)`` to look up the names for any interface.

        Rejected properties are always reported, never swallowed — a condition
        that exists but silently ignores its value is worse than a failed call.

        Args:
            physics_name: Interface tag or label
            conditions: One condition dict, or a list of them
            dimension: Default entity dimension (default: derived from the geometry)
            model_name: Model name (default: current model)

        Returns:
            Created conditions and, separately, those that failed.
        """
        model, error = require_model(model_name)
        if error:
            return error
        return boundary_create_core(model, physics_name, conditions,
                                    dimension=dimension)

    @mcp.tool(annotations=WRITE)
    def physics_builder_generate(
        filepath: str,
        typename: str,
        label: str,
        field_variable: str,
        weak_expression: str,
        diffusivity_param: str = "D",
        source_param: str = "f",
        boundary_param: str = "u0",
        extra_substitutions: Optional[dict] = None,
    ) -> dict:
        """Generate a custom physics interface (.mphphb) from the bundled template.

        The template carries one dependent variable, one weak-form domain equation,
        two domain inputs (diffusivity, source), one Dirichlet boundary group and a
        zero-flux default. For steady diffusion the weak expression is
        ``D*∇u·test(∇u)-f*test(u)``.

        After generating, call ``physics_builder_register`` and restart the COMSOL
        session: registration is only read at session start.

        Args:
            filepath: Output .mphphb path
            typename: Interface type for physics().create, e.g. "MyDiffusion"
            label: Display name, e.g. "My Steady Diffusion"
            field_variable: Dependent variable name, e.g. "u"
            weak_expression: COMSOL weak form referencing the field variable,
                the diffusivity/source parameters and test(...)
            diffusivity_param: Name of the diffusivity input (default D)
            source_param: Name of the source input (default f)
            boundary_param: Name of the boundary-value input (default u0)
            extra_substitutions: Optional ``{old: new}`` replacements applied to
                every property value

        Returns:
            Generated file path and the parameters it declares.
        """
        return generate_mphphb(
            filepath, typename, label, field_variable, weak_expression,
            diffusivity_param, source_param, boundary_param,
            extra_substitutions=extra_substitutions,
        )

    @mcp.tool(annotations=WRITE)
    def physics_builder_register(filepath: str) -> dict:
        """Register a .mphphb as a development file, then restart the session.

        Writes ``physicsbuilder.settings.developmentfiles`` and ``usebuilder=on``
        into BOTH ``comsol.prefs`` and ``comsolserver.prefs``. Duplicate entries
        break interface loading, so existing entries are unescaped and deduplicated
        first. COMSOL booleans are on/off — ``true`` is silently ignored.

        Registration is read at session start: restart the COMSOL session, then
        ``physics().create(tag, typename, geom)`` works like a built-in interface.
        A model that uses a custom physics does not embed its definition, so the
        .mphphb must be registered on every machine that opens it.

        Args:
            filepath: Path to the .mphphb file

        Returns:
            Which preference files were changed.
        """
        return register_mphphb(filepath)

    @mcp.tool(annotations=READ)
    def physics_builder_status() -> dict:
        """Show the current Physics Builder registration state.

        Returns:
            The development-file list and usebuilder flag per preference file.
        """
        return ok(prefs=_builder_status())
