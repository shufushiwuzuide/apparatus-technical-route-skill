---
name: apparatus-technical-route
description: Generate or source-preservingly edit experimental apparatus diagrams, numbered process workflows and staged technical-route diagrams from actual case materials, with source-bound components, port pairs, material/energy/information flows, recycle/waste paths, steps and milestones. Builds a queryable model, renders editable SVG, verifies arrow geometry and stream semantics, exports real PNG/PDF, and reports sources, uncertainty and changes. Use when asked to draw an experimental setup, apparatus assembly, material flow, operating sequence, research roadmap or technical route.
---

# 实验装置与技术路线图：建模 → 渲染 → 回读 → 导出

目标：把实际材料转成可复核的装置图、工艺流程图或技术路线图。部件、接口、
连接方向、步骤编号、分流/合流、回流、废料出口和阶段依赖均须有来源；同时交付可
编辑 `model.json`、分层 `figure.svg`、真实 PNG/PDF 与核验记录。脚本约束图面一致性，
**不能替代对材料语义和任务约束的判断**。

评审平台将本 Skill 安装在 `/skills/weekly-skill`。以该安装的脚本和资源为准，
不依赖本机路径。每次运行读取实际 `/input/case.json`、`/input/task.md` 和附件，
在 `/app/work` 工作，最终结果写入 `/app/output`。若实际任务给出其他输入/输出
路径，任务原文优先。不得按文件名或错误的领域标签补造内容。

```bash
export SKILL=/skills/weekly-skill
export PYTHONUTF8=1
export MPLCONFIGDIR=/app/work/.mpl     # 本地使用时任选可写目录
```

## 不可违反的来源规则

1. **先读材料，后建模**。每条关系都要能定位到原文：`evidence.locator` + `source` 是
   最低要求，能给出原文逐字 `quote` 更好；三者至少填其一（`model_check` 对全缺才警告，
   不再因没有逐字引文而拒绝渲染）。不确定的接口、流向、顺序或终止条件列入
   `uncertainties`，不自动补齐。正确性由评审对照材料判断，不要为了凑引文漏画已证实的连接。
2. **方向编码语句语义，而不是画面朝向**。`from` 是来源/上游，`to` 是目标/下游。
   渲染后再检查箭头尖端确实落在语义目标一侧。
3. **物料、能量和信息分开**。默认蓝色实线=物料/样品，橙色实线=能量/公用工程，
   紫色虚线=测量/控制信息。所有使用的类型都从符号库生成图例，不能只改图例文字。
4. **接口不猜测**。仅在来源明确时成对填写 `from_port`/`to_port`；只知一端也留空
   两端并记录缺失，不能捏造另一端。`connects` 只表示已证实的物理连接，不暗示流向。
5. **步骤不自行编号**。保留材料编号 `1, 2a, 2b, ...`，同号并行分支用不同后缀。
   主序列 `precedes` 的步骤必须递增，重复返工用 `recycle` 并保留失败条件；材料给出的
   循环终止/结束条件用 `decision` 节点连到 `output`/结束实体表达，不自行补一个结束。
6. **数值缺源不显示**。运行条件或测量值放在 `value_label`，须另有
   `data_evidence`（quote/locator/source 至少其一）；不得把设备位号中的数字当成工作参数。
   缺失不是零。
7. **构型与操作的区分**。`component`/`stage` 只表达材料明确给出的部件/阶段；
   不把“瓶、装置、路线”等类别标签推断成实际连接关系。若题目含生物机制来源（如 figure03），
   仍按该来源的实体与相互作用表达，不强套实验装置类别：实体用生物 `kind`
   （protein/gene/receptor/complex/small_molecule/compartment/cell/family，配椭圆/六边形/圆形/
   跨膜矩形等形状），关系用 `activates`/`inhibits`/`binds`/`modifies`/`transports`/`indirect`，
   区室用 `groups[].kind: compartment/membrane`。
8. **宁可部分交付**。**不能凭引文通过就宣称科学正确**，也不能用格式通过掩盖
   材料缺失或源冲突。已完成的部分先保存，余下项写清限制和人工确认需求。

## 执行流程

三步：**脚手架 → 建模型 → 一次跑完**。所有命令都在本仓库，Agent 不必记脚本顺序，
也几乎不会漏跑导出或结果落盘。

### 1. 建立保底脚手架（一次）

先查看 `/input/case.json` 任务正文与 `output_contract`、读取 task.md；列出 `/input`
实际材料、读取 `environment/resources.yaml`（若有）。抽取任务要求的 `case_id`、图号/场景、
目标格式、尺寸/分辨率/色彩、指定源文件与修改对象。

```bash
mkdir -p /app/work /app/output
find /input -maxdepth 3 -type f -print
sed -n '1,260p' /input/task.md       # 路径以实际发现为准
python "$SKILL/run.py" --case /input/case.json --out /app/output
```

`run.py`（无 `--model`）立即写出：镜像全部 `output_contract` 字段的 `result.json` 骨架、
`materials.json` 材料清单、`review_checklist.json`。中途任何一步失败，也已有结构正确的
保底结果。读不到 `case_id` 就诚实用 `case_id: null`，不编造；`output_contract` 原始字段
逐字保留。

### 2. 建立可定位的材料清单

可读文本直接读取。真实 PDF 以实际文件运行 pdftotext，视觉关键布局用 pdftoppm、
OCR 或可用 PDF 工具；图片不得只按 alt 文本解释。

```bash
# MATERIAL 设为实际发现的材料目录，或逐个指定材料文件
MATERIAL=/input/materials
python "$SKILL/scripts/parse_sources.py" \
  --input "$MATERIAL" --out /app/work/sources/inventory.json
```

解析器只建立 sha256、页码/行号与提取结果清单；Agent 仍须阅读正文、方法段、装置说明、
图题和标注，建立“实体—接口—连接/流向—步骤—条件—阶段”的提取表。**提取完整性优先**：
装置清单里的每个部件（名称、数量、位号、角色）都要有实体，同型多台保留各自 id；
每条有源依据的连接（物料/能量/信息/控制/机械）都成边并标方向；**无任何连接的部件也要
保留为 `standalone`，不能因没有连线就删掉**；回流/废料要落在材料明确给出的专用出口，
不因“看着通”就补一条。任何图中的数值均回到原始数据/文本，不从别人的图反推精确值。
任务要求**数据图表**时，用顶层 `chart_type`（bar/line/scatter）与 `data_encoding`
（每系列 `points`/`x_labels`/`evidence`）填进模型，逐字保留精度并绑定来源；本 Skill 只画
给定数据，不做拟合或统计。

详细边界见 [references/scenario-playbooks.md](references/scenario-playbooks.md) 与
[references/model-schema.md](references/model-schema.md)。

### 3. 复制大纲模板并就地填写，运行画前校验

```bash
cp "$SKILL/assets/outline-template.json" /app/work/model.json
```

先把空白骨架复制为 `/app/work/model.json`，再逐项就地填实：每个实体 `id`/`label`/`type`/
`kind`(component/utility/process/input/output/waste/sensor/controller/decision/milestone/
sample/other)/`step`/`lane`/`evidence`；每条关系 `from`/`to`/`type`/`direction`/`label`/
`direct`/`from_port`/`to_port`/`value_label`/`evidence`(+`data_evidence` 当有数值时)；每个组
`label`/`kind`(zone/stage/apparatus/subunit)/`members`/`evidence`，技术路线的**阶段**还要填
`goal`/`method`/`inputs`/`outputs`（阶段目标、方法手段、输入、输出，缺来源留空不补造）；装置复杂
区域用顶层 `insets[]` 填 `id`/`label`/`focus`(要放大的实体)/`evidence` 表示**局部放大**。
材料给出的**部件数值**（流量/温度/体积/浓度等）用顶层 `parameters[]` 填
`{id,label,value,unit,attach_to,evidence}`，渲染到对应部件框内，数值+单位逐字来自材料
（quote 须含该数值，缺源不显示）。任务要求**数据图表**时再填 `chart_type`(bar/line/scatter) 与
`data_encoding[]`（每系列 `series`/`points`/`x_labels`/`evidence`，点值逐字来自材料，
`x_axis_label`/`y_axis_label` 可选；有误差/显著性/样本量时填可选 `error`/`significance`/`n`）；
不要从零手写，直接在骨架里改，能显著减少漏填字段。详见
[references/model-schema.md](references/model-schema.md) 与
[references/symbol-conventions.md](references/symbol-conventions.md)。最小装置片段：

```json
{
  "title": "Source-bound apparatus synopsis",
  "entities": [
    {"id":"T1","label":"Feed tank T-1","type":"feed vessel","kind":"component",
     "evidence":{"quote":"Feed tank T-1...","locator":"methods p.2","source":"case methods"}},
    {"id":"P1","label":"Pump P-1","type":"pump","kind":"component",
     "evidence":{"quote":"...pump P-1...","locator":"methods p.2","source":"case methods"}}
  ],
  "relations": [
    {"id":"f1","from":"T1","to":"P1","type":"material_flow","direction":"A_to_B",
     "from_port":"outlet","to_port":"suction",
     "evidence":{"quote":"...outlet...pump P-1 suction...","locator":"methods p.2","source":"case methods"}}
  ]
}
```

上述是**接口示意，不是正式案例结果**。对技术路线使用实体 `step`、节点 `kind: process/
decision/milestone` 和 `groups[].kind: stage`。布局上可用数值 `lane` 区分设备/仪表，
但 `lane` 不是证据，不能改变关系含义。

```bash
python "$SKILL/scripts/model_check.py" /app/work/model.json --out /app/work/model-check.json
```

（`run.py` 第 3 步会自动再跑一次校验；这里先自查更省预算。）无 error 才进入渲染。
`dangling_endpoint`、`incomplete_port_pair`、`step_order_inversion`、
`duplicate_step_number` 是 error，必须解决；缺来源证据（`*_no_evidence`）只是 warning，
补 `quote` 或 `locator`（能定位到材料；`source` 是补充）即可，不阻塞渲染。正确性由评审
对照材料判断，不是逐字引文匹配。
未知流向设 `direction: "unknown"` 且线型虚线+`?`；不能合理猜测。
冲突原文并列记录，不合成为一条边。需要拆分或合并的多个真实部件保留各自 id，
不因为同名“反应器/样本”误合并。

### 4. 一次跑完：校验 → 渲染导出 → 回读 → 结果落盘

```bash
python "$SKILL/run.py" --case /input/case.json --out /app/output \
  --model /app/work/model.json --reviewed
```

`run.py`（带 `--model`）在**一次调用**里完成整条链，Agent 不必再分别执行多个脚本：

1. `model_check.py` 画前校验——结构性 error（悬空端点、接口不配对、步骤倒序/断号、
   非法方向、chart 点值非数值）阻塞，缺来源证据只是 warning；
2. `make_schematic.py --export --pptx` 一次产出分层可编辑 `figure.svg` + PNG（300 dpi）
   + 矢量 PDF（+ 可编辑 PPTX）；模型含 `chart_type`+`data_encoding` 时同一条命令走图表
   路径。节点、边、组、图例为独立 `<g>` 层，携带 `data-entity-id`/`data-relation-id`/
   `data-from`/`data-to`/`data-from_port`/`data-to_port`/`data-step`/流向颜色与来源属性，
   完整 model 嵌入 `<metadata id="model-embed">`（SVG 自包含、可复跑）；
3. `verify_svg.py` 重新解析磁盘 SVG 做**非阻塞审计**，写到 `/app/output/verify.json`
   （实体/关系覆盖、from/to 与端标、箭头尖端几何方向、实线/虚线、流颜色、图例、
   组框成员/非成员、步骤、接口与值字段、文字适配与重叠、嵌入模型与源模型一致性）；
4. 自动写满 `result.json`：`case_id` + 全部 `output_contract` 字段 + 真实产物路径 +
   诚实 status + sources + uncertainty + change_records，并生成 `entity-relation-table.md`；
5. `check_result.py` 独立复核契约字段与产物路径。

改模型后**重跑同一条命令**即可，不要手动改动 SVG/PNG 或 result 造成失同步。几何/导出
发现写在 verify.json，属审计提示，不代表科学判断——最终正确性由评审对照材料决定。

**实际目检（关键，不要跳过）**：`--reviewed` 表示你已打开 PNG 逐项核对——部件名称与数量、
连接方向、步骤编号、图例颜色线型、有无断头/反向/溢出、数据值与刻度、废料出口与回流。
核对通过才加 `--reviewed`；发现问题就改 model 再重跑。warn 必须有解释或修复。

## 三类不确定性（材料缺失 / 无法判断 / 运行失败分别说明）

`result.json` 的 `uncertainty` 每条必须带 `category`，按题面三类**分别**说明，不得混为
一条笼统的「不确定」；`run.py` 已按此自动组装：

| category | 适用 |
|-|-|
| `material_missing` | 输入 case/材料不可读或缺失、无 case_id（`run.py scaffold` 自动填） |
| `cannot_judge` | model_check/verify 的 warn：方向未知、证据缺失、文字重叠、图例/数据不能完全核对、未目检 |
| `run_failed` | model_check 结构性 error 阻塞、SVG/PNG/PDF 未产出、verify 回读失败、导出失败 |

建 `model.json` 时把材料缺失、接口留空、方向未知等标入 `uncertainties`（每项可带 `category`，
缺省按 `cannot_judge`）；`run.py` 渲染时把 `model.json` 的 `uncertainties` **原样并入**
`result.json` 的 `uncertainty`，不丢弃 Agent 已标注的内容。

`completed` 仅在任务要求的实体、关系、图例、源文件和目标导出件均产出、必要核验通过且
目检后使用；部分产物注明缺失和人工确认事项，不因保守声明把失败写成「已完成」。

导出后端说明：PNG/PDF 按 cairosvg → 可用浏览器 → matplotlib → PIL 次序真实尝试并记录
实际 backend 与降级；`cairosvg` 可选装 `python3 -m pip install cairosvg`。不要用文件名
推断导出成功，也不要把截图当作源文件。PDF 确认字体不丢中文、矢量未被整页栅格化。

## 已有图修改：先保存源，再最小修改

```bash
python "$SKILL/scripts/model_check.py" /app/work/model.json --out /app/work/before-model.json
python "$SKILL/scripts/verify_svg.py" /app/work/model.json /app/work/figure_before.svg \
  --out /app/work/before-verify.json
```

| 请求 | 主修改手段 | 必要记录 |
|---|---|---|
| 新增/删除部件、连接、步骤、分流或阶段 | 修改模型后重新生成；已有 artefact 不覆盖 | change_log：源、理由、前后 id、旧图路径 |
| 改标签文字、颜色、标题 | `edit_svg.py`，变更指定 SVG 元素，并同步模型中对应展示字段 | change_log + edit report + 未变元素签名 |
| 改关系类型 | 回到来源更新模型；必要时更新同场景图例；不能只改外观 | 语义来源 + 重渲染与回读报告 |
| 改箭头方向 | 只有当源修正了语义时才改模型方向并重画 | 明显记录方向变化、原因、核验 |
| 已有来源可编辑模型 | 保留原文件，在副本修改，再复跑 | 输入文件 hash、修改版本、前后报告 |

最小修改示例：

```json
{"edits":[{"op":"set_title","value":"Revised apparatus overview",
            "reason":"user requested a title-only change",
            "source":"user request"}]}
```

```bash
python "$SKILL/scripts/edit_svg.py" /app/work/figure_before.svg /app/work/edits.json \
  -o /app/output/figure_edited.svg --out /app/output/edit-report.json
python "$SKILL/scripts/verify_svg.py" /app/work/model.json /app/output/figure_edited.svg \
  --out /app/output/verify_edited.json
```

编辑操作逐项执行，失败项标 `refused` 且 exit 3。保留 `data-*` 证据、id、关系和未涉及
元素签名；结构编辑不能只改 path 以造成外观合理但模型错误。数值或图例映射受保护的，
先修改源模型和证据再重渲染。

## 最小示例与回归测试

四个**明确标注为 synthetic interface fixtures** 的示例位于 `examples/`：一个装置
回流与控制回路、一个阶段化技术路线、一个生物信号通路（figure03 生物来源：区室带 +
基因椭圆/复合物六边形/小分子圆形等形状）、一个数据图表（synthetic-chart：bar/line/scatter
与 `data_encoding` 的接口夹具）。它们不是平台官方案例或科学方案，不能作为真实条件
引用。生成图前运行：

```bash
python "$SKILL/scripts/smoke_test.py"
```

测试包含 model check、SVG 回读、目标反例拒绝和 PNG/PDF 导出。常规新增语义/布局后
增加小 fixture，再检查实际 PNG，而不是只检查数据文件。所有平台正式输入以运行时为准，
不要把示例结果复制为案例答案。更多场景处理见
[references/scenario-playbooks.md](references/scenario-playbooks.md)。
