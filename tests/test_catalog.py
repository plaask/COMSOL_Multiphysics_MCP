"""Tests for the offline catalog layer (no COMSOL session needed)."""

from __future__ import annotations

from src.tools import catalog


# --- coverage and provenance -------------------------------------------------

def test_info_counts():
    info = catalog.coverage_summary()
    counts = info["counts"]
    assert counts["interfaces"] >= 250       # 291 on a full COMSOL 6.3 install
    assert counts["plugin_features"] >= 10000   # 14211 on COMSOL 6.3
    assert counts["couplings"] >= 100          # 170 on COMSOL 6.3


def test_info_reports_the_verified_overlay():
    """The registry contributes interfaces the static extraction does not have."""
    counts = catalog.coverage_summary()["counts"]
    assert counts["verified_registry_interfaces"] >= 20
    assert counts["verified_registry_features"] >= 600


# --- interfaces --------------------------------------------------------------

def test_search_battery_interfaces():
    ids = [hit["id"] for hit in catalog.search_interfaces("battery")]
    assert "LithiumIonBatteryMPH" in ids
    assert "LumpedBattery" in ids
    # supersets beyond the hand-verified registry
    assert any(
        name in ids
        for name in ("BatteryPack", "LeadAcidBattery", "BatteryBinaryElectrolyte")
    )


def test_search_marks_verified_interfaces():
    hits = {hit["id"]: hit for hit in catalog.search_interfaces("LithiumIonBatteryMPH")}
    entry = hits["LithiumIonBatteryMPH"]
    assert entry["verified"] is True
    assert entry["category"] == "battery"
    assert entry["label_en"]


def test_overlay_supplies_interfaces_absent_from_static_registry():
    """Corrosion/electrodeposition come only from the verified registry."""
    ids = {hit["id"] for hit in catalog.search_interfaces("Corrosion")}
    assert "CorrosionSecondary" in ids
    entry = catalog.interface_features("CorrosionSecondary")
    assert entry is not None
    assert entry["verified"] is True
    assert entry["features"]


def test_interface_feature_tree():
    iface = catalog.interface_features("SecondaryCurrentDistribution")
    assert iface is not None
    feature_ids = [feature["id"] for feature in iface["features"]]
    assert "ElectrodeSurface" in feature_ids
    assert "ExternalShort" in feature_ids

    nested = [
        feature["id"] for feature in iface["features"]
        if feature.get("parent") == "PorousElectrode"
    ]
    assert nested, "PorousElectrode has no sub-features"


def test_overlay_corrects_shell_feature_dimension():
    """The static registry says `domain`; the verified value for shells is 2."""
    iface = catalog.interface_features("ElectrodeShell")
    feature = next(f for f in iface["features"] if f["id"] == "CorrodingElectrode")
    assert feature["dim_3d"] == 2


def test_unknown_interface_fails_with_a_next_step():
    result = catalog.interface_features("NoSuchInterface")
    assert result is None


# --- couplings ---------------------------------------------------------------

def test_search_couplings():
    ids = [entry["id"] for entry in catalog.search_couplings("Electrochemical")]
    assert "ElectrochemicalHeating" in ids
    assert "ElectrochemicalHeatSource" in ids


# --- layers and schemas ------------------------------------------------------

def test_layers():
    assert {"FreeTet", "BndLayer"} <= set(catalog.layer_types("mesh"))
    assert "CyclicVoltammetry" in catalog.layer_types("study")
    assert {"Interpolation", "DNN"} <= set(catalog.layer_types("function"))
    assert {"Block", "WorkPlane"} <= set(catalog.layer_types("geometry"))


def test_study_layer_knows_parametric():
    """`Parametric` is a real study feature type; `ParametricSweep` is not."""
    types = set(catalog.layer_types("study"))
    assert "Parametric" in types
    assert "ParametricSweep" not in types


def test_function_layer_type_names():
    """`Wave` is the type name; `Waveform` is not one."""
    types = set(catalog.layer_types("function"))
    assert "Wave" in types
    assert "Waveform" not in types


def test_mesh_size_property_schema():
    props = catalog.layer_schema("mesh", "Size")
    names = {prop["name"] for prop in props}
    assert {"hmax", "hmin", "hcurve", "hgrad", "hnarrow", "hauto", "custom"} <= names

    hauto = next(prop for prop in props if prop["name"] == "hauto")
    assert hauto["type"] == "Double" and hauto["default"] == "5"

    hmaxactive = next(prop for prop in props if prop["name"] == "hmaxactive")
    assert hmaxactive["type"] == "Boolean" and hmaxactive["default"] == "on"


def test_parametric_sweep_property_names():
    """A sweep writes plistarr, not plist."""
    props = catalog.layer_schema("study", "Parametric")
    names = {prop["name"] for prop in props}
    assert {"sweeptype", "pname", "plistarr"} <= names
    assert "plist" not in names


def test_physics_schema_resolved_props():
    schema = catalog.physics_schema("LithiumIonBatteryMPH")
    assert schema is not None
    porous = next(
        feature for feature in schema["features"] if feature["name"] == "PorousElectrode"
    )
    names = {prop["name"] for prop in porous["props"]}
    assert len(names) >= 70
    assert {"sigmal", "Dl", "taul", "epsl"} <= names

    iface = catalog.interface_features("SecondaryCurrentDistribution")
    surface = next(f for f in iface["features"] if f["id"] == "ElectrodeSurface")
    assert surface.get("props"), "ElectrodeSurface is missing its resolved props"


# --- variables and discretisation -------------------------------------------

def test_variables_dictionary():
    hits = catalog.variables_search("eta", module="bfc", name_only=True)
    assert any("eta" in hit["name"] for hit in hits)

    averaged = catalog.variables_search("itotavg", name_only=True)
    assert averaged and averaged[0]["name"].endswith("itotavg")
    assert "item.int(" in averaged[0]["expression"]


def test_discretization_index():
    entry = catalog.discretization("LithiumIonBatteryMPH")
    assert entry["element_orders"]["order_concentration"] == "2"
    assert entry["element_orders"]["order_electricpotential"] == "2"

    laminar = catalog.discretization("LaminarFlow")
    assert laminar["element_orders"]["order_fluid"] == "1"
