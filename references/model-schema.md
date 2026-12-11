# Figure model schema (`model.json`)

模型是可复跑图稿的主来源。每个实体、关系和组均需有支持该语义的 `evidence`；
布局参数和美学推断不得伪装成实验事实。数值工作条件独立使用 `data_evidence`。
下列示例仅说明接口，不能预填正式案例。

## 顶层

| field | type | required | meaning |
|---|---|---|---|
| `title` | string | recommended | 任务给定的准确标题/研究对象 |
| `figure_label` | string | optional | 材料本身提供的图号，如 `Figure 3` |
| `entities` | array | yes | 非空部件、样本、步骤、决策、里程碑等 |
| `relations` | array | yes | 非空连接、流向、依赖、控制等 |
| `groups` | array | optional | 有来源的装置区、功能单元或技术阶段 |
| `canvas_width` | number | optional | 最小画布宽；内容需要时自动扩展 |
| `physical_width_mm` | number | optional | 显式物理输出宽度，不改变科学内容 |
| `legend_extra` | array | optional | `[{key, meaning}]`，仅记录确实需要补充的文字型说明 |
| `chart_type` | string | optional | `bar` / `line` / `scatter`；填了就走数据图表渲染路径 |
| `data_encoding` | array | optional | 图表系列 `[{series, points, x_labels, error?, n?, significance?, evidence}]`，点值必须来自材料 |
| `parameters` | array | optional | 部件数值 `[{id, label, value, unit, attach_to, evidence}]`，数值+单位逐字来自材料并绑定到实体 |
| `x_axis_label`, `y_axis_label` | string | optional | 坐标轴标签，来自材料 |

当 `chart_type` 与 `data_encoding` 同时存在时，渲染器按**数据图表**处理：每个数值逐字保留精度并
出现在所属系列的 `evidence.quote` 中，绝不按领域常识补数；本 Skill 只画给定数据，不做拟合或统计
（题面明确排除数据分析与数值拟合）。`error`（每点一个数值，画误差棒）、`n`（正整数样本量，进图例）、
`significance`（每点一个显著性标签）为可选统计标注，均须来自材料。图表同样输出可编辑 SVG
（`<text>` 可改）、PNG（300 dpi）和矢量 PDF，并把完整 model 嵌入 `<metadata id="model-embed">`。

`parameters` 把材料给出的运行条件/测量值（流量、温度、体积、浓度等）画到对应部件框内：
`attach_to` 指向已有实体 id，`value`+`unit` 逐字来自材料（quote 里须包含该数值，缺源不显示），
`label` 为可选量名。这是题面「数据编码」与「标注数值与来源一致」的直接落点。

## 实体

| field | type | default | meaning |
|---|---|---|---|
| `id` | ASCII string | required | 模型内唯一；不要用自动生成 ID 替代部件位号 |
| `label` | string | `id` | 图面名称，保留材料的单位/位号；多个同名实体用源 ID 区分 |
| `type` | string | `""` | 人类可读的部件类别或步骤类型，如 `pump` |
| `kind` | enum | `other` | 装置类 `component`, `utility`, `process`, `input`, `output`, `waste`, `sensor`, `controller`, `decision`, `milestone`, `sample`；生物类 `protein`, `gene`, `receptor`, `complex`, `small_molecule`, `compartment`, `cell`, `family`；`other` |

figure03 使用生物来源时，实体用生物 `kind` 并配对应形状（gene=椭圆、complex=六边形、
small_molecule=圆形、receptor=跨膜矩形、family=虚线框），关系用 `activates`/`inhibits`/
`binds`/`modifies`/`transports`/`indirect`；不要硬套装置类别。区室用 `groups[].kind:
compartment/membrane`。
| `step` | string | `""` | 原文步骤 `1`、`2a`、`2b`；不合法格式/重复编号会报错 |
| `lane` | number | `0` | 仅布局用，例如设备=0、仪表/控制=1；不承载实验语义 |
| `evidence` | object | required | `quote`, `locator`, `source`，可加 `doi` |

`evidence.quote` 是逐字材料片段，不是 Agent 的总结、翻译或合理陈述；`locator` 使用
页码、方法段、表格行、源文件行号等可复查定位；`source` 包括材料名/版本/sha256 前缀。
三者至少填其一即可通过校验（缺全部只警告）；能逐字给出 quote 时优先给 quote，
找不到逐字片段时用 locator+source 定位，正确性由评审对照材料判断。
若要求全部关键组件都来自实际设备清单，逐项核对数量和位号，不能只画“类型示例”。

## 关系

| field | type | default | meaning |
|---|---|---|---|
| `id` | ASCII string | required | 必填且全局唯一，用于 SVG 与修改记录 |
| `from`, `to` | string | required | 源实体/组、目标实体/组；不能悬空或自环 |
| `type` | enum | required | 见 `symbols/symbols.json` 与本文件下方 |
| `direction` | enum | `A_to_B` | `A_to_B`, `B_to_A`, `both`, `unknown`；以语义指向为准 |
| `label` | string | `""` | 关系名称/条件，如 `pass`, `recovered solvent` |
| `direct` | boolean | `true` | 如为 `false` 用虚线表示间接/推断，不能冒充实测直接连接 |
| `from_port`, `to_port` | string | omitted | 只有材料明确两端接口时成对提供 |
| `value_label` | string | `""` | 如 `80 °C` 或 `2.5 L/min`；照抄源数据与单位 |
| `evidence` | object | required | 支持连接/流向/顺序/控制的原文 |
| `data_evidence` | object | conditional | `value_label` 非空时必需，独立给出数值引文及定位 |

### 关系类型选择

| type | meaning | default visual |
|---|---|---|
| `material_flow` | 物料、样品或产品从来源到目标 | 蓝色实线箭头 |
| `energy_flow` | 热、蒸汽、电或其他公用工程流的已知方向 | 橙色实线箭头 |
| `information_flow` | 明确的测量/数据信号传输 | 紫色虚线箭头 |
| `measures` | 过程变量被传感器读取，沿实际信息读取方向编码 | 紫色虚线箭头 |
| `controls` | 控制器向受控设备发送控制信号 | 紫色虚线箭头 |
| `connects` | 已证实的物理连接；流向不明或不允诺流动 | 无箭头实线 |
| `recycle` | 有来源的回流、循环或失败返工 | 蓝色实线箭头/长回边 |
| `waste_flow` | 明确流到废料/废气/废液出口 | 灰色实线箭头 |
| `precedes` | 主流程先后或技术阶段时间顺序 | 深灰实线箭头 |
| `depends_on` | 技术路线中依赖/先决关系，不把同时并行误作依赖 | 深灰实线箭头 |
| `contains` | 部件归属到装置单元/系统 | 组框语义；优先 groups |
| `binds` | 无方向结合/装配，不是有向物流 | 无箭头实线 |
| `activates`, `inhibits`, `modifies`, `transports`, `indirect` | 一般科研关系图的保留类型 | 端标/线型按符号库 |

不用 `material_flow` 代替 `precedes`：前者表示具体物料方向，后者表示步骤关系。
不用 `recycle` 隐藏步骤倒序：返工应明确条件，主序列 `precedes` 的步骤必须递增。
不用 `connects` 猜测物料方向，也不从设备外形/文字标签推出未说明的接口。

## 步骤编号

- `step` 格式为自然数加可选小写字母，例如 `1`, `2a`, `2b`。
- 同一主编号可用后缀区分并行步骤；编号必须与原方法文字一一对应，不能自行重排。
- 每个 id 的步骤唯一。`step_order_inversion` 会在 `precedes` 从高到低时报错。
- branches/merges 应分成多条来自真实端点的关系，不把箭头连到空白画布。
- 决策节点的 pass/fail 条件写在来源支持的关系 `label`；若源没有阈值，不能补阈值。
- 终止产出用实际材料中的 milestone/output；没有终止条件时记为不确定，不创造“成功”。

## 组：装置结构或技术阶段

| field | type | required | meaning |
|---|---|---|---|
| `id`, `label` | string | yes | 真实区域/单元/阶段及名称 |
| `kind` | string | `group` | `zone`, `stage`, `apparatus`, `subunit`, `group`, `compartment`, `membrane` |

生物图的区室（extracellular/membrane/cytoplasm/nucleus）用 `compartment`/`membrane`：
渲染为整幅宽度的横向**区室带**，按模型内出现顺序自上而下排布；实体画在自己的区室带里、
按 rank 从左到右流动，反馈边直接跨带。区室带内的实体 `kind` 用生物类别（protein/gene/…）。
| `members` | array | yes | 只能包含本模型已有 entity 或 group id |
| `evidence` | object | yes | 支持成员归属和阶段关系的来源 |
| `goal` | string | optional | 技术路线的**阶段目标**，逐字或忠实压缩自材料 |
| `method` | string | optional | 该阶段的**方法手段**（实验/计算/装置） |
| `inputs` | array | optional | 该阶段的**输入**（物料、数据、前置成果） |
| `outputs` | array | optional | 该阶段的**输出**（产物、里程碑、结论） |

`goal`/`method`/`inputs`/`outputs` 用于「技术路线表达」：阶段不能只画一个空框，
要能看出该阶段要达成什么、用什么手段、依赖什么输入、产出什么。这些文字仍须由组的
`evidence` 支持；没有来源的阶段目标/方法/输入输出不得补造，留空并记不确定。

## 局部放大（insets）

顶层可选 `insets` 数组，用于装置结构表达中的**局部放大**（复杂区域/接口密集处另开
细节面板）：

| field | type | required | meaning |
|---|---|---|---|
| `id` | string | yes | 放大视图唯一 id |
| `label` | string | yes | 放大区域名称，如「反应器内部」 |
| `focus` | array | yes | 要放大的 entity id 列表（已有实体） |
| `scale` | number | optional | 标注的放大倍数（无真实几何依据时省略，不虚构） |
| `evidence` | object | yes | 支持该区域为关键/复杂区域的原文 |

不允许组互为成员或包含自己。只有声明为成员的实体中心才位于组框内；
若布局导致非成员被框住，调整 lane 或布局后重渲染，不删除真实成员来“通过”。
不能以提高可读性为由把两个无关单元并入同一框。

## 示例 JSON（合成接口演示，不是实验方案）

```json
{
  "title": "Example numbered route",
  "entities": [
    {"id":"PREP","label":"Prepare sample","kind":"process","step":"1",
     "evidence":{"quote":"Step 1 prepares sample","locator":"line 1","source":"fixture"}},
    {"id":"QC","label":"Quality decision","kind":"decision","step":"2",
     "evidence":{"quote":"Step 2 checks quality","locator":"line 2","source":"fixture"}}
  ],
  "groups":[{"id":"S1","label":"Validation stage","kind":"stage","members":["PREP","QC"],
             "evidence":{"quote":"preparation and checking belong to validation",
                       "locator":"line 3","source":"fixture"}}],
  "relations":[{"id":"p1","from":"PREP","to":"QC","type":"precedes",
                "evidence":{"quote":"Step 2 follows preparation","locator":"line 2","source":"fixture"}}]
}
```

## 校验退出码与可执行约束

`model_check.py`：0=无 error（可含已解释 warning），1=发现 error，2=文件不可用。
除上述字段错误外，还会检查重复 id、悬空端点、自环、未列入符号库的类型和包含环。
这些检查防止结构性错误，并不能保证未给脚本的材料语义一定正确；Agent 必须再次
按材料核对数量、部件身份、方向、阶段、数据列和终止条件。
