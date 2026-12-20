# 工具脚本

从仓库根目录运行：

```bash
python3 scripts/layout_preview.py assets/example_layout.json layout.html
```

布局预演不替代 EDA 规则检查。

## 原理图绘制准入与预期网表

```bash
python3 scripts/selection_gate.py circuit.json --sheet 01_POWER --netlist expected-01_POWER.csv
```

沿用 circuit.json，在每款 part 加入 [selection 字段](../assets/SELECTION_EXAMPLE.json)（示例全为待确认）。实际日期、证据必须可追溯；native.evidence 是真实专业版查询/用户确认的记录，native.pins 是已核对的实际物理映射。mall.url 须为国内立创商城具体商品详情（item.szlcsc.com）。mall.availability 允许 in_stock/orderable/unknown，明确无货/停产不能通过；unknown 仅表示未查实时库存。价格不是此关口。

替代时增加 replacement_for、replacement_status=confirmed 及 replacement_evidence（电气、参数、映射、外围重算和机械差异）。专用器件例外使用 route=exception，exception_status=approved、approval_evidence（用户明确同意记录）、exception_reason、alternate_url、alternate_evidence、alternate_availability=in_stock/orderable；仍须实际可放置的原生/自建库和技术、脚位核验，不虚构 C 号。非替代件不填 replacement_for。

脚本只检查提交的证据字段和当前页物理连接完整性（NC 理由、具名页间端口、型号与 C 号一致等）；不会联网或认证证据真伪。退出码 0=记录结构符合绘制流程，1=阻塞，2=输入/文件错误；不代表真实库存、EDA、电气或生产通过。可选 netlist 仅在通过后写入新文件，用于独立原生网表对照，不生成 SVG、HTML 或采购 BOM，不覆盖旧记录。检查器不能发现用户没录入的元件或未声明的技术风险，须人工审核整页。

## 可选 BOM 成本核算（Python 标准库）

```bash
python3 scripts/bom_calculator.py assets/BOM_TEMPLATE.csv --detail
python3 scripts/bom_calculator.py examples/rtk-base-rover/bom.csv --units 1 10 100 --detail
```

UTF-8 CSV（可带 BOM 标记）；另存后修改价格、数量即可重算。一个 `item` 是一个已选采购口径的成本项，复用该名称的多行表示同一供应方案的价格阶梯，不是多个供应商。不同候选分别复制一张表。

- `category`：hardware、software、testing。硬件包含制造、装配、运税与损耗；软件和验证单列。
- `basis`：per_unit 随套数增加；per_batch 每个计划批次固定，例如工程费。分属多张板时合并每套数量。
- 需求量 = 向上取整(基础用量 × (1 + spare_pct/100))；采购量 = 需求和 MOQ 较大值，再按 pack 向上取整。break_qty 是档位下限，选实际采购量达到的最高档；不主动超买凑折扣。
- `status`：quote（渠道报价，上下限填同值）、estimate（有依据的估算区间）、unknown（两格留空）。目标预算不进报价列；没有适用档位按未知处理，不用零填补。
- 所有已计价格须先人工统一币种、税口径与费用边界，`price_scope` 填 normalized 表示已核对。另收的运费、税费做独立成本行，不二次计费。零费用需有明确依据。脚本不联网询价、不判断证据是否真实。

## 本地设计对照检查

使用 Python 标准库，将独立原生 EDA 导出的实际连接转换为 UTF-8 CSV，列为 `net,ref,pin`，每个物理引脚恰有一行（只列已接网脚；显式 NC 不列）。保留真实脚号和大小写，合并已确认的网络别名，不能通过名字猜测连接；多单元符号、层次网、重复焊盘须在转换时正确映射。预期网表默认用 selection_gate.py 的 --netlist 输出（明确同一页/范围）；历史预演的 netlist.csv 仅为兼容。保留原始网表和转换记录，检查未接引脚、封装与 NC 仍需原生报告。

```bash
python3 scripts/design_check.py netlist output/netlist.csv actual-normalized.csv
python3 scripts/design_check.py placement placement-rules.json
```

默认要求网名、连通关系一致；若仅 EDA 自动命名不同，核实电源/接口等重要名称后可指定 `--allow-net-rename`，报告仍列改名。输出缺/多引脚、拆网、并网与改名；拒绝空表、重复物理脚和格式错误。拒绝将同一个文件作为双输入；文件不同不代表来源独立，仍须核对来源。

布局输入使用**同版同坐标基准的实际焊盘中心绝对坐标（mm）**，规则阈值由原厂布局说明或本项目计算得出，注明来源；下例纯属数字测试，不是设计建议：

```json
{
  "unit": "mm",
  "revision": "demo-only",
  "geometry_source": "synthetic test, not an EDA export",
  "points": {"U1.1": [10, 10], "C1.1": [11, 10]},
  "rules": [
    {"id": "DEMO-01", "a": "U1.1", "b": "C1.1", "max_mm": 2, "source": "synthetic example"}
  ]
}
```

允许 `min_mm`、`max_mm` 或同时存在；缺端点时 UNKNOWN，不得通过。脚本检查平面中心距，不是实际走线长度、环路面积、阻抗、焊盘间隙或布线 DRC。输出 JSON（可重定向到报告），包含输入 SHA-256，退出码 0=PASS、1=FAIL、2=UNKNOWN/ERROR。每次改动使用本版真实数据重新跑；不把脚本 PASS 当成生产资格。


## 聊天原理图分区渲染

```bash
python3 scripts/schematic_preview.py circuit.json --chat-sheet 01_POWER
python3 scripts/schematic_preview.py circuit.json --chat-sheet 01_POWER --chat-format png
python3 scripts/selection_gate.py circuit.json --record-native-miss C1 --evidence '目标专业版按 C 号和完整型号搜索均未找到'
```

聊天入口只向标准输出给 JSON：每区同源的矢量图及放置行，默认整页通过记录检查后才输出；`--draft` 在图中标记未放行并隐藏候选 C 号。主机使用平台的内联图像接口渲染图，不要把 JSON、Base64 或 SVG 源码直接发给用户。第二条命令用已安装的 Inkscape 生成内存 PNG（无需下载）；仅在平台不支持矢量时使用。当前布局使用同名网标签和独立正交引线，不自动画跨器件导线或原生 EDA 工程。需要更多器件时拆分功能区域。第三条命令返回修订后的 circuit JSON，不覆盖原件；核对并纳入原设计数据后再做替换，不能只换显示文字。旧位置参数形式仍按需生成离线原理图。
