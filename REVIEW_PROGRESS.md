# 整改记录

原始源码存档 6371e4c。Linux / Python 3.12.14。安装 requirements.txt 后，原版 python -m pytest -q -rs 为 30 passed / 2 skipped（Windows 凭据及对应界面）。pytest 9.2.0、openai 2.54.0、streamlit 1.67.0、jieba 0.42.1、rank_bm25 0.2.2、jsonschema 4.26.0、setuptools 80.10.2、pypdf 6.21.4。原复现脚本四项旧行为均观察到。后续定向及全量均使用 python -m pytest -q。所有测试仅使用夹具或回环 HTTP。

## P0-1

tools/design.py、tools/files.py、agent/registry.py、data/catalog.json、tests/test_plausibility.py、tests/test_regressions_from_review.py。先运行新用例：6 failed / 8 passed / 3 xfailed。修复后定向 14 passed / 3 xfailed，全量 44 passed / 2 skipped / 3 xfailed。2 A 和 10 A 阻断，30 A 仅教学经验警告，15.2 A 无经验报警。旧版本保留。计算来源单列，同一工况真实性待核。原复现脚本作为历史资料保留；后续执行正式回归用例。下一项 P0-2。

## P0-2

tools/intent.py、agent/registry.py、tools/files.py、tests/test_mode_consistency.py 及复现回归。定向 10 passed / 2 xfailed，全量 53 passed / 2 skipped / 2 xfailed。task.md 原文偏移与方向、启动方式分别保存；错误模板阻断，正反转加星三角标 unsupported。规则识别覆盖有限，复杂自然语言仍须核对。下一项 P0-3。

## P0-3

tools/design.py、tools/files.py、tests/test_validator_independent.py。定向 23 passed，全量 55 passed / 2 skipped / 2 xfailed。错误生成器稳定地选 9 A 时一致性仍通过，但独立 rating.KMF 失败；FR 越界失败，缺整定值待核。现场配合及厂家条件未核实。下一项 P1-1。

## P1-1 · 里程碑 A

agent/loop.py、app.py、tools/files.py、tests/test_status_scope.py。定向 1 passed，全量 56 passed / 2 skipped / 2 xfailed。报告、界面及运行元数据同步展示草案边界。未核事项包括实际电气条件。下一项 P0-4。

## P0-4

tools/evidence.py、agent/registry.py、agent/checkpoint.py、tools/design.py、tools/files.py、文档及证据回归。定向 7 passed / 1 xfailed，全量 60 passed / 2 skipped / 1 xfailed。核对量纲、W/kW、逗号小数及单位边界；三位逗号歧义留待确认。明确绑定或自动查找引文，错读可纠正一次。资料声明的真实性待核。下一项 P0-5。

## P0-5

tools/version.py、agent/loop.py、agent/checkpoint.py、scripts/check_examples.py、README 与两项身份/新鲜度测试。定向 4 passed，全量 62 passed / 2 skipped / 1 xfailed。实际文件字节参与断点身份，本地 HTTP 重试恢复成功。五例现有真实运行元数据均 stale，保留原件，等作者重跑。下一项 P1-2。

## P1-2 · 里程碑 B

上轮中断前 agent/llm.py、agent/loop.py、agent/checkpoint.py 和 tests/test_loop_recovery.py 已完成关键请求预算、异常分类和本地错误位置记录。沿用已测结果：定向 8 passed，全量 64 passed / 2 skipped / 1 xfailed。暂停后未重复执行。HTTP 读取超时与前台总预算分开，后台的第三方阻塞调用不能由 Python 线程强杀。下一项为产品语义修订和 P2-1。

## 产品定位修订

README、AGENTS、v2 原任务书、agent_rules、报告/界面及校验元数据改用工程开发辅助智能体和工程设计初稿。原 18 项编号和依赖继续适用。test_status_scope 对原教学措辞的断言按作者新要求更新，并增加分级与未授权审核的断言。定向 1 passed，全量 64 passed / 2 skipped / 1 xfailed。历史成果不回写；暂未执行的仿真及外部验证状态为 false。

## P2-1 最小 IR · 里程碑 C

tools/ir.py、tools/design.py、tools/files.py、tests/test_simulate.py、原复现回归和 README。定向 10 passed，全量 71 passed / 2 skipped，已取消最后一个 xfail。按实际 IR 实例执行扫描，对全部布尔输入和有限可达状态做独立比较；四类错误模型产生反例。导出 design_model.json，记录版本、稳定设备标识、规则、来源及映射。当前星三角时序、物理反馈、图纸接线及厂家软件待核。下一项 P0-6。

## P0-6

tools/design.py、tests/test_catalog.py。定向 4 passed，全量 73 passed / 2 skipped。连续区间分析识别缺口和交叠；12.5 A 的两个候选并列，目录倒序不影响结果。未新增任何未经厂家核实的型号，使用类别和工况待核。下一项 P1-6。

## P1-6 · 里程碑 D

tools/files.py、tools/pdf_reader.py、app.py、tests/test_uploads.py。定向 9 passed / 1 skipped，全量 80 passed / 2 skipped。新建和追加共用独占创建、保留同名文件、路径/格式检查、单件及总量限制。PDF 通过独立进程限时、限页、限文本。损坏 PDF 仅报告简短原因；Windows 原生行为待核。异常断电可能留下 .upload-lock 目录，确认无写入后可移除。下一项 P1-3。

## P1-3

tools/site.py、agent/registry.py、tools/design.py、TOOLS.md、tests/test_site_candidates.py。定向 1 passed，全量 81 passed / 2 skipped。按字段完整性导入用户计算表的 QF/W 条件性候选，保留来源及缺项；目前不独立计算压降或短路耐受。下一项 P1-4。

## P1-4

tools/notes.py、tools/files.py、tests/test_note.py。定向 5 passed，全量 86 passed / 2 skipped。无依据的熔断器电流、型号和实机承诺在写文件前拒绝；普通章节号及已知电机参数可导出。自然语言覆盖有限；具体元件数据优先使用结构化清单。下一项 P1-5。

## P1-5

tools/knowledge.py、agent/registry.py、tests/test_knowledge.py。定向 22 passed，全量 87 passed / 2 skipped。只引用已有 Markdown 的章节/明确页码，过滤零分；未补造课程内容。下一项 P1-7。

## P1-7

.gitattributes 和启动工作台.cmd 换行。源压缩包启动脚本实际为 LF，已将工作副本规范为 CRLF；检查 Git 属性和脚本逐行字节，全量 87 passed / 2 skipped。未在 Windows 执行启动器。下一项 P1-8。

## P1-8

tools/evidence.py、agent/registry.py、tools/design.py、tests/test_frequency.py。定向 1 passed，全量 88 passed / 2 skipped。按供电、铭牌、其他来源区分 Hz；两组不同只要求确认，不独立推断不兼容。后续 P2-1 星三角扩展、P2-2/3/4。

## P2-2

tools/fx2n.py、tools/files.py、tests/test_fx2n.py、README。定向 2 passed，全量 90 passed / 2 skipped。两种扫描模型生成基本指令的执行结果与独立预期比较，覆盖可达状态及布尔输入；厂家软件编译、端子及内部地址分配待核。星三角可选时序扩展目前保持 pending，现场加速、释放和过渡时间均未提供。下一项 P2-3。

## P2-3

agent/registry.py、TOOLS.md、tests/test_compare.py。定向 22 passed，全量 91 passed / 2 skipped。只读比较两类启动方法及适用前提；未用固定比例推断真实负载启动能力。下一项 P2-4。

## P2-4

eval/cases.json、eval/run_eval.py、tools/intent.py、agent/registry.py、tests/test_evaluation.py。10 个固定场景本地逐一评估。首次发现取消过载保护仍能走 prepare_design，现由工具拒绝。定向 1 passed，全量 92 passed / 2 skipped。真实模型质量、成本及对照实验待作者执行；未扩为 25～30 个案例。

## 工程闭环复核

tools/design.py、tools/files.py、agent/registry.py、agent/loop.py、README、AGENTS、任务书和 tests/test_model_revision.py。两次需求版本生成不同内容摘要，后版正确引用前版；BOM/点表从本版 IR 导出；修改实际转移条件后旧文字说明无法通过。定向 8 passed，全量 94 passed / 2 skipped。历史版本可读；早期无模型摘要的成果不补写修订关系。

## 工况与旧成果复核

tools/evidence.py、tools/design.py、tests/test_engineering_inputs.py。定向 6 passed，全量 96 passed / 2 skipped。显式标成启动、堵转等的电流不能单独冒充额定线电流；缺 IR 的旧成果可查看，重新导出须重建。任意自然语言中的跨工况混用仍需逐项核对。

## 阶段验收 · 里程碑 E

app.py、tools/design.py、tools/files.py、tools/intent.py、tests/test_product_scope.py。报告和界面逐级标注中英文验证阶段；明确的多台电机请求返回 unsupported。定向 4 passed / 1 skipped，全量 **97 passed / 0 failed / 2 skipped / 0 xfailed**，2 项依赖弃用提示。Linux Python 3.12.14。五例在临时目录的 Mock 实跑结果依次为 complete、complete、complete、needs_input、refused，仅直接启动与正反转有离线行为验证。固定工具评估 10/10。五份历史真实成果均缺当前源码指纹。未调用真实 DeepSeek，未使用用户密钥。

最终运行文件指纹 bcba8a9a243bc6d7ae9fd089bc1aa746add24b349c495c9c807f15abeb1bca56。Git 标签 review-A/B/C/D/E。源码与历史修改由 Git 保留。后续从 review-E 继续。

### 未完成与未验证

- P2-1 已实现最小范围；星三角可执行时序、反馈超时及参数化时钟扩展仍待开发。当前星三角只输出自动校核的初稿。
- P2-4 已实现首批十例，扩容和真实模型对照未做。P1-2 实现 B 阶段关键异常/超时处理，未验证所有第三方 SDK 挂起和操作系统网络故障。
- Windows 凭据及原生启动、厂家软件编译、现场选型/接线、外部验证、工程人员审批均未执行。目录数据维持候选。QF/W 支持导入有条件的用户候选，暂不进行独立现场计算。
- 下一阶段首选统一器件端子和连接数据，用同一个模型关联控制转移、图纸和 PLC 地址，并验证需求修改后受影响的成果；随后完善星三角受控时钟、反馈和故障场景。

## Stage 2 A1 · 通用图模型及结构校验

从 review-E 原提交在 stage-2 分支开发。tools/engineering.py 与 tests/test_engineering_model.py 定义版本化设备/部件/端子/网络/导线/映射/互锁集合、JSON 往返及内容摘要。重复设备、悬空端子、跨网、自连及错误映射均产生对象定位。定向 6 passed，全量 103 passed / 2 Windows skipped。尚未接入案例；下一项 A2。

## Stage 2 A2 · 接入实际 IR，验收 A

tools/motor_project.py、tools/design.py、tests/test_motor_project.py。直接及换向控制已转换为物理设备、独立硬接线保护/反馈触点、线圈、导线、网络与 PLC 映射。校核对照本版 IR 和实际互锁串联网络。删除端子、改地址、删互锁、旁路、悬空设备均阻断。定向 13 passed，全量 110 passed / 2 Windows skipped。厂家端子、控制电源和输出接口待核；星三角继续沿用第一阶段。下一项 B1。

## Stage 2 B1 · 模型驱动图纸

tools/project_drawing.py、tools/schematics.py、tools/files.py、tests/test_project_drawing.py。直接启动与正反转的正常导出从 engineering 的部件、端子、网络及导线绘制 SVG，每个对象带稳定标识，工程模型进入版本摘要。定向 22 passed，全量 111 passed / 2 Windows skipped。图上端子属于项目功能标识。下一项 B2：跨成果校核与版本门禁。

## Stage 2 B2 · 成果一致性与失效门禁

tools/project_audit.py 与正常导出、校核和预览入口接通。按实际版次写出 BOM、设备清单、I/O 和接线表，独立解析 SVG 可见标识、圆形端点及导线路径起止坐标。成果先在临时目录校核，通过才发布；已有文件拒绝覆盖。网页预览和下载前核对摘要及版次。定向 8 passed / 1 skipped，全量 117 passed / 2 Windows skipped。剩余为工程变更、差异与案例验收。

## Stage 2 B3 · 离线工程变更

tools/project_change.py、scripts/project_revision.py、tests/test_project_change.py。支持 verify/extract/revise。案例同时修改 KMF 功能端号和同网分支导线的实际起点，在新目录发布更新的两张图、接线表及清单，并给出对象级 change_set。旧图混入新版可检出；删除被引用端子时输出错误且不发布新版。定向 8 passed，全量 119 passed / 2 Windows skipped。下一项为五例交付验收及版本门禁边界。

## Stage 2 B4 · 结构约束与变更验收

tools/motor_topology.py 独立遍历实际接线，核对单机案例的相序、动力支路必要器件、PE、反馈和驱动回路。另验收新增端子排与随后删除，BOM/图纸/接线随版本更新。有效端子间误换相也能定位；变更记录与父修订一起核对。定向 11 passed，全量 121 passed / 2 Windows skipped。这些是理想通断拓扑检查；线圈电气特性、端子容量与故障动作时间待核。下一项：整理可复核的最终案例包与离线入口说明。

## Stage 2 B5 · 阶段验收

README、工程端号校核/显示、修订元数据及 tests/test_project_change.py。录入厂家端号须附出处与适用条件，仍显示资料待核。定向 12 passed；最终全量 **122 passed / 0 failed / 2 Windows skipped**，另有 2 项依赖弃用提示。已通过实际 CLI verify/extract/revise 和正常 Mock 入口检验以下五例：

1. 单向直接启动：主电路、控制回路、接线表、设备/BOM 及点表通过本版结构校核。
2. 停稳换向：两套接触器、辅助常闭触点、线圈、PLC 绑定及互锁支路可定位；理想导通拓扑能检出错误换相。
3. 工程变更：KMF/L1/in 的功能端号与 branch.L1/w2 起点变更后，两张图、接线表和版本关系重建，原版仍可独立核对。另有增删端子排的往返回归。
4. 错误注入：删除 KMF/L1/in 导致相关导线引用和悬空端子报错，新目录未发布。
5. 一致性：将旧主电路 SVG 复制到新版，独立校验报告版次、可见端号、导线端点及摘要差异。

Stage 2 完成，标签 stage2-B 保留本次验收点。阶段范围为直接启动和正反转；星三角保留原入口。尚未核实厂家接线定义、保护配合、现场工况、专业 CAD/厂家编译和工程人员审批。源码、Git 历史和离线样例独立打包；未使用真实模型服务。

## Stage 2.1 · SVG 独立几何/拓扑校验与真实模型引文契约修补

从 `stage2-B`（`308e67e`）切出 `stage-2.1` 分支（不动 `stage-2` 与 `stage2-B` 保底基线）：

1. **SVG 独立符号几何校验**：`tools/project_drawing.py` 为 `driver` 定义可与 `no` 明确区分的闭合菱形驱动符号，并为同网 T 型汇合点显式绘制 `data-junction` 连接结点；新增 `tools/svg_geometry.py`（零导入绘图端 `SYMBOL`），在 `tools/project_audit.py` 中独立解析 `<path d>` 与 `transform` 还原绝对坐标线段，按实际几何特征分类并比对模型 `part["kind"]`，同时核对双端子坐标对齐。
2. **SVG 导线拓扑、跨线与结点校验**：`tools/svg_geometry.py` 与 `tools/project_audit.py` 逐段检查 `<polyline>`，阻断导线折线误穿/触及无关端子圆、阻断不同网共线重叠或端点接触、允许不同网严格内部正交跨线、并严禁在跨网交点或非同网导线上放置连接结点（含无 `data-junction` 的非端子圆）。
3. **真实 DeepSeek 引文契约修复**：真实联调暴露 `prepare_design.evidence` Schema 未限定允许字段且 `tools/evidence.py` 报错未列出多余键导致模型多传 `mode/plc` 后盲目重试；已在 `agent/registry.py` 显式限定允许键名与描述、`tools/evidence.py` 与 `agent/loop.py` 输出精确错误字段提示。
4. **验证结果**：新增 `tests/test_svg_semantics.py` 与 `tests/test_evidence.py` 回归，覆盖 NC/NO/driver 图形篡改保留 `data-kind`、等价 `L` 命令通过（非字符串匹配）、符号偏移/删除、导线绕经无关端子、跨网共线重叠、跨网交点误加结点、同网结点缺失/孤立及真实引文报错；本机 Windows 全量 `pytest` **136 passed / 0 failed / 0 skipped**，打标 `stage2.1`。

## Stage 3 M1–M2 · 声明式控制规格 + 通用定时执行器 + 五维独立验证器 + 精确归因变异与可审计修复闭环

从 `stage2.1`（`02acd9a`）切出 `stage-3` 分支（不动 `stage-2`/`stage2-B` 与 `stage-2.1`/`stage2.1`）：

1. **声明式控制规格 Schema 与通用执行器**：新增 `tools/control_spec.py` 与 `tools/control_exec.py`（全模块零控制模板分支与 `mode` 特判），支持状态、输出、定时器（`preset_ms` + `active_timers`）、守卫（电平/边沿/上一周期/定时器状态）、环境约束过滤的精确可达符号图构建，以及支持 `dt_ms` 真实时钟推进的轨迹仿真；提供 `extract_interface_summary` 作为与 Stage 2 物理模型的显式解耦接口。
2. **独立五维形式化验证器（`tools/control_verify.py`）**：
   - 安全不变式（BFS 最短反例）；
   - 环境约束下的合法输入可达性（防物理互斥输入假阳性）；
   - 带环境假设与定时器公平进展的有界功能响应（且要求前置条件可达，防死系统空洞通过）；
   - 第二层双层时间约束验证：基于 Fresh-Timer Dijkstra 证明两事件间最短可保证物理时间下界（`min_delay_between`）与故障超时区间（`max_timeout_to`），无需逐毫秒穷举即可精确检出 `preset_ms=0`、偏小预设值、绕过定时器、提前启动定时器与缺超时保护；
   - 需求覆盖硬门禁：每条需求绑定原文引用与冻结性质 ID，关键安全需求未映射为可检查性质直接阻断通过（`uncovered_safety_requirement`）。
3. **可审计修复闭环与真实模型脚本**：新增 `tools/control_repair.py`（冻结性质包 SHA-256 防篡改隔离 + 每轮规格/反例/diff 审计落盘）、`tools/deepseek_spec_proposer.py`、`scripts/run_stage3_eval.py`；新增纯数据 JSON 规格与冻结性质包 `data/control_specs/{direct,reverse,star_delta,dual_motor_seq}_*.json`（星三角正式纳入新体系，双电机顺序启停带延时联锁作为无模板新场景）。
4. **离线验收与变异测试（`tests/test_stage3_verifier.py`）**：11 项专项验收全部通过，覆盖零模板代码审计、4 类纯数据规格（含星三角与无模板双电机）通过、星三角真实时钟仿真、删互锁/颠倒顺序/死系统/定时设 0/定时偏小/提前启定时器/缺超时/非法输入可达/复位自启等精确归因变异检出、未映射安全需求硬阻断、以及防篡改 Mock 3 轮修复闭环。打标 `stage3-M2`（待运行真实 DeepSeek M3 实测）。

## Stage 3 M3 · 真实 DeepSeek 验收与审计加固

使用真实 `deepseek-flash`（零人工修改通用执行器与验证器、冻结性质包 SHA-256 不可变）完成全链路实测，审计轨迹落盘于 `eval/stage3_real_runs/`：

1. **真实模型审出并修补 1 项验证器下界漏洞**：首轮人工复核 `star_delta` 真实产出时，发现模型在 `WAIT_KMY_REL` 态增加了 `KMY_FB=0` 时 0 ms 立即跳停的转移，而旧版 `max_timeout_to` 仅查了超时上界（`<= 2000 ms`）未查 `min_ms` 下界过早跳停。随即用 Fresh-Timer Dijkstra 在 `tools/control_verify.py` 补齐超时下界校验，并在 `tests/test_stage3_verifier.py` 新增 `test_mutation_premature_zero_ms_feedback_trip_caught` 回归。
2. **加固后真实 DeepSeek 验收结果（`eval/stage3_real_runs/summary.json`）**：
   - **`star_delta`（开路星三角）**：通过（3 轮）。第 1 轮被抓出 `["response_violation", "timing_timeout_violated"]`（0 ms 过早跳停）；第 2 轮删除过早跳停后被抓出 `["response_violation"]`（超时优先级倒置）；第 3 轮调整优先级后五维全过（`repaired_via_counterexample = true`）。
   - **`dual_motor_seq`（无预置模板新场景：双电机顺序启停带延时联锁与逆序停机）**：通过（第 1 轮直出干净规格五维全过，人工逐行复核无缺陷）。
   - **`dual_motor_seq` 故意注入双缺陷 → 反例修复**：向已通过规格注入 `preset_ms=0` 与去除复位防自启，独立验证器精准检出 `["response_violation", "timing_min_delay_violated"]`，真实 DeepSeek 仅凭反例 **1 轮修复全部通过**。
   - **工作台端到端回归（Stage 2.1 引文契约修复）**：真实 DeepSeek 运行此前报错的正反转测试 1，一次完成导出且通过 Stage 2.1 全部 SVG 几何与导线拓扑校验（`status = complete`, `audit_errors = []`）。
3. **全量测试结果**：本机 Windows 全量 `pytest` **148 passed / 0 failed / 0 skipped**，打标 `stage3-M3`。剩余工程边界：真实 PLC 厂家软件编译、现场电气参数/保护配合核定、将 Stage 3 通用规格桥接到 Stage 2 多电机物理图纸自动布图仍属后续工程范围，未超额宣称。

## Stage 3 接入智能体与网页工作台（`stage3-integrated`）

1. **智能体工具闭环接入**：新增 `tools/control_diagram.py`（模型驱动状态机 SVG 绘图）与 `tools/control_export.py`（冻结性质包发现、原子发布与磁盘独立复验 `inspect_control_deliverables`）；在 `agent/registry.py`、`agent/loop.py`、`TOOLS.md`、`agent_rules.md` 接入 `list_property_packs`、`verify_control_spec`（含完整 Schema v1 JSON Schema 契约）、`export_control_spec` 三个 Stage 3 工具，并支持在 `materials/` 上传 `.json` 自定义冻结性质包。
2. **Streamlit 工作台接入（`app.py`）**：侧栏新增「工作模式」切换（默认「单电机电气设计 Stage 2.1」兼容既有工作流与全部界面测试；切换至「通用控制逻辑验证 Stage 3 无模板」可直接选内置/自定义冻结性质包、选择 `run_agent` 工具闭环或 `run_repair_loop` 专职修复引擎执行，并内置模型驱动状态机 SVG 预览、五维明细表、需求覆盖矩阵、多轮反例/diff 审计时间线及“一键注入双缺陷 → 抓反例 → DeepSeek 现场修复”演示）。
3. **验证与真实智能体实测**：新增 `tests/test_stage3_agent_integration.py` 覆盖智能体反例修复与未验证导出拦截、自定义上传冻结包、网页 Stage 3 控制台与篡改门禁；真实 DeepSeek 在 `run_agent()` 主循环中自主完成 `list_property_packs → verify_control_spec(false) → verify_control_spec(true) → export_control_spec`（2 轮反例自修复通过 `pack_dual_motor_seq_v1`，独立复验 `audit_errors = []`）；本机全量 `pytest` **151 passed / 0 failed / 0 skipped**，打标 `stage3-integrated`。

## Stage 4 · 双泵主备切换与 24 V DC 离散控制全链路（`stage4-accepted` / `55242a9`）

1. **无模板拓扑综合与 FX2N 等价证明**：新增 `tools/spec_to_project.py`、`tools/fx2n_stage3.py`、`tools/pack_drafting.py`、`tools/control_hardware.py` 并升级 `tools/project_drawing.py` 与 `tools/control_export.py`，实现单电机/多电机分仓/星三角六端及 24 V DC 离散负载（电磁阀、灯、报警器、继电器与支路独立常闭硬切）全自动原理图综合与八进制 FX2N 指令表逐边等价性证明。
2. **真实 DeepSeek 端到端案例**：完成 `examples/task_06_dual_pump_standby`（12 项性质通过，FX2N 576 边等价）、`examples/task_07_tank_level_control`（15 项性质通过）与 `examples/task_08_cabinet_door_alarm`（11 项性质通过），全量 `pytest` **165 passed / 0 failed / 0 skipped**。

## Stage 5 · 有界计数器 + 状态机耦合多电机配电选型 + 交互式数字孪生仿真台（`stage5-complete`）

从 `stage-4`（`55242a9`）切出 `stage-5` 分支（不动 `stage-2`..`stage-4` 历史基线）：

1. **有界计数器（`C0..C31`）与 FX2N 上升沿硬件等价证明**：在 `tools/control_spec.py`、`tools/control_exec.py`、`tools/control_verify.py`、`tools/control_diagram.py`、`tools/fx2n_stage3.py` 与 `agent/registry.py`、`agent/checkpoint.py` 接入有界计数器（`1 <= preset <= 32`）及乘积图 `(逻辑态, 上一拍计数器线圈态)` 硬件上升沿等价验证，能抓出连续高电平丢脉冲、篡改 `K` 值与删除 `RST C0`。
2. **状态机耦合多电机分级配电与目录选型（`tools/motor_sizing.py`）**：基于可达图计算最大并发持续母排电流 $I_{\text{bus,cont}}$ 与错峰启动冲击尖峰 $I_{\text{peak}}$，复用 `data/catalog.json` 及教学支路/总开关与导线目录，结合原文铭牌引文防幻觉核验与 `inspect_control_deliverables` 防篡改复验（`engineering_model.json["sizing"]` + `bom.csv`）。
3. **网表导通求解数字孪生仿真台（`tools/digital_twin.py` + `app.py`）**：纯内存实现 AC 三相/星三角/多电机与 24 V DC 离散电路双阶段导通求解（验证硬接线急停/过载/高液位常闭切断优先于软件输出）及状态机/主电路/控制回路三图实时高亮；新增旗舰案例 `examples/task_09_alternating_dual_pump`（26 项性质通过、216 逻辑态 / 260 硬件上下文 / 39,424 条 FX2N 转移边零偏差、`I_bus_cont = 15.2 A`、`I_peak = 98.8 A`、`NSX100F TM25D`）与 `scripts/run_stage5_eval.py`（支持 `--offline-reference` 与 `--real` 断点续跑）。
4. **验证结果**：新增 `tests/test_stage5_counters.py`、`tests/test_motor_sizing.py`、`tests/test_digital_twin.py` 共 10 项专项验收测试，本机全量 `pytest` **175 passed / 0 failed / 0 skipped**，`ruff check --select F` 零错误，全部 4 个 Stage 4/5 案例（`task_06..09`）独立复验 `audit_errors = []`，并在 `http://localhost:8501` 浏览器完成交互式仿真实景核验，打标 `stage5-complete`。
