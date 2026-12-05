"""Feature-creation hints, derived from the offline catalog for every interface.

Why this module exists
----------------------
Creating a physics feature reliably needs two facts that COMSOL does not tell you
until it raises:

* the **entity dimension** the feature must be created at — a Port is a boundary
  feature, a WaveEquationElectric is a domain feature, and creating either at the
  wrong dimension fails with an opaque error;
* whether the interface **already ships** an instance of that feature, because
  several interfaces refuse a second one.

Both facts are in the offline catalog (`catalog.py`) for all 291 interfaces on a
full install. This module is the adapter that answers them, and it deliberately
reads the catalog rather than any single module's private registry: earlier, only
the 26 interfaces in the electrochemistry registry got dimension and singleton
handling, which left wave optics, acoustics, heat transfer and everything else
falling through to trial and error.
"""

from __future__ import annotations

from typing import Optional

from . import catalog

# Entity level -> offset from the model's geometric dimension. A 3D model has
# domains at 3, boundaries at 2, edges at 1 and points at 0.
_LEVEL_TO_DIM = {"domain": 3, "boundary": 2, "edge": 1, "point": 0}

# Explicit overrides where the catalog's `domainlevels` is known to be wrong.
# ElectrodeShell reports `domain` for features that must be created at dimension 2,
# because a shell interface lives on a 2D manifold inside the 3D model. The
# verified value was recorded from a successful live create.
_DIMENSION_OVERRIDES = {
    ("ElectrodeShell", "CorrodingElectrode"): 2,
    ("ElectrodeShell", "CurrentSource"): 2,
    ("ElectrodeShell", "DepositingElectrode"): 2,
    ("ElectrodeShell", "Electrode"): 2,
    ("ElectrodeShell", "ExternalCurrentDensity"): 2,
    ("ElectrodeShell", "NormalCurrentDensity"): 2,
}


def _resolve_interface_id(physics_type: Optional[str]) -> Optional[str]:
    """Find the catalog id for an interface type, honouring case."""
    if not physics_type:
        return None
    known = {entry["id"] for entry in catalog._interfaces()}
    if physics_type in known:
        return physics_type
    lowered = physics_type.lower()
    for interface_id in known:
        if interface_id.lower() == lowered:
            return interface_id
    return None


def _feature(physics_type: Optional[str], feature_type: str) -> Optional[dict]:
    """The catalog feature entry for one feature of one interface."""
    interface_id = _resolve_interface_id(physics_type)
    if interface_id is None:
        return None
    entry = catalog.interface_features(interface_id)
    if entry is None:
        return None
    for feature in entry.get("features") or []:
        if feature.get("id") == feature_type:
            return feature
    # The feature may be nested; the catalog records its parent, not a path.
    for feature in entry.get("completion_only_features") or []:
        if feature.get("name") == feature_type:
            return feature
    return None


def candidate_dimensions(physics_type: Optional[str], feature_type: str,
                         base_dim: Optional[int] = None,
                         space_dim: Optional[int] = None) -> list:
    """Ordered dimension candidates for creating a feature.

    The order is: a recorded override, then the catalog's entity level, then the
    geometric dimension and progressively lower ones, then 1 and 0. Callers try
    each in turn, so a wrong first guess costs one failed create rather than the
    whole operation.
    """
    dimensions: list = []

    interface_id = _resolve_interface_id(physics_type)
    override = _DIMENSION_OVERRIDES.get((interface_id, feature_type))
    if override is not None:
        dimensions.append(int(override))

    feature = _feature(physics_type, feature_type)
    if feature is not None:
        recorded = feature.get("dim_3d")
        if recorded is not None and int(recorded) not in dimensions:
            dimensions.append(int(recorded))
        levels = catalog._normalise_levels(feature.get("domainlevels"))
        if levels and len(levels) == 1:
            derived = _LEVEL_TO_DIM.get(levels[0])
            if derived is not None and derived not in dimensions:
                dimensions.append(derived)

    if base_dim is not None:
        for fallback in (base_dim, base_dim - 1):
            if fallback is not None and fallback >= 0 and fallback not in dimensions:
                dimensions.append(fallback)
    for fallback in (1, 0):
        if fallback not in dimensions:
            dimensions.append(fallback)
    return dimensions


def is_singleton(physics_type: Optional[str], feature_type: str) -> bool:
    """True when the interface already ships an instance of this feature."""
    feature = _feature(physics_type, feature_type)
    return bool(feature and feature.get("singleton"))


def feature_schema(physics_type: Optional[str],
                   feature_type: str) -> Optional[dict]:
    """Property schema for a feature, for error messages and diagnostics."""
    return _feature(physics_type, feature_type)


__all__ = [
    "candidate_dimensions",
    "feature_schema",
    "is_singleton",
]
