"""Electrochemistry is a physics topic, not a layer.

These tests keep it that way. The contribution originally shipped ten
``electrochemistry_*`` tools and a private interface registry; both are gone.
What remains is data — 26 interfaces and their features, verified against a live
COMSOL 6.3 session — served through the same ``catalog_*`` lookups and created
through the same ``physics_*`` tools that wave optics or heat transfer use.

The behaviours pinned here are the ones that were electrochemistry-specific and
are now generic:

* an interface whose feature tree is known is created by ``physics_add``;
* a boundary feature is created at the boundary dimension without the caller
  passing ``dim``;
* a singleton feature reuses the instance COMSOL already made;
* a rejected property is reported, not swallowed;
* interface-level property groups (``BatterySettings``) are readable and writable.
"""

from __future__ import annotations

import pytest

from src.tools import _common, catalog, physics, physics_registry
from src.tools.electrochemistry_data import (
    ELECTROCHEMISTRY_INTERFACES,
    INTERFACE_CATEGORIES,
)
from tests.conftest import FakeMCP


# ---------------------------------------------------------------------------
# 1. The verified data survived the refactor
# ---------------------------------------------------------------------------

def test_registry_has_26_verified_interfaces():
    assert len(ELECTROCHEMISTRY_INTERFACES) == 26
    assert INTERFACE_CATEGORIES["battery"] == [
        "BatteryBinaryElectrolyte",
        "BatteryPack",
        "LeadAcidBattery",
        "LithiumIonBatteryMPH",
        "LumpedBattery",
        "SingleParticleBattery",
    ]


def test_registry_feature_types_have_dimensions():
    lithium = ELECTROCHEMISTRY_INTERFACES["LithiumIonBatteryMPH"]
    surface = lithium["features"]["ElectrodeSurface"]
    assert surface["dim_3d"] == 2
    assert surface["levels"] == "boundary"
    assert surface["subfeatures"]["ElectrodeReaction"]["singleton"] is True
    assert lithium["features"]["PorousElectrode"]["dim_3d"] == 3
    assert "ReferenceElectrode" in lithium["design_only_types"]


def test_registry_is_exposed_through_the_catalog():
    """No private lookup path: these interfaces come back from catalog_search."""
    hits = {
        hit["id"]: hit
        for hit in catalog.search_interfaces("LithiumIonBatteryMPH")
    }
    entry = hits["LithiumIonBatteryMPH"]
    assert entry["verified"] is True
    assert entry["category"] == "battery"
    assert entry["label_zh"]


def test_category_filter_selects_the_battery_family():
    battery = [
        hit for hit in catalog.search_interfaces("")
        if hit.get("category") == "battery"
    ]
    assert len(battery) == 6


def test_corroded_interfaces_come_from_the_overlay():
    """These six exist only in the verified registry, not the static extraction."""
    for interface_id in ("CorrosionSecondary", "ElectrodepositionTertiaryNP"):
        entry = catalog.interface_features(interface_id)
        assert entry is not None, f"{interface_id} missing from the merged catalog"
        assert entry["verified"] is True
        assert entry["features"]


def test_shell_dimension_override_is_applied():
    """The static registry says 'domain' for shell features; the truth is 2."""
    dims = physics_registry.candidate_dimensions(
        "ElectrodeShell", "CorrodingElectrode", base_dim=2
    )
    assert dims[0] == 2


# ---------------------------------------------------------------------------
# 2. Fakes covering the Java surface the physics tools touch
# ---------------------------------------------------------------------------

class FakeSelection:
    def __init__(self, dim=2):
        self._dim = dim
        self.values = None
        self.named_value = None

    def set(self, values):
        self.values = values

    def named(self, name):
        self.named_value = name

    def all(self):
        self.values = "all"

    def dim(self):
        return self._dim

    def entities(self, dim=None):
        return self.values or []


class FakeFeatureList:
    def __init__(self):
        self.items = {}

    def tags(self):
        return list(self.items)

    def size(self):
        return len(self.items)

    def __call__(self, tag):
        return self.items.get(tag)

    def get(self, tag):
        return self.items.get(tag)

    def create(self, tag, feature_type, dim=None, rejected=()):
        feature = FakeFeature(tag, feature_type, rejected)
        self.items[tag] = feature
        return feature


class FakeFeature:
    def __init__(self, tag, feature_type, rejected=()):
        self._tag = tag
        self._type = feature_type
        self._label = tag
        self._selection = FakeSelection()
        self._children = FakeFeatureList()
        self.props = {}
        self.rejected = set(rejected)

    def tag(self):
        return self._tag

    def label(self, value=None):
        if value is None:
            return self._label
        self._label = value
        return self

    def getType(self):
        return self._type

    def selection(self):
        return self._selection

    def feature(self, tag=None):
        return self._children if tag is None else self._children(tag)

    def create(self, tag, feature_type, dim=None):
        child = FakeFeature(tag, feature_type, self.rejected)
        self._children.items[tag] = child
        return child

    def set(self, name, value):
        if name in self.rejected:
            raise RuntimeError(f"{name} is not a valid property")
        self.props[name] = value

    def properties(self):
        return ["a", "b", "c"] + list(self.props)

    def active(self, value):
        self._active = value

    def isActive(self):
        return getattr(self, "_active", True)


class FakePropertyGroup:
    def __init__(self, values=None):
        self._values = dict(values or {})

    def properties(self):
        return list(self._values) + ["minput_temperature_src", "item.def"]

    def getString(self, name):
        if name not in self._values:
            raise KeyError(name)
        return self._values[name]

    def set(self, name, value):
        self._values[name] = value


class FakePropList:
    def __init__(self, groups):
        self.groups = groups

    def tags(self):
        return list(self.groups)

    def __call__(self, tag):
        if tag not in self.groups:
            raise KeyError(tag)
        return self.groups[tag]


class FakePhysics(FakeFeature):
    def __init__(self, tag="cd1", physics_type="SecondaryCurrentDistribution",
                 base_dim=3, rejected_properties=()):
        super().__init__(tag, physics_type, rejected_properties)
        self.physics_type = physics_type
        self.base_dim = base_dim
        self.features = FakeFeatureList()
        self._props = FakePropList({})

    def feature(self, tag=None):
        return self.features if tag is None else self.features(tag)

    def create(self, tag, feature_type, dim=None):
        if dim is not None and not isinstance(dim, int):
            raise TypeError(f"unexpected third argument {dim!r}")
        if feature_type.startswith("MadeUp"):
            # Stand in for COMSOL rejecting a type it does not know.
            raise RuntimeError(f"Unknown feature type: {feature_type}")
        feature = FakeFeature(tag, feature_type, self.rejected)
        self.features.items[tag] = feature
        return feature

    def prop(self, tag=None):
        if tag is None:
            return self._props
        return self._props(tag)

    def getType(self):
        return self.physics_type


class FakePhysicsWithGroups(FakePhysics):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._props = FakePropList({
            "BatterySettings": FakePropertyGroup({"I_app": "1[A]", "Q_cell0": "5[A*h]"})
        })


class FakePhysicsList:
    def __init__(self, physics=None):
        self.items = {physics.tag(): physics} if physics else {}

    def tags(self):
        return list(self.items)

    def size(self):
        return len(self.items)

    def __call__(self, tag):
        return self.items.get(tag)

    def get(self, tag):
        return self.items.get(tag)

    def create(self, tag, physics_type, third=None):
        item = FakePhysics(tag, physics_type, base_dim=3)
        self.items[tag] = item
        return item

    def remove(self, tag):
        del self.items[tag]

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.items) + 1}"


class FakeGeometry:
    def __init__(self, space_dim=3):
        self._space_dim = space_dim

    def tag(self):
        return "geom1"

    def getSDim(self):
        return self._space_dim


class FakeGeometryList:
    def __init__(self):
        self.items = [FakeGeometry()]

    def size(self):
        return len(self.items)

    def tags(self):
        return [item.tag() for item in self.items]

    def __iter__(self):
        return iter(self.items)


class FakeComponent:
    def __init__(self, physics_node):
        self._physics = FakePhysicsList(physics_node)
        self._geometry = FakeGeometryList()

    def tag(self):
        return "comp1"

    def physics(self, tag=None):
        return self._physics if tag is None else self._physics(tag)

    def geom(self, tag=None):
        if tag is None:
            return self._geometry
        return self._geometry.items[0]


class FakeComponentList:
    def __init__(self, items):
        self.items = list(items)

    def size(self):
        return len(self.items)

    def tags(self):
        return [item.tag() for item in self.items]

    def __call__(self, tag=None):
        if tag is None:
            return self
        return next((item for item in self.items if item.tag() == tag), None)


class FakeMultiphysicsList:
    def tags(self):
        return []

    def size(self):
        return 0


class FakeJavaModel:
    def __init__(self, component):
        self._components = FakeComponentList([component])
        self._multiphysics = FakeMultiphysicsList()

    def component(self, tag=None):
        return self._components if tag is None else self._components(tag)

    def multiphysics(self):
        return self._multiphysics


class FakeModel:
    def __init__(self, physics_node):
        self.java = FakeJavaModel(FakeComponent(physics_node))

    def name(self):
        return "battery"


def build_tools(monkeypatch, physics_node=None):
    """Register the physics layer against a fake model holding one interface."""
    if physics_node is None:
        physics_node = FakePhysics()
    model = FakeModel(physics_node)
    monkeypatch.setattr(_common.session_manager, "get_model", lambda name=None: model)
    mcp = FakeMCP()
    physics.register(mcp)
    return mcp.tools


# ---------------------------------------------------------------------------
# 3. Behaviours that used to be electrochemistry-only tools
# ---------------------------------------------------------------------------

def test_interface_is_added_by_the_generic_tool(monkeypatch):
    """physics_add replaces electrochemistry_add_interface."""
    node = FakePhysics(tag="tcd", physics_type="TertiaryCurrentDistributionNernstPlanck")
    tools = build_tools(monkeypatch, node)

    result = tools["physics_add"](
        physics_type="SecondaryCurrentDistribution", physics_tag="cd1"
    )

    assert result["success"] is True, result
    assert result["physics"]["type"] == "SecondaryCurrentDistribution"
    assert "default_features" in result["physics"]


def test_boundary_feature_gets_the_boundary_dimension(monkeypatch):
    """No caller-supplied dim: the catalog says ElectrodeSurface is a boundary."""
    tools = build_tools(monkeypatch)

    result = tools["physics_feature_create"](
        "cd1", "ElectrodeSurface",
        selection=[1, 2],
        physics_type_hint="SecondaryCurrentDistribution",
    )

    assert result["success"] is True, result
    assert result["feature"]["dimension"] == 2
    assert result["feature"]["selection"] == [1, 2]
    assert result["feature"]["type_readback"] == "ElectrodeSurface"


def test_rejected_property_is_reported(monkeypatch):
    node = FakePhysics(rejected_properties={"badprop"})
    tools = build_tools(monkeypatch, node)

    result = tools["physics_feature_create"](
        "cd1", "ElectrodeSurface",
        selection=[1],
        properties={"badprop": "1"},
        physics_type_hint="SecondaryCurrentDistribution",
    )

    assert result["success"] is False
    assert "badprop" in result["property_errors"]


def test_unknown_feature_reports_the_catalog_next_step(monkeypatch):
    tools = build_tools(monkeypatch)

    result = tools["physics_feature_create"](
        "cd1", "MadeUpFeature",
        selection=[1],
        physics_type_hint="SecondaryCurrentDistribution",
    )

    assert result["success"] is False
    assert "MadeUpFeature" in result["error"]
    assert "catalog_features" in result["hint"]


def test_subfeature_is_created_under_its_parent(monkeypatch):
    """An ElectrodeReaction lives under an ElectrodeSurface, not at interface level."""
    node = FakePhysics()
    tools = build_tools(monkeypatch, node)
    parent = node.features.create("es1", "ElectrodeSurface", 2)

    result = tools["physics_feature_create"](
        "cd1", "DoubleLayerCapacitance",
        parent="es1",
        selection=[1],
        physics_type_hint="SecondaryCurrentDistribution",
    )

    assert result["success"] is True, result
    assert result["feature"]["parent_feature"] == "es1"
    child_types = [f.getType() for f in parent._children.items.values()]
    assert "DoubleLayerCapacitance" in child_types


def test_singleton_feature_reuses_the_existing_instance(monkeypatch):
    """LumpedBattery ships one CellEquilibriumPotential; COMSOL allows no second."""
    node = FakePhysics(tag="lb1", physics_type="LumpedBattery")
    node.features.create("cep1", "CellEquilibriumPotential", 3)
    tools = build_tools(monkeypatch, node)

    result = tools["physics_feature_create"](
        "lb1", "CellEquilibriumPotential",
        physics_type_hint="LumpedBattery",
        properties={"Eeq": "3.7[V]"},
    )

    assert result["success"] is True, result
    assert result["feature"]["reused_default_instance"] is True
    assert result["feature"]["tag"] == "cep1"
    assert node.features.items["cep1"].props == {"Eeq": "3.7[V]"}


def test_feature_properties_are_listed(monkeypatch):
    node = FakePhysics()
    tools = build_tools(monkeypatch, node)
    node.features.create("f1", "ElectrodeSurface", 2)

    result = tools["physics_feature_properties"]("cd1", "f1")

    assert result["success"] is True
    assert result["properties"] == ["a", "b", "c"]
    assert result["type"] == "ElectrodeSurface"


def test_feature_selection_can_be_changed(monkeypatch):
    node = FakePhysics()
    tools = build_tools(monkeypatch, node)
    feature = node.features.create("f1", "Insulation", 2)

    result = tools["physics_set_feature_selection"]("cd1", "f1", [4, 5])

    assert result["success"] is True, result
    assert feature.selection().values == [4, 5]

    missing = tools["physics_set_feature_selection"]("cd1", "missing", [1])
    assert missing["success"] is False


def test_interface_property_group_is_readable(monkeypatch):
    node = FakePhysicsWithGroups()
    tools = build_tools(monkeypatch, node)

    result = tools["physics_interface_properties"]("cd1", "BatterySettings")

    assert result["success"] is True
    assert result["properties"]["I_app"] == "1[A]"
    # internal COMSOL inputs are filtered out
    assert not any(key.startswith("minput_") for key in result["properties"])

    missing = tools["physics_interface_properties"]("cd1", "NoGroup")
    assert missing["success"] is False


def test_interface_property_group_is_writable(monkeypatch):
    node = FakePhysicsWithGroups()
    tools = build_tools(monkeypatch, node)

    result = tools["physics_interface_set"](
        "cd1", "BatterySettings", {"I_app": "-2.3[A]"}
    )

    assert result["success"] is True, result
    assert result["updated_values"]["I_app"] == "-2.3[A]"
    assert "property_errors" not in result
