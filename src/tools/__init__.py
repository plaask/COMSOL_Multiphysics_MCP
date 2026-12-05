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
    node       any node of any branch, by path      (the shared action axis)
    catalog    offline reference data               (not part of the tree)
    audit      whole-tree introspection             (not part of the tree)
    docs       embedded documentation               (not part of the tree)

A tool name is ``<layer>_<object>_<action>``. The layer segment is a Model Builder
branch, never a topic: heat transfer, acoustics, PDE and electrochemistry are
values of ``physics_type``, not name segments.

``node`` is the one layer that is not a branch. Every branch of the tree offers the
same four operations on the nodes inside it, and copying them per branch produced
22 tools that differed only in how they walked a path. ``node_create`` /
``node_get`` / ``node_set`` / ``node_delete`` take that path as an argument and
dispatch on its first segment, so the branch-specific tools left are the ones
that carry knowledge about *building* — geometry tag at physics create, entity
dimension from the catalog, batch boundary conditions.
"""

from . import (
    audit,
    catalog,
    geometry,
    global_defs,
    material,
    mesh,
    model,
    node,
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
    "node",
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
    node.register,
    catalog.register,
    audit.register,
    embedded.register_knowledge_tools,
]
