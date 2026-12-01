# Stage 5 工程开发与验收技术规范（Codex 执行任务书）

> **定位**：面向“本科顶尖毕业设计”的 Stage 5 完整升级包，在已有 `stage-4`（`55242a9`）高可信神经符号闭环（165 passed）基础上，实现三大高含金量能力：
> 1. **有界计数器（`Counter C0..Cn`）全链路支持**（形式化验证 + 三菱 FX2N 真实上升沿硬件等价证明）；
> 2. **状态机可达图驱动的多电机分级配电计算与目录选型**（铭牌电流 + 并发负载分析 + `QF/KM/FR/线径` 选型）；
> 3. **基于真实网表导通求解的网页交互式数字孪生仿真台**（开关/过载注入/毫秒时钟推进 + 三图实时高亮）。

---

## 0. 仓库环境、Git 纪律与绝不可破坏的既有不变量

### 0.1 运行环境
- **仓库根目录**：`.`
- **唯一指定 Python 解释器**：`.venv/Scripts/python.exe`
  - 静态检查：`python -m ruff check --select F`
  - 全量测试：`python -m pytest -q`

### 0.2 Git 分支与提交纪律
- 从当前 `stage-4`（`55242a9`）切出新分支 **`stage-5`** 开发：`git checkout -b stage-5 stage-4`。
- **禁止改动**历史分支与标签：`stage-2`、`stage-2.1`、`stage-3`、`stage-4`、`stage2-B`、`stage2.1`、`stage3-integrated`、`stage4-accepted`。
- Windows 下 `examples/task_01..05/output/*` 可能因换行符显示 modified；**严禁使用 `git add -A` 或 `git add .`**，必须逐个显式 `git add <file>` 仅提交 Stage 5 新增或修改的文件。

### 0.3 绝不可破坏的既有代码契约（踩坑预警）
1. **165 项既有单测零回归**：全部既有测试必须保持通过，`0 failed, 0 skipped`。
2. **`data/catalog.json` 原表不可改项**：`tests/test_catalog.py` 显式断言 `CAT["relay"]` 存在 `(18, 23)` 缺口和 `(12, 13)` 重叠，严禁修改现有 `contactor` 或 `relay` 数组条目；新增的断路器/铜芯导线表请作为新顶层键（如 `"motor_breaker"`、`"main_breaker"`、`"copper_wire"`）追加，或放在 `tools/motor_sizing.py` 内置目录中。
3. **`TOOLS.md` 与 `agent/registry.py` 强一致**：`tests/test_design.py:97` 校验 `all("## " + name in doc for name in SPECS)`，任何新工具都必须在 `TOOLS.md` 补写对应 `## <tool_name>` 章节。
4. **SVG 独立几何与拓扑审计契约**（`tools/project_audit.py`、`tools/svg_geometry.py`）：
   - 归档 SVG 中 `<g data-part="...">` 内的 `<text class="device">` 与 `<text class="part">` 文本必须与模型严格一致；
   - `<circle>` 仅允许用于端子圆（`<g data-pin>` 内）或同网汇合结点（`data-junction`）；装饰性圆形（电机符号等）必须用 `<path>` 圆弧绘制。
5. **归档文件 SHA-256 不可变**：交互式数字孪生仿真台只能对内存中的 SVG 字符串叠加高亮，**严禁修改** `output/<version>/` 下已落盘的 `main_circuit.svg`、`control_circuit.svg`、`control_state_diagram.svg` 或 `deliverables.json`。
6. **诚实运行模式标记**：DeepSeek API 账号曾出现 402 余额不足；新增 `scripts/run_stage5_eval.py` 必须同时支持 `--offline-reference`（确定性离线验收）和 `--real`（有余额时真实模型断点续跑），且 `run_meta.json` / `acceptance_summary.json` 必须如实记录 `mode`（**严禁在离线模式伪造 `mode: "real"`**）。

---

## 1. 模块一：有界计数器（`Counter C0..Cn`）全链路支持

### 1.1 Schema 扩展（`tools/control_spec.py`、`agent/registry.py`、`tools/pack_drafting.py`）
保持 `schema_version = 1` 向后兼容（未声明 `counters` 时默认为空数组 `[]`）：

- **顶层可选字段 `counters`**：
  ```json
  "counters": [
    {"id": "C_ALT", "preset": 2, "description": "停机奇偶轮换计数"},
    {"id": "C_FAULT", "preset": 3, "description": "连续过载闭锁计数"}
  ]
  ```
  - 校验规则：`id` 为非空不重复字符串，不得与 `inputs`/`outputs`/`timers` 重名；`preset` 必须为整数且满足 **`1 <= preset <= 32`**（强有界，防状态空间爆炸）。
- **转移对象可选动作字段**：
  - `"inc_counters": ["C_FAULT"]`：转移触发时对应计数器饱和加 1：`min(cur + 1, preset)`；
  - `"reset_counters": ["C_ALT"]`：转移触发时对应计数器清零为 `0`；
  - 校验规则：引用的 ID 必须已在顶层 `counters` 声明；**禁止同一条转移在 `inc_counters` 与 `reset_counters` 中同时包含同一个计数器**。
- **转移 `guard` 新增可选字段**：
  - `"counters_done": ["C_FAULT"]`（当前计数值 `>= preset`）
  - `"counters_not_done": ["C_FAULT"]`（当前计数值 `< preset`）
- **`eval_expr` 新增可选谓词**（`tools/control_spec.py`）：
  - `{"counter_done": "C_FAULT"}`
  - `{"counter_eq": ["C_FAULT", 2]}`
  - `{"counter_at_least": ["C_FAULT", 1]}`
  - `eval_expr` 函数签名增加可选关键字参数 `counters=None`（默认 `{}`，向后兼容所有旧调用方）。
- 同步更新 `agent/registry.py` 中的 `CONTROL_SPEC_SCHEMA` 与 `GUARD_SCHEMA`，使 DeepSeek 工具调用能通过本地 `jsonschema` 校验。

### 1.2 执行器与五维形式化验证扩展（`tools/control_exec.py`、`tools/control_verify.py`）
- **`normalize_spec(spec)`**：新增 `counter_order: tuple[str, ...]` 与 `counters: dict[id -> {id, preset, description}]`；每条归一化转移新增 `inc_counters: frozenset[str]`、`reset_counters: frozenset[str]`，守卫新增 `counters_done`、`counters_not_done`。
- **`initial_config(norm_spec)`**：返回 4 元组 `(init_state, frozenset(), init_timers, init_counters)`，其中 `init_counters = tuple(0 for _ in norm_spec["counter_order"])`。
- **`step_scan(...)`**：增加参数 `counter_tuple=()`（若未传且 `counter_order` 为空则默认 `()` 保持向后兼容）：
  1. 守卫 `_guard_satisfied` 传入 `counter_map = {cid: (val, preset)}` 检查 `counters_done` / `counters_not_done`；
  2. 转移命中时更新计数器：`reset_counters` 归 `0`，`inc_counters` 饱和加 1 `min(val + 1, preset)`，其余保持原值；
  3. 返回扩展（建议返回 6 元组或在 `step_scan` 保持清晰内部契约并同步更新全部调用点：`control_exec.py`、`control_verify.py`、`fx2n_stage3.py`）。
- **`build_reachable_graph(...)`**：符号图节点扩展为 `(state_id, prev_inputs, timer_tuple, counter_tuple)`；`reconstruct_trace` 与 `run_trace` 每步输出增加 `"counters": {cid: val}` 字段。
- **`control_verify.py`**：`_edge_eval_kwargs` 与 `_node_eval_kwargs` 透传 `counters` 字典（`{cid: val}` 及完成态判定）；确认安全不变式、可达性、响应性、Fresh-Timer Dijkstra 双层时间验证均在带 `counter_tuple` 的可达图上完整运行无回归。
- **`control_diagram.py`**：标题摘要补充 `计数器 {len(norm['counter_order'])}`；转移标签 `_guard_summary` 展示 `counters_done`/`counters_not_done` 及 `+C0` / `↺C0` 计数动作。

### 1.3 三菱 FX2N 计数器编译与硬件上升沿等价证明（`tools/fx2n_stage3.py`）
- **软元件映射（`allocate_fx2n_map`）**：
  - 计数器分配 `C0..C31`（`"counters": {cid: {"device": f"C{i}", "preset": preset, "inc_bit": f"M{250 + i}", "rst_bit": f"M{280 + i}"}}`）。
- **FX2N 编译指令**：
  - 守卫条件：`counters_done` → `AND C{i}`；`counters_not_done` → `ANI C{i}`。
  - 转移更新阶段：
    - 汇总所有触发 `reset_counters` 含 `cid` 的 `M_trig_*` → `OUT M_rst` → `LD M_rst / RST C{i}`；
    - 汇总所有触发 `inc_counters` 含 `cid` 的 `M_trig_*` → `OUT M_inc` → `LD M_inc / OUT C{i} K{preset}`。
- **核心硬件真实性要求（`simulate_fx2n_scan` & `verify_fx2n_equivalence`）**：
  - 真实三菱 FX2N 的 `OUT C{i} K{n}` 仅在**线圈输入从 `0 → 1` 上升沿**递增（饱和至 `n`），若连续两拍保持 `1 → 1` 不会再次递增；`RST C{i}` 将当前值归 0 并清除完成位。
  - `parse_fx2n_il` 解析 `OUT C0 K3` 与 `RST C0`；`simulate_fx2n_scan` 维护 `counter_vals: dict[str, int]`、`counter_presets: dict[str, int]` 与 `counter_prev_coil: dict[str, bool]`，读 `C{i}` 触点返回 `counter_vals[C{i}] >= counter_presets[C{i}]`。
  - **关键等价证明要求**：在 `verify_fx2n_equivalence` 中，不仅比对 `(next_state, next_outputs, next_timers)`，还逐边比对 `next_counters`！而且在扫描前将 `counter_prev_coil` 按上一可达边是否刚驱动过 `M_inc` 初始化（或对 `verify_fx2n_equivalence` 增加相邻两步脉冲保持检查）：**如果某规格允许连续两拍不回零驱动同一个 `inc_counters` 导致真实 FX2N 硬件丢脉冲，等价证明必须报 `equivalent = False` 并给出失配边**；同时篡改 `OUT C0 K3` 的 `K` 值或删除 `RST C0` 必须立即被 `verify_fx2n_equivalence` 与 `inspect_control_deliverables` 拦截！

---

## 2. 模块二：状态机耦合的多电机分级配电计算与目录选型

### 2.1 新增模块 `tools/motor_sizing.py`
建立确定性多电机配电计算与目录选型引擎，**严格向后兼容**：

1. **性质包可选 `motors` 字段契约**（在 `tools/pack_drafting.py` 校验，`tools/control_hardware.py` 或 `tools/motor_sizing.py` 核验原文引文）：
   ```json
   "motors": [
     {
       "id": "M1",
       "outputs": ["KM1"],
       "power_kw": 7.5,
       "voltage_v": 380,
       "current_a": 15.2,
       "efficiency": null,
       "cos_phi": null,
       "start_factor": 6.5,
       "evidence": {"file": "task.md", "quote": "7.5 kW / 380 V / 15.2 A"}
     }
   ]
   ```
   - `outputs` 必须引用已声明的 `required_outputs`（如单电机正反转 `["KMF", "KMR"]`，星三角 `["KML", "KMY", "KMD"]`，多电机各自 `["KM1"]`、`["KM2"]`）。
   - 复用 `tools/design.py` 中的 `calc_rated_current` 与 `check_nameplate_plausibility`：若 `power_kw * 1000 > sqrt(3) * voltage_v * current_a` 等物理矛盾必须报错拦截；若缺少 `current_a` 则必须提供合法 `efficiency` 与 `cos_phi`。
   - 原文引文校验（类似 `control_hardware.check_hardware_evidence`）：读取 `task_root / evidence["file"]`，确认 `evidence["quote"]` 真实存在于原文中且包含对应数值（阻断模型编造铭牌）。
2. **状态机可达图驱动的并发负载分析函数 `analyze_concurrent_loads(spec, motors, env_assumptions=())`**：
   - 构建 `build_reachable_graph(normalize_spec(spec), env_assumptions=env_assumptions)`；
   - 对每个可达节点 `n`，判定每台电机是否运行：`is_on(m, s) = bool(set(m["outputs"]) & state_outputs)`（星三角以主接触器/有输出计）；
   - 计算：
     - **最大并发持续母排电流**：
       $$I_{\text{bus,cont}} = \max_{s \in S_{\text{reach}}} \sum_{m \in \text{On}(s)} I_{n,m}$$
       并记录取到最大值的见证状态 ID 及运行电机列表（例如双泵互斥时 `max_concurrent_motors = 1`，顺序双电机时 `max_concurrent_motors = 2`）；
     - **最大启动冲击电流（错峰校核）**：遍历每条可达边 $(s \to s')$，将持续运行电机按 $I_{n,m}$ 计、本拍新启动电机（`m not in On(s)` 且 `m in On(s')`）按 $k_{\text{st},m} I_{n,m}$（星三角启动首态降压按 $\frac{1}{3} k_{\text{st},m} I_{n,m}$）计，求全局最大 $I_{\text{peak}}$ 及见证转移。
3. **分级器件目录选型函数 `size_multi_motor_distribution(spec, motors, env_assumptions=())`**：
   - **支路级（每台电机 $M_i$）**：
     - 交流接触器 `KM`：复用 `tools/design.py` `CAT["contactor"]` 规则（按 $I_{n,i}$ 与 `power_kw`、`voltage_v` 选最小满足型号，如 `LC1D18`）；
     - 热过载继电器 `FR`：复用 `CAT["relay"]` 与 `relay_coverage`（如 `LRD21，12–18 A`；命中 `(18, 23)` 缺口时明确标示 `位于目录区间缺口，型号待核`）；
     - 支路电机保护断路器 `QF_i`（内置教学选型目录，如施耐德 `GV2ME` 序列：`GV2ME14 6–10A` / `GV2ME16 9–14A` / `GV2ME20 13–18A` / `GV2ME21 17–23A` / `GV2ME22 20–25A` / `GV2ME32 24–32A` / `GV3P40` / `GV3P50` / `GV3P65`，并明确标注“分断能力与厂家配合表待现场核定”）；
     - 支路铜芯导线参考截面（按 $1.25 \times I_{n,i}$ 查教学载流量表 `1.5 / 2.5 / 4 / 6 / 10 / 16 / 25 mm²`，标注“敷设方式、环境温度与压降待现场复核”）。
   - **总进线级（主母排与总开关 `QF`）**：
     - 计算电流 $I_{\text{calc}} = 1.25 \times I_{\text{bus,cont}}$（热脱扣校验基准），兼顾 $I_{\text{peak}}$ 躲过瞬时脱扣系数（按 $I_{\text{mag}} \approx 10 \times I_n$ 校核是否躲过最大启动尖峰）；
     - 从塑壳断路器目录（`NSX100F TM16D / TM25D / TM32D / TM40D / TM50D / TM63D / TM80D / TM100D`）选出总开关 `QF` 型号及主干铜芯线参考截面。
4. **集成到物理综合与导出链路**：
   - 在 `tools/spec_to_project.py` 中，当 `property_pack` 含 `motors` 时，调用 `size_multi_motor_distribution` 将真实选出的型号写入 `m["devices"]` 各器件的 `bom["规格"]` 与 `bom["依据"]`，并将完整计算结果存入 `m["sizing"]`；
   - 在 `tools/control_export.py` 的 `_build_stage3_report` 中新增 `## 多电机分级配电与并发负载计算书` 章节（输出各电机额定电流表、状态机最大并发态与启动冲击电流、支路及总开关选型依据）；
   - 在 `inspect_control_deliverables` 中核对：若 `property_pack.json` 含 `motors`，必须重新执行 `size_multi_motor_distribution` 验证 `engineering_model.json["sizing"]` 与 `bom.csv` 未被篡改！
   - 在 `app.py` 的 `BOM / I-O / 接线表` 标签页中，若 `engineering_model.json` 含 `sizing`，以指标卡 + 表格展示并发负载分析与分级配电计算书。

---

## 3. 模块三：网页交互式数字孪生仿真台（真实网表导通求解 + 三图同步高亮）

### 3.1 新增模块 `tools/digital_twin.py`
实现纯内存、无磁盘副作用的交互仿真与网表导通引擎：

1. **交互式步进会话状态 `TwinState` / `init_twin(spec)` / `step_twin(spec, state, inputs, dt_ms=0)`**：
   - 维护：`state_id`、`prev_inputs`、`timer_states`、`timer_elapsed_ms`、`counter_values`、`step`、`last_transition`、`history`（最多保留最近 50 步用于波形/日志表）。
   - 支持两种推进方式：
     - `step_twin(..., dt_ms=0)`：单次 PLC 扫描（可先推进 `dt_ms` 使运行中定时器累加时间并在达到 `preset_ms` 时产生 `expired_timers`，再调用 `control_exec.step_scan`）；
     - `advance_to_next_timer(spec, state, inputs)`：一键快进至当前运行中最早到期的定时器所需 `dt_ms` 并触发该拍扫描（方便答辩演示一键跨越 `2000 ms` 或 `5000 ms`）。
2. **基于 `engineering_model.json` 的真实网表导通求解器 `solve_circuit_conductance(eng_model, active_inputs, plc_outputs)`**：
   - **支持全部拓扑**：单电机直启/正反转、星三角、多电机并列、以及 `dc24_discrete`（24V 直流离散控制）。
   - **两阶段真实物理求解（绝不硬编码设备名假高亮）**：
     - **阶段 A（控制回路导通求解）**：
       - 建立 `sheet == "control"` 上所有 `terminals` 和 `wires` 的图；
       - 判定每个 2 端控制部件当前是否闭合导通：
         - 输入采样触点（`bindings` 中 `direction == "输入"` 的 `part`）：`signal in active_inputs` 即闭合；
         - 硬接线安全/切断常闭触点（如 `SB0/stop`、`FR/trip`、`FR1/trip`、`*/cut_*`）：查找其关联输入信号（按设备名或 `cutoff_inputs`），信号健康（`signal in active_inputs`）即闭合，故障/按下急停（`0`）即断开！
         - `PLC/Y*` 驱动输出接口（`kind == "driver"`）：其绑定的输出信号 `signal in plc_outputs` 即闭合；
         - 接触器互斥常闭联锁触点（`interlocks` 中 `contact`）：按上一拍物理吸合线圈反相（或自洽迭代 2 轮），对向线圈未吸合即闭合。
       - **DI 回路**：从 `INPUT_SUPPLY/feed` 出发，经导通输入触点到达 `PLC/X*` 构成导通网络集；
       - **DO 线圈回路**：寻找所有从 `CONTROL/feed` 出发、经过一系列导通开关与**恰好 1 个 `kind == "coil"` 部件**并连通到 `CONTROL/return` 的闭合电流路径！只有存在该完整闭合路径的线圈才进入 `energized_coils`（物理线圈实际得电！）。
         - *验证效果*：哪怕强行令 `plc_outputs = {"KM1"}`，只要硬接线 `SB0=0` 或 `FR1=0`，控制回路在 `SB0/stop` 或 `FR1/trip` 处物理断开，`KM1/coil` 不在 `energized_coils` 中！
     - **阶段 B（主回路导通求解）**：
       - 判定每个 2 端主回路部件是否导通：
         - `breaker`（`QF*`）、`thermal`（`FR*` 主热元件）、`terminal_link`：闭合；
         - `no` 接触器/中间继电器主触头（`KM*/L1..L3`、`KA*/power`）：当且仅当该设备的线圈在 `energized_coils` 中时闭合！
       - **AC 三相电机主回路**：从 `SUPPLY/L1, L2, L3` 出发做图连通搜索，记录所有带电的 `main` 网络（按相序到达电机端子）；当某台电机 `M*` 的 `U/V/W`（或星三角 `U1/V1/W1` + 星点闭合或三角 `U2/V2/W2` 闭合）三相均得电时，标记该电机进入 `energized_motors`。
       - **24 V DC 负载主回路**：从 `SUPPLY/feed` 经导通的 `QF*/branch` → `KA*/power` → 负载 `kind == "load"` 连通至 `SUPPLY/return` 时，标记该支路网络与负载器件进入 `energized_loads`。
   - 返回结构化字典：`{"energized_nets": set, "energized_coils": set, "energized_motors": set, "energized_loads": set, "closed_parts": set, "open_fault_parts": set}`。
3. **纯内存 SVG 高亮渲染器**：
   - `highlight_circuit_svg(svg_text, conductance_result, sheet) -> str`：使用 `xml.etree.ElementTree` 解析内存副本，为得电的 `polyline[data-net]` 与 `circle[data-junction]` 注入高对比得电样式（主回路 `#d92d20` 醒目红、控制回路 `#0f766e` 翠青色，`stroke-width: 3.0`），为得电线圈/电机/负载部件添加高亮边框与状态色，为断开的故障保护触点（`open_fault_parts`）标琥珀色警示；**严禁回写磁盘**。
   - `highlight_state_svg(svg_text, twin_state, norm_spec) -> str`：高亮当前激活状态节点 `g[data-state="{state_id}"]`（亮绿加粗框），若 `last_transition` 非空则高亮刚触发的转移标签/边，并在顶部叠加实时运行状态横幅（当前态、定时器 `elapsed/preset ms`、计数器 `val/preset`）。

### 3.2 Streamlit 网页接入（`app.py`）
在 `render_stage3_version` 的 `st.tabs(...)` 中新增第一个或紧随原理图后的独立标签页 **`"⚡ 交互式数字孪生仿真台"`**：
- 使用 `st.session_state[f"twin_{folder.name}"]` 保存该版本的独立仿真状态；
- 顶部一行控制区：
  - 左侧列：按 `spec["inputs"]` 自动生成交互控件——电源/急停/过载/液位/门磁类信号默认 `st.toggle`（健康信号初始默认 `True`，按钮/传感器初始 `False`）；同时提供一键脉冲按钮（例如 `[脉冲按下 SB1 (1拍)]`，点击即执行 `SB1=1` 扫一拍后再自动把 `SB1` 复位为 `0`，也允许用 toggle 保持 `SB1=1` 现场演示“失电/急停复位防自启”！）；
  - 右侧列：时钟与步进操作栏 `[▶ 单步扫描]`、`[+500 ms]`、`[+1000 ms]`、`[+2000 ms]`、`[⚡ 快进至定时到期]`、`[↺ 重置冷启动]`；
- 中部实时仪表盘：当前状态 `state_id`、当前物理得电负载/电机列表、各定时器进度条（`st.progress`）、各计数器读数（`st.metric`）；
- 下方三图联动展示区：
  - 左/上：高亮后的 `control_state_diagram.svg`；
  - 下排双列（或可切换全宽）：高亮后的 `main_circuit.svg` 与 `control_circuit.svg`；
- 最底部折叠区：实时仿真事件日志表（步骤、输入变化、触发转移、当前态、物理得电线圈/电机、定时器与计数器快照）。

---

## 4. 旗舰毕设综合案例（`examples/task_09_alternating_dual_pump/` + `scripts/run_stage5_eval.py`）

新增第 9 个旗舰案例，在单次答辩演示中一次性展示**有界计数器 + 逻辑耦合多电机选型 + 交互数字孪生**：

- **场景名称**：`两台 7.5 kW 水泵奇偶交替轮换 + 过载 2000 ms 死区切换 + 3 次过载闭锁报警`
- **铭牌参数（写在 `task.md` 中作为原文引文依据）**：
  - `M1`（1 号水泵）：`7.5 kW / 380 V / 15.2 A`（绑定 `KM1`）
  - `M2`（2 号水泵）：`7.5 kW / 380 V / 15.2 A`（绑定 `KM2`）
- **输入输出**：
  - 输入：`POWER`（电源健康）、`SB0`（急停常闭健康）、`FR1`（1号泵热继健康）、`FR2`（2号泵热继健康）、`SB1`（启动按钮）、`SB2`（正常停机按钮）、`RST`（闭锁复位按钮）
  - 输出：`KM1`（1号泵）、`KM2`（2号泵）、`ALM`（3次过载闭锁报警灯）— *注：`ALM` 为报警指示输出，不计入三相电机主回路，或聚焦双泵纯电机输出 `["KM1", "KM2"]` 保持主电路双泵清晰度（若需报警灯，可在 `spec_to_project.py` 对 `ALM` 仅在控制回路输出或采用双泵 `["KM1", "KM2"]` 闭锁全停状态 `LOCKOUT`！）*
  - **推荐清晰方案**：输出保持 `["KM1", "KM2"]`（双泵主电路极其整洁！），计数闭锁通过专用状态 `FAULT_LOCKOUT`（两泵全部禁止启动，仅当 `POWER/SB0/FR1/FR2` 均健康且按下 `RST` 上升沿时清零 `C_FAULT` 回到 `IDLE`）清晰表达！
- **逻辑与计数要求**：
  1. `KM1` 与 `KM2` 永不同时吸合（验证互斥 → 自动按单台 `15.2 A` 选总断路器，而非 30.4 A！）；
  2. `C_ALT`（`preset: 1` 或奇偶标志配合状态/计数器 `preset: 2`）：第 1 次按 `SB1` 启动 `KM1`，按 `SB2` 正常停机后自动切换下一次启动优先 `KM2`，再次停机后轮回 `KM1`（实现两泵磨损均衡轮换）；
  3. 任一运行泵发生热过载（`FR1=0` 或 `FR2=0`）时，立即断开故障泵并令 `C_FAULT`（`preset: 3`）加 1：
     - 若 `C_FAULT` 未满 3 次且备泵健康，经 `>= 2000 ms` 切换死区（`T_DEAD`）后投入备泵；
     - 若累计过载满 3 次（`counters_done: ["C_FAULT"]`），立即进入 `FAULT_LOCKOUT` 闭锁态（忽略 `SB1`，禁止再启任何泵），必须排除故障并按下 `RST` 上升沿清零 `C_FAULT` 才允许恢复待机！
  4. 失电 `POWER=0` 或急停 `SB0=0` 立即全停且复位防自启。
- **`scripts/run_stage5_eval.py`**：
  - 支持 `--offline-reference`（运行完整 5 维验证 → 多电机分级选型 → 双泵主控 SVG 与拓扑审计 → FX2N 含 `C0..Cn` 逐边等价证明 → 写入 `examples/task_09_alternating_dual_pump/`，记录 `mode: "offline_reference"`）以及 `--real`（在 DeepSeek API 余额充足时调用真实模型起草/修复并记录 `mode: "real"`）。

---

## 5. 必须新增的自动化测试与验收标准

### 5.1 必增测试文件
1. **`tests/test_stage5_counters.py`**：
   - 验证有界计数器 `validate_spec`（拒绝 `preset <= 0`、`preset > 32`、同转移既 `inc` 又 `reset` 同一计数器、未声明 ID）；
   - 验证 `task_09` 参考规格（双泵奇偶轮换 + 2000ms 死区 + 3 次过载闭锁）五维验证全部通过；
   - 变异测试：把 `C_FAULT` 的 `preset` 改为 `1` 或删去 `RST` 的 `reset_counters` → 验证器精准抓出反例；
   - FX2N 编译与硬件上升沿等价测试：`verify_fx2n_equivalence` 全部可达边 `equivalent == True`；篡改 `OUT C0 K3` 为 `OUT C0 K2` 或删去 `RST C0` → `equivalent == False` 且 `inspect_control_deliverables` 拦截！
   - 连续两拍同信号递增（无边沿复位）导致真实 FX2N 计数丢失的反例测试，确认堆栈机能抓出硬件失配。
2. **`tests/test_motor_sizing.py`**：
   - 同为两台 `7.5 kW / 380 V / 15.2 A` 电机：
     - 一用一备互斥规格 → `I_bus_cont == 15.2 A`，总断路器选小一档；
     - 顺序双机并运规格 → `I_bus_cont == 30.4 A`，启动尖峰反映错峰启动（小于双机同启尖峰），总断路器规格明显更大；
   - 目录缺口测试（如 `21 A` 电机）→ `FR` 如实标注“位于目录区间缺口，型号待核”；
   - 物理矛盾铭牌（`7.5 kW / 380 V / 2 A`）与伪造原文引文 → 确定性报错阻断；
   - `inspect_control_deliverables` 篡改 `bom.csv` 或 `engineering_model.json["sizing"]` → 独立审计拦截。
3. **`tests/test_digital_twin.py`**：
   - 物理导通单元测试（覆盖 AC 多电机、单电机正反转、24V DC 离散控制 3 类拓扑）：
     - 正常启动态：`KM1/coil` 得电、`M1` 进入 `energized_motors`、对应三相导线在 `energized_nets`；
     - **硬接线保护优先于软件测试**：人为传入 `plc_outputs={"KM1"}` 但 `SB0` 不在 `active_inputs`（或 `FR1` 不在 `active_inputs`）→ `KM1/coil` 必须失电、`M1` 必须失电！
     - 24V DC 水箱案例：`HIGH=0`（常闭触发硬切）时，即使 `plc_outputs={"INLET_VALVE"}`，进水阀支路继电器与电磁阀仍断电；
   - 内存高亮 SVG 单元测试：`highlight_circuit_svg` 与 `highlight_state_svg` 返回合法 XML 且原磁盘文件哈希零变动；
   - Streamlit `AppTest` 测试：打开 `task_06`、`task_07` 与 `task_09` 成果页，验证 `⚡ 交互式数字孪生仿真台` 标签页无异常渲染。

### 5.2 最终验收通过门槛（全部满足方可提交 `stage-5` 并打标 `stage5-complete`）
1. `python -m ruff check --select F` → `All checks passed!`
2. `python -m pytest -q` → 全部既有 165 项 + 新增 Stage 5 测试 **100% passed（0 failed, 0 skipped）**。
3. `inspect_control_deliverables` 对 `examples/task_06_dual_pump_standby`、`task_07_tank_level_control`、`task_08_cabinet_door_alarm` 及新增 `task_09_alternating_dual_pump` 全部返回 `[]`。
4. 更新 `README.md` 与 `REVIEW_PROGRESS.md`，如实记录 Stage 5 能力、实测通过数与 `task_09` 的真实/离线模式说明，显式 `git add` 后提交至 `stage-5` 分支并打标签 `stage5-complete`。
