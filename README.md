# Hardware Design Mentor V2.0

面向 **嘉立创 EDA 专业版** 的硬件设计 Skill。先按真实需求比较性能与综合成本，再按阶段协助完成器件选型、原理图、PCB 布局布线和打板前复核；默认由用户操作 EDA。

## Linux 安装与升级

仓库内读取 `SKILL.md` 即可使用；安装到助手时复制到技能目录。保留现有项目 JSON 和状态文件，升级只替换 Skill 副本，不覆盖用户 EDA 工程。旧版无 `schema_version` 的布局 JSON 仍走矩形模式；要试布时新建副本，按示例补齐 `schema_version: 2` 和真实封装几何，不能把概念矩形自动算作封装。

## 快速开始

1. 将本目录复制到支持 `SKILL.md` 的助手技能目录（如 `~/.agents/skills/hardware-design-mentor`），或者在项目中让助手读取 `SKILL.md`。
2. 新项目复制 [项目状态模板](assets/PROJECT_STATE.md)，已有项目提供当前版本、原理图或网表，以及卡住的环节。
3. 示例：「使用 hardware-design-mentor，帮我设计低压 STM32 采集板。先做完整选型、核价和电气设计，再交付原理图及 BOM；按模块指导我复现。」

## 整页原理图预演

```bash
python3 scripts/schematic_preview.py assets/example_circuit.json output
```

在浏览器离线打开 `output/schematic.html`，先看整页，再看同源局部图、分区料表和页末成本。可缩放、拖动、点击总图的分区空白或标题放大、搜索及高亮同名网络；可导出 BOM/SVG。例子是 RC 滤波小电路，报价未核实。真实项目按 [电路数据格式](references/workflow.md#电路数据与预演)填入物料、封装和网络；网页不替代嘉立创原生 ERC、DRC 与实测。

## PCB 焊盘与关键网试布

在已下载的仓库目录运行，Python 3 标准库即可：

```bash
python3 scripts/schematic_preview.py assets/example_circuit.json output
python3 scripts/layout_preview.py assets/example_pad_layout.json output/pcb.html \
  --pins output/pin_connections.csv --report output/pcb_review.json \
  --coordinates output/coordinates.csv
```

打开 `output/pcb.html`。示例展示焊盘、层、禁区、过孔、飞线和关键网，仍使用演练封装，不生成可录入的坐标 CSV。更换为原生 EDA / 可追溯封装数据，按[试布与坐标校准](references/layout.md#焊盘级试布与坐标校准)录入实测锚点后再输出坐标。查看脚号不匹配、过孔或间距问题时，先改 JSON，再重跑；别用移动前的试布。

## 旧版矩形预演

仅需 Python 3，无第三方依赖：

```bash
python3 scripts/layout_preview.py assets/example_layout.json layout.html
```

在浏览器打开 `layout.html`，可拖动器件、按 90° 旋转并导出坐标。尺寸采用毫米，坐标原点为板框左下角。示例为虚构几何练习，不是可生产设计；矩形检查不替代封装核对、真实走线或 EDA 规则检查。

## 资料索引

| 需要做什么 | 从这里开始 |
| --- | --- |
| 使用 Skill 或续做项目 | [SKILL.md](SKILL.md) |
| 了解各阶段交付物 | [工作流](references/workflow.md) |
| 规划板框与器件位置 | [布局说明](references/layout.md) |
| 复核制造与首次上电 | [发布清单](references/release.md) |

分阶段归档思路参考 [AirHardware](https://gitee.com/openLuat/airhardware)，未复制其代码。

## PCB 层数与制造工艺

由 Skill 主动给出层数、板厚、铜厚和逐层结构的条件推荐，比较工艺与综合成本。按[方案 A、布局 B、制造 C](references/layout.md)复核；没有实布、报价或实测证据的地方明确保留待核实。可参考[五类桌面验证](examples/README.md#pcb-叠层决策五类桌面验证)。

## 采购与成本

先填[需求](assets/REQUIREMENTS_TEMPLATE.md)与[方案对照](assets/DESIGN_COMPARISON_TEMPLATE.md)，硬门槛通过后再比较成本和性能。用[采购记录](assets/SOURCING_TEMPLATE.csv)保存渠道证据，把统一币种与税运口径后的价格填入[成本模板](assets/BOM_TEMPLATE.csv)。

```bash
python3 scripts/bom_calculator.py examples/rtk-base-rover/bom.csv --detail
python3 -m unittest discover -s tests -v
```

- [完整核算用法](scripts/README.md)：1/10/100 套、阶梯价与起订量、制造/软件/测试成本、未知价。
- [RTK、USB 扩展坞和 STM32 采集板](examples/README.md)：公开资料的桌面案例，不是可生产设计或实物验收。
- [采购核验](references/sourcing-verification.md) · [性价比和降本](references/cost-performance.md) · [技术证据](references/component-selection.md)

## V1.1 验证范围

Ubuntu/Linux 工作环境中执行 8 项 BOM 回归：批量价、起订量、包装倍数、备损、混币/错误输入、缺价、固定费用及 RTK 示例等通过。旧版与新版从同一 JSON 生成的布局 HTML 逐字节一致；未新增真实焊盘渲染，未进行 EDA 实物或交互复验。公开渠道价格是案例快照；完整采购成本和跨厂商互操作需另行验证。

## 版本变更

- **V2.0**：可选焊盘级布局、分层试布和间距诊断、原理图引脚对照、坐标锚点校准、完善续做状态；保留 V1.4 整页交付。暂不自动寻路、计算阻抗、求解铺铜、读取专有 EDA 工程或自动制造。
- **V1.4**：按整页交付、分区复现，复用同一份 SVG 和电路数据；增加本区料表、页末成本与跨页网复核。
- **V1.3**：整板先设计后复现，批量采购核验；一个电路 JSON 生成离线原理图、同源 BOM 和连接表，复用现有成本核算。
- **V1.2**：新增层数与制造工艺决策、A/B/C 复核闭环、完整制造成本比较和五类案例；未改布局预演或 BOM 脚本。
- **V1.1**：增加需求冻结、硬准入与方案评分、SKU 级采购核验、综合成本与降本清单，提供 BOM 计算器和三个案例。保留嘉立创专业版逐阶段操作、交互布局、坐标导出、布线与制造复核。
- **V1.0**：初版嘉立创专业版分阶段教学，支持布局预演与制造复核。
