# 三类项目的桌面验证

[RTK 示例](rtk-base-rover/README.md) 附可编辑 BOM 与渠道快照。下面两例用同一硬门槛和降本流程做桌面推演，未做实物样机和采购下单；价格、具体后缀与供货未核实的不填猜测分。

## 四口 USB 扩展坞

假设四口需支持 USB 2.0 High-Speed，不把 480 Mbit/s 信令速率写成每口实测吞吐量。硬门槛：四口枚举、上游不被反灌、端口过流保护、插拔及热预算；多个端口重载时核对总电源预算。

- 低研发成本：复用有技术文档的四口成品模块，核对主机兼容、电源与保护，不把载板供应价当芯片价格。
- 均衡候选：[Microchip USB2514B 数据手册 DS00001692D §1 及封装章节](https://ww1.microchip.com/downloads/en/DeviceDoc/USB251xB-xBi-Data-Sheet-DS00001692D.pdf) 和[评估板](https://www.microchip.com/en-us/development-tool/EVB-USB2514BC)。核对端口电源开关、过流信号、ESD（Electrostatic Discharge，静电放电）保护及实际阻抗叠层。
- 高性能候选：[TI TUSB8041 SLLSEE4E §1/§10](https://www.ti.com/lit/ds/symlink/tusb8041.pdf) 支持四口 USB 3.0；仅有 USB 2.0 需求时，高速线、板层和验证成本未获用途证据。若未来规定 USB 3.x 为硬门槛，前两个不合格，不因低价保留。
- 降本动作：复用模块或去除非必需显示与超高速选项。比齐物料价、端口电源开关、连接器、外壳、叠层、装配与开发；节省金额待含运税报价。验证枚举、吞吐、四口负载、保护及误插。无 DRC/电气合规结论。

## 低压 STM32 数据采集板

假设 4 路低压模拟量、每通道 1 kS/s（每秒 1,000 次采样），所需精度/输入范围/输入故障尚待冻结。硬门槛：输入保护、触发和数据无遗漏、有效精度及接口；标称 ADC（Analog-to-Digital Converter，模数转换器）位数不等同有效精度。

- 低成本候选：[STM32F103C8](https://www.st.com/en/microcontrollers-microprocessors/stm32f103c8.html) + 内部 ADC；在调试前先证明每通道采样时间、模拟源阻抗和参考稳定性；不得将家族最高规格套到具体型号。
- 均衡候选：[STM32G431CB 数据手册 §3.18](https://www.st.com/resource/en/datasheet/stm32g431cb.pdf#page=29) + 内部 ADC 和合适的模拟前端，适用于确有额外模拟特性或定时余量要求时；要重新核对封装引脚和软件配置。
- 高精度架构：主控加独立精密 ADC 与基准、输入缓冲或抗混叠。型号未冻结；如果要求同步、高动态范围，再根据通道数、延迟和实测误差选型。不虚构可用 MPN、引脚或库存。
- 降本动作：如果内置 ADC 经校准实测达标，不加外置 ADC；须验证直流增益/偏置、噪声、温漂、串扰及最坏吞吐。节省金额待真实报价；不能删除输入保护。
