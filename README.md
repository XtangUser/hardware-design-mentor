# Hardware Design Mentor

面向 **嘉立创 EDA 专业版** 的硬件设计 Skill。按阶段协助完成器件选型、原理图、PCB 布局布线和打板前复核；默认由用户操作 EDA。

## 快速开始

1. 将本目录复制到支持 `SKILL.md` 的助手技能目录（如 `~/.agents/skills/hardware-design-mentor`），或者在项目中让助手读取 `SKILL.md`。
2. 新项目复制 [项目状态模板](assets/PROJECT_STATE.md)，已有项目提供当前版本、原理图或网表，以及卡住的环节。
3. 示例：「使用 hardware-design-mentor，帮我设计低压 STM32 采集板。先明确需求和电源预算，每次只推进一个阶段。」

## 布局预演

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
