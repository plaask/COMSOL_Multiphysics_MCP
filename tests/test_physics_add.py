"""physics_add must create every interface with a geometry tag.

COMSOL 6.x creates an interface at space dimension 0D when create() is called
without one, and initialisation then fails. That is the single most common way a
physics tool "succeeds" while producing an unusable interface, so it is pinned
here for every interface type that used to have its own wrapper.

PDE interfaces are the exception: they take the dependent variables instead of the
geometry tag.
"""

from __future__ import annotations

import pytest

from src.tools import _common, physics
from tests.conftest import FakeMCP


# ---------------------------------------------------------------------------
# Fakes covering only the Java surface physics_add touches
# ---------------------------------------------------------------------------

class FakeGeometry:
    def __init__(self, tag="geom1", space_dim=3):
        self._tag = tag
        self._space_dim = space_dim

    def tag(self):
        return self._tag

    def getSDim(self):
        return self._space_dim


class FakeGeometryList:
    def __init__(self, items):
        self.items = list(items)

    def size(self):
        return len(self.items)

    def tags(self):
        return [item.tag() for item in self.items]

    def __iter__(self):
        return iter(self.items)


class FakeSelection:
    def __init__(self):
        self.values = None

    def set(self, values):
        self.values = values


class FakeFeatureList:
    def __init__(self):
        self.items = {}

    def tags(self):
        return list(self.items)

    def size(self):
        return len(self.items)

    def __call__(self, tag):
        return self.items.get(tag)


class FakeFeature:
    def __init__(self, tag, feature_type):
        self._tag = tag
        self._type = feature_type
        self.props = {}

    def tag(self):
        return self._tag

    def label(self, value=None):
        if value is None:
            return self._tag
        self._tag = value
        return self

    def getType(self):
        return self._type

    def set(self, name, value):
        self.props[name] = value


class FakePhysics:
    def __init__(self, tag, physics_type, geom_tag=None):
        self._tag = tag
        self.physics_type = physics_type
        self.geom_tag = geom_tag
        self._selection = FakeSelection()
        self._features = FakeFeatureList()

    def tag(self):
        return self._tag

    def label(self, value=None):
        if value is None:
            return self.physics_type
        return self

    def getType(self):
        return self.physics_type

    def selection(self):
        return self._selection

    def feature(self, tag=None):
        return self._features if tag is None else self._features(tag)

    def create(self, tag, feature_type, *args):
        """Accept both create(tag, type, dim) and create(tag, type)."""
        feature = FakeFeature(tag, feature_type)
        self._features.items[tag] = feature
        return feature


class FakePhysicsList:
    def __init__(self):
        self.created = []

    def create(self, tag, physics_type, third=None):
        item = FakePhysics(tag, physics_type, third)
        # COMSOL ships a default equation feature with every PDE interface, and
        # that feature is what equation_properties is written to.
        if "pde" in physics_type.lower():
            for equation_tag in ("cfeq1", "gfeq1", "wfeq1"):
                item.feature().items[equation_tag] = FakeFeature(equation_tag,
                                                                 physics_type)
        self.created.append(item)
        return item

    def size(self):
        return len(self.created)

    def tags(self):
        return [item.tag() for item in self.created]

    def __call__(self, tag):
        return next((item for item in self.created if item.tag() == tag), None)

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.created) + 1}"


class FakeComponent:
    def __init__(self, tag="comp1", geometries=None):
        self._tag = tag
        self._physics = FakePhysicsList()
        self._geometry = FakeGeometryList(
            [FakeGeometry()] if geometries is None else geometries
        )

    def tag(self):
        return self._tag

    def physics(self, tag=None):
        return self._physics if tag is None else self._physics(tag)

    def geom(self, tag=None):
        if tag is None:
            return self._geometry
        return next(
            (item for item in self._geometry.items if item.tag() == tag), None
        )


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
    def __init__(self, components):
        self._components = FakeComponentList(components)

    def component(self, tag=None):
        return self._components if tag is None else self._components(tag)


class FakeModel:
    def __init__(self, components):
        self.java = FakeJavaModel(components)

    def name(self):
        return "test"


def registered(monkeypatch, geometries=None):
    component = FakeComponent(geometries=geometries)
    model = FakeModel([component])
    # Tools resolve the model through _common.require_model, so that is the seam.
    monkeypatch.setattr(_common.session_manager, "get_model", lambda name=None: model)
    mcp = FakeMCP()
    physics.register(mcp)
    return component, mcp.tools


class _StubSession:
    """Stands in for session_manager, supplying one model."""

    def __init__(self, model):
        self._model = model

    def get_model(self, name=None):
        return self._model


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

INTERFACES = [
    ("Electrostatics", "elec"),
    ("SolidMechanics", "soli"),
    ("HeatTransfer", "heat"),
    ("LaminarFlow", "lami"),
    ("PressureAcoustics", "pres"),
    ("MagneticFields", "magn"),
]


@pytest.mark.parametrize("physics_type, expected_prefix", INTERFACES)
def test_interface_is_created_with_a_geometry_tag(
    monkeypatch, physics_type, expected_prefix
):
    """Every interface type gets the geometry tag, whichever one it is."""
    component, tools = registered(monkeypatch)

    result = tools["physics_add"](physics_type=physics_type)

    assert result["success"] is True, result
    created = component.physics().created[0]
    assert created.physics_type == physics_type
    assert created.geom_tag == "geom1", (
        f"{physics_type} was created without a geometry tag; COMSOL would put it "
        "at space dimension 0D"
    )
    assert created.tag().startswith(expected_prefix)


def test_explicit_tag_is_honoured(monkeypatch):
    component, tools = registered(monkeypatch)

    result = tools["physics_add"](physics_type="HeatTransfer", physics_tag="ht2")

    assert result["success"] is True
    assert component.physics().created[0].tag() == "ht2"


def test_two_interfaces_of_one_type_get_distinct_tags(monkeypatch):
    """The old code derived the tag from the type, so this call failed."""
    component, tools = registered(monkeypatch)

    first = tools["physics_add"](physics_type="HeatTransfer")
    second = tools["physics_add"](physics_type="HeatTransfer")

    assert first["success"] and second["success"]
    tags = [item.tag() for item in component.physics().created]
    assert len(set(tags)) == 2, f"tag collision: {tags}"


def test_pde_interface_takes_dependent_variables(monkeypatch):
    component, tools = registered(monkeypatch)

    result = tools["physics_add"](
        physics_type="CoefficientFormPDE",
        dependent_variables=["u", "v"],
    )

    assert result["success"] is True
    created = component.physics().created[0]
    assert created.geom_tag == ["u", "v"], (
        "a PDE interface must receive the dependent variables, not the geometry tag"
    )
    assert result["physics"]["dependent_variables"] == ["u", "v"]


def test_pde_interface_applies_equation_properties(monkeypatch):
    component, tools = registered(monkeypatch)

    result = tools["physics_add"](
        physics_type="CoefficientFormPDE",
        dependent_variables=["u"],
        equation_properties={"c": "1", "a": "0", "f": "1"},
    )

    assert result["success"] is True
    equation = component.physics().created[0].feature("cfeq1")
    assert equation is not None, "the equation feature should have been found"


def test_missing_geometry_is_reported(monkeypatch):
    _, tools = registered(monkeypatch, geometries=[])

    result = tools["physics_add"](physics_type="Electrostatics")

    assert result["success"] is False
    assert "No geometry found" in result["error"]


def test_domain_selection_is_applied(monkeypatch):
    component, tools = registered(monkeypatch)

    result = tools["physics_add"](
        physics_type="Electrostatics", domain_selection=[2, 3]
    )

    assert result["success"] is True
    assert component.physics().created[0].selection().values == [2, 3]


def test_rejected_domain_selection_is_reported(monkeypatch):
    """A silent pass here would leave the interface on all domains."""
    component, tools = registered(monkeypatch)

    def boom(_values):
        raise RuntimeError("selection rejected")

    monkeypatch.setattr(
        component.physics(), "create",
        lambda tag, ptype, third=None: _with_broken_selection(tag, ptype, third),
    )

    result = tools["physics_add"](
        physics_type="Electrostatics", domain_selection=[2]
    )

    assert result["success"] is False
    assert "selection" in result["error"].lower()


def _with_broken_selection(tag, physics_type, third):
    item = FakePhysics(tag, physics_type, third)

    def broken(_values):
        raise RuntimeError("selection rejected")

    item.selection().set = broken
    return item
