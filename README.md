# apparatus-technical-route

一个实验装置与技术路线图的 Agent Skill：从真实案例材料建立**部件—接口—流向—步骤—阶段**模型，生成可编辑的分层 SVG，独立回读校验，并输出真实 PNG/PDF、来源和修改记录。

公开仓库：<https://github.com/shufushiwuzuide/apparatus-technical-route-skill>

## 范围

面向实验装置、物料流、工艺流程和技术路线，不判断实验本身的科学合理性，也不从缺失信息
补造安全条件、装置连接、时序或数值。任务中同时包含生物机制来源时（如 figure03），按实际
来源保留名词与相互作用，不因题型标签把生物机制硬套成设备图：生物实体用
protein/gene/receptor/complex/small_molecule 等类别并配基因椭圆、复合物六边形、小分子
圆形等形状，区室（extracellular/membrane/cytoplasm/nucleus）用 `groups[].kind:
compartment/membrane` 渲染为整幅宽度的横向区室带，通路按 rank 从左到右流动、反馈边跨带。

技术路线的阶段除成员归属外，还填 `goal`/`method`/`inputs`/`outputs`（阶段目标、方法手段、
输入、输出），渲染为图下方的阶段元信息表；装置复杂区域用顶层 `insets[]` 表示局部放大。

任务要求**数据图表**时，用顶层 `chart_type`（bar/line/scatter）+ `data_encoding[]`
（每系列 `series`/`points`/`x_labels`/`evidence`）走图表渲染路径：点值逐字来自材料、
绝不变造，只画给定数据、不做拟合或统计；一次产出可编辑 SVG、PNG（300 dpi）和矢量 PDF。
生成路径还追加 `--pptx` 出可编辑 PPTX 镜像，并把完整 model 嵌入 `<metadata id="model-embed">`
使 SVG 自包含、可复跑。

核心约束：

- **每个元素可回查**：实体/关系/组带逐字引文与页码、段落、表格行或文件行号。
- **流向分开**：物料/样品（蓝）、能量（橙）、测量与控制信息（紫虚线）、废料（灰）。
- **接口成对留证**：未说明端口时不填；不能猜“典型入口/出口”。
- **步骤可回溯**：使用原文 `1, 2a, 2b`；并行支路不串接，失败回退用明确回流。
- **数值独立留证**：`value_label` 必须另有 `data_evidence.quote`，缺失不是零。
- **结构不等于外观**：回读器核对 from/to、箭头尖端几何位置、流颜色、虚线、组框
  成员和非成员、步骤、图例、文字适配，而不是仅检查 SVG 能否打开。
- **可编辑/可复跑**：`model.json` 是主来源；SVG 保留命名组、id 和 data 属性，
  结构化修改保留原文件与核验历史。

## 安装与运行

该仓库按 Agent Skill 组织，实际评审时安装到 `/skills/weekly-skill`。**单入口 `run.py`**
一次跑完整条链，Agent 不必逐个调用脚本：

```bash
export SKILL=/skills/weekly-skill
python "$SKILL/run.py" --case /input/case.json --out /app/output        # 保底脚手架
# ...在 /app/work/model.json 里填写模型后...
python "$SKILL/run.py" --case /input/case.json --out /app/output \
  --model /app/work/model.json --reviewed                              # 校验+渲染导出+回读+结果
```

`run.py` 内部按序调用 `model_check.py` → `make_schematic.py --export --pptx` →
`verify_svg.py` → 写满 `result.json` → `check_result.py`。各脚本也可单独调用：

完整流程见 [SKILL.md](SKILL.md)。无安装包依赖的解析、校验、SVG 生成和回读仅使用
Python 3 标准库。优先使用实际存在的 CairoSVG/浏览器；无这些后端时，matplotlib
处理彩色及双端箭头、虚线、CJK 文本和 TrueType 矢量字体；PIL 是最后的 PNG 后端。
可选依赖以实际前端报告为准：

```bash
python3 -m pip install cairosvg pypdf matplotlib pillow
python3 -m pip install pypdfium2  # 仅在确需该 PDF 渲染后端时安装
```

## 文件结构

| 路径 | 用途 |
|---|---|
| `SKILL.md` | 执行入口、来源红线和运行时工单流程 |
| `symbols/symbols.json` | 流颜色、端标、线型和图例的共享定义 |
| `references/model-schema.md` | 实体、接口、数值、步骤和组字段 |
| `references/symbol-conventions.md` | 视觉语义及流/图例审计 |
| `references/scenario-playbooks.md` | 装置、流程、技术路线、chart 和编辑边界 |
| `references/output-schema.md` | `case_id`、来源、状态、不确定性和契约字段 |
| `run.py` | 单入口：脚手架 → 校验 → 渲染导出 → 回读 → result.json → 契约复核 |
| `scripts/parse_sources.py` | 原始文本/PDF 的 sha256 与页/行级材料索引 |
| `scripts/init_result.py`, `check_result.py` | `output_contract` 对应结构化工单及校验 |
| `scripts/model_check.py`, `schematic_lib.py` | 画前语义/结构约束 |
| `scripts/make_schematic.py` | 分层 SVG、编号、泳道、组框、流图例、回边绕行 |
| `scripts/verify_svg.py` | 独立 SVG 回读及几何/语义/图例检查 |
| `scripts/edit_svg.py` | 保真结构化编辑、来源和未触及元素签名 |
| `scripts/export_svg.py` | 真实后端导出、字体/DPI/PDF 检查 |
| `examples/` | 四个人工合成接口夹具（装置回路、技术路线、生物通路、数据图表），不是官方案例或科学协议 |

## 最小调用与失败测试

```bash
python scripts/smoke_test.py --work /tmp/apparatus-route-smoke
```

该测试自动查找 `examples/*/model.json`，执行 model check → 生成 → 回读 → 删除/篡改反例
检查 → PNG/PDF 导出。开发期另外验证：

- 主序列倒序：`step_order_inversion`；
- 重复/不合法步骤、缺接口对：`duplicate_step_number`、`incomplete_port_pair`；
- `80 °C` 等值无独立来源：`value_label_no_evidence`；
- 红色物料路径代替定义中的蓝色：`stream_semantics`；
- 标题专用修改：其他元素签名保持不变。

当前四个示例各自上述主链路均为通过。它们只说明实现约束和回归行为，**不是官方固定
案例的结果、白板增益或科学合理性评分**。没有可访问的正式案例输入时，不虚构运行成功。
输出核验提供一致性证据；对材料的科学判断由 Agent 在证据范围内完成。

## 输入与交付

模型至少含 `entities` 和 `relations`（数据图表则含 `chart_type`+`data_encoding`），每个关键
关系/数据系列有支持语义的来源。目标输出通常包括：

- `model.json`：可复跑主源和数据映射；
- `figure.svg`：真实、分层的矢量可编辑稿（内嵌 `<metadata id="model-embed">`）；
- `figure_300dpi.png`（任务另有 DPI 时采用其要求）；
- `figure.pdf`：真实导出件和字体检查结果；
- `figure.pptx`：可编辑 PPTX 镜像（python-pptx 可用时）；
- `verify.json`、`render.json`、来源索引；
- `result.json`：`case_id`、原始 output contract 字段、状态、来源、不确定性、修改与路径。

运行时读取实际 `/input/case.json` 与任务书，`output_contract` 有额外字段时均镜像保留，
不能只交付以上默认集合。图件后端失败时保留 SVG 与其他有效产物，status 诚实标注 partial。

## 限制与维护

- 自动布局用于设备/流程关系示意，不是尺寸图、安全设计或三维 CAD 重建；
- 未提供的接口、空间比例、工艺参数、阈值和数据不会自动补齐；
- 从技术名称推断“必然包括泵/阀门”会被视为未证实内容；先输入缺失和人工确认；
- 复杂统计图需以实际源数据创建可复查绘图代码，不能将流程 SVG 渲染器当作数值图表工具；
- 修改流类型/符号修改 `symbols/symbols.json` 后，要检查生成、编辑、图例、回读和
  matplotlib/PIL 导出的语义一致性，并对 PNG 目检；
- 维护时先跑四个夹具，再添加最小失败用例测试新增错误，保留变更原因和核验结论。
