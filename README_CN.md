# COMSOL MCP Server

基于 MCP 协议的 COMSOL Multiphysics 仿真自动化服务器，支持 AI 代理（如 Claude）直接控制 COMSOL 进行多物理场仿真。

[English](README.md) | 中文

## ⭐ Star History

[![GitHub stars](https://img.shields.io/github/stars/wjc9011/COMSOL_Multiphysics_MCP?style=social)](https://github.com/wjc9011/COMSOL_Multiphysics_MCP/stargazers)

[![Star History Chart](https://starchart.cc/wjc9011/COMSOL_Multiphysics_MCP.svg)](https://starchart.cc/wjc9011/COMSOL_Multiphysics_MCP)

## 📄 相关论文与引用

介绍 COMSOL-MCP 的研究论文已发表于 *Neurocomputing*：

> Naiyin Zhang and Junchao Wang, “[COMSOL-MCP: An open-source model context protocol interface for AI-assisted multiphysics simulation](https://doi.org/10.1016/j.neucom.2026.134481),” *Neurocomputing*, vol. 703, article 134481, 2026.

出版商页面：[ScienceDirect](https://linkinghub.elsevier.com/retrieve/pii/S0925231226018795)

如果 COMSOL-MCP 对您的研究有帮助，请引用该论文：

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

### 引用指引

- 介绍 COMSOL-MCP 的方法、架构、功能或评估结果时，请引用上述论文。
- 使用或修改本软件时，建议同时引用论文和代码仓库。可使用 GitHub 的 **Cite this repository**（引用此仓库）菜单；引用信息由 [`CITATION.cff`](CITATION.cff) 提供。
- 为确保研究可复现，请注明所使用的具体发布版本或 commit，并在数据/代码可用性声明中附上仓库链接和访问日期。

## 🎯 项目目标

构建完整的 COMSOL MCP Server，使 AI 代理能够通过 MCP 协议执行多物理场仿真：

1. **模型管理** - 创建、加载、保存、版本控制
2. **几何建模** - 长方体、圆柱、球体、布尔运算
3. **物理场配置** - 传热、流体、静电、固体力学
4. **网格与求解** - 自动网格划分、稳态/瞬态研究
5. **结果可视化** - 表达式求值、导出图表
6. **知识库集成** - 内置物理指南 + PDF 语义搜索

## 📋 系统要求

| 组件 | 要求 |
|------|------|
| COMSOL Multiphysics | 5.x 或 6.x 版本 |
| Python | 3.10+（**不要使用 Microsoft Store 版本**） |
| Java 运行时 | MPh/COMSOL 需要 |

## 🚀 安装步骤

```bash
# 1. 克隆仓库
git clone https://github.com/wjc9011/COMSOL_Multiphysics_MCP.git
cd COMSOL_Multiphysics_MCP

# 2. 安装依赖
python -m pip install -e .

# 3. 测试服务器
python -m src.server
```

### 构建 PDF 知识库（可选）

```bash
# 安装额外依赖
pip install pymupdf chromadb sentence-transformers

# 构建知识库
python scripts/build_knowledge_base.py

# 检查状态
python scripts/build_knowledge_base.py --status
```

## ⚙️ 配置方法

### 方法一：Claude Desktop 配置

编辑 `%APPDATA%\Claude\claude_desktop_config.json`（Windows）或 `~/Library/Application Support/Claude/claude_desktop_config.json`（macOS）：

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

### 方法二：Claude Code 配置

在项目根目录创建 `.mcp.json`：

```json
{
  "mcpServers": {
    "comsol": {
      "command": "python",
      "args": ["-m", "src.server"],
      "cwd": "/path/to/COMSOL_Multiphysics_MCP",
      "env": {
        "JAVA_HOME": "/path/to/java"
      }
    }
  }
}
```

### 方法三：opencode 配置

在项目根目录创建 `opencode.json`：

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

## 📁 代码结构

工具模块即层级，一层一个命名空间。`src/tools/__init__.py` 里的 `LAYERS` 是唯一注册清单，它的顺序就是建模顺序。

```
comsol_mcp/
├── pyproject.toml                   # 打包与 pytest 配置
├── README.md / README_CN.md
│
├── src/
│   ├── server.py                    # 从 src.tools.LAYERS 构建服务器
│   ├── tools/
│   │   ├── __init__.py              # LAYERS：唯一注册清单
│   │   ├── _common.py               # 节点查找、选择集、属性写入助手
│   │   ├── _envelope.py             # ok()/fail() 响应信封
│   │   ├── _annotations.py          # READ / WRITE / DESTROY 三档注解
│   │   ├── session.py               # session_*   COMSOL 进程本身
│   │   ├── model.py                 # model_*     .mph 文档与组件
│   │   ├── global_defs.py           # global_*    全局定义（参数、函数）
│   │   ├── geometry.py              # geometry_*  组件 > 几何
│   │   ├── material.py              # material_*  组件 > 材料
│   │   ├── physics.py               # physics_*   组件 > 物理场
│   │   ├── physics_registry.py       # 特征维度/singleton 提示（读离线目录）
│   │   ├── physicsbuilder.py        # .mphphb 生成（自身无工具）
│   │   ├── electrochemistry_data.py # 实测接口数据（自身无工具）
│   │   ├── mesh.py                  # mesh_*      组件 > 网格
│   │   ├── study.py                 # study_*     研究：步骤、扫描、求解器
│   │   ├── result.py                # result_*    结果：求值、绘图、导出
│   │   ├── catalog.py               # catalog_*   离线参考数据
│   │   ├── audit.py                 # audit_*     全树自省
│   │   └── (knowledge/embedded.py)  # docs_*      内置文档
│   ├── resources/
│   │   └── model_resources.py       # MCP 资源
│   ├── knowledge/                   # 文档工具与 PDF 检索
│   ├── async_handler/solver.py      # 后台求解与进度跟踪
│   └── utils/versioning.py          # 模型版本路径
│
├── scripts/                         # 知识库构建、离线目录提取、文档改名、测试运行器
├── comsol_models/                   # 保存的模型，一模型一目录
└── tests/                           # 含 test_architecture.py 层级护栏
```

## 🛠️ 可用工具（108 个）

工具名格式为 `<层>_<对象>_<动作>`。第一段是 COMSOL 模型开发器里的分支，**不是主题**：传热、声学、PDE 形式、波动光学、电化学都是 `physics_type` 的取值，共用同一套工具，不再各占命名空间。

层按建模顺序排列。`result_` 之后是四个不属于模型树的层：`catalog_`（离线参考）、`audit_`（自省）、`docs_`（文档），以及 `physics_` 里的构建器工具。

### 会话 Session（4）

| 工具 | 说明 |
|------|------|
| `session_start` | 启动本地 COMSOL 客户端 |
| `session_connect` | 连接远程 COMSOL 服务器 |
| `session_disconnect` | 销毁客户端并清空所有模型 |
| `session_status` | 查询连接、版本与已载入模型 |

### 模型 Model（11）

| 工具 | 说明 |
|------|------|
| `model_load` | 载入 .mph 文件 |
| `model_create` | 新建空模型 |
| `model_create_component` | 建组件及其几何序列 |
| `model_save` | 按路径或格式保存 |
| `model_save_version` | 保存带时间戳的版本与 `_latest` |
| `model_list` | 列出会话中的模型 |
| `model_list_components` | 列出模型中的组件 |
| `model_set_current` | 切换默认模型 |
| `model_clone` | 克隆模型做风险试验 |
| `model_remove` | 从内存移除模型 |
| `model_inspect` | 列出模型树的每个分支 |

### 全局定义 Global Definitions（5）

| 工具 | 说明 |
|------|------|
| `global_parameter_get` | 读参数值及其描述 |
| `global_parameter_set` | 设参数值与描述 |
| `global_parameter_list` | 列出全部参数 |
| `global_function_create` | 建插值/解析/阶跃等函数 |
| `global_function_set` | 改函数属性或数据表 |

### 几何 Geometry（18）

| 工具 | 说明 |
|------|------|
| `geometry_list` | 列出几何序列 |
| `geometry_create` | 新建几何序列 |
| `geometry_add_feature` | 添加任意几何特征并设属性 |
| `geometry_add_feature` | 添加长方体 |
| `geometry_add_feature` | 添加圆柱 |
| `geometry_add_feature` | 添加球 |
| `geometry_add_feature` | 添加 2D 矩形 |
| `geometry_add_feature` | 添加 2D 圆 |
| `geometry_boolean_union` | 布尔并集 |
| `geometry_boolean_difference` | 布尔差集 |
| `geometry_import` | 导入 CAD 文件 |
| `geometry_build` | 构建几何序列 |
| `geometry_list_features` | 列出几何特征 |
| `geometry_selection_create_box` | 按坐标建命名 Box 选择 |
| `geometry_selection_create_sides` | 建左/右/上/下四条边选择 |
| `geometry_feature_delete` | 删除特征并重建 |
| `geometry_set_feature_selection` | 设置特征的实体选择 |
| `geometry_boundary_info` | 包围盒、逐边界长度、相邻域 |

### 材料 Materials（4）

| 工具 | 说明 |
|------|------|
| `material_create` | 建带属性组的材料 |
| `material_set` | 设标签、选择或属性组 |
| `material_assign` | 建材料并填入内置物性值 |
| `material_delete` | 删除材料 |

### 物理场 Physics（19）

一个工具加任意接口，一个工具建任意边界条件，特征工具支持任意嵌套深度。主题只是形参值。

| 工具 | 说明 |
|------|------|
| `physics_list` | 列出接口与耦合 |
| `physics_add` | 按类型添加任意接口，含电池与光学接口 |
| `physics_remove` | 删除接口 |
| `physics_list_features` | 列出特征、选择集与启用状态 |
| `physics_feature_info` | 读任意深度的单个特征 |
| `physics_feature_create` | 建特征，可选嵌套 |
| `physics_feature_set` | 设特征属性并回读 |
| `physics_feature_properties` | 列出 COMSOL 接受的属性名 |
| `physics_feature_toggle` | 启用或禁用特征 |
| `physics_feature_delete` | 删除特征 |
| `physics_set_feature_selection` | 修改特征的选择集 |
| `physics_set_interface_selection` | 限定接口在哪些域求解 |
| `physics_interface_properties` | 读接口级属性组 |
| `physics_interface_set` | 写接口级属性组 |
| `physics_boundary_create` | 建边界或域条件 |
| `physics_coupling_add` | 添加多物理场耦合 |
| `physics_builder_generate` | 生成自定义接口（.mphphb） |
| `physics_builder_register` | 注册 .mphphb 为开发文件 |
| `physics_builder_status` | 查询物理场构建器注册状态 |

### 网格 Mesh（4）

| 工具 | 说明 |
|------|------|
| `mesh_list` | 列出网格序列 |
| `mesh_create_sequence` | 只建序列不构建 |
| `mesh_create` | 构建网格，缺序列时自动创建 |
| `mesh_info` | 特征、几何绑定与统计 |

### 研究 Study（12）

一个层，因为研究、参数化扫描、求解与求解器配置在模型开发器里就是同一个分支。

| 工具 | 说明 |
|------|------|
| `study_list` | 列出研究与步骤 |
| `study_create` | 建研究及其求解步骤 |
| `study_sweep_setup` | 给研究加参数化扫描 |
| `study_solve` | 求解，阻塞或后台 |
| `study_solve` | 启动后台求解 |
| `study_progress` | 查询后台求解状态 |
| `study_cancel` | 请求取消 |
| `study_wait` | 等待后台求解结束 |
| `study_solver_list` | 导出求解器配置树 |
| `study_solver_set` | 设求解器特征属性 |
| `study_solver_toggle` | 启用或禁用求解器特征 |
| `study_solutions` | 列出求解器配置 |

### 结果 Results（13）

| 工具 | 说明 |
|------|------|
| `result_evaluate` | 在数据集上求表达式 |
| `result_evaluate` | 求全局表达式为标量 |
| `result_inner_values` | 内层解取值（时间步） |
| `result_outer_values` | 外层解取值（扫描工况） |
| `result_interpolate` | 在任意坐标处求值 |
| `result_numerical_evaluate` | 求派生值节点 |
| `result_node_create` | 建派生值/数据集/导出/表格节点 |
| `result_node_set` | 设结果节点属性 |
| `result_node_delete` | 删除结果节点 |
| `result_export` | 运行导出节点（数据或图片） |
| `result_list` | 列出导出节点 |
| `result_list` | 列出绘图节点 |
| `result_list` | 列出数据集 |

### 离线目录 Catalog（7）

不需要 COMSOL 会话。创建任何东西之前先查这里：它回答本机装了什么类型、接受哪些属性、默认值是什么——覆盖全部 291 个接口，不只是电化学那批。

| 工具 | 说明 |
|------|------|
| `catalog_info` | 覆盖范围、数据来源与各层含义 |
| `catalog_search` | 搜索接口与多物理场耦合 |
| `catalog_features` | 某接口的特征及其属性 schema |
| `catalog_properties` | 某层某特征类型的属性 schema |
| `catalog_variables` | 搜索约 19000 个物理场变量 |
| `catalog_discretization` | 某接口的默认单元阶次 |
| `catalog_layer` | 某建模层的合法类型名 |

### 审计 Audit（3）

| 工具 | 说明 |
|------|------|
| `audit_model` | 遍历全树，写出 JSON 与 Markdown 报告 |
| `audit_diff` | 结构化比较两份审计 JSON |
| `audit_export_java` | 导出为 Java API 源码 |

### 文档 Documentation（8）

| 工具 | 说明 |
|------|------|
| `docs_get` | 取一个内置文档主题 |
| `docs_list` | 列出内置主题 |
| `docs_guide` | 某个物理场主题的快查 |
| `docs_troubleshoot` | 常见故障排查 |
| `docs_best_practices` | 某个方向的最佳实践 |
| `docs_pdf_search` | 在 COMSOL 手册中语义检索 |
| `docs_pdf_status` | 检索索引状态与覆盖的文档模块 |


## 📚 使用示例

### 示例 1：芯片热分析（TSV）

3D 热分析：含硅通孔（TSV）的硅芯片。

**几何**: 60×60×5 µm 芯片，5 µm 直径 TSV 孔，10×10 µm 热源

```python
# 主要步骤：
# 1. 创建芯片块和 TSV 圆柱
# 2. 布尔差集（从芯片减去 TSV）
# 3. 添加硅材料（k=130 W/m·K）
# 4. 添加传热物理场
# 5. 设置顶部热通量，底部固定温度
# 6. 求解并评估温度分布
```

**工具序列**（`docs_get("workflow")` 里有完整走法）:
```
session_start(cores=4)
model_create("chip_tsv")
model_create_component(space_dimension=3)
global_parameter_set("k_si", "130[W/(m*K)]")
geometry_add_feature(feature_type="Block", ...)              # 芯片本体
geometry_add_feature(feature_type="Cylinder", ...)           # TSV
geometry_boolean_difference("blk1", ["cyl1"])
material_assign("Silicon")
physics_add(physics_type="HeatTransfer")
physics_boundary_create("ht", [
    {"type": "HeatFlux",    "boundaries": [<顶面>],  "properties": {"q0": "1e6[W/m^2]"}},
    {"type": "Temperature", "boundaries": [<底面>], "properties": {"T0": "293.15[K]"}},
])
mesh_create()
study_create("Stationary")
study_solve()
result_evaluate("max(T)", scalar=True)
```

### 示例 2：微混合器流体仿真

微流控通道中的 3D 层流仿真。

**几何**: 600×100×50 µm 矩形通道

```python
# 主要步骤：
# 1. 创建矩形通道块
# 2. 添加水材料（ρ=1000 kg/m³，μ=0.001 Pa·s）
# 3. 添加层流物理场
# 4. 设置入口速度（1 mm/s），出口压力
# 5. 添加稀物质传递用于混合分析
# 6. 求解并评估速度分布
```

**工具序列**:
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

## 📝 关键技术说明

### mph 库 API 模式

```python
# 通过属性访问 Java 模型（不是可调用对象）
jm = model.java  # 不是 model.java()

# 创建组件：两参数形式，空间维度由几何序列决定
comp = jm.component().create('comp1', True)
geom = comp.geom().create('geom1', 3)  # 3 = 3D

# 创建 3D 几何
geom = comp.geom().create('geom1', 3)

# 创建物理场
physics = comp.physics().create('ht', 'HeatTransfer', 'geom1')

# 创建边界条件
bc = physics.create('bc1', 'HeatFlux')
bc.selection().set([1, 2, 3])
bc.set('q0', '1e6[W/m^2]')
```

### 边界条件属性名

| 物理场 | 条件类型 | 属性名 |
|--------|----------|--------|
| 传热 | HeatFlux | `q0` |
| 传热 | Temperature | `T0` |
| 传热 | ConvectiveHeatFlux | `h`，`Text` |
| 层流 | InletBoundary | `U0` |
| 层流 | OutletBoundary | `p0` |
| 固体力学 | Fixed | 无额外属性 |
| 固体力学 | BoundaryLoad | `Fx`，`Fy`，`Fz` |
| 压力声学 | SoundHard | 无额外属性 |
| 压力声学 | SoundSoft | 无额外属性 |
| 压力声学 | Pressure | `p0` |
| 压力声学 | Impedance | `Zn` |
| 压力声学 | NormalAcceleration | `nacc` |
| 压力声学 | NormalVelocity | `nvel` |
| 压力声学 | PlaneWaveRadiation | 无额外属性 |
| 压力声学 | SphericalWaveRadiation | 无额外属性 |
| PDE | DirichletBoundary | `r` |
| PDE | FluxBoundary | `g`，`q` |
| PDE | ZeroFluxBoundary | 无额外属性 |
| PDE | WeakContribution | `weak` |
| PDE | PeriodicCondition | 无额外属性 |

### 离线嵌入模型

PDF 搜索支持离线操作，使用本地 HuggingFace 缓存：

```bash
# 国内用户设置镜像
export HF_ENDPOINT=https://hf-mirror.com
```

## 🔧 开发状态

| 阶段 | 描述 | 状态 |
|------|------|------|
| 1 | 基础框架 + 会话 + 模型管理 | ✅ 完成 |
| 2 | 参数 + 求解 + 结果 | ✅ 完成 |
| 3 | 几何 + 物理场 + 网格 | ✅ 完成 |
| 4 | 内置知识库 + 工具文档 | ✅ 完成 |
| 5 | PDF 向量检索 | ✅ 完成 |
| 6 | 集成测试 | 🔄 进行中 |

## 📊 MCP 资源

| URI | 说明 |
|-----|------|
| `comsol://session/info` | 会话信息 |
| `comsol://model/{name}/tree` | 模型树结构 |
| `comsol://model/{name}/parameters` | 模型参数 |
| `comsol://model/{name}/physics` | 物理场接口 |

## 📄 许可证

MIT
