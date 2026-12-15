# Synthetic examples — interface tests only

这两个夹具由本项目为测试接口编写，**不是组织方提供的固定案例、不是真实实验方案、
也不能作为工艺条件引用**。`source.md` 明示其合成属性；模型 `evidence.source`
均为相应的 synthetic fixture，不引用外部文献。每个夹具提供 `source.md`（输入）、
`model.json`（结构化主源）、`figure.svg`（真实可编辑的示意输出）和 `verify.json`
（独立回读记录）。SVG 与验证记录仅对应本合成输入，不是官方案例结果。

## `apparatus-loop/`

10 个实体、11 条关系和一个热区：

- 供料—泵—预热—反应—分离—产品主物流；
- 蒸汽能量流、分离器废气流和回收溶剂回流；
- 反应器—温度传感器—控制器—预热器信息/控制链；
- 明确端口对、缺省接口（不补写）、两个独立数值证据；
- 设备/仪表泳道和热区 false containment 回归；
- 长回流与控制回边绕行，彩色箭头 SVG 与 PNG/PDF 一致性。

## `technical-route/`

6 个实体、7 条关系和三个阶段组：

- 步骤 1 制备样品；
- 并行步骤 2a 光谱和 2b 组成表征，不伪造两者先后；
- 步骤 3 数据整合、步骤 4 质控决策及步骤 5 里程碑；
- pass/fail 条件，其中 fail 通过回流到步骤 1；
- 图中可见的步骤前缀与 `precedes` 递增校验。

## `biological-pathway/`（figure03 生物来源）

区室带 + 基因椭圆/复合物六边形/小分子圆形：生物实体的相互作用（activates/inhibits/binds/
transports）与区室（membrane/cytosol/nucleus）表达，不套实验装置类别。

## `synthetic-chart/`（数据图表接口）

`chart_type` + `data_encoding`（bar/line/scatter）的接口夹具：点值/误差/显著性/样本量与来源
绑定，只画给定数据，不做拟合。

## 运行

仓库根目录：

```bash
mkdir -p smoke_work/ap-example
python scripts/model_check.py examples/apparatus-loop/model.json \
  --out smoke_work/ap-example/model-check.json
python scripts/make_schematic.py examples/apparatus-loop/model.json \
  -o smoke_work/ap-example/figure.svg
python scripts/verify_svg.py examples/apparatus-loop/model.json \
  smoke_work/ap-example/figure.svg --out smoke_work/ap-example/verify.json
python scripts/export_svg.py smoke_work/ap-example/figure.svg \
  --outdir smoke_work/ap-example/exports
```

产物写在 `smoke_work/`（临时工作区），不污染 `examples/`。将路径替换为
`examples/technical-route`（或 `examples/biological-pathway`、`examples/synthetic-chart`）
可运行其余例子。也可以完整执行：

```bash
python scripts/smoke_test.py
```

烟雾测试还会在临时工作区生成错误 SVG、要求验证器非零退出，并实际调用 PNG/PDF 后端。
没有真实源数据的正式场景不得复制这些模型中的位号、工作条件或研究结果。
