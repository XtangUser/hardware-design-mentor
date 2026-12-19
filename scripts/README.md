# 工具脚本

从仓库根目录运行：

```bash
python3 scripts/layout_preview.py assets/example_layout.json layout.html
```

布局预演不替代 EDA 规则检查。

## BOM 核算（Python 标准库）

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
