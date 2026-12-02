# 电气设计工作台

面向电气控制系统设计的课程工作台，覆盖三相电机控制与 24 V DC 离散设备控制。由任务需求起草验收性质与设备定义，再根据审核结果生成并校验控制逻辑和工程成果。

版本化控制规格通过稳定的信号和设备标识关联 I/O、BOM、图纸、FX2N 指令表和仿真。已覆盖直接启动、停稳换向、开路星三角、多电机顺序控制、反接制动及 24 V DC 开关量控制。

验证记录区分 draft（设计初稿）、checked（自动规则校核）、simulated（离线仿真验证）、externally_verified（外部工程软件验证）、approved（授权工程人员审核）。现场施工或投运须另行工程审查。
本机启动后可在终端查看访问地址。课程演示可部署到 Streamlit Community Cloud。

| 交付物 | 入口 |
|---|---|
| 智能体 | [在线演示入口（Streamlit）](https://motor-design-workbench-huu3qfspwuhegfr2dtedft.streamlit.app/)（在线生成需自填 DeepSeek API Key，内置示例与数字孪生可直接浏览）；本机运行双击“启动工作台.cmd” |
| 工具清单 | [TOOLS.md](TOOLS.md) |
| 智能体规则 | [agent_rules.md](agent_rules.md) |
| 主循环 | [agent/loop.py](agent/loop.py) |
| 实例任务和资料 | [内置案例](examples/) |
| 成果 | 运行后位于对应任务 output/版本号/。网页运行示例会复制到 tasks/，保留原始示例。 |

## 首次安装（Windows）
本机运行推荐 Python 3.13。从公网发布分支下载后，如需使用本机持久任务，可先移除 `.streamlit/public-demo`。在项目目录运行：
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m streamlit run app.py --server.address localhost
```
如下载慢可给 pip install 追加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。网页侧栏输入 DeepSeek API Key 与模型名；点击“保存到此电脑”后可由当前用户的 Windows 凭据管理器长期保存，下次可留空。命令行读取 LLM_API_KEY（或 DEEPSEEK_API_KEY）、LLM_MODEL、可选 LLM_BASE_URL 和 LLM_EXTRA_BODY。默认使用 DeepSeek 官方地址。模型名称请查[首次调用 API](https://api-docs.deepseek.com/zh-cn/)。不得将密钥放入仓库。

## 公网演示

公网在线演示地址：https://motor-design-workbench-huu3qfspwuhegfr2dtedft.streamlit.app/ （公开仓库：https://github.com/jack87956/motor-design-workbench ）。

包含 `.streamlit/public-demo` 的发布分支启用访客模式。在 Streamlit Community Cloud 选择该分支，入口填 `app.py`，Python 选 3.12，Secrets 留空。访客可以直接浏览 11 个只读示例，并在 `task_06` 至 `task_11` 操作数字孪生。访客新建的个人任务、历史版本与回收站默认通过当前浏览器 IndexedDB 增量自动同步（单浏览器上限 50 MB，刷新或重开页面自动恢复，无痕窗口天然隔离为空，可在「🗂️ 项目管理与回收站」一键清空本机缓存）；各任务输入框右侧提供按任务独立记忆的「🧠 深度思考」推理开关。

在线生成使用访客在侧栏输入的 DeepSeek API Key。默认仅在当前会话使用。勾选「在当前浏览器记住 API Key」后，浏览器保存加密记录，下次在同一浏览器配置打开时自动回填。取消勾选会删除保存的记录，点击「清除本机保存的 Key」还会清空当前会话的输入框。

浏览器回归可在启用访客模式的实例上运行，使用的都是假 Key。

```powershell
uv run --isolated --with playwright==1.65.2 python -m playwright install --only-shell chromium
uv run --isolated --with playwright==1.65.2 python scripts/check_browser_key.py http://localhost:8501
```

## 查看案例与离线复验

启动工作台后，在「内置示例」打开 `task_09_alternating_dual_pump`，可以预览原理图、清单和审计轨迹，也可以在数字孪生页步进。预览、仿真和下面的复验命令可离线完成。选择生成新方案时，工作台会另存个人任务和版本，记录任务快照、元信息及轨迹。

```powershell
python -m pytest -q
python scripts/check_examples.py
```

`check_examples.py` 用固定的历史内容摘要核查 `task_01` 到 `task_05` 的完整性，仅对历史文本统一 CRLF 和 LF。`task_06` 到 `task_11` 逐个执行交付审计，核对清单中的原始字节摘要、冻结包和运行元数据。缺件或不一致时返回非零退出码。

## 示例与评测总表

| 记录 | 运行模式 | 覆盖内容 |
|---|---|---|
| [task_01～05](examples/) | 真实模型运行，历史归档 | 正反转、星三角、直接启动、缺参补充与保护拒绝 |
| [Stage 3 评测](eval/stage3_real_runs/summary.json) | 真实模型运行 | 星三角与双电机顺序启停，含注入故障后的反例修复 |
| [task_06 双泵主备](examples/task_06_dual_pump_standby/acceptance_summary.json) | 真实模型运行 | 主泵故障后的延时切换与互锁 |
| [task_07 水箱液位](examples/task_07_tank_level_control/acceptance_summary.json) | 真实模型运行 | 进水阀独立硬切、液位报警 |
| [task_08 检修柜](examples/task_08_cabinet_door_alarm/acceptance_summary.json) | 真实模型运行 | 照明、柜门超时蜂鸣与关门复位 |
| [task_09 双泵轮换](examples/task_09_alternating_dual_pump/acceptance_summary.json) | 离线参考归档 | 交替启停、配电计算、三次过载闭锁 |
| [task_10 单向反接制动](examples/task_10_plug_braking/) | 离线参考归档 | 速度原则、串电阻制动与来源快照 |
| [task_11 双向反接制动](examples/task_11_reverse_plug_braking/) | 离线参考归档 | 双向运行、对向制动与来源快照 |

## 工程边界
离线验证和在线软件测试均属于软件层验收。真实 PLC 下载联调、样机运行、厂家端子接线和现场保护配合需分别验收。元器件数据见 `data/catalog.json`，课程依据见 `knowledge/`。缺少现场短路电流或导线敷设资料时，器件和电缆规格标为待核。

默认模型和请求参数来自 data/deepseek.json，可用环境变量覆盖。使用 DeepSeek 官方地址时，首次验收默认关闭思考模式；自定义服务地址默认使用空的额外请求参数。字段依据见 [DeepSeek 官方说明](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)。

声明式控制可离线验证星三角的互锁、转换死区及反馈超时，并导出 FX2N 指令表。S7-1200 的原有单机流程交付逻辑 I/O 表。目标型号的内部地址、扫描标志、输出接口和接线须在实际工程中核对。


### 复核和迭代

`design_model.json` 记录模型内容摘要和上一版初稿的版本关系。修改需求后生成的新 I/O、BOM、扫描模型、指令草稿及校核记录写入新版本目录。以 `python eval/run_eval.py` 检查十个固定离线场景。

## Stage 2 工程模型与图纸

Stage 2 的直接启动和正反转版本在 `design_model.json` 中同时保存控制 IR 和物理工程模型 `engineering`。模型用设备、部件、端子、网络和导线的稳定 ID 表达连接，`bindings` 关联 PLC 地址与物理接口、反馈触点或线圈。当前声明式流程在独立的 `engineering_model.json` 中保存工程模型。

每张 SVG 的 data-device、data-part、data-pin、data-wire 可对应到模型。图上交叉线不表示连接；导线按端点和网络 ID 识别。功能端号可修改 label 并保留稳定 ID。录入 manufacturer_terminal 时须填写 source、conditions，图纸与接线表会显示所录端号并标记资料待核。

已有 Stage 2 版本可在项目根目录离线修订（将 V1 和 V2 替换为版本目录，V2 须为新路径）：

```bash
python scripts/project_revision.py verify V1
python scripts/project_revision.py extract V1 edit.json
# 修改 edit.json 中的功能端号或连接，保留对象 ID
python scripts/project_revision.py revise V1 edit.json V2
python scripts/project_revision.py verify V2
```

V2 保存全部重新生成的成果及 change_set.json，可查看变更对象、前后值和需复核的关联对象。deliverables.json 记录版次与文件摘要。对调图纸、删改清单或变更后沿用旧校核时，校验会报错。校验分为模型与图纸结构一致性、布尔扫描逻辑仿真和范围有限的电气规则核对。厂家端子适配、现场工况、外部软件验证和授权审核须另行记录。

## Stage 2.1 与 Stage 3：SVG 独立几何校验与通用声明式控制逻辑验证

- **Stage 2.1（SVG 几何与导线拓扑校验）**：`tools/svg_geometry.py` 与 `tools/project_audit.py` 独立解析 `<path>` 绝对线段与 `<polyline>` 折线拓扑，按实际视觉几何验证 `no/nc/coil/thermal/breaker/terminal_link/driver` 符号与模型一致（禁止仅信 `data-kind`），拦截导线误穿无关端子、跨网共线重叠与跨网交点误放结点，同时放行合法不同网正交跨线。
- **Stage 3（无模板声明式控制逻辑 + 独立五维验证 + 反例自修复）**：
  - 通用引擎（`tools/control_spec.py`、`tools/control_exec.py`、`tools/control_verify.py`、`tools/control_repair.py`）零控制模板分支，支持任意声明式定时有限状态机控制规格；
  - 独立五维验证：安全不变式、满足环境约束的合法输入可达性、带环境假设与定时器公平进展的有界功能响应、双层时间约束（非确定性到期逻辑层 + Fresh-Timer Dijkstra 物理最短时间下界与超时窗口检查）、以及关键安全需求未映射即阻断的需求覆盖硬门禁；
  - **已接入统一智能体主循环与 Streamlit 工作台**：智能体新增 `list_property_packs`、`verify_control_spec`、`export_control_spec` 工具；在统一「新建任务」页可直接让智能体自动判断，或可选挂载内置冻结性质包（如双电机顺序启停 `pack_dual_motor_seq_v1`、开路星三角 `pack_star_delta_v1`）及上传自定义冻结 JSON 性质包，支持“保存并立即生成”，原地展示模型驱动状态机图 `control_state_diagram.svg`、完整审计轨迹与一键“注入缺陷 → 抓反例 → AI 修复”现场演示。
  - 离线实测与真实 DeepSeek 验收入口：`python scripts/run_stage3_eval.py --scenarios star_delta dual_motor_seq --inject-fault-repair`。

## Stage 4 双泵主备切换验收

工作台可为没有匹配性质包的任务起草验收规则，待用户审核冻结后再生成控制规格。统一的工程模型生成主电路、控制回路、状态机图、BOM、I/O 和接线表，并导出通过项目内离线等价检查的 FX2N 指令表。现场器件规格与厂家软件编译、下载另行验证。

[双泵真实案例](examples/task_06_dual_pump_standby/) 保存原始草案和真实模型的最终成果。脚本测试冻结方式、草案与冻结后的摘要记录于 `pack_review.json`。在本次验收中，最终通过 12 项性质，FX2N 指令表在离线模型中核对了 576 条转移。[验收摘要](examples/task_06_dual_pump_standby/acceptance_summary.json)

从项目根目录启动一项新的真实验收。

```powershell
python scripts/run_stage4_eval.py --out eval/stage4_new_run --no-install
```

首次运行生成草案及其摘要。人工核对草案后，把其摘要替换到以下命令。若编辑了草案，可用 `--review-pack` 指向编辑后的 JSON，再运行一次取得新版摘要。中断后用同一目录重试，已保存的草案、冻结审核记录和历史版本可以用于续跑。

```powershell
python scripts/run_stage4_eval.py --out eval/stage4_new_run --approve-sha256 填写审核版摘要 --no-install
```

自动技术验收可用 `--scripted-review` 代替人工确认参数，记录会标为脚本测试。省略 `--no-install` 时，成功结果会复制到独立的工作台任务，供预览和下载。

## 24 V DC 离散设备控制

新建任务时选择「自动判断」，在设计要求里说明电源、控制器、输入接点、负载及动作条件。工作台根据任务填写设备定义与逻辑验收条款。在「待确认设备与接线」里核对常开或常闭接点、各负载和独立切断条件，确认冻结后会生成状态机、主回路和控制回路原理图、清单、接线表及 FX2N 指令表。

同一套工具可组合常开和常闭干接点输入、两端直流电磁阀、灯、报警器及继电器线圈。每个输出经中间继电器驱动独立保护支路，设备与连接数据用于绘图和表格。要求硬切的输出还会增加一项 PLC 命令约束。FX2N 的 X/Y 地址使用八进制。[三菱官方地址说明](https://fa-faq.mitsubishielectric.com/faq/show/24868)

| 真实 DeepSeek 验收任务 | 核对内容 | 记录 |
|---|---|---|
| [水箱液位控制](examples/task_07_tank_level_control/task.md) | 进水阀独立硬切，报警跟随高液位 | [验收摘要](examples/task_07_tank_level_control/acceptance_summary.json) |
| [检修柜照明与柜门报警](examples/task_08_cabinet_door_alarm/task.md) | 照明与蜂鸣分支、2000 ms 连续开门延时、关门复位 | [验收摘要](examples/task_08_cabinet_door_alarm/acceptance_summary.json) |

两例保存模型原始草案、自动化验收的审核改动、冻结包、真实调用轨迹与最终成果。FX2N 校验在项目自带的离线模型中进行。现场接线需核对 PLC 完整型号、负载电流、端号和接点条件。[三菱 FX2N 硬件手册](https://dl.mitsubishielectric.com/dl/fa/document/manual/plc_fx/jy992d66301/jy992d66301s.pdf)

目前支持上述离散控制与原有电机拓扑。模拟量调节、变频和通信系统需要相应的器件模型、电路综合规则与验证工具。

## Stage 5 有界计数器、状态机耦合多电机配电选型与交互式数字孪生仿真台

在保持 `stage-4` 全部能力与既有测试零回归的基础上，Stage 5 补齐了面向本科毕业设计全链路的三大核心升级：

1. **有界计数器（`C0..C31`，`1 <= preset <= 32`）与 FX2N 上升沿语义离线等价检查**：
   - `tools/control_spec.py`、`tools/control_exec.py`、`tools/control_verify.py` 原生支持 `counters`、`inc_counters`、`reset_counters` 与 `counters_done` / `counters_not_done` 守卫（支持奇偶轮换与累计故障闭锁）；
   - `tools/fx2n_stage3.py` 编译为三菱 `OUT C0 K3` / `RST C0`。独立虚拟机比较可达逻辑态和上一拍线圈态，能检出连续两拍无回零造成的丢计数及预置值篡改。
2. **状态机可达图驱动的多电机分级配电计算与目录选型（`tools/motor_sizing.py`）**：
   - 性质包可选声明 `motors` 铭牌与原文引文依据，自动遍历可达态集合求取最大并发持续母排电流 $I_{\text{bus,cont}}$ 与错峰启动冲击尖峰 $I_{\text{peak}}$（如互斥双泵自动按单台 `15.2 A` 而非 `30.4 A` 选总开关）；
   - 自动给出每支路接触器、热继电器（保留目录缺口提示）、支路断路器、参考线径与总进线塑壳断路器选型，并写入 `engineering_model.json["sizing"]`、BOM 与《多电机分级配电与并发负载计算书》。
3. **基于真实网表导通求解的交互式数字孪生仿真台（`tools/digital_twin.py` + `app.py`）**：
   - 在任意 Stage 3/4/5 成果页新增 **「⚡ 交互式数字孪生仿真台」** 标签页，支持开关拨动、点动按钮脉冲、热过载/急停故障注入与毫秒时钟推进/一键快进至定时器到期；
   - 依据 `engineering_model.json` 执行两阶段真实图连通导通求解（硬接线急停/过载/高液位常闭切断优先于软件输出），纯内存同步高亮状态机、主电路与控制回路三张 SVG（零改动磁盘归档文件）。
4. **旗舰综合案例（`examples/task_09_alternating_dual_pump/`）**：
   - 演示两台 `7.5 kW / 380 V / 15.2 A` 水泵奇偶交替轮换 + 过载 `2000 ms` 死区切换 + 累计 3 次过载当拍闭锁复位；
   - 运行离线参考验收或断点续跑真实 DeepSeek 验收：
     ```powershell
     python scripts/run_stage5_eval.py --offline-reference
     python scripts/run_stage5_eval.py --real --out eval/stage5_real_runs
     ```
     （[验收摘要](examples/task_09_alternating_dual_pump/acceptance_summary.json) 如实记录运行模式 `offline_reference` 或 `real`。）
