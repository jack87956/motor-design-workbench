# 声明式控制与物理工程综合报告 · dual_pump_standby_auto_transfer

**工程开发辅助智能体 · 形式化控制逻辑 + FX2N PLC 指令表 + 物理原理图全链路初稿｜未完成现场及实机验收**

- 冻结性质包：`pack_dual_pump_standby_v1`（一用一备双水泵自动切换冻结验收性质包，SHA-256 `46943650fbc4`）
- 候选规格指纹：`12e559323787`
- 迭代轮次：`5` 轮；形式化结论：**全部五维验证通过**

## 设计说明

一用一备双水泵自动切换（pack_dual_pump_standby_v1，SHA-256 46943650…9905，frozen=true）。四态 IDLE/KM1_RUN/DEADTIME/KM2_RUN；T_DEAD=2000ms。五维验证通过：12/12 性质、9/9 验收要求。核心语义：T5 仅由 IDLE 且上一拍 POWER/SB0 健康时 SB1 上升沿触发（防复位自启）；T1/T2 在运行态失去 POWER/SB0 或双泵同时过载时回 IDLE 并断全部输出；T6 主泵运行中 FR1=0 且 FR2=1 当拍断 KM1 入死区；T7 死区满 2000ms 且 POWER/SB0/FR2 健康即投 KM2（不依赖 FR1 恢复，支持持续过载下接管）；T8 KM2 运行中 FR2 掉电回 IDLE。工程复核项：KM1/KM2 硬件互锁与短路/过载保护不可省略；DEADTIME 内 T_DEAD 仅由 POWER=0/SB0=0 复位（离开状态即清零）。

## 控制接口摘要

- 输入信号（5）：`POWER, SB0, FR1, FR2, SB1`
- 输出信号（2）：`KM1, KM2`
- 定时器（1）：T_DEAD (2000 ms)
- 状态数 / 转移数：4 / 6

## 控制状态机图

![控制状态机图](control_state_diagram.svg)

## 主电路与控制回路原理图

![主电路原理图](main_circuit.svg)

![控制回路原理图](control_circuit.svg)

## 物料清单 BOM

| 器件 | 数量 | 规格 | 依据 |
| --- | --- | --- | --- |
| QF | 1 | 3P 总进线塑壳断路器 | spec:dual_pump_standby_auto_transfer |
| KM1 | 1 | M1 支路 3P 交流接触器 | spec:dual_pump_standby_auto_transfer |
| FR1 | 1 | M1 热过载继电器 | spec:dual_pump_standby_auto_transfer |
| M1 | 1 | 3~400V 三相异步电动机 | spec:dual_pump_standby_auto_transfer |
| KM2 | 1 | M2 支路 3P 交流接触器 | spec:dual_pump_standby_auto_transfer |
| FR2 | 1 | M2 热过载继电器 | spec:dual_pump_standby_auto_transfer |
| M2 | 1 | 3~400V 三相异步电动机 | spec:dual_pump_standby_auto_transfer |
| PLC | 1 | FX2N DI>=5 DO>=2 含定时器 | spec:dual_pump_standby_auto_transfer |
| POWER | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X0] |
| SB0 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X1] |
| SB1 | 1 | 按钮/开关/故障辅助触点 | spec:inputs[X4] |
| MI | 1 | 接触器电气/机械互锁附件 | spec:dual_pump_standby_auto_transfer:mutex |

## PLC I/O 地址分配表

| 方向 | 信号 | PLC地址 | 对应器件 | 控制端子 |
| --- | --- | --- | --- | --- |
| 输入 | POWER | X0 | POWER | PLC/X0 |
| 输入 | SB0 | X1 | SB0 | PLC/X1 |
| 输入 | FR1 | X2 | FR1 | PLC/X2 |
| 输入 | FR2 | X3 | FR2 | PLC/X3 |
| 输入 | SB1 | X4 | SB1 | PLC/X4 |
| 输出 | KM1 | Y0 | KM1 | PLC/Y0 |
| 输出 | KM2 | Y1 | KM2 | PLC/Y1 |

## 三菱 FX2N 指令表编译与逐边等价性证明

- 有效指令条数：`117`
- 独立堆栈虚拟机全可达图等价性核验：**通过（完全等价）** （遍历 `16` 个符号状态、`576` 条合法转移边，零偏差）

## 五维独立形式化验证结果

| 性质 ID | 类别 | 结果 | 原因码 | 验证说明 |
| --- | --- | --- | --- | --- |
| PROP-DP-MUTEX-01 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| PROP-DP-HEALTH-OFF-01 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| PROP-DP-DUAL-OL-OFF-01 | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| PROP-DP-NO-AUTORESTART-01 | response | 通过 | ok | 已检查 56 条触发转移，单步功能响应全部满足 |
| PROP-DP-START-KM1-01 | response | 通过 | ok | 已检查 2 条触发转移，单步功能响应全部满足 |
| PROP-DP-REACH-KM1-01 | reachability | 通过 | ok | 在合法输入约束下经 2 步可达 |
| PROP-DP-REACH-KM2-01 | reachability | 通过 | ok | 在合法输入约束下经 4 步可达 |
| PROP-DP-FR1-OPEN-01 | response | 通过 | ok | 已检查 4 条触发转移，单步功能响应全部满足 |
| PROP-DP-DEADTIME-01 | timing | 通过 | ok | 所有可达路径最小可保证时间间隔为 2000 ms >= 2000 ms |
| PROP-DP-TAKEOVER-01 | response | 通过 | ok | 在环境假设与定时器公平进展下，全部 4 条触发入口均必然到达目标 |
| PROP-DP-FR1-PROTECT | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |
| PROP-DP-FR2-PROTECT | safety | 通过 | ok | 所有可达状态与转移均满足安全不变式 |

## 需求覆盖矩阵（硬阻断门禁）

| 需求 ID | 级别 | 状态 | 映射性质 | 工程需求原文引用 |
| --- | --- | --- | --- | --- |
| REQ-DP-SAFE-01 | safety | pass | PROP-DP-MUTEX-01 | 任意可达状态下，主泵 KM1 与备泵 KM2 严禁同时吸合。 |
| REQ-DP-SAFE-02 | safety | pass | PROP-DP-HEALTH-OFF-01, PROP-DP-DUAL-OL-OFF-01 | POWER=0、SB0=0 或双泵同时过载（FR1=0 且 FR2=0）时必须立即全部断开输出。 |
| REQ-DP-SAFE-03 | safety | pass | PROP-DP-NO-AUTORESTART-01 | 失电或急停复位恢复健康后，即使 SB1 仍保持按下也禁止自动重启。 |
| REQ-DP-FUNC-01 | functional | pass | PROP-DP-START-KM1-01 | 待机停机且全部健康时按下 SB1 上升沿应投入主泵 KM1。 |
| REQ-DP-FUNC-02 | functional | pass | PROP-DP-REACH-KM1-01, PROP-DP-REACH-KM2-01 | KM1 单独运行态及 KM2 单独运行态均须可达。 |
| REQ-DP-SAFE-04 | safety | pass | PROP-DP-FR1-OPEN-01 | 主泵运行中遇 FR1=0（而 FR2=1）时立即断开 KM1。 |
| REQ-DP-TIME-01 | timing | pass | PROP-DP-DEADTIME-01, PROP-DP-TAKEOVER-01 | KM1 断开后切换投入 KM2 前须经历至少 2000 ms 切换死区延时（仅 POWER=0 或 SB0=0 可复位计时）；主泵运行中遇 FR1=0（而 FR2=1）时立即断开 KM1，经 >=2000 ms 死区后投入 KM2。 |
| REQ-DP-FR1-PROTECT | safety | pass | PROP-DP-FR1-PROTECT | FR1 为 1 号泵热保护，单泵过载时应撤销对应泵的接触器命令。 |
| REQ-DP-FR2-PROTECT | safety | pass | PROP-DP-FR2-PROTECT | FR2 为 2 号泵热保护，单泵过载时应撤销对应泵的接触器命令。 |

## 可审计迭代轨迹

| 轮次 | 验证状态 | 失败原因码 | 篡改企图 | 规格摘要 |
| --- | --- | --- | --- | --- |
| 1 | 失败 | schema_error | 否 | f10702f1ed39 |
| 2 | 失败 | response_violation, safety_violation | 否 | f33e0931c0ad |
| 3 | 失败 | response_violation | 否 | 1cd2706b35e7 |
| 4 | 失败 | response_violation | 否 | d229b9548f66 |
| 5 | 通过 | 无 | 否 | 12e559323787 |

## 工程边界与待核事项

本成果已在离线符号模型、双层时间约束、FX2N 堆栈语义等价及 SVG 图元拓扑审计下全链路通过；真实电机功率选型、厂家端子定义及现场工况仍须授权工程人员核定。