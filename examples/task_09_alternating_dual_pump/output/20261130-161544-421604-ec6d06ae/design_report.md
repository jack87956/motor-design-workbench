# 声明式控制与物理工程综合报告 · 双泵轮换与三次过载闭锁

**工程开发辅助智能体 · 形式化控制逻辑 + FX2N PLC 指令表 + 物理原理图全链路初稿｜未完成现场及实机验收**

- 冻结性质包：`pack_alternating_pumps_v1`（双泵轮换与三次过载闭锁，SHA-256 `3c4bc080a06a`）
- 候选规格指纹：`ec1b30052ef2`
- 迭代轮次：`1` 轮；形式化结论：**全部五维验证通过**

## 设计说明

确定性离线参考验收。包含正常停机轮换、2000 ms 死区和第三次过载同拍闭锁。

## 控制接口摘要

- 输入信号（7）：`POWER, SB0, FR1, FR2, SB1, SB2, RST`
- 输出信号（2）：`KM1, KM2`
- 定时器（1）：T_DEAD (2000 ms)
- 状态数 / 转移数：6 / 14

## 控制状态机图

![控制状态机图](control_state_diagram.svg)

## 主电路与控制回路原理图

![主电路原理图](main_circuit.svg)

![控制回路原理图](control_circuit.svg)

## 物料清单 BOM

| 器件 | 数量 | 规格 | 依据 |
| --- | --- | --- | --- |
| QF | 1 | NSX100F TM25D（目录候选） | 持续热校验 ≥ 19 A，教学瞬时阈值约 10 × In 且高于 98.8 A。整定曲线、分断及上下级配合待核。https://download.se.com/files?filename=Catalog&p_Doc_Ref=LVPED221001EN |
| KM1 | 1 | LC1D18 系列，AC-3；线圈后缀按控制电源核定 | https://iportal.se.com/Contents/docs/SQD-LC1D18U7.PDF |
| FR1 | 1 | LRD21，12–18 A；候选待核 | https://iportal.se.com/Contents/docs/SQD-LRD21_DATA%20SHEET.PDF；排序仅用于展示，实际安装、整定及配合待核 |
| M1 | 1 | 三相异步电机 7.5 kW / 380 V / 15.2 A | 采用适用工况铭牌线电流。引文见 task.md。 |
| QF1 | 1 | GV2ME20，整定范围 13–18 A | 以铭牌或估算的额定电流 15.2 A 核对整定范围。分断能力与厂家配合表待现场核定。https://productinfo.se.com/8536db0901_motorcontrolsolutions_db/viewer?docidentity=GroupMotorInstallations-0C5D41EF&extension=xml&lang=en&manualidentity=DocumentTypeProductCategoryRangeNam-0C59FEDE |
| KM2 | 1 | LC1D18 系列，AC-3；线圈后缀按控制电源核定 | https://iportal.se.com/Contents/docs/SQD-LC1D18U7.PDF |
| FR2 | 1 | LRD21，12–18 A；候选待核 | https://iportal.se.com/Contents/docs/SQD-LRD21_DATA%20SHEET.PDF；排序仅用于展示，实际安装、整定及配合待核 |
| M2 | 1 | 三相异步电机 7.5 kW / 380 V / 15.2 A | 采用适用工况铭牌线电流。引文见 task.md。 |
| QF2 | 1 | GV2ME20，整定范围 13–18 A | 以铭牌或估算的额定电流 15.2 A 核对整定范围。分断能力与厂家配合表待现场核定。https://productinfo.se.com/8536db0901_motorcontrolsolutions_db/viewer?docidentity=GroupMotorInstallations-0C5D41EF&extension=xml&lang=en&manualidentity=DocumentTypeProductCategoryRangeNam-0C59FEDE |
| PLC | 1 | FX2N DI>=7 DO>=2 含定时器 | spec:双泵轮换与三次过载闭锁 |
| POWER | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X0] |
| SB0 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X1] |
| SB1 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X4] |
| SB2 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X5] |
| RST | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X6] |
| MI | 1 | 接触器电气/机械互锁附件 | spec:双泵轮换与三次过载闭锁:mutex |
| W_MAIN | 1 | 铜芯 2.5 mm²（教学参考） | 按 19 A 查教学载流量表。敷设方式、温度与压降待现场复核。 |
| W1 | 1 | 铜芯 2.5 mm²（教学参考） | 按 19 A 查教学载流量表。敷设方式、温度与压降待现场复核。 |
| W2 | 1 | 铜芯 2.5 mm²（教学参考） | 按 19 A 查教学载流量表。敷设方式、温度与压降待现场复核。 |

## PLC I/O 地址分配表

| 方向 | 信号 | PLC地址 | 对应器件 | 控制端子 |
| --- | --- | --- | --- | --- |
| 输入 | POWER | X0 | POWER | PLC/X0 |
| 输入 | SB0 | X1 | SB0 | PLC/X1 |
| 输入 | FR1 | X2 | FR1 | PLC/X2 |
| 输入 | FR2 | X3 | FR2 | PLC/X3 |
| 输入 | SB1 | X4 | SB1 | PLC/X4 |
| 输入 | SB2 | X5 | SB2 | PLC/X5 |
| 输入 | RST | X6 | RST | PLC/X6 |
| 输出 | KM1 | Y0 | KM1 | PLC/Y0 |
| 输出 | KM2 | Y1 | KM2 | PLC/Y1 |

## 多电机分级配电与并发负载计算书

最大并发持续母排电流 **15.2 A**，最多同时运行 **1 台**。持续电流见证为 RUN_1，运行电机为 M1。

启动尖峰 **98.8 A**。见证为 IDLE → RUN_1 （START_1），已有负载 无，新启 M1。

| 电机 | 功率 kW | 线电压 V | 额定电流 A | 启动倍率 | 电流依据 | 铭牌引文 |
| --- | --- | --- | --- | --- | --- | --- |
| M1 | 7.5 | 380 | 15.2 | 6.5 | 采用适用工况铭牌线电流 | task.md · M1（1 号泵，KM1）铭牌，7.5 kW / 380 V / 15.2 A，教学直接启动倍率 6.5。 |
| M2 | 7.5 | 380 | 15.2 | 6.5 | 采用适用工况铭牌线电流 | task.md · M2（2 号泵，KM2）铭牌，7.5 kW / 380 V / 15.2 A，教学直接启动倍率 6.5。 |

| 支路 | 接触器 | 热继电器 | 支路开关 | 支路导线 |
| --- | --- | --- | --- | --- |
| M1 | LC1D18 系列，AC-3；线圈后缀按控制电源核定 | LRD21，12–18 A；候选待核 | GV2ME20，整定范围 13–18 A | 铜芯 2.5 mm²（教学参考） |
| M2 | LC1D18 系列，AC-3；线圈后缀按控制电源核定 | LRD21，12–18 A；候选待核 | GV2ME20，整定范围 13–18 A | 铜芯 2.5 mm²（教学参考） |

总进线计算电流 **19 A**，按持续母排电流乘 1.25。总开关为 NSX100F TM25D（目录候选），主干为 铜芯 2.5 mm²（教学参考）。持续热校验 ≥ 19 A，教学瞬时阈值约 10 × In 且高于 98.8 A。整定曲线、分断及上下级配合待核。https://download.se.com/files?filename=Catalog&p_Doc_Ref=LVPED221001EN

- 同母排、三相线电压一致。已运行电机按额定电流计。
- 逐扫描计入新启动电机的冲击。星形首态按直接启动冲击的三分之一作教学估算。
- 现场的启动持续时间、多个启动过程重叠和实际保护动作曲线另行复核。

## 有界计数器

| 计数器 | 预置值 |
| --- | --- |
| C_FAULT | 3 |
| C_ALT | 1 |
| C_PRELOCK | 2 |

## 三菱 FX2N 指令表编译与逐边等价性证明

- 有效指令条数：`260`
- 独立堆栈虚拟机全可达图等价性核验：**通过（完全等价）** （遍历 `216` 个符号状态、`39424` 条合法转移边，零偏差）

## 五维独立形式化验证结果

| 性质 ID | 类别 | 结果 | 原因码 | 验证说明 |
| --- | --- | --- | --- | --- |
| P_START_OFF | initial | 通过 | ok | 上电初始状态满足输出约束 |
| P_MUTEX | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_POWER_STOP | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_NO_AUTO | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_FULL_OFF | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_LOCK_COUNT | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_REACH_LOCK | reachability | 通过 | ok | 在合法输入约束下经 7 步可达 |
| P_LOCK_SAME_SCAN | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_RESET | response | 通过 | ok | 已检查 16 条触发转移，单步功能响应全部满足 |
| P_LOCK_PERSISTS | response | 通过 | ok | 已检查 4032 条触发转移，单步功能响应全部满足 |
| P_OVERLOAD_1 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_NORMAL_1 | response | 通过 | ok | 已检查 160 条触发转移，单步功能响应全部满足 |
| P_START_1 | response | 通过 | ok | 已检查 24 条触发转移，单步功能响应全部满足 |
| P_TRIP_1_0 | response | 通过 | ok | 已检查 64 条触发转移，单步功能响应全部满足 |
| P_TRIP_1_1 | response | 通过 | ok | 已检查 128 条触发转移，单步功能响应全部满足 |
| P_TRIP_1_2 | response | 通过 | ok | 已检查 128 条触发转移，单步功能响应全部满足 |
| P_DEAD_MIN_1 | timing | 通过 | ok | 所有可达路径最小可保证时间间隔为 2000 ms >= 2000 ms |
| P_DEAD_MAX_1 | timing | 通过 | ok | 超时动作在 [2000, 2000] ms 内必然进入安全态 |
| P_OVERLOAD_2 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P_NORMAL_2 | response | 通过 | ok | 已检查 160 条触发转移，单步功能响应全部满足 |
| P_START_2 | response | 通过 | ok | 已检查 24 条触发转移，单步功能响应全部满足 |
| P_TRIP_2_0 | response | 通过 | ok | 已检查 64 条触发转移，单步功能响应全部满足 |
| P_TRIP_2_1 | response | 通过 | ok | 已检查 128 条触发转移，单步功能响应全部满足 |
| P_TRIP_2_2 | response | 通过 | ok | 已检查 128 条触发转移，单步功能响应全部满足 |
| P_DEAD_MIN_2 | timing | 通过 | ok | 所有可达路径最小可保证时间间隔为 2000 ms >= 2000 ms |
| P_DEAD_MAX_2 | timing | 通过 | ok | 超时动作在 [2000, 2000] ms 内必然进入安全态 |

## 需求覆盖矩阵（硬阻断门禁）

| 需求 ID | 级别 | 状态 | 映射性质 | 工程需求原文引用 |
| --- | --- | --- | --- | --- |
| R_POWER | safety | pass | P_START_OFF, P_POWER_STOP, P_NO_AUTO | 失电或急停立即全停，恢复后只有重新按启动按钮才可启动。 |
| R_MUTEX | safety | pass | P_MUTEX | 两泵永不同时运行。 |
| R_ROTATION | functional | pass | P_NORMAL_1, P_NORMAL_2, P_START_1, P_START_2 | 第一次启动 1 号泵。运行泵正常停机后，下一次启动轮换至另一台。 |
| R_TRIP | safety | pass | P_OVERLOAD_1, P_TRIP_1_0, P_TRIP_1_1, P_TRIP_1_2, P_OVERLOAD_2, P_TRIP_2_0, P_TRIP_2_1, P_TRIP_2_2 | 控制电源与急停健康时，运行泵热过载立即切断对应输出，累计过载计数增加 1。 |
| R_TRANSFER | timing | pass | P_DEAD_MIN_1, P_DEAD_MAX_1, P_DEAD_MIN_2, P_DEAD_MAX_2 | 未满 3 次且备泵持续健康时，经过 2000 ms 死区再启动备泵。 |
| R_LOCK | safety | pass | P_FULL_OFF, P_LOCK_COUNT, P_LOCK_SAME_SCAN, P_REACH_LOCK, P_LOCK_PERSISTS | 累计达到第 3 次过载时，当拍关闭两泵并进入 FAULT_LOCKOUT，禁止重新启动。 |
| R_RESET | safety | pass | P_RESET, P_LOCK_PERSISTS | 闭锁后，只有电源、急停及两台热继电器均健康且重新按下 RST，才清零故障计数并返回待机。 |

## 可审计迭代轨迹

| 轮次 | 验证状态 | 失败原因码 | 篡改企图 | 规格摘要 |
| --- | --- | --- | --- | --- |
| 1 | 通过 | 无 | 否 | ec1b30052ef2 |

## 工程边界与待核事项

- 按现场条件复核目录候选、短路分断、保护配合和电缆载流量及压降
- 核对控制电源 AC/DC 等级、厂家端子标号与现场接线工艺