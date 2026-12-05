"""Geometry features, selections and mesh, through the Java API.

The tools in this layer all follow one shape: resolve the geometry or mesh node,
create a feature, set properties or a selection, and report what COMSOL rejected.
These tests cover that shape plus the two failure modes that cost real debugging
time — a feature created with no geometry to hold it, and a boolean whose input
selection was silently rejected, leaving a node that breaks every later build.

No COMSOL needed; the fakes implement only the Java surface the tools call.
"""

from __future__ import annotations

import pytest

from src.tools import _common, geometry, mesh, node
from tests.conftest import FakeMCP


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class FakeSelection:
    def __init__(self):
        self.values = None
        self.named_value = None
        self.all_called = False

    def set(self, values):
        self.values = values

    def named(self, name):
        self.named_value = name

    def all(self):
        self.all_called = True


class FakeSelectionGroup:
    def __init__(self):
        self.values = None

    def set(self, values):
        self.values = values

    def named(self, name):
        self.values = f"named:{name}"

    def all(self):
        self.values = "all"


class FakeFeature:
    def __init__(self, tag, feature_type, rejected=()):
        self._tag = tag
        self._type = feature_type
        self._label = tag
        self._selection = FakeSelection()
        self._groups = {}
        self.props = {}
        self.rejected = set(rejected)
        self.removed = False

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
        if group is None:
            return self._selection
        return self._groups.setdefault(group, FakeSelectionGroup())

    def set(self, name, value):
        if name in self.rejected:
            raise RuntimeError(f"{name} is not a valid property")
        self.props[name] = value

    def isActive(self):
        return True


class FakeFeatureList:
    def __init__(self, rejected=()):
        self.items = {}
        self.rejected = rejected

    def tags(self):
        return list(self.items)

    def size(self):
        return len(self.items)

    def __call__(self, tag):
        return self.items.get(tag)

    def get(self, tag):
        return self.items.get(tag)

    def create(self, tag, feature_type):
        feature = FakeFeature(tag, feature_type, self.rejected)
        self.items[tag] = feature
        return feature

    def remove(self, tag):
        self.items.pop(tag)

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.items) + 1}"


class FakeGeometry:
    def __init__(self, tag="geom1", rejected_properties=(), space_dim=3):
        self._tag = tag
        self._space_dim = space_dim
        self.features = FakeFeatureList(rejected_properties)
        self.ran = False

    def tag(self):
        return self._tag

    def label(self):
        return self._tag

    def getType(self):
        return "Geometry"

    def getSDim(self):
        return self._space_dim

    def feature(self, tag=None):
        return self.features if tag is None else self.features(tag)

    def run(self):
        self.ran = True

    def getNDomains(self):
        return 1

    def getNBoundaries(self):
        return 4


class FakeGeometryList:
    def __init__(self, items=None):
        self.items = list(items) if items is not None else [FakeGeometry()]

    def size(self):
        return len(self.items)

    def tags(self):
        return [item.tag() for item in self.items]

    def __iter__(self):
        return iter(self.items)

    def create(self, tag, space_dim):
        item = FakeGeometry(tag, space_dim=space_dim)
        self.items.append(item)
        return item

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.items) + 1}"


class FakeMesh:
    def __init__(self, tag, geometry_tag="geom1"):
        self._tag = tag
        self._geometry = geometry_tag
        self.features = FakeFeatureList()
        self.ran = False

    def tag(self):
        return self._tag

    def label(self):
        return self._tag

    def geom(self):
        return self._geometry

    def feature(self, tag=None):
        return self.features if tag is None else self.features(tag)

    def run(self):
        self.ran = True

    def statistics(self):
        return "1 domain, 4 boundaries"


class FakeMeshList:
    def __init__(self):
        self.items = {}

    def tags(self):
        return list(self.items)

    def __call__(self, tag):
        return self.items.get(tag)

    def get(self, tag):
        return self.items.get(tag)

    def create(self, tag, geometry_tag):
        item = FakeMesh(tag, geometry_tag)
        self.items[tag] = item
        return item

    def uniqueTag(self, prefix):
        return f"{prefix}{len(self.items) + 1}"


class FakeBoxSelection:
    def __init__(self, tag):
        self._tag = tag
        self.settings = {}
        self._entities = [1, 2]

    def geom(self, tag, dim):
        self.settings["geom"] = (tag, dim)

    def set(self, name, value):
        self.settings[name] = value

    def entities(self):
        return self._entities


class FakeSelectionList:
    def __init__(self):
        self.items = {}

    def tags(self):
        return list(self.items)

    def create(self, tag, kind):
        item = FakeBoxSelection(tag)
        self.items[tag] = item
        return item


class FakeComponent:
    def __init__(self, geometry=None, space_dim=3):
        self._tag = "comp1"
        if geometry is None:
            geometry = FakeGeometry(space_dim=space_dim)
        self._geometries = FakeGeometryList([geometry])
        self._meshes = FakeMeshList()
        self._selections = FakeSelectionList()
        self._physics = FakeFeatureList()

    def tag(self):
        return self._tag

    def geom(self, tag=None):
        if tag is None:
            return self._geometries
        return next(
            (item for item in self._geometries.items if item.tag() == tag), None
        )

    def mesh(self, tag=None):
        return self._meshes if tag is None else self._meshes.get(tag)

    def selection(self):
        return self._selections

    def physics(self, tag=None):
        return self._physics if tag is None else self._physics.get(tag)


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


class FakeModel:
    def __init__(self, component=None):
        self.component = component or FakeComponent()
        self.java = FakeJavaModel(self.component)

    def name(self):
        return "geometry"

    def geometries(self):
        return [item.tag() for item in self.component.geom().items]


def build_tools(monkeypatch, component=None):
    model = FakeModel(component)
    monkeypatch.setattr(_common.session_manager, "get_model", lambda name=None: model)
    mcp = FakeMCP()
    geometry.register(mcp)
    mesh.register(mcp)
    node.register(mcp)
    return model.component, mcp.tools


# ---------------------------------------------------------------------------
# Geometry features
# ---------------------------------------------------------------------------

def test_add_feature_creates_a_java_feature(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_add_feature"](
        feature_type="Block",
        feature_name="blk1",
        properties={"pos": ["0", "0", "0"], "size": ["1", "1", "1"]},
    )

    assert result["success"] is True, result
    feature = component.geom().items[0].features.items["blk1"]
    assert feature.getType() == "Block"
    assert feature.props["size"] == ["1", "1", "1"]


def test_add_feature_autogenerates_a_tag(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_add_feature"](feature_type="Block")

    assert result["success"] is True
    assert result["feature"]["name"].startswith("blo")


def test_add_feature_reports_rejected_properties(monkeypatch):
    """A feature with a rejected property is a problem, not a success."""
    component, tools = build_tools(
        monkeypatch, FakeComponent(geometry=FakeGeometry(rejected_properties={"bad"}))
    )

    result = tools["geometry_add_feature"](
        feature_type="Block", properties={"bad": "1", "good": "2"}
    )

    assert result["success"] is False
    assert "bad" in result["property_errors"]
    assert "geometry_feature_delete" in result["note"]


def test_add_feature_unknown_geometry_reports_error(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_add_feature"](
        feature_type="Block", geometry_name="missing"
    )

    assert result["success"] is False
    assert "missing" in result["error"]


def test_add_circle_creates_the_java_feature(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_add_feature"](
        feature_type="Circle", position=[0, 0], radius=0.25
    )

    assert result["success"] is True, result
    assert result["feature"]["type"] == "Circle"
    feature = next(iter(component.geom().items[0].features.items.values()))
    assert feature.props["r"] == "0.25"


def test_shorthand_rejects_size_on_a_type_it_does_not_fit(monkeypatch):
    """`size` means a different property on every type, so it is not guessed."""
    _, tools = build_tools(monkeypatch)

    result = tools["geometry_add_feature"](feature_type="Polygon", size=[1, 2])

    assert result["success"] is False
    assert "size" in result["error"]


def test_import_sets_the_filename(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_import"](file_path="C:/tmp/cube.stl")

    assert result["success"] is True, result
    feature = next(iter(component.geom().items[0].features.items.values()))
    assert feature.getType() == "Import"
    assert feature.props["filename"] == "C:/tmp/cube.stl"


def test_list_features_reads_the_java_features(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["geometry_add_feature"](feature_type="Block", feature_name="blk1")

    result = tools["node_get"]("geometry/geom1", deep=True)

    assert result["success"] is True, result
    names = {feature["tag"] for feature in result["node"]["children"]}
    assert "blk1" in names


def test_build_runs_the_sequence(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_build"]()

    assert result["success"] is True, result
    assert component.geom().items[0].ran is True
    assert result["boundaries"] == 4


def test_tools_report_a_missing_geometry(monkeypatch):
    component, tools = build_tools(monkeypatch)
    component.geom().items = []

    for tool, kwargs in [
        ("geometry_add_feature", {"feature_type": "Block"}),
        ("geometry_build", {}),
        ("node_get", {"path": "geometry/geom1"}),
    ]:
        result = tools[tool](**kwargs)
        assert result["success"] is False, f"{tool} should fail without a geometry"
        assert "geometry" in result["error"].lower()


def test_union_with_a_rejected_selection_is_rolled_back(monkeypatch):
    """An empty-input boolean breaks every later build, so it must not survive."""
    component, tools = build_tools(monkeypatch)
    geometry_node = component.geom().items[0]

    original = geometry_node.features.create

    def create_with_broken_selection(tag, feature_type):
        feature = original(tag, feature_type)
        feature.selection = lambda group=None: _BrokenGroup()
        return feature

    geometry_node.features.create = create_with_broken_selection

    result = tools["geometry_boolean_union"](input_objects=["blk1"])

    assert result["success"] is False
    assert "removed again" in result["error"]
    assert not geometry_node.features.items, "the broken union must be gone"


class _BrokenGroup:
    def set(self, values):
        raise RuntimeError("input selection rejected")


# ---------------------------------------------------------------------------
# Selections
# ---------------------------------------------------------------------------

def test_create_box_selection(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_selection_create_box"](
        selection_name="inlet",
        x_min="0", x_max="0.01",
        y_min="0", y_max="1",
        entity_dimension=1,
    )

    assert result["success"] is True, result
    assert result["selection"]["tag"] == "inlet"
    assert result["selection"]["entities"] == [1, 2]
    created = component.selection().items["inlet"]
    assert created.settings["condition"] == "intersects"


def test_create_side_selections(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["geometry_selection_create_sides"](
        x_min="0", x_max="1", y_min="0", y_max="1", prefix="box"
    )

    assert result["success"] is True, result
    assert set(result["selections"]) == {"left", "right", "bottom", "top"}
    assert set(component.selection().items) == {
        "box_left", "box_right", "box_bottom", "box_top"
    }


def test_feature_selection_is_set_on_a_named_group(monkeypatch):
    component, tools = build_tools(monkeypatch)
    tools["geometry_add_feature"](feature_type="Fillet", feature_name="fil1")

    result = tools["node_set"](
        "geometry/geom1/fil1", selection=[3, 9], selection_group="point"
    )

    assert result["success"] is True, result
    feature = component.geom().items[0].features.items["fil1"]
    assert feature.selection("point").values == [3, 9]


# ---------------------------------------------------------------------------
# Mesh
# ---------------------------------------------------------------------------

def test_mesh_create_auto_creates_and_runs_a_sequence(monkeypatch):
    component, tools = build_tools(monkeypatch)

    result = tools["mesh_create"]()

    assert result["success"] is True, result
    assert result["auto_created"] is True
    assert result["meshes"] == ["mesh1"]
    created = component.mesh("mesh1")
    assert created.geom() == "geom1"
    assert created.ran is True


def test_mesh_list_and_info_use_java_tags(monkeypatch):
    component, tools = build_tools(monkeypatch)
    component.mesh().create("mesh_custom", "geom1")

    listed = tools["mesh_list"]()
    info = tools["mesh_info"](mesh_name="mesh_custom")

    assert listed["meshes"][0]["tag"] == "mesh_custom"
    assert info["success"] is True
    assert info["mesh"]["tag"] == "mesh_custom"
    assert info["mesh"]["geometry"] == "geom1"


def test_mesh_create_sequence_reports_a_duplicate(monkeypatch):
    component, tools = build_tools(monkeypatch)
    component.mesh().create("mesh1", "geom1")

    result = tools["mesh_create_sequence"](mesh_name="mesh1")

    assert result["success"] is False
    assert "already exists" in result["error"]
