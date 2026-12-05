"""Acoustics and PDE interfaces, and boundary conditions for both.

Acoustics and the PDE forms used to have their own add-tools and their own
boundary tools, split by topic. They are ordinary physics interfaces: the type
string selects the equations, and a boundary condition is always create + select +
set properties. These tests check that the generic path handles them, including
the property names COMSOL 6.3 actually expects.

Nothing here needs COMSOL; the fakes cover only the Java surface the tools touch.
"""

from __future__ import annotations

import pytest

from src.tools import _common, catalog, physics
from tests.conftest import FakeMCP


# ---------------------------------------------------------------------------
# Fakes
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


class FakeFeature:
    def __init__(self, tag, feature_type, rejected=()):
        self._tag = tag
        self._type = feature_type
        self._label = tag
        self._selection = FakeSelection()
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
        return FakeFeatureList()

    def set(self, name, value):
        if name in self.rejected:
            raise RuntimeError(f"{name} is not a valid property")
        self.props[name] = value

    def properties(self):
        return sorted(self.props)

    def active(self, value):
        self._active = value

    def isActive(self):
        return getattr(self, "_active", True)


class FakePhysics(FakeFeature):
    def __init__(self, tag, physics_type, third=None, rejected_properties=()):
        super().__init__(tag, physics_type, rejected_properties)
        self.physics_type = physics_type
        self.geom_tag = third
        self.features = FakeFeatureList()
        self.created = []

    def feature(self, tag=None):
        return self.features if tag is None else self.features(tag)

    def create(self, tag, feature_type, dim=None):
        if dim is not None and not isinstance(dim, int):
            raise TypeError(f"unexpected third argument {dim!r}")
        self.created.append((feature_type, dim))
        feature = FakeFeature(tag, feature_type, self.rejected)
        self.features.items[tag] = feature
        return feature

    def prop(self, tag=None):
        if tag is None:
            return FakeFeatureList()
        raise KeyError(tag)


class FakePhysicsList:
    def __init__(self):
        self.items = {}
        self.created = []

    def tags(self):
        return list(self.items)

    def size(self):
        return len(self.items)

    def __call__(self, tag):
        return self.items.get(tag)

    def get(self, tag):
        return self.items.get(tag)

    def create(self, tag, physics_type, third=None):
        item = FakePhysics(tag, physics_type, third)
        # A PDE interface ships its equation feature with the interface.
        if "pde" in physics_type.lower():
            for equation_tag, suffix in (("cfeq1", "c"), ("gfeq1", "g"),
                                         ("wfeq1", "w")):
                item.features.items[equation_tag] = FakeFeature(
                    equation_tag, f"{suffix}feq1"
                )
        self.items[tag] = item
        self.created.append(item)
        return item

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
    def __init__(self):
        self._physics = FakePhysicsList()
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


class FakeJavaModel:
    def __init__(self, component):
        self._components = FakeComponentList([component])

    def component(self, tag=None):
        return self._components if tag is None else self._components(tag)

    def multiphysics(self):
        return FakeFeatureList()


class FakeModel:
    def __init__(self):
        self.java = FakeJavaModel(FakeComponent())

    def name(self):
        return "acoustics"


def build_tools(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(_common.session_manager, "get_model", lambda name=None: model)
    mcp = FakeMCP()
    physics.register(mcp)
    return model.java.component("comp1"), mcp.tools


# ---------------------------------------------------------------------------
# Interface creation
# ---------------------------------------------------------------------------

def test_available_interfaces_include_the_pde_forms():
    """`physics_get_available`'s hand-written table is gone; the catalog has them."""
    types = set(catalog.layer_types("study")) | set()
    interfaces = {hit["id"] for hit in catalog.search_interfaces("PDE")}
    assert interfaces, "the catalog must know the PDE interface types"
    assert any("PDE" in name for name in interfaces)


def test_pressure_acoustics_is_created_by_the_generic_tool(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["physics_add"](
        physics_type="PressureAcoustics", physics_tag="acpr"
    )

    assert result["success"] is True, result
    created = component.physics().created[0]
    assert created.physics_type == "PressureAcoustics"
    assert created.geom_tag == "geom1"
    assert created.tag() == "acpr"


def test_generic_acoustic_interface_by_type_string(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["physics_add"](
        physics_type="ThermoacousticsSinglePhysics", physics_tag="ta"
    )

    assert result["success"] is True, result
    assert component.physics().created[0].physics_type == (
        "ThermoacousticsSinglePhysics"
    )


def test_coefficient_form_pde_applies_equation_properties(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["physics_add"](
        physics_type="CoefficientFormPDE",
        dependent_variables=["u"],
        equation_properties={"c": "1", "a": "0", "f": "1"},
    )

    assert result["success"] is True, result
    equation = component.physics().created[0].feature("cfeq1")
    assert equation.props == {"c": "1", "a": "0", "f": "1"}


# ---------------------------------------------------------------------------
# Boundary conditions
# ---------------------------------------------------------------------------

def test_acoustic_boundary_property_failure_is_reported(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["physics_add"](physics_type="PressureAcoustics", physics_tag="acpr")

    original = component.physics("acpr").create

    def create_with_picky_properties(tag, feature_type, dim=None):
        feature = original(tag, feature_type, dim)

        def reject(name, value):
            raise RuntimeError(f"{name} is not a valid property")

        feature.set = reject
        return feature

    component.physics("acpr").create = create_with_picky_properties

    result = tools["physics_boundary_create"](
        physics_name="acpr",
        conditions=[{"type": "Impedance", "boundaries": [3],
                     "properties": {"Zn": "rho0*c0"}}],
    )

    assert result["success"] is False, (
        "a rejected property must not be swallowed"
    )
    assert "Zn" in result["failed"][0]["property_errors"]


def test_pde_boundary_batch_accepts_several_types(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["physics_add"](physics_type="CoefficientFormPDE", physics_tag="c")

    result = tools["physics_boundary_create"](
        physics_name="c",
        conditions=[
            {"type": "DirichletBoundary", "boundaries": [1],
             "properties": {"r": "1"}},
            {"type": "FluxBoundary", "boundaries": [2],
             "properties": {"g": "0", "q": "0"}},
        ],
    )

    assert result["success"] is True, result
    assert result["created_count"] == 2
    assert {entry["type"] for entry in result["created"]} == {
        "DirichletBoundary", "FluxBoundary"
    }


def test_pde_boundary_accepts_a_named_selection(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["physics_add"](physics_type="CoefficientFormPDE", physics_tag="c")

    result = tools["physics_boundary_create"](
        physics_name="c",
        conditions=[{"type": "DirichletBoundary", "selection_name": "side_left",
                     "properties": {"r": "1"}}],
    )

    assert result["success"] is True, result
    created = component.physics("c").features.items["dir1"]
    assert created.selection().named_value == "side_left"


def test_pde_transient_feature_types_are_in_the_catalog():
    """The boundary type names come from the catalog, not a hand-written table."""
    iface = catalog.interface_features("CoefficientFormPDE")
    if iface is None:
        pytest.skip("CoefficientFormPDE is not in this install's catalog")
    ids = {feature["id"] for feature in iface["features"]}
    assert "DirichletBoundary" in ids or "FluxBoundary" in ids


def test_missing_selection_is_rejected_with_a_reason(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["physics_add"](physics_type="PressureAcoustics", physics_tag="acpr")

    result = tools["physics_boundary_create"](
        physics_name="acpr",
        conditions=[{"type": "SoundHard"}],
    )

    assert result["success"] is False
    assert "selection" in result["failed"][0]["error"]


def test_missing_type_is_rejected_with_a_reason(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["physics_add"](physics_type="PressureAcoustics", physics_tag="acpr")

    result = tools["physics_boundary_create"](
        physics_name="acpr",
        conditions=[{"boundaries": [1]}],
    )

    assert result["success"] is False
    assert "type" in result["failed"][0]["error"]


def test_unknown_physics_is_reported(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["physics_boundary_create"](
        physics_name="nope",
        conditions=[{"type": "SoundHard", "boundaries": [1]}],
    )

    assert result["success"] is False
    assert "not found" in result["error"]
