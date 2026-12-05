"""MCP tools for COMSOL, grouped into the layers of the Model Builder tree.

`LAYERS` is the single registration list. Its order matches the order a model is
built, so reading it top to bottom is reading the modelling workflow:

    session    the COMSOL process itself            (not part of the tree)
    model      the .mph document                    (not part of the tree)
    global     Global Definitions — parameters, functions
    geometry   Component ▸ Geometry
    material   Component ▸ Materials
    physics    Component ▸ Physics / Multiphysics
    mesh       Component ▸ Mesh
    study      Study — steps, parametric sweep, solver configurations
    result     Results — data sets, derived values, plots, export
    catalog    offline reference data               (not part of the tree)
    audit      whole-tree introspection             (not part of the tree)
    docs       embedded documentation               (not part of the tree)

A tool name is ``<layer>_<object>_<action>``. The layer segment is a Model Builder
branch, never a topic: heat transfer, acoustics, PDE and electrochemistry are
values of ``physics_type``, not name segments.
"""

from . import (
    audit,
    catalog,
    geometry,
    global_defs,
    material,
    mesh,
    model,
    physics,
    result,
    session,
    study,
)
from ..knowledge import embedded

__all__ = [
    "LAYERS",
    "audit",
    "catalog",
    "embedded",
    "geometry",
    "global_defs",
    "material",
    "mesh",
    "model",
    "physics",
    "result",
    "session",
    "study",
]

# Registration order is also the reading order of a modelling session.
LAYERS = [
    session.register,
    model.register,
    global_defs.register,
    geometry.register,
    material.register,
    physics.register,
    mesh.register,
    study.register,
    result.register,
    catalog.register,
    audit.register,
    embedded.register_knowledge_tools,
]
