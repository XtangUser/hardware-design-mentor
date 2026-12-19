# 案例：独立无线 RTK 基准站 + 双天线移动站

案例用于验证 Skill，不是通用模板默认选型，也不是原理图、装机或飞行结论。RTK（Real-Time Kinematic，实时动态差分）用于位置修正；RTCM（Radio Technical Commission for Maritime Services，差分消息格式）传输修正数据；双天线静止航向是另一项观测。

**需求**：基准站独立生成差分并无线发送，不依赖互联网；移动站同时获得固定解和静止航向，并能传递给目标版本的 PX4。具体航向精度、基线、更新率、改正年龄、无线距离/合法频段、环境、功耗及失联行为待验。更高定位频率不替代静止测向。

|路线|设计假设|证据、风险及判定|
|---|---|---|
|低成本候选|LC29HBSMD 基站 + UM982 移动站|[Quectel 协议 V1.0](https://www.quectel.com/content/uploads/2024/02/Quectel_LC29HBS_GNSS_Protocol_Specification_V1.0.pdf#page=19) 验证基站消息能力；L1/L5 与移动端有效共同信号、RTCM 消息和固定解实测待验证；不以价格直接推荐。|
|均衡候选|UM960 基站 + UM982 移动站|[Unicore N4 命令手册 R1.6 §1.1](https://en.unicore.com/uploads/file/Unicore%20Reference%20Commands%20Manual%20For%20N4%20High%20Precision%20Products_V2_EN_R1.6.pdf#page=21) 给出两者基站能力，实际角色依固件/授权；[UM982 官方页](https://en.unicore.com/products/um982/) 给出定位与测向能力。PX4 的 [Holybro UM982 接入](https://docs.px4.io/main/en/gps_compass/rtk_gps_holybro_unicore_um982) 对应成品 GPS 配置，不等同任意自研模块已可用。|
|扩展对照|UM980 基站 + UM982，或兼容 ZED-F9P 固定基站 + 两个支持 Moving Base 的 ZED-F9P 构成移动站|[UM980 官方页](https://unicore.com/products/detail/27) 的 Heading2 不是单模块双物理天线的证明；基站角色见 N4。F9P 查 [u-blox UBX-18010802 R16 §3.1.5.6](https://content.u-blox.com/sites/default/files/ZED-F9P_IntegrationManual_UBX-18010802.pdf#page=23)，核对固件对 Moving Base 和 4072.0 的支持。第三接收机、射频、配置和联调成本可能更高，不把它预判为更准。|

## 实价与完整成本

[sourcing.csv](sourcing.csv) 记录 2026-12-19 查到的公开页面档位，不保证当前库存、原装状态、最终价格或可送达。云汉 UM960 1/10/100 颗分别为 ¥540/540/495，UM982 为 ¥720/720/660，前两档分别沿用页面 1+ 档（另有 30+ 档）；内地含增值税展示价。LC29HBSMD 的 [DigiKey](https://www.digikey.com/en/products/detail/quectel/LC29HBSMD/21272647) 美区剪带页面快照为 $23.78/$20.737/$18.2373（1/10/100）；[Mouser](https://www.mouser.com/en/ProductDetail/Quectel/LC29HBSMD?qs=17ckDYBRdekte9XE3ySggQ%3D%3D) 整盘 $17.37 对应 250 件起订，不是单件价。LC29H-BS 值得按内地到手价独立核查，不将美元未结算数字直接与含税人民币总价合并。型号后缀/许可未核实则不冻结；UM980、ZED-F9P 未取得可比的到手报价。

[bom.csv](bom.csv) 演示均衡候选完整成本统计口径。1/10/100 套仅已计接收机小计分别为 ¥1,260 / ¥12,600 / ¥115,500；天线、电源、无线、电路板、制造和其他费用尚未核价，不是整机报价。若举例给定 ¥500 样机目标且其他费用预算 ¥241，两个接收机须合计不超过 ¥259，低价展示不能当作达标证据。采用买到手的模块先做互通测试再定板，可降低重做风险；节省金额待两个口径一致的报价。

## 准入顺序

1. 验证固定基座坐标、改正输出类型和有效速率，记录无线端到端消息、丢包/老化和恢复。具体频段、发射功率与地域合规另核。
2. 检查两端固定基站消息（例如参考位置、共同星座的 MSM 观测）和版本；Moving Base 厂商私有消息不等同固定基站改正。
3. 独立检查固定解、两天线基线方向/长度、静止航向有效性、PX4 驱动接收与失效拒绝。地面实测未做；暂无可冻结路线。不得把固定解当成静止航向证据。
