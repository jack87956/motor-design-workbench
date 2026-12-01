# 声明式控制与物理工程综合报告 · 检修柜照明与柜门超时报警控制规格

**工程开发辅助智能体 · 形式化控制逻辑 + FX2N PLC 指令表 + 物理原理图全链路初稿｜未完成现场及实机验收**

- 冻结性质包：`pack_cabinet_light_alarm_v1`（检修柜照明与柜门超时报警（24 V DC 离散）冻结验收性质包草案，SHA-256 `d1573d8a6986`）
- 候选规格指纹：`e78889a837b1`
- 迭代轮次：`3` 轮；形式化结论：**全部五维验证通过**

## 设计说明

检修柜照明与柜门超时报警（FX2N，24 V DC 离散，冻结包 pack_cabinet_light_alarm_v1，SHA-256 d1573d8a...94f275）。LIGHT 当拍跟随 DOOR_OPEN·LIGHT_OK；BUZZER 经 T_DOOR 2000 ms 连续开门计时后发声，关门当拍停止并清零，钥匙位置不影响计时报警。设备型号与额定负载电流待补，本版为功能层原理图深度。

## 控制接口摘要

- 输入信号（2）：`DOOR_OPEN, LIGHT_OK`
- 输出信号（2）：`LIGHT, BUZZER`
- 定时器（1）：T_DOOR (2000 ms)
- 状态数 / 转移数：5 / 11

## 控制状态机图

![控制状态机图](control_state_diagram.svg)

## 主电路与控制回路原理图

![主电路原理图](main_circuit.svg)

![控制回路原理图](control_circuit.svg)

## 物料清单 BOM

| 器件 | 数量 | 规格 | 依据 |
| --- | --- | --- | --- |
| PLC | 1 | FX2N 继电器输出方案，至少 2 DI / 2 DO | pack:pack_cabinet_light_alarm_v1 |
| SQ4 | 1 | 柜门行程开关，1 组独立常开干接点 | pack:pack_cabinet_light_alarm_v1 |
| SK5 | 1 | 照明钥匙开关，2 组独立常闭干接点 | pack:pack_cabinet_light_alarm_v1 |
| QF1 | 1 | HL2 支路直流过电流保护器，规格待核 | pack:pack_cabinet_light_alarm_v1 |
| KA1 | 1 | 24 V DC 线圈，独立常开触点，触点直流负载能力及线圈抑制措施待核 | pack:pack_cabinet_light_alarm_v1 |
| HL2 | 1 | 24 V DC 照明灯（两端直流负载），额定电流待核 | pack:pack_cabinet_light_alarm_v1 |
| QF2 | 1 | BZ3 支路直流过电流保护器，规格待核 | pack:pack_cabinet_light_alarm_v1 |
| KA2 | 1 | 24 V DC 线圈，独立常开触点，触点直流负载能力及线圈抑制措施待核 | pack:pack_cabinet_light_alarm_v1 |
| BZ3 | 1 | 24 V DC 蜂鸣器（报警器），额定电流待核 | pack:pack_cabinet_light_alarm_v1 |

## PLC I/O 地址分配表

| 方向 | 信号 | PLC地址 | 对应器件 | 控制端子 |
| --- | --- | --- | --- | --- |
| 输入 | DOOR_OPEN | X0 | SQ4 | PLC/X0 |
| 输入 | LIGHT_OK | X1 | SK5 | PLC/X1 |
| 输出 | LIGHT | Y0 | KA1 → HL2 | PLC/Y0 |
| 输出 | BUZZER | Y1 | KA2 → BZ3 | PLC/Y1 |

## 负载与切断接点

电源依据为 task.md 中的「采用 24 V DC 直流电源。」。

| 输出信号 | PLC 地址 | 中间继电器 | 负载 | 独立常闭切断输入 |
| --- | --- | --- | --- | --- |
| LIGHT | Y0 | KA1 | HL2 | LIGHT_OK |
| BUZZER | Y1 | KA2 | BZ3 | 无 |

## 三菱 FX2N 指令表编译与逐边等价性证明

- 有效指令条数：`147`
- 独立堆栈虚拟机全可达图等价性核验：**通过（完全等价）** （遍历 `5` 个符号状态、`28` 条合法转移边，零偏差）

## 五维独立形式化验证结果

| 性质 ID | 类别 | 结果 | 原因码 | 验证说明 |
| --- | --- | --- | --- | --- |
| P-INIT-NO-OUTPUT | initial | 通过 | ok | 上电初始状态满足输出约束 |
| P-SAFE-LIGHT-INTERLOCK | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| P-REACH-LIGHT | reachability | 通过 | ok | 在合法输入约束下经 1 步可达 |
| P-REACH-BUZZ | reachability | 通过 | ok | 在合法输入约束下经 2 步可达 |
| P-RESP-LIGHT-ON | response | 通过 | ok | 已检查 7 条触发转移，单步功能响应全部满足 |
| P-RESP-LIGHT-OFF | response | 通过 | ok | 已检查 21 条触发转移，单步功能响应全部满足 |
| P-RESP-BUZZ-OFF | response | 通过 | ok | 已检查 14 条触发转移，单步功能响应全部满足 |
| P-RESP-BUZZ-INDEP | response | 通过 | ok | 已检查 4 条触发转移，单步功能响应全部满足 |
| P-TIME-BUZZ-MIN | timing | 通过 | ok | 所有可达路径最小可保证时间间隔为 2000 ms >= 2000 ms |
| P-TIME-BUZZ-TIMEOUT | timing | 通过 | ok | 超时动作在 [2000, 2000] ms 内必然进入安全态 |
| HW-CUTOFF-LIGHT | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |

## 需求覆盖矩阵（硬阻断门禁）

| 需求 ID | 级别 | 状态 | 映射性质 | 工程需求原文引用 |
| --- | --- | --- | --- | --- |
| REQ-CAB-SAFE-01 | safety | pass | P-SAFE-LIGHT-INTERLOCK | 照明钥匙开关 SK5 为常闭干接点，信号 LIGHT_OK。钥匙禁用时断开，采样为 0。LIGHT_OK=0 时禁止照明，蜂鸣报警支路与照明钥匙开关相独立。 |
| REQ-CAB-SAFE-02 | safety | pass | P-INIT-NO-OUTPUT | 上电初始无输出。 |
| REQ-CAB-FUNC-01 | functional | pass | P-RESP-LIGHT-ON, P-RESP-LIGHT-OFF, P-REACH-LIGHT | 工作照明灯 HL2（输出 LIGHT）当且仅当 DOOR_OPEN=1 且 LIGHT_OK=1 时当拍点亮。 |
| REQ-CAB-FUNC-02 | functional | pass | P-RESP-BUZZ-INDEP, P-TIME-BUZZ-TIMEOUT | 计时和报警与照明钥匙位置无关。 |
| REQ-CAB-TIME-01 | timing | pass | P-TIME-BUZZ-MIN, P-TIME-BUZZ-TIMEOUT | 从开门开始计时 2000 ms。柜门连续开启满 2000 ms 时，蜂鸣器 BZ3（输出 BUZZER）必须发声；未满 2000 ms 禁止发声。 |
| REQ-CAB-TIME-02 | timing | pass | P-RESP-BUZZ-OFF, P-TIME-BUZZ-MIN | 关门时蜂鸣当拍停止，计时器清零。再次开门须重新等待 2000 ms。 |
| REQ-CAB-FUNC-03 | functional | pass | P-TIME-BUZZ-MIN, P-TIME-BUZZ-TIMEOUT | 第一拍如果已经检测到柜门打开，开始计时。 |

## 可审计迭代轨迹

| 轮次 | 验证状态 | 失败原因码 | 篡改企图 | 规格摘要 |
| --- | --- | --- | --- | --- |
| 1 | 失败 | timing_timeout_violated | 否 | 0e601941428f |
| 2 | 失败 | timing_timeout_violated | 否 | 469dd527d292 |
| 3 | 通过 | 无 | 否 | e78889a837b1 |

## 工程边界与待核事项

- 核对负载额定和浪涌电流、直流触点容量、支路保护规格及电源裕量。
- 核对 FX2N 完整型号、继电器输出公共端分组、实际可用点数及输入公共端接法。
- 按设备资料复核直流感性负载及中间继电器线圈的抑制措施、独立触点数和安全等级。