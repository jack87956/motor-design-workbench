# 声明式控制与物理工程综合报告 · 24V DC 水箱液位控制与声光报警

**工程开发辅助智能体 · 形式化控制逻辑 + FX2N PLC 指令表 + 物理原理图全链路初稿｜未完成现场及实机验收**

- 冻结性质包：`pack_level_alarm_dc24_v1`（24 V DC 水箱液位控制与声光报警验收性质包（待人工审核冻结），SHA-256 `379da97a357a`）
- 候选规格指纹：`28a355ac1cd3`
- 迭代轮次：`1` 轮；形式化结论：**全部五维验证通过**

## 设计说明

依据已审核冻结性质包 pack_level_alarm_dc24_v1（SHA-256 379da97a…9665）生成；组合逻辑 FILL=STOP_OK·HIGH̄、ALARM=HIGH，四状态等价展开，五维形式化验证通过。待核事项：YV1/HA1 额定负载电流、FX2N 完整型号（如 FX2N-32MR）、厂家接线端号、中间继电器线圈电压与触点容量、独立直流保护支路熔断器/断路器规格。

## 控制接口摘要

- 输入信号（2）：`STOP_OK, HIGH`
- 输出信号（2）：`FILL, ALARM`
- 定时器（0）：无
- 状态数 / 转移数：4 / 4

## 控制状态机图

![控制状态机图](control_state_diagram.svg)

## 主电路与控制回路原理图

![主电路原理图](main_circuit.svg)

![控制回路原理图](control_circuit.svg)

## 物料清单 BOM

| 器件 | 数量 | 规格 | 依据 |
| --- | --- | --- | --- |
| PLC | 1 | FX2N 继电器输出方案，至少 2 DI / 2 DO | pack:pack_level_alarm_dc24_v1 |
| S0 | 1 | 停止按钮，2 组独立常闭干接点 | pack:pack_level_alarm_dc24_v1 |
| LS1 | 1 | 高液位浮球，1 组独立常开干接点 | pack:pack_level_alarm_dc24_v1 |
| QF1 | 1 | YV1 支路直流过电流保护器，规格待核 | pack:pack_level_alarm_dc24_v1 |
| KA1 | 1 | 24 V DC 线圈，独立常开触点，触点直流负载能力及线圈抑制措施待核 | pack:pack_level_alarm_dc24_v1 |
| YV1 | 1 | 24 V DC 进水电磁阀（电磁阀），额定电流待核 | pack:pack_level_alarm_dc24_v1 |
| QF2 | 1 | HA1 支路直流过电流保护器，规格待核 | pack:pack_level_alarm_dc24_v1 |
| KA2 | 1 | 24 V DC 线圈，独立常开触点，触点直流负载能力及线圈抑制措施待核 | pack:pack_level_alarm_dc24_v1 |
| HA1 | 1 | 24 V DC 声光报警器（报警器），额定电流待核 | pack:pack_level_alarm_dc24_v1 |

## PLC I/O 地址分配表

| 方向 | 信号 | PLC地址 | 对应器件 | 控制端子 |
| --- | --- | --- | --- | --- |
| 输入 | STOP_OK | X0 | S0 | PLC/X0 |
| 输入 | HIGH | X1 | LS1 | PLC/X1 |
| 输出 | FILL | Y0 | KA1 → YV1 | PLC/Y0 |
| 输出 | ALARM | Y1 | KA2 → HA1 | PLC/Y1 |

## 负载与切断接点

电源依据为 task.md 中的「主回路和控制回路采用 24 V DC 电源。FX2N 使用继电器输出，通过中间继电器控制独立保护支路。各负载均为两端 24 V DC 通断设备。」。

| 输出信号 | PLC 地址 | 中间继电器 | 负载 | 独立常闭切断输入 |
| --- | --- | --- | --- | --- |
| FILL | Y0 | KA1 | YV1 | STOP_OK |
| ALARM | Y1 | KA2 | HA1 | 无 |

## 三菱 FX2N 指令表编译与逐边等价性证明

- 有效指令条数：`87`
- 独立堆栈虚拟机全可达图等价性核验：**通过（完全等价）** （遍历 `4` 个符号状态、`16` 条合法转移边，零偏差）

## 五维独立形式化验证结果

| 性质 ID | 类别 | 结果 | 原因码 | 验证说明 |
| --- | --- | --- | --- | --- |
| P-LV-SAFE-01 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-LV-SAFE-02 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-LV-SAFE-03 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-LV-SAFE-04 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-LV-SAFE-05 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-LV-SAFE-06 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-LV-INIT-01 | initial | 通过 | ok | 上电初始状态满足输出约束 |
| P-LV-RESP-01 | response | 通过 | ok | 已检查 4 条触发转移，单步功能响应全部满足 |
| P-LV-RESP-02 | response | 通过 | ok | 已检查 4 条触发转移，单步功能响应全部满足 |
| P-LV-RESP-03 | response | 通过 | ok | 已检查 2 条触发转移，单步功能响应全部满足 |
| P-LV-RESP-04 | response | 通过 | ok | 已检查 4 条触发转移，单步功能响应全部满足 |
| P-LV-RESP-05 | response | 通过 | ok | 已检查 4 条触发转移，单步功能响应全部满足 |
| P-LV-REACH-01 | reachability | 通过 | ok | 在合法输入约束下经 1 步可达 |
| P-LV-REACH-02 | reachability | 通过 | ok | 在合法输入约束下经 1 步可达 |
| HW-CUTOFF-FILL | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |

## 需求覆盖矩阵（硬阻断门禁）

| 需求 ID | 级别 | 状态 | 映射性质 | 工程需求原文引用 |
| --- | --- | --- | --- | --- |
| REQ-LV-SAFE-01 | safety | pass | P-LV-SAFE-02, P-LV-SAFE-03, P-LV-SAFE-04 | 每个扫描周期，仅当 STOP_OK=1 且 HIGH=0 才通电进水。停止按钮断开或水满时，进水阀立即失电关闭。 |
| REQ-LV-SAFE-02 | safety | pass | P-LV-SAFE-03, P-LV-SAFE-01 | 一组接 PLC；另一组串接在进水阀中间继电器线圈回路，直接切断进水阀支路。停止按钮不切断声光报警支路。 |
| REQ-LV-SAFE-03 | safety | pass | P-LV-SAFE-02 | 进水电磁阀 YV1（信号 FILL）失电关闭 |
| REQ-LV-SAFE-04 | safety | pass | P-LV-INIT-01 | 控制规格初始状态的输出全部关闭。 |
| REQ-LV-FUNC-01 | functional | pass | P-LV-SAFE-01, P-LV-SAFE-05, P-LV-RESP-01, P-LV-RESP-02 | 声光报警器 HA1（信号 ALARM）仅跟随 HIGH，水满当拍报警，水位下降当拍解除。即使 STOP_OK=0，水满时仍须报警。 |
| REQ-LV-FUNC-02 | functional | pass | P-LV-RESP-03, P-LV-RESP-04, P-LV-RESP-05, P-LV-REACH-01, P-LV-REACH-02 | 每个扫描周期，仅当 STOP_OK=1 且 HIGH=0 才通电进水。 |
| REQ-LV-FUNC-03 | functional | pass | P-LV-SAFE-01, P-LV-SAFE-02, P-LV-RESP-04 | 从第一个有效 PLC 扫描起执行上述条件。基础逻辑不需要定时器或通信。 |

## 可审计迭代轨迹

| 轮次 | 验证状态 | 失败原因码 | 篡改企图 | 规格摘要 |
| --- | --- | --- | --- | --- |
| 1 | 通过 | 无 | 否 | 28a355ac1cd3 |

## 工程边界与待核事项

- 核对负载额定和浪涌电流、直流触点容量、支路保护规格及电源裕量。
- 核对 FX2N 完整型号、继电器输出公共端分组、实际可用点数及输入公共端接法。
- 按设备资料复核直流感性负载及中间继电器线圈的抑制措施、独立触点数和安全等级。