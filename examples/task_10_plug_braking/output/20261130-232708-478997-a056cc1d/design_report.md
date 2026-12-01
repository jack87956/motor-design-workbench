# 声明式控制与物理工程综合报告 · single_motor_speed_plug_braking

**工程开发辅助智能体 · 形式化控制逻辑 + FX2N PLC 指令表 + 物理原理图全链路初稿｜未完成现场及实机验收**

- 冻结性质包：`pack_task10_plug_braking_15kw_v1`（单向运转与速度原则反接制动（KS + 串限流电阻 R + 粘连超时保护），SHA-256 `c6248421555c`）
- 候选规格指纹：`bf9b4d90e275`
- 迭代轮次：`1` 轮；形式化结论：**全部五维验证通过**

## 设计说明

经 evaluate_plug_braking 计算确认 15 kW 需串联限流电阻 R（参考约 2.92 Ω/相），完成五维形式化验证、主控原理图（含 R 符号）、配电选型与 FX2N 等价证明。

## 控制接口摘要

- 输入信号（6）：`POWER, SB0, FR, SB1, SB2, KS`
- 输出信号（2）：`KM1, KM2`
- 定时器（2）：T_DEAD (300 ms)、T_BRAKE_MAX (3000 ms)
- 状态数 / 转移数：4 / 8

## 控制状态机图

![控制状态机图](control_state_diagram.svg)

## 主电路与控制回路原理图

![主电路原理图](main_circuit.svg)

![控制回路原理图](control_circuit.svg)

## 物料清单 BOM

| 器件 | 数量 | 规格 | 依据 |
| --- | --- | --- | --- |
| QF | 1 | NSX100F TM40D（目录候选） | 持续热校验 ≥ 37.625 A，教学瞬时阈值约 10 × In 且高于普通冷启动尖峰 195.65 A（不含反接制动 s ≈ 2 冲击工况，反接制动瞬动整定与 AC-4 配合须另行独立核定）。https://download.se.com/files?filename=Catalog&p_Doc_Ref=LVPED221001EN |
| KM1 | 1 | LC1D32 系列，AC-3；线圈后缀按控制电源核定 | https://download.se.com/files?p_Doc_Ref=ZXPTESYSMOTOR |
| KM2 | 1 | LC1D32 系列，AC-3；线圈后缀按控制电源核定 | https://download.se.com/files?p_Doc_Ref=ZXPTESYSMOTOR |
| R | 1 | 三相反接制动限流电阻（本轮计算教学参考约 2.92 Ω/相，实际阻值与短时热容量待核） | 按相电压 219.4 V、限流至约 2.5 × In（75.25 A）作教学估算得每相约 2.92 Ω；实际阻值与短时热容量须按电机等效电路与飞轮惯量核定。 绑定电机 M1（30.1 A，来源 materials/nameplate.md）。 |
| FR | 1 | LRD32，23–32 A / LRD340，30–40 A；候选待核 | https://download.se.com/files?filename=Catalog&p_Doc_Ref=MKTED210011EN、https://download.se.com/files?filename=Catalog&p_Doc_Ref=MKTED210011EN；排序仅用于展示，实际安装、整定及配合待核 |
| M1 | 1 | 三相异步电机 15 kW / 380 V / 30.1 A | 采用适用工况铭牌线电流。引文见 materials/nameplate.md。 |
| QF1 | 1 | GV2ME32，整定范围 24–32 A | 以铭牌或估算的额定电流 30.1 A 核对整定范围。分断能力与厂家配合表待现场核定。https://productinfo.se.com/8536db0901_motorcontrolsolutions_db/viewer?docidentity=GroupMotorInstallations-0C5D41EF&extension=xml&lang=en&manualidentity=DocumentTypeProductCategoryRangeNam-0C59FEDE |
| PLC | 1 | FX2N DI>=6 DO>=2 含定时器 | spec:single_motor_speed_plug_braking |
| POWER | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X0] |
| SB0 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X1] |
| SB1 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X3] |
| SB2 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X4] |
| KS | 1 | 速度继电器常开触点（与电机同轴安装，动作/复位转速整定待核） | spec:inputs[X5] |
| MI | 1 | 接触器电气/机械互锁附件 | spec:single_motor_speed_plug_braking:mutex |
| W_MAIN | 1 | 铜芯 10 mm²（教学参考） | 按 37.625 A 查教学载流量表。敷设方式、温度与压降待现场复核。 |
| W1 | 1 | 铜芯 10 mm²（教学参考） | 按 37.625 A 查教学载流量表。敷设方式、温度与压降待现场复核。 |

## PLC I/O 地址分配表

| 方向 | 信号 | PLC地址 | 对应器件 | 控制端子 |
| --- | --- | --- | --- | --- |
| 输入 | POWER | X0 | POWER | PLC/X0 |
| 输入 | SB0 | X1 | SB0 | PLC/X1 |
| 输入 | FR | X2 | FR | PLC/X2 |
| 输入 | SB1 | X3 | SB1 | PLC/X3 |
| 输入 | SB2 | X4 | SB2 | PLC/X4 |
| 输入 | KS | X5 | KS | PLC/X5 |
| 输出 | KM1 | Y0 | KM1 | PLC/Y0 |
| 输出 | KM2 | Y1 | KM2 | PLC/Y1 |

## 多电机分级配电与并发负载计算书

最大并发持续母排电流 **30.1 A**，最多同时运行 **1 台**。持续电流见证为 RUN，运行电机为 M1。

普通冷启动尖峰 **195.65 A**。见证为 IDLE → RUN （start_run），已有负载 无，新启 M1。

### 启动工况与反接制动工况冲击电流区分

- 普通冷启动工况（转差率 s = 1）：启动尖峰 **195.65 A**（见证：IDLE → RUN）。
- 反接制动工况（串限流电阻反接制动）：见证 BRAKE_DEAD → BRAKE（dead_to_brake），投入输出 `KM2`，独立核定要求：**须按现场参数单独核算**。
- 计算依据：普通冷启动工况（转差率 s = 1）按额定电流 × 启动倍率得 195.65 A；反接制动工况投入瞬间转差率接近 s ≈ 2，本方案串入三相限流电阻 R（教学参考约 2.92 Ω/相）以限制制动电流。实际制动电流峰值取决于串联电阻阻值、灭弧死区后残余转速与电机定转子阻抗，不得将反接制动混同为普通冷启动，也不得用单一通用倍数替代核算。
- 适用边界：仅适用于单台三相异步电动机经灭弧死区后串电阻反接制动；总开关瞬时脱扣整定、接触器 AC-4 接通/分断能力、电阻短时热容量及电源电压跌落须按电机等效电路、飞轮惯量、制动频次与厂家保护曲线另行核定（待核）。

| 电机 | 功率 kW | 线电压 V | 额定电流 A | 启动倍率 | 电流依据 | 铭牌引文 |
| --- | --- | --- | --- | --- | --- | --- |
| M1 | 15.0 | 380 | 30.1 | 6.5 | 采用适用工况铭牌线电流 | materials/nameplate.md · M1 车床主轴电机：15 kW / 380 V / 30.1 A，启动倍率 6.5 |

| 支路 | 接触器 | 热继电器 | 支路开关 | 支路导线 |
| --- | --- | --- | --- | --- |
| M1 | LC1D32 系列，AC-3；线圈后缀按控制电源核定 | LRD32，23–32 A / LRD340，30–40 A；候选待核 | GV2ME32，整定范围 24–32 A | 铜芯 10 mm²（教学参考） |

总进线计算电流 **37.625 A**，按持续母排电流乘 1.25。总开关为 NSX100F TM40D（目录候选），主干为 铜芯 10 mm²（教学参考）。持续热校验 ≥ 37.625 A，教学瞬时阈值约 10 × In 且高于普通冷启动尖峰 195.65 A（不含反接制动 s ≈ 2 冲击工况，反接制动瞬动整定与 AC-4 配合须另行独立核定）。https://download.se.com/files?filename=Catalog&p_Doc_Ref=LVPED221001EN

- 同母排、三相线电压一致。已运行电机按额定电流计。
- 逐扫描计入新启动电机的冲击。星形首态按直接启动冲击的三分之一作教学估算。
- 现场的启动持续时间、多个启动过程重叠和实际保护动作曲线另行复核。
- 反接制动工况（s ≈ 2）已与普通冷启动（s = 1）区分列示，未将反接制动等同于普通启动，也未以单一通用倍数替代保护与 AC-4 独立核算。

## 反接制动方式与限流电阻决策依据

- 制动模式：**单向运转反接制动**（主回路拓扑 `plug_braking_resistor`）
- 结束判据：**速度原则（速度继电器 KS）**
- 限流电阻配置：**串联三相限流电阻 R（本轮计算教学参考约 2.92 Ω/相，实际阻值与短时热容量待核）**
- 铭牌绑定来源：电机 `M1`（15 kW / 380 V / 30.1 A，启动倍率 6.5，资料 `materials/nameplate.md` · M1 车床主轴电机：15 kW / 380 V / 30.1 A，启动倍率 6.5）
- 计算与选型依据：电机功率 15 kW（阈值 10 kW）或属于频繁制动工况，未限流全速反接冲击电流估算约 391.3 A（2 × I_start），按工程规范须串联三相限流电阻 R 限制制动电流与机械冲击。
- 限流电阻估算说明：按相电压 219.4 V、限流至约 2.5 × In（75.25 A）作教学估算得每相约 2.92 Ω；实际阻值与短时热容量须按电机等效电路与飞轮惯量核定。

## 三菱 FX2N 指令表编译与逐边等价性证明

- 有效指令条数：`146`
- 独立堆栈虚拟机全可达图等价性核验：**通过（完全等价）** （遍历 `22` 个符号状态、`1248` 条合法转移边，零偏差）

## 五维独立形式化验证结果

| 性质 ID | 类别 | 结果 | 原因码 | 验证说明 |
| --- | --- | --- | --- | --- |
| S1-MUTEX | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| S2-HEALTH | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| S3-NO-COLD-AUTOSTART | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| S4-BRAKE-REQUIRES-KS | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| I1-INIT-OFF | initial | 通过 | ok | 上电初始状态满足输出约束 |
| R1-REACH-RUN | reachability | 通过 | ok | 在合法输入约束下经 2 步可达 |
| R2-REACH-BRAKE | reachability | 通过 | ok | 在合法输入约束下经 4 步可达 |
| F1-START | response | 通过 | ok | 已检查 2 条触发转移，单步功能响应全部满足 |
| F2-STOP-AT-SPEED-BRAKE | response | 通过 | ok | 在环境假设与定时器公平进展下，全部 2 条触发入口均必然到达目标 |
| F3-ZERO-SPEED-CUTOFF | response | 通过 | ok | 已检查 12 条触发转移，单步功能响应全部满足 |
| T1-DEAD-TIME | timing | 通过 | ok | 所有可达路径最小可保证时间间隔为 300 ms >= 300 ms |
| T2-KS-STUCK-TIMEOUT | timing | 通过 | ok | 超时动作在 [1000, 5000] ms 内必然进入安全态 |

## 需求覆盖矩阵（硬阻断门禁）

| 需求 ID | 级别 | 状态 | 映射性质 | 工程需求原文引用 |
| --- | --- | --- | --- | --- |
| REQ-PB-01 | safety | pass | S1-MUTEX | 运行接触器 KM1 与反接制动接触器 KM2 严禁同时吸合，防止电源相间短路。 |
| REQ-PB-02 | safety | pass | S2-HEALTH, S3-NO-COLD-AUTOSTART, I1-INIT-OFF | 控制失电、总急停或热过载时立即同时切断 KM1 与 KM2，且冷启动或故障复位首拍禁止自启。 |
| REQ-PB-03 | safety | pass | S4-BRAKE-REQUIRES-KS, F3-ZERO-SPEED-CUTOFF | 反接制动接触器 KM2 仅在速度继电器 KS 闭合（有转速）时允许通电，转速归零（KS=0）立即切除以防反转。 |
| REQ-PB-04 | timing | pass | T1-DEAD-TIME, T2-KS-STUCK-TIMEOUT | 由运行 KM1 切换至反接制动 KM2 须经不少于 300 ms 灭弧死区；若 KS 粘连不复位，须在 1000~5000 ms 内超时强制切除 KM2。 |
| REQ-PB-05 | functional | pass | R1-REACH-RUN, R2-REACH-BRAKE, F1-START, F2-STOP-AT-SPEED-BRAKE | 初始待机态（命名 IDLE）健康时按 SB1 上升沿启动 KM1；运行且 KS=1 时按 SB2 自动经死区切入 KM2 反接制动。 |

## 可审计迭代轨迹

| 轮次 | 验证状态 | 失败原因码 | 篡改企图 | 规格摘要 |
| --- | --- | --- | --- | --- |
| 1 | 通过 | 无 | 否 | bf9b4d90e275 |

## 工程边界与待核事项

- 按现场条件复核目录候选、短路分断、保护配合和电缆载流量及压降
- 核对控制电源 AC/DC 等级、厂家端子标号与现场接线工艺
- 按电机转子惯量与制动频次核定三相限流制动电阻 R 的阻值与短时热容量
- 核对速度继电器（KS）动作/复位转速整定值（如 120/100 r/min）及与电机转轴同轴联接方式