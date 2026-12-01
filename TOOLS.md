# 智能体工具清单
模型可以调用下列工具。确定性 Python 子步骤由 prepare_design 统一执行。任务内状态在一次运行中共享，运行轨迹保存在版本目录。

## list_files
列出本次任务的全部资料。参数示例 {}，返回相对路径列表。

## read_file
读取允许范围内的 UTF-8 文本、CSV 或文字层 PDF。示例 {"path":"materials/铭牌.md","offset":0}，返回 text 与下一段字符位置 next_offset，null 表示读完。

## retrieve_knowledge
使用 jieba 和 BM25 查询本地课程笔记。示例 {"query":"过载保护"}，返回来源及段落。

## prepare_design
根据已读资料建立当前设计，重新计算时废止旧校验。参数包括控制方式、PLC、功率、线电压、铭牌线电流、效率、功率因数、六端条件、三角额定电压、降压启动条件和来源。返回电流、依据及逻辑摘要。
示例 {"mode":"reverse","plc":"FX2N","power_kw":7.5,"voltage_v":380,"current_a":15.2,"efficiency":null,"cos_phi":null,"six_terminals":false,"delta_voltage_v":null,"reduced_start_ok":false,"source":"materials/铭牌.md，380 V 工况"}

## validate_design
检查当前设计的保护、选型、地址、互锁及引用。参数 {}，返回 passed、checks、范围。

## export_design_files
示例 {"note":"按停止优先和停稳后换向组织输送机控制。"}。仅导出本版通过校验的设计，返回结束提示。

## finish
示例 {"status":"needs_input","message":"请确认三角形额定线电压。"}。状态可为 needs_input、refused、unsupported，返回给用户的追问或原因。

prepare_design 可选 evidence，参数名映射到 file 和 quote，须与任务或铭牌资料的路径、引文、数值及单位对应。省略时工具自动寻找出处。source 是补充说明。

现场候选可通过 materials/ 中 UTF-8 CSV 导入。公共列为 器件、候选规格、资料出处。QF 增加 现场预期短路电流、启动条件、厂家配合表、实际器件、分断能力、整定条件；W 增加 敷设方式、环境温度、线路长度、成组校正、保护配合、短路耐受、压降。完整行作为用户计算资料候选列入校核，缺项显示待核。未进行独立短路或载流量计算。

## compare_start_methods
只读比较直接启动和开路星三角的适用条件，参数 {}。不改变本轮设计或校核状态。

## evaluate_plug_braking
确定性计算三相异步电动机反接制动的额定电流、未限流尖峰电流（约 `2 × I_start`），按功率（常规 `>= 10 kW`）与制动频次判别是否须串联三相限流电阻 `R` 并估算教学参考阻值，同时给出推荐的主回路拓扑（单向无电阻 `plug_braking_direct`、单向串电阻 `plug_braking_resistor`、双向无电阻 `reverse`、双向串电阻三接触器 `reverse_plug_braking_resistor`）与 `braking_config`。参数包含 `power_kw`、`voltage_v`、`current_a`、`efficiency`、`cos_phi`、`start_factor`、`bidirectional`、`control_principle`（`speed` / `time`）、`duty`（`normal` / `frequent`）、`resistor_preference`（`auto` / `with_resistor` / `without_resistor`）。

## list_property_packs
列出当前可用的 Stage 3 只读冻结工程验收性质包（包含内置包如 `pack_star_delta_v1`、`pack_dual_motor_seq_v1` 以及任务 `materials/` 目录上传或人工冻结的自定义 JSON 性质包）。参数 `{}`，返回各性质包的 `pack_id`、`pack_sha256`、必需输入/输出接口、环境约束及需求原文条款。

## propose_property_pack_draft
为尚无匹配冻结性质包的离散控制需求起草性质包，提交结构与反空真预检。系统写入 `draft_property_pack.json` 并等待人工审核与冻结。参数 `{"pack": {schema_version: 1, pack_id, title, required_inputs, required_outputs, environment_assumptions, requirements, properties}}`。24 V DC 两端负载另外使用 `hardware`，定义电源原文、干接点输入和负载输出。审核后的接口与切断约束用于逻辑验证、图纸和清单。

## verify_control_spec
调用 Stage 3/4 通用定时执行器与独立五维形式化验证器（安全不变式、合法输入可达性、功能响应、双层时间约束、需求覆盖硬门禁），检验模型提交的候选声明式控制规格 JSON。参数 `{"pack_id":"pack_dual_motor_seq_v1","spec":{...}}`。失败时返回精确原因码和反例轨迹，同时在内存中记录每轮迭代 diff；禁止修改冻结性质包。

## export_control_spec
仅在 `verify_control_spec` 全部五维验证通过后调用，自动综合 Stage 2 物理工程模型（`main_circuit.svg`、`control_circuit.svg`、`bom.csv`、`io_table.csv`、`wiring.csv`、`devices.csv`）与通过逐边等价性证明的三菱 FX2N 指令表（`fx2n_program.txt`、`fx2n_equivalence.json`），并与 Stage 3 规格、状态机 SVG 图、验证报告与审计轨迹一并原子导出。参数 `{"note":"设计说明"}`。
