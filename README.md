# COMSOL MCP Server

MCP Server for COMSOL Multiphysics simulation automation via AI agents.

English | [中文](README_CN.md)

## Star History

[![GitHub stars](https://img.shields.io/github/stars/wjc9011/COMSOL_Multiphysics_MCP?style=social)](https://github.com/wjc9011/COMSOL_Multiphysics_MCP/stargazers)

[![Star History Chart](https://starchart.cc/wjc9011/COMSOL_Multiphysics_MCP.svg)](https://starchart.cc/wjc9011/COMSOL_Multiphysics_MCP)

## Publication and Citation

The research paper describing COMSOL-MCP is available in *Neurocomputing*:

> Naiyin Zhang and Junchao Wang, “[COMSOL-MCP: An open-source model context protocol interface for AI-assisted multiphysics simulation](https://doi.org/10.1016/j.neucom.2026.134481),” *Neurocomputing*, vol. 703, article 134481, 2026.

Publisher page: [ScienceDirect](https://linkinghub.elsevier.com/retrieve/pii/S0925231226018795)

If COMSOL-MCP contributes to your research, please cite the paper:

```bibtex
@article{Zhang2026COMSOLMCP,
  title   = {COMSOL-MCP: An Open-Source Model Context Protocol Interface for AI-Assisted Multiphysics Simulation},
  author  = {Zhang, Naiyin and Wang, Junchao},
  journal = {Neurocomputing},
  volume  = {703},
  pages   = {134481},
  year    = {2026},
  doi     = {10.1016/j.neucom.2026.134481},
  url     = {https://doi.org/10.1016/j.neucom.2026.134481}
}
```

### Citation guidance

- Cite the paper when referring to the COMSOL-MCP method, architecture, capabilities, or evaluation.
- If you use or modify the software, cite both the paper and the repository. Use GitHub’s **Cite this repository** menu, which is backed by [`CITATION.cff`](CITATION.cff).
- For reproducibility, identify the exact release tag or commit used and include the repository URL and access date in your data/code availability statement.

## Project Goal

Build a complete COMSOL MCP Server enabling AI agents (like Claude, opencode) to perform multiphysics simulations through the MCP protocol:

1. **Model Management** - Create, load, save, version control
2. **Geometry Building** - Blocks, cylinders, spheres, boolean operations
3. **Physics Configuration** - Heat transfer, fluid flow, electrostatics, solid mechanics
4. **Meshing & Solving** - Auto mesh, stationary/time-dependent studies
5. **Results Visualization** - Evaluate expressions, export plots
6. **Knowledge Integration** - Embedded guides + PDF semantic search

## Requirements

- **COMSOL Multiphysics** (version 5.x or 6.x)
- **Python 3.10+** (NOT Windows Store version)
- **Java runtime** (required by MPh/COMSOL)

## Installation

```bash
# Clone repository
git clone https://github.com/wjc9011/COMSOL_Multiphysics_MCP.git
cd COMSOL_Multiphysics_MCP

# Install dependencies
python -m pip install -e .

# Test server
python -m src.server
```

## Building PDF Knowledge Base

```bash
# Install additional dependencies
pip install pymupdf chromadb sentence-transformers

# Build knowledge base
python scripts/build_knowledge_base.py

# Check status
python scripts/build_knowledge_base.py --status
```


## Usage

### Option 1: With opencode

Create `opencode.json` in project root:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "comsol": {
      "type": "local",
      "command": ["python", "-m", "src.server"],
      "enabled": true,
      "environment": {
        "HF_ENDPOINT": "https://hf-mirror.com"
      },
      "timeout": 30000
    }
  }
}
```

### Option 2: With Claude Desktop

```json
{
  "mcpServers": {
    "comsol": {
      "command": "python",
      "args": ["-m", "src.server"],
      "cwd": "/path/to/COMSOL_Multiphysics_MCP"
    }
  }
}
```

## Code Structure

Tool modules are the layers, one namespace each. `src/tools/__init__.py` holds the
single registration list, and its order is the order a model is built.

```
comsol_mcp/
├── pyproject.toml                   # Packaging + pytest configuration
├── README.md                        # This file
│
├── src/
│   ├── server.py                    # Builds the server from src.tools.LAYERS
│   ├── tools/
│   │   ├── __init__.py              # LAYERS: the one registration list
│   │   ├── _common.py               # Node lookup, selection, property helpers
│   │   ├── _envelope.py             # The ok()/fail() response envelope
│   │   ├── _annotations.py          # READ / WRITE / DESTROY tool annotations
│   │   ├── session.py               # session_*   the COMSOL process
│   │   ├── model.py                 # model_*     the .mph document + components
│   │   ├── global_defs.py           # global_*    Global Definitions
│   │   ├── geometry.py              # geometry_*  Component > Geometry
│   │   ├── material.py              # material_*  Component > Materials
│   │   ├── physics.py               # physics_*   Component > Physics
│   │   ├── physics_registry.py      # Feature hints read from the offline catalog
│   │   ├── physicsbuilder.py        # .mphphb generation (no tools of its own)
│   │   ├── electrochemistry_data.py # Verified interface data (no tools)
│   │   ├── mesh.py                  # mesh_*      Component > Mesh
│   │   ├── study.py                 # study_*     Study: steps, sweep, solvers
│   │   ├── result.py                # result_*    Results: values, plots, export
│   │   ├── catalog.py               # catalog_*   Offline reference data
│   │   ├── audit.py                 # audit_*     Whole-tree introspection
│   │   └── (knowledge/embedded.py)  # docs_*      Embedded documentation
│   ├── resources/
│   │   └── model_resources.py       # MCP resources (session, tree, parameters)
│   ├── knowledge/
│   │   ├── embedded.py              # docs_* tools + embedded topics
│   │   ├── retriever.py             # PDF vector search retriever
│   │   └── pdf_processor.py         # PDF chunking + embedding
│   ├── async_handler/
│   │   └── solver.py                # Background solving with progress tracking
│   └── utils/
│       └── versioning.py            # Model version path management
│
├── scripts/
│   ├── build_knowledge_base.py      # Build the PDF vector database
│   ├── generate_static_catalog.py   # Extract the offline catalog from an install
│   ├── rename_docs_to_layers.py     # Rewrite tool names in the docs
│   ├── reflow_doc_boxes.py          # Re-align the ASCII diagrams in the docs
│   └── run_tests.ps1                # Run pytest with the DSH-safe interpreter
│
├── client_script/                   # Standalone example scripts
│
├── comsol_models/                   # Saved models, one directory per model
│
└── tests/
    ├── conftest.py                  # Shared FakeMCP
    ├── test_architecture.py         # Guards the layer scheme itself
    ├── test_catalog.py              # Offline catalog + verified overlay
    ├── test_electrochemistry.py     # Battery interfaces through the generic tools
    ├── test_geometry_and_mesh.py    # Geometry features, selections, mesh
    ├── test_physics_add.py          # Interface creation via physics_add
    ├── test_physics_boundaries.py   # Acoustics and PDE boundary conditions
    ├── test_wave_optics.py          # Wave optics goes through the same paths
    └── test_basic.py                # Versioning utilities
```

## Available Tools (108 total)

The name of a tool is `<layer>_<object>_<action>`. The first segment is a branch of
the COMSOL Model Builder, never a topic: heat transfer, acoustics, PDE forms,
wave optics and electrochemistry are all values of `physics_type`, so they share
one set of tools instead of getting a namespace each.

Layers appear in build order. After `result_` come four layers that are not part of
the model tree: `catalog_` (offline reference), `audit_` (introspection), `docs_`
(documentation) and `physics_`'s builder tools.

### Session (4)

| Tool | Description |
|------|-------------|
| `session_start` | Start a local COMSOL client |
| `session_connect` | Connect to a remote COMSOL server |
| `session_disconnect` | Destroy the client and clear every model |
| `session_status` | Report connection, version and loaded models |

### Model (11)

| Tool | Description |
|------|-------------|
| `model_load` | Load a .mph file |
| `model_create` | Create an empty model |
| `model_create_component` | Create a component and its geometry sequence |
| `model_save` | Save to a path, or in a given format |
| `model_save_version` | Save a timestamped version plus `_latest` |
| `model_list` | List the models in the session |
| `model_list_components` | List the components in a model |
| `model_set_current` | Choose the default model |
| `model_clone` | Clone a model for a risky variant |
| `model_remove` | Remove a model from memory |
| `model_inspect` | List every branch of the model tree |

### Global Definitions (5)

| Tool | Description |
|------|-------------|
| `global_parameter_get` | Read a parameter with its description |
| `global_parameter_set` | Set a parameter value and description |
| `global_parameter_list` | List every parameter |
| `global_function_create` | Create an Interpolation/Analytic/... function |
| `global_function_set` | Update a function's properties or table |

### Geometry (18)

| Tool | Description |
|------|-------------|
| `geometry_list` | List geometry sequences |
| `geometry_create` | Create a geometry sequence |
| `geometry_add_feature` | Add any geometry feature with properties |
| `geometry_add_feature` | Add a block |
| `geometry_add_feature` | Add a cylinder |
| `geometry_add_feature` | Add a sphere |
| `geometry_add_feature` | Add a 2D rectangle |
| `geometry_add_feature` | Add a 2D circle |
| `geometry_boolean_union` | Union objects |
| `geometry_boolean_difference` | Subtract objects |
| `geometry_import` | Import a CAD file |
| `geometry_build` | Build the sequence |
| `geometry_list_features` | List the sequence's features |
| `geometry_selection_create_box` | Create a named Box selection |
| `geometry_selection_create_sides` | Create left/right/top/bottom selections |
| `geometry_feature_delete` | Remove a feature and rebuild |
| `geometry_set_feature_selection` | Set a feature's entity selection |
| `geometry_boundary_info` | Bounding box, per-boundary measure, adjacency |

### Materials (4)

| Tool | Description |
|------|-------------|
| `material_create` | Create a material with property groups |
| `material_set` | Set label, selection or property groups |
| `material_assign` | Create a material filled with built-in values |
| `material_delete` | Remove a material |

### Physics (19)

One tool adds any interface, one tool creates any boundary condition, and the
feature tools work at any nesting depth. Topics are parameter values.

| Tool | Description |
|------|-------------|
| `physics_list` | List interfaces and couplings |
| `physics_add` | Add any interface by type, including battery and optics ones |
| `physics_remove` | Remove an interface |
| `physics_list_features` | List features with selection and state |
| `physics_feature_info` | Read one feature at any depth |
| `physics_feature_create` | Create a feature, optionally nested |
| `physics_feature_set` | Set feature properties, with readback |
| `physics_feature_properties` | List the property names COMSOL accepts |
| `physics_feature_toggle` | Enable or disable a feature |
| `physics_feature_delete` | Delete a feature |
| `physics_set_feature_selection` | Change a feature's selection |
| `physics_set_interface_selection` | Restrict where an interface is solved |
| `physics_interface_properties` | Read an interface-level property group |
| `physics_interface_set` | Write an interface-level property group |
| `physics_boundary_create` | Create boundary or domain conditions |
| `physics_coupling_add` | Add a multiphysics coupling |
| `physics_builder_generate` | Generate a custom interface (.mphphb) |
| `physics_builder_register` | Register a .mphphb as a development file |
| `physics_builder_status` | Show the Physics Builder registration state |

### Mesh (4)

| Tool | Description |
|------|-------------|
| `mesh_list` | List mesh sequences |
| `mesh_create_sequence` | Create a sequence without building it |
| `mesh_create` | Build a mesh, creating the sequence if needed |
| `mesh_info` | Features, geometry binding and statistics |

### Study (12)

One layer, because a study, its parametric sweep, the solve and the solver
configuration are one branch of the tree.

| Tool | Description |
|------|-------------|
| `study_list` | List studies and their steps |
| `study_create` | Create a study with a solution step |
| `study_sweep_setup` | Add a Parametric Sweep to a study |
| `study_solve` | Solve, blocking or in the background |
| `study_solve` | Start a background solve |
| `study_progress` | Report the background solver's status |
| `study_cancel` | Request cancellation |
| `study_wait` | Wait for the background solve |
| `study_solver_list` | Dump the solver configuration tree |
| `study_solver_set` | Set properties on a solver-tree feature |
| `study_solver_toggle` | Enable or disable a solver feature |
| `study_solutions` | List the solver configurations |

### Results (13)

| Tool | Description |
|------|-------------|
| `result_evaluate` | Evaluate expressions on a dataset |
| `result_evaluate` | Evaluate a global expression to a scalar |
| `result_inner_values` | Inner solution values (time steps) |
| `result_outer_values` | Outer solution values (sweep cases) |
| `result_interpolate` | Evaluate at arbitrary coordinates |
| `result_numerical_evaluate` | Evaluate a Derived Values node |
| `result_node_create` | Create a derived-value/dataset/export/table node |
| `result_node_set` | Set a results-node property |
| `result_node_delete` | Delete a results node |
| `result_export` | Run an export node (data or image) |
| `result_list` | List export nodes |
| `result_list` | List plot nodes |
| `result_list` | List data sets |

### Offline Catalog (7)

No COMSOL session needed. Use these before creating anything: they answer which
type names exist on this install, what properties they take, and what defaults
they carry — for all 291 interfaces, not only the electrochemistry ones.

| Tool | Description |
|------|-------------|
| `catalog_info` | Coverage, provenance and layer meanings |
| `catalog_search` | Search interfaces and couplings |
| `catalog_features` | An interface's features with property schemas |
| `catalog_properties` | Property schema for one layer's feature type |
| `catalog_variables` | Search ~19,000 physics variables |
| `catalog_discretization` | Default element orders for an interface |
| `catalog_layer` | Valid type names for one modelling layer |

### Audit (3)

| Tool | Description |
|------|-------------|
| `audit_model` | Walk the whole tree, write JSON and Markdown reports |
| `audit_diff` | Structurally diff two audit JSON files |
| `audit_export_java` | Export the model as Java API source |

### Documentation (8)

| Tool | Description |
|------|-------------|
| `docs_get` | Get an embedded topic |
| `docs_list` | List the embedded topics |
| `docs_guide` | Quick guide for one physics topic |
| `docs_troubleshoot` | Troubleshooting for a common failure |
| `docs_best_practices` | Best practices for one area |
| `docs_pdf_search` | Semantic search over the COMSOL manuals |
| `docs_pdf_status` | State of the search index and the modules it covers |


## Example Cases

### Case 1: Chip Thermal Model with TSV

3D thermal analysis of a silicon chip with Through-Silicon Via (TSV).

**Geometry**: 60×60×5 µm chip, 5 µm diameter TSV hole, 10×10 µm heat source

```python
# Key steps:
# 1. Create chip block and TSV cylinder
# 2. Boolean difference (subtract TSV from chip)
# 3. Add Silicon material (k=130 W/m·K)
# 4. Add Heat Transfer physics
# 5. Set heat flux on top, temperature on bottom
# 6. Solve and evaluate temperature distribution
```

**Tools** (the sequence `workflow.md` walks through):
```
session_start(cores=4)
model_create("chip_tsv")
model_create_component(space_dimension=3)
global_parameter_set("k_si", "130[W/(m*K)]")
geometry_add_feature(feature_type="Block", ...)              # chip body
geometry_add_feature(feature_type="Cylinder", ...)           # the TSV
geometry_boolean_difference("blk1", ["cyl1"])
material_assign("Silicon")
physics_add(physics_type="HeatTransfer")
physics_boundary_create("ht", [
    {"type": "HeatFlux",     "boundaries": [<top>],    "properties": {"q0": "1e6[W/m^2]"}},
    {"type": "Temperature",  "boundaries": [<bottom>], "properties": {"T0": "293.15[K]"}},
])
mesh_create()
study_create("Stationary")
study_solve()
result_evaluate("max(T)", scalar=True)
```

**Results**: Temperature rise from ambient with heat flux of 1 MW/m²

### Case 2: Micromixer Fluid Flow

3D laminar flow simulation in a microfluidic channel.

**Geometry**: 600×100×50 µm rectangular channel

```python
# Key steps:
# 1. Create rectangular channel block
# 2. Add water material (ρ=1000 kg/m³, μ=0.001 Pa·s)
# 3. Add Laminar Flow physics
# 4. Set inlet velocity (1 mm/s), outlet pressure
# 5. Add Transport of Diluted Species for mixing
# 6. Solve and evaluate velocity profile
```

**Tools**:
```
model_create_component(space_dimension=3)
geometry_add_feature(feature_type="Block", size=["600[um]", "100[um]", "50[um]"])
geometry_selection_create_sides(x_min="0", x_max="600[um]",
                                y_min="0", y_max="100[um]")
material_assign("Water")
physics_add(physics_type="LaminarFlow")
physics_boundary_create("spf", [
    {"type": "InletBoundary",  "selection_name": "side_left",
     "properties": {"U0": "1[mm/s]"}},
    {"type": "OutletBoundary", "selection_name": "side_right",
     "properties": {"p0": "0"}},
])
mesh_create()
study_solve()
result_evaluate("spf.U", scalar=True)
```

**Results**: Velocity distribution, concentration mixing profile

## Model Versioning

Models are saved with structured paths:

```
./comsol_models/{model_name}/{model_name}_{timestamp}.mph
./comsol_models/{model_name}/{model_name}_latest.mph
```

Example:
```
./comsol_models/my_model/my_model_20260216_140514.mph
./comsol_models/my_model/my_model_latest.mph
```

## Key Technical Discoveries

### 1. mph Library API Patterns

```python
# Access Java model via property (not callable)
jm = model.java  # NOT model.java()

# Create component with True flag
comp = jm.component().create('comp1', True)

# Create 3D geometry
geom = comp.geom().create('geom1', 3)

# Create physics with geometry reference
physics = comp.physics().create('spf', 'LaminarFlow', 'geom1')

# Boundary condition with selection
bc = physics.create('inl1', 'InletBoundary')
bc.selection().set([1, 2, 3])
bc.set('U0', '1[mm/s]')
```

### 2. Boundary Condition Property Names

| Physics | Condition | Property |
|---------|-----------|----------|
| Heat Transfer | HeatFluxBoundary | `q0` |
| Heat Transfer | TemperatureBoundary | `T0` |
| Heat Transfer | ConvectiveHeatFlux | `h`, `Text` |
| Laminar Flow | InletBoundary | `U0`, `NormalInflowVelocity` |
| Laminar Flow | OutletBoundary | `p0` |
| Pressure Acoustics | SoundHard | No additional property |
| Pressure Acoustics | SoundSoft | No additional property |
| Pressure Acoustics | Pressure | `p0` |
| Pressure Acoustics | Impedance | `Zn` |
| Pressure Acoustics | NormalAcceleration | `nacc` |
| Pressure Acoustics | NormalVelocity | `nvel` |
| Pressure Acoustics | PlaneWaveRadiation | No additional property |
| Pressure Acoustics | SphericalWaveRadiation | No additional property |
| PDE | DirichletBoundary | `r` |
| PDE | FluxBoundary | `g`, `q` |
| PDE | ZeroFluxBoundary | No additional property |
| PDE | WeakContribution | `weak` |
| PDE | PeriodicCondition | No additional property |


### 3. Client Session Limitation

The mph library creates a singleton COMSOL client. Only one Client can exist per Python process:

```python
# This is handled in session.py - client is kept alive and models are cleared
client.clear()  # Clear models instead of full disconnect
```

### 4. Offline Embedding Model

PDF search supports offline operation with local HuggingFace cache:

```bash
# Set mirror for China
export HF_ENDPOINT=https://hf-mirror.com
```

## Development Status

| Phase | Description | Status |
|-------|-------------|--------|
| 1 | Basic framework + Session + Model | Done |
| 2 | Parameters + Solving + Results | Done |
| 3 | Geometry + Physics + Mesh | Done |
| 4 | Embedded knowledge + Tool docs | Done |
| 5 | PDF vector retrieval | Done |
| 6 | Integration tests | In Progress |

## Next Steps

1. **Complete Phase 6** - Full integration test with proper boundary conditions
2. **Visualization Export** - Generate PNG images from plot groups
3. **LSP Warnings** - Fix type hints in physics.py
4. **More Examples** - Add electrostatics, solid mechanics cases
5. **Error Handling** - Improve error messages and recovery


## Resources

| URI | Description |
|-----|-------------|
| `comsol://session/info` | Session information |
| `comsol://model/{name}/tree` | Model tree structure |
| `comsol://model/{name}/parameters` | Model parameters |
| `comsol://model/{name}/physics` | Physics interfaces |

## License

MIT
