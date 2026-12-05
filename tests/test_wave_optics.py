"""Wave optics must go through the same paths as any other physics topic.

These tests exist because the electrochemistry contribution brought its own
private registry, and feature-creation hints were wired to that registry alone.
Every other module — wave optics included — fell through to trial and error: no
dimension hint, no singleton protection. The point of these tests is that wave
optics has no special path: it is reached by `catalog_search`,
`catalog_features`, `physics_add` and `physics_feature_create` like everything
else, and the hints come from the same catalog.

Nothing here needs COMSOL. The first group checks the catalog data, the second
checks the adapter that turns that data into creation hints, and the third checks
that the tools consume it.
"""

from __future__ import annotations

import pytest

from src.tools import _common, catalog, physics, physics_registry
from tests.conftest import FakeMCP

INTERFACE = "ElectromagneticWavesFrequencyDomain"


# ---------------------------------------------------------------------------
# 1. The catalog knows wave optics
# ---------------------------------------------------------------------------

def test_wave_optics_interfaces_are_in_the_catalog():
    ids = {hit["id"] for hit in catalog.search_interfaces("ElectromagneticWaves")}
    assert INTERFACE in ids
    assert "ElectromagneticWavesBeamEnvelopes" in ids


def test_wave_optics_is_not_marked_verified():
    """Only the electrochemistry interfaces carry the verified flag."""
    hit = next(
        h for h in catalog.search_interfaces(INTERFACE) if h["id"] == INTERFACE
    )
    assert hit.get("verified") is not True
    assert hit["module"] == "com.comsol.woptics"


def test_wave_optics_feature_tree_is_available():
    iface = catalog.interface_features(INTERFACE)
    assert iface is not None
    ids = {feature["id"] for feature in iface["features"]}
    assert {"WaveEquationElectric", "Port", "PerfectElectricConductor",
            "Scattering", "PeriodicStructure"} <= ids
    assert len(iface["features"]) >= 30


def test_wave_optics_features_carry_property_schemas():
    iface = catalog.interface_features(INTERFACE)
    equation = next(
        f for f in iface["features"] if f["id"] == "WaveEquationElectric"
    )
    assert equation.get("props"), "WaveEquationElectric has no resolved properties"
    names = {prop["name"] for prop in equation["props"]}
    assert {"epsilonr", "mur", "sigma"} & names, (
        f"expected the usual wave-equation inputs, got {sorted(names)[:20]}"
    )


def test_wave_optics_singletons_are_recorded():
    iface = catalog.interface_features(INTERFACE)
    singletons = {f["id"] for f in iface["features"] if f.get("singleton")}
    assert "PeriodicStructure" in singletons
    assert "ReferencePoint" in singletons


# ---------------------------------------------------------------------------
# 2. The hint adapter serves wave optics exactly as it serves electrochemistry
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "feature_type, expected_first",
    [
        ("WaveEquationElectric", 3),        # domain feature
        ("PerfectElectricConductor", 2),    # boundary feature
        ("Scattering", 2),                  # boundary feature
        ("EdgeCurrent", 1),                 # edge feature
    ],
)
def test_dimension_hint_comes_from_the_catalog(feature_type, expected_first):
    dimensions = physics_registry.candidate_dimensions(
        INTERFACE, feature_type, base_dim=2
    )
    assert dimensions[0] == expected_first, (
        f"{feature_type} should be tried at dimension {expected_first} first, "
        f"got {dimensions}"
    )


def test_singleton_hint_covers_wave_optics():
    """This returned False before the hint adapter read the catalog."""
    assert physics_registry.is_singleton(INTERFACE, "PeriodicStructure") is True
    assert physics_registry.is_singleton(INTERFACE, "WaveEquationElectric") is False


def test_unknown_interface_yields_safe_fallbacks():
    dimensions = physics_registry.candidate_dimensions(
        "NoSuchInterface", "SomeFeature", base_dim=2
    )
    assert dimensions == [2, 1, 0], (
        "an unknown interface must still produce a usable fallback order"
    )


def test_electrochemistry_hint_still_wins_where_the_catalog_is_wrong():
    """The shell override must survive the move to a catalog-driven adapter."""
    dimensions = physics_registry.candidate_dimensions(
        "ElectrodeShell", "CorrodingElectrode", base_dim=2
    )
    assert dimensions[0] == 2, (
        "ElectrodeShell features are created at dimension 2 even though the "
        f"catalog says 'domain'; got {dimensions}"
    )


# ---------------------------------------------------------------------------
# 3. The tools consume that data for wave optics too
# ---------------------------------------------------------------------------

class FakeGeometry:
    def __init__(self, tag="geom1", space_dim=3):
        self._tag = tag
        self._space_dim = space_dim

    def tag(self):
        return self._tag

    def getSDim(self):
        return self._space_dim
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
        self.named_value = None

    def set(self, values):
        self.values = values

    def named(self, name):
        self.named_value = name

    def all(self):
        self.values = "all"

    def dim(self):
        return 2


class FeatureList:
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
    def __init__(self, tag, feature_type):
        self._tag = tag
        self._type = feature_type
        self._label = tag
        self._selection = FakeSelection()
        self.props = {}
        self.created_at = []

    def tag(self):
        return self._tag

    def label(self, value=None):
        """COMSOL labels are read with no argument and written with one."""
        if value is None:
            return self._label
        self._label = value
        return self

    def getType(self):
        return self._type

    def selection(self):
        return self._selection

    def set(self, name, value):
        self.props[name] = value

    def properties(self):
        return list(self.props)

    def active(self, value):
        self._active = value

    def isActive(self):
        return getattr(self, "_active", True)

    def feature(self):
        return FeatureList()


class FakePhysics(FakeFeature):
    def __init__(self, tag, physics_type, third=None):
        super().__init__(tag, physics_type)
        self.physics_type = physics_type
        self.geom_tag = third
        self._features = FeatureList()
        self.created = []

    def feature(self, tag=None):
        return self._features if tag is None else self._features(tag)

    def create(self, tag, feature_type, dim=None):
        """Record the dimension each attempt was made at."""
        if dim is not None and not isinstance(dim, int):
            raise TypeError(f"unexpected third argument {dim!r}")
        self.created.append((feature_type, dim))
        feature = FakeFeature(tag, feature_type)
        feature.created_at.append(dim)
        self._features.items[tag] = feature
        return feature


class FakePhysicsList:
    def __init__(self):
        self.created = []

    def create(self, tag, physics_type, third=None):
        item = FakePhysics(tag, physics_type, third)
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
    def __init__(self, space_dim=3):
        self._tag = "comp1"
        self._physics = FakePhysicsList()
        self._geometry = FakeGeometryList([FakeGeometry(space_dim=space_dim)])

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
    def __init__(self, space_dim=3):
        self.java = FakeJavaModel([FakeComponent(space_dim=space_dim)])

    def name(self):
        return "optics"


def registered(monkeypatch, space_dim=3):
    model = FakeModel(space_dim=space_dim)
    monkeypatch.setattr(_common.session_manager, "get_model", lambda name=None: model)
    mcp = FakeMCP()
    physics.register(mcp)
    return model.java.component("comp1"), mcp.tools


def test_physics_add_creates_a_wave_optics_interface(monkeypatch):
    component, tools = registered(monkeypatch)

    result = tools["physics_add"](physics_type=INTERFACE, physics_tag="ewfd")

    assert result["success"] is True, result
    created = component.physics().created[0]
    assert created.physics_type == INTERFACE
    assert created.geom_tag == "geom1"


def test_feature_create_uses_the_catalog_dimension(monkeypatch):
    """WaveEquationElectric is a domain feature: dimension 3 in a 3D model."""
    component, tools = registered(monkeypatch)
    tools["physics_add"](physics_type=INTERFACE, physics_tag="ewfd")

    result = tools["physics_feature_create"](
        physics_name="ewfd",
        feature_type="WaveEquationElectric",
        physics_type_hint=INTERFACE,
    )

    assert result["success"] is True, result
    assert result["feature"]["dimension"] == 3


def test_feature_create_retries_lower_dimensions(monkeypatch):
    """A boundary feature must land at dimension 2, not 3."""
    component, tools = registered(monkeypatch)
    tools["physics_add"](physics_type=INTERFACE, physics_tag="ewfd")

    result = tools["physics_feature_create"](
        physics_name="ewfd",
        feature_type="PerfectElectricConductor",
        physics_type_hint=INTERFACE,
        selection=[1, 2],
    )

    assert result["success"] is True, result
    assert result["feature"]["dimension"] == 2
    assert result["feature"]["selection"] == [1, 2]


def test_singleton_feature_reuses_the_existing_instance(monkeypatch):
    """PeriodicStructure is a singleton; a second create must not be attempted."""
    component, tools = registered(monkeypatch)
    tools["physics_add"](physics_type=INTERFACE, physics_tag="ewfd")
    physics_node = component.physics().created[0]

    # The interface ships one instance already.
    existing = FakeFeature("pstru1", "PeriodicStructure")
    physics_node.feature().items["pstru1"] = existing

    result = tools["physics_feature_create"](
        physics_name="ewfd",
        feature_type="PeriodicStructure",
        physics_type_hint=INTERFACE,
        properties={"d": "1[um]"},
    )

    assert result["success"] is True, result
    assert result["feature"]["reused_default_instance"] is True
    assert result["feature"]["tag"] == "pstru1"
    assert existing.props == {"d": "1[um]"}


def test_boundary_conditions_are_created_generically(monkeypatch):
    """Wave optics boundaries go through physics_boundary_create like any other."""
    component, tools = registered(monkeypatch)
    tools["physics_add"](physics_type=INTERFACE, physics_tag="ewfd")

    result = tools["physics_boundary_create"](
        physics_name="ewfd",
        conditions=[
            {"type": "Scattering", "boundaries": [1, 2]},
            {"type": "Port", "boundaries": [3], "properties": {"Pin": "1[W]"}},
        ],
    )

    assert result["success"] is True, result
    assert result["created_count"] == 2
    assert {entry["type"] for entry in result["created"]} == {"Scattering", "Port"}


def test_rejected_condition_property_is_reported(monkeypatch):
    component, tools = registered(monkeypatch)
    tools["physics_add"](physics_type=INTERFACE, physics_tag="ewfd")
    physics_node = component.physics().created[0]

    original = physics_node.create

    def create_with_picky_properties(tag, feature_type, dim=None):
        feature = original(tag, feature_type, dim)

        def reject(name, value):
            raise RuntimeError(f"{name} is not a valid property")

        feature.set = reject
        return feature

    physics_node.create = create_with_picky_properties

    result = tools["physics_boundary_create"](
        physics_name="ewfd",
        conditions=[{"type": "Port", "boundaries": [3],
                     "properties": {"Pin": "1[W]"}}],
    )

    assert result["success"] is False, (
        "a rejected property must not be silently swallowed"
    )
    assert result["failed_count"] == 1
    assert "Pin" in result["failed"][0]["property_errors"]
