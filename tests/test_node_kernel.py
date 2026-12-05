"""The node kernel: one implementation of create/read/write/delete by path.

The kernel exists because four branches of the Model Builder tree each offered
the same four operations, and copying them per branch produced 22 tools that
differed only in how they walked a path. These tests cover the path grammar, the
branch dispatch, and the two pieces of COMSOL knowledge the kernel carries —
catalog-driven entity dimensions for physics features, and singleton reuse.

The fakes are deliberately more complete than the per-layer ones: the kernel is
the only code that touches all four branches, so its fake has to expose all four.
"""

from __future__ import annotations

import pytest

from src.tools import _common, node
from tests.conftest import FakeMCP


# ---------------------------------------------------------------------------
# A fake model with all four branches
# ---------------------------------------------------------------------------

class FakeSelection:
    def __init__(self):
        self.values = None
        self.named_value = None

    def set(self, values):
        self.values = values

    def named(self, name):
        self.named_value = name

    def all(self):
        self.values = "all"

    def dim(self):
        return 2


class FakeGroup:
    def __init__(self, values):
        self._values = dict(values)

    def properties(self):
        return list(self._values)

    def getString(self, name):
        return self._values[name]

    def set(self, name, value):
        self._values[name] = value


class FakeGroupList:
    def __init__(self, groups=()):
        self.groups = dict(groups)

    def tags(self):
        return list(self.groups)

    def __call__(self, tag):
        if tag not in self.groups:
            raise KeyError(tag)
        return self.groups[tag]


class FakeFeature:
    def __init__(self, tag, feature_type):
        self._tag = tag
        self._type = feature_type
        self._label = tag
        self._selection = FakeSelection()
        self._children = FakeFeatureList()
        self.props = {}

    def tag(self):
        return self._tag

    def label(self, value=None):
        if value is None:
            return self._label
        self._label = value
        return self

    def getType(self):
        return self._type

    def selection(self, group=None):
        return self._selection

    def feature(self, tag=None):
        return self._children if tag is None else self._children(tag)

    def create(self, tag, feature_type, dim=None):
        child = FakeFeature(tag, feature_type)
        self._children.items[tag] = child
        return child

    def isActive(self):
        return True

    def active(self, value):
        return self

    def set(self, name, value):
        self.props[name] = value

    def properties(self):
        return ["a", "b", "c"]


class FakeFeatureList:
    def __init__(self):
        self.items = {}

    def tags(self):
        return list(self.items)

    def __call__(self, tag):
        return self.items.get(tag)

    def get(self, tag):
        return self.items.get(tag)

    def size(self):
        return len(self.items)

    def remove(self, tag):
        del self.items[tag]

    def create(self, tag, feature_type):
        item = FakeFeature(tag, feature_type)
        self.items[tag] = item
        return item

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.items) + 1}"


class FakePhysics(FakeFeature):
    def __init__(self, tag="cd1", physics_type="SecondaryCurrentDistribution"):
        super().__init__(tag, physics_type)
        self.physics_type = physics_type
        self.features = FakeFeatureList()
        self._props = FakeGroupList({
            "BatterySettings": FakeGroup({"I_app": "1[A]", "minput_x": "0"}),
        })

    def feature(self, tag=None):
        return self.features if tag is None else self.features(tag)

    def create(self, tag, feature_type, dim=None):
        if not isinstance(dim, int):
            raise TypeError(f"unexpected third argument {dim!r}")
        if feature_type.startswith("MadeUp"):
            raise RuntimeError(f"Unknown feature type: {feature_type}")
        feature = FakeFeature(tag, feature_type)
        self.features.items[tag] = feature
        return feature

    def prop(self, tag=None):
        return self._props if tag is None else self._props(tag)


class FakeGeometryFeature(FakeFeature):
    pass


class FakeGeometry:
    def __init__(self):
        self.features = FakeFeatureList()
        self.features.items["blk1"] = FakeFeature("blk1", "Block")

    def tag(self):
        return "geom1"

    def getSDim(self):
        return 3

    def feature(self, tag=None):
        return self.features if tag is None else self.features(tag)

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.features.items) + 1}"


class FakeResultGroup:
    def __init__(self):
        self.items = {"gev1": FakeFeature("gev1", "Global")}

    def tags(self):
        return list(self.items)

    def get(self, tag):
        return self.items.get(tag)

    def create(self, tag, node_type):
        item = FakeFeature(tag, node_type)
        self.items[tag] = item
        return item

    def remove(self, tag):
        del self.items[tag]


class FakeResult:
    def __init__(self):
        self._numerical = FakeResultGroup()
        self._dataset = FakeResultGroup()
        self._dataset.items = {}
        self._export = FakeResultGroup()
        self._export.items = {}

    def numerical(self):
        return self._numerical

    def dataset(self):
        return self._dataset

    def export(self):
        return self._export

    def table(self):
        return FakeResultGroup()


class FakeSolution(FakeFeature):
    def __init__(self):
        super().__init__("sol1", "Solution")
        self.feature().items["t1"] = FakeFeature("t1", "Time")


class FakeSolutionList:
    def __init__(self):
        self.items = {"sol1": FakeSolution()}

    def tags(self):
        return list(self.items)

    def __call__(self, tag):
        return self.items.get(tag)


class FakeComponent:
    def __init__(self):
        self._physics = FakePhysicsList()
        self._geometry = FakeGeometry()

    def tag(self):
        return "comp1"

    def geom(self, tag=None):
        if tag is None:
            return FakeGeometryList()
        return self._geometry
    def physics(self, tag=None):
        return self._physics if tag is None else self._physics(tag)


class FakeGeometryList:
    def __init__(self):
        self._geometry = FakeGeometry()

    def tags(self):
        return ["geom1"]

    def size(self):
        return 1

    def __call__(self, tag):
        return self._geometry


class FakePhysicsList:
    def __init__(self):
        self.items = {"cd1": FakePhysics()}

    def tags(self):
        return list(self.items)

    def __call__(self, tag):
        return self.items.get(tag)


class FakeComponentList:
    def __init__(self):
        self._component = FakeComponent()

    def size(self):
        return 1

    def tags(self):
        return ["comp1"]

    def __call__(self, tag):
        return self._component

class FakeJavaModel:
    def __init__(self):
        self._components = FakeComponentList()
        self._result = FakeResult()
        self._sol = FakeSolutionList()

    def component(self, tag=None):
        return self._components if tag is None else self._components(tag)

    def result(self):
        return self._result

    def sol(self, tag=None):
        return self._sol if tag is None else self._sol(tag)


class FakeModel:
    def __init__(self):
        self.java = FakeJavaModel()

    def name(self):
        return "kernel"


@pytest.fixture
def tools(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(_common.session_manager, "get_model",
                        lambda name=None: model)
    # mph.node.cast / get talk to a live JVM. These tests exercise the kernel's
    # dispatch and readback, not mph's type conversion, so identity stands in for
    # both: the real cast is exercised by the integration tests against COMSOL.
    monkeypatch.setattr(_common, "_mph_cast", lambda value: value)
    monkeypatch.setattr(_common, "_mph_get", lambda node, name: node.props.get(name))
    mcp = FakeMCP()
    node.register(mcp)
    return mcp.tools, model


# ---------------------------------------------------------------------------
# Path grammar
# ---------------------------------------------------------------------------

def test_unknown_branch_is_rejected_with_the_valid_set(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("nonsense/x/y")

    assert result["success"] is False
    for branch in ("geometry", "physics", "result", "solver"):
        assert branch in result["error"]


def test_empty_path_is_rejected(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("")

    assert result["success"] is False
    assert "path" in result["error"].lower()


def test_a_branch_without_a_node_names_the_grammar(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("physics")

    assert result["success"] is False
    assert "physics/" in result["error"]


def test_a_missing_container_lists_what_is_available(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("physics/nosuch")

    assert result["success"] is False
    assert "cd1" in result["error"]


# ---------------------------------------------------------------------------
# Round trip, one per branch
# ---------------------------------------------------------------------------

def test_geometry_round_trip(tools):
    tool_map, model = tools

    created = tool_map["node_create"](
        "geometry/geom1", "Sphere", properties={"r": "0.25"}
    )
    assert created["success"] is True, created
    tag = created["tag"]
    assert model.java.component("comp1").geom("geom1").feature(tag) is not None

    read = tool_map["node_get"](f"geometry/geom1/{tag}")
    assert read["success"] is True
    assert read["node"]["type"] == "Sphere"

    listed = tool_map["node_get"]("geometry/geom1", deep=True)
    assert listed["success"] is True
    assert {child["tag"] for child in listed["node"]["children"]} >= {"blk1", tag}

    removed = tool_map["node_delete"](f"geometry/geom1/{tag}")
    assert removed["success"] is True
    assert "rebuild" in removed["note"]


def test_physics_round_trip(tools):
    tool_map, _ = tools

    created = tool_map["node_create"](
        "physics/cd1", "ElectrodeSurface",
        selection=[1, 2], type_hint="SecondaryCurrentDistribution",
    )
    assert created["success"] is True, created
    assert created["dimension"] == 2
    tag = created["tag"]

    set_result = tool_map["node_set"](
        f"physics/cd1/{tag}", properties={"a": "1"}
    )
    assert set_result["success"] is True, set_result

    read = tool_map["node_get"](f"physics/cd1/{tag}", properties_only=True)
    assert read["properties"] == ["a", "b", "c"]

    disabled = tool_map["node_set"](f"physics/cd1/{tag}", enabled=False)
    assert disabled["success"] is True

    removed = tool_map["node_delete"](f"physics/cd1/{tag}")
    assert removed["success"] is True


def test_nested_physics_node_is_addressed_by_a_deeper_path(tools):
    """An ElectrodeReaction lives under an ElectrodeSurface, not at interface level."""
    tool_map, _ = tools

    surface = tool_map["node_create"](
        "physics/cd1", "ElectrodeSurface", type_hint="SecondaryCurrentDistribution"
    )
    assert surface["success"] is True, surface

    reaction = tool_map["node_create"](
        f"physics/cd1/{surface['tag']}", "ElectrodeReaction",
        type_hint="SecondaryCurrentDistribution",
    )
    assert reaction["success"] is True, reaction

    read = tool_map["node_get"](f"physics/cd1/{surface['tag']}/{reaction['tag']}")
    assert read["success"] is True
    assert read["node"]["type"] == "ElectrodeReaction"


def test_result_round_trip(tools):
    tool_map, _ = tools

    created = tool_map["node_create"](
        "result/numerical", "Global", properties={"expr": "T"}
    )
    assert created["success"] is True, created
    tag = created["tag"]

    read = tool_map["node_get"](f"result/numerical/{tag}")
    assert read["success"] is True
    assert read["node"]["type"] == "Global"

    removed = tool_map["node_delete"](f"result/numerical/{tag}")
    assert removed["success"] is True
    assert "rebuild" not in removed


def test_a_result_path_cannot_carry_a_tag_at_create(tools):
    """A Results create names the group; naming a node would silently misplace it."""
    tool_map, _ = tools

    result = tool_map["node_create"]("result/numerical/gev1", "Global")

    assert result["success"] is False
    assert "group" in result["error"]


def test_solver_round_trip(tools):
    tool_map, _ = tools

    read = tool_map["node_get"]("solver/sol1/t1")
    assert read["success"] is True
    assert read["node"]["type"] == "Time"

    set_result = tool_map["node_set"]("solver/sol1/t1", properties={"a": "5"})
    assert set_result["success"] is True, set_result
    assert set_result["readback"] == {"a": "5"}

    toggled = tool_map["node_set"]("solver/sol1/t1", enabled=False)
    assert toggled["success"] is True


def test_a_missing_solver_configuration_lists_what_exists(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("solver/nope/t1")

    assert result["success"] is False
    assert "sol1" in result["error"]


# ---------------------------------------------------------------------------
# The two pieces of COMSOL knowledge the kernel carries
# ---------------------------------------------------------------------------

def test_catalog_decides_the_entity_dimension(tools):
    """No caller-supplied dimension: the catalog says ElectrodeSurface is a boundary."""
    tool_map, _ = tools

    result = tool_map["node_create"](
        "physics/cd1", "ElectrodeSurface",
        type_hint="SecondaryCurrentDistribution",
    )

    assert result["success"] is True, result
    assert result["dimension"] == 2


def test_an_explicit_dimension_wins(tools):
    tool_map, _ = tools

    result = tool_map["node_create"](
        "physics/cd1", "ElectrodeSurface",
        type_hint="SecondaryCurrentDistribution", dimension=1,
    )

    assert result["success"] is True, result
    assert result["dimension"] == 1


def test_a_singleton_reuses_the_instance_the_interface_ships(tools):
    """LumpedBattery ships one CellEquilibriumPotential; COMSOL allows no second."""
    tool_map, model = tools
    physics = model.java.component("comp1").physics("cd1")
    physics.features.items["cep1"] = FakeFeature("cep1", "CellEquilibriumPotential")

    result = tool_map["node_create"](
        "physics/cd1", "CellEquilibriumPotential",
        type_hint="LumpedBattery",
        properties={"Eeq": "3.7[V]"},
    )

    assert result["success"] is True, result
    assert result["tag"] == "cep1"
    # No second instance was created, and the properties landed on the original.
    assert list(physics.features.items) == ["cep1"]
    assert physics.features.items["cep1"].props == {"Eeq": "3.7[V]"}


def test_an_unknown_feature_points_at_the_catalog(tools):
    tool_map, _ = tools

    result = tool_map["node_create"](
        "physics/cd1", "MadeUpFeature",
        type_hint="SecondaryCurrentDistribution",
    )

    assert result["success"] is False
    assert "catalog_features" in result["hint"]


# ---------------------------------------------------------------------------
# Property groups are not nodes
# ---------------------------------------------------------------------------

def test_a_property_group_is_read_from_the_interface(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("physics/cd1", property_group="BatterySettings")

    assert result["success"] is True
    assert result["properties"]["I_app"] == "1[A]"
    # COMSOL's internal inputs are filtered out.
    assert "minput_x" not in result["properties"]


def test_a_property_group_is_written_with_its_own_readback(tools):
    tool_map, _ = tools

    result = tool_map["node_set"](
        "physics/cd1", property_group="BatterySettings",
        properties={"I_app": "-2.3[A]"},
    )

    assert result["success"] is True, result
    assert result["readback"]["I_app"] == "-2.3[A]"


def test_a_missing_property_group_lists_the_available_ones(tools):
    tool_map, _ = tools

    result = tool_map["node_get"]("physics/cd1", property_group="NoGroup")

    assert result["success"] is False
    assert "BatterySettings" in result["error"]


def test_a_selection_cannot_be_set_on_a_property_group(tools):
    """A group has no entities, so accepting the argument would silently drop it."""
    tool_map, _ = tools

    result = tool_map["node_set"](
        "physics/cd1", property_group="BatterySettings", selection=[1],
    )

    assert result["success"] is False
    assert "selection" in result["error"]


# ---------------------------------------------------------------------------
# Writing nothing is an error, not a silent success
# ---------------------------------------------------------------------------

def test_set_without_anything_to_write_is_rejected(tools):
    tool_map, model = tools
    physics = model.java.component("comp1").physics("cd1")
    physics.features.items["f1"] = FakeFeature("f1", "ElectrodeSurface")

    result = tool_map["node_set"]("physics/cd1/f1")

    assert result["success"] is False
    assert "Nothing to set" in result["error"]


def test_delete_refuses_to_remove_a_container(tools):
    tool_map, _ = tools

    result = tool_map["node_delete"]("physics/cd1")

    assert result["success"] is False
    assert "container" in result["error"].lower()
