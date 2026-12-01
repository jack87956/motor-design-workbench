"""Stage 5 真实网表导通求解与网页交互式数字孪生仿真台验收测试。"""
import json
import xml.etree.ElementTree as ET

from streamlit.testing.v1 import AppTest

from tools.control_export import inspect_control_deliverables
from tools.control_spec import normalize_spec
from tools.design import ROOT
from tools.digital_twin import (
    advance_to_next_timer,
    highlight_circuit_svg,
    highlight_state_svg,
    init_twin,
    solve_circuit_conductance,
    step_twin,
)
from tools.spec_to_project import synthesize_project_from_spec
from tools.version import sha

TASK06 = ROOT / "examples" / "task_06_dual_pump_standby"
TASK07 = ROOT / "examples" / "task_07_tank_level_control"
TASK09 = ROOT / "examples" / "task_09_alternating_dual_pump"


def _latest_output(case_dir):
    summary = json.loads((case_dir / "acceptance_summary.json").read_text(encoding="utf8"))
    if "output" in summary:
        return case_dir / summary["output"]
    ver = summary.get("final_version") or summary["phase3_version"]
    return case_dir / "output" / ver


def test_conductance_hardwired_protection_overrides_plc_outputs():
    # 1. AC 多电机（task_09）：正常 KM1 吸合 -> M1 得电、M2 失电；硬切 SB0 或 FR1 必须压倒软件强制 PLC 输出
    out09 = _latest_output(TASK09)
    eng09 = json.loads((out09 / "engineering_model.json").read_text(encoding="utf8"))
    healthy = {"POWER", "SB0", "FR1", "FR2"}

    res_on = solve_circuit_conductance(eng09, healthy, {"KM1"})
    assert "KM1/coil" in res_on["energized_coils"]
    assert "M1" in res_on["energized_motors"] and "M2" not in res_on["energized_motors"]
    assert any(n.startswith("m1.motor.") for n in res_on["energized_nets"])

    # 急停 SB0 断开：即使强行令 plc_outputs={"KM1"}，硬接线 SB0/stop 切断控制干线
    res_estop = solve_circuit_conductance(eng09, {"POWER", "FR1", "FR2"}, {"KM1"})
    assert "KM1/coil" not in res_estop["energized_coils"]
    assert res_estop["energized_motors"] == set()
    assert "SB0/stop" in res_estop["open_fault_parts"]

    # FR1 热保护断开：即使强行令 plc_outputs={"KM1"}，M1 支路必须断电，但不阻止备泵 KM2 独立投入
    res_fr1 = solve_circuit_conductance(eng09, {"POWER", "SB0", "FR2"}, {"KM1"})
    assert "KM1/coil" not in res_fr1["energized_coils"]
    assert "M1" not in res_fr1["energized_motors"]
    assert "FR1/trip" in res_fr1["open_fault_parts"]

    res_backup = solve_circuit_conductance(eng09, {"POWER", "SB0", "FR2"}, {"KM2"})
    assert "KM2/coil" in res_backup["energized_coils"]
    assert res_backup["energized_motors"] == {"M2"}

    # 2. 单电机正反转拓扑：FR=0 时硬接线切断 KMF 线圈与电机 M
    rev_spec = {
        "schema_version": 1,
        "name": "rev_twin",
        "inputs": ["POWER", "SB0", "FR", "SB1", "SB2"],
        "outputs": ["KMF", "KMR"],
        "initial_state": "IDLE",
        "states": [
            {"id": "IDLE", "outputs": []},
            {"id": "FWD", "outputs": ["KMF"]},
            {"id": "REV", "outputs": ["KMR"]},
        ],
        "transitions": [
            {"id": "STOP", "from": "*", "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0", "FR"]}},
            {"id": "GO_F", "from": "IDLE", "to": "FWD", "priority": 10, "guard": {"all_true": ["POWER", "SB0", "FR"], "rising": ["SB1"]}},
        ],
    }
    eng_rev = synthesize_project_from_spec(rev_spec)
    assert solve_circuit_conductance(eng_rev, {"POWER", "SB0", "FR"}, {"KMF"})["energized_motors"] == {"M"}
    assert solve_circuit_conductance(eng_rev, {"POWER", "SB0"}, {"KMF"})["energized_motors"] == set()

    # 3. 24 V DC 离散控制（task_07 水箱液位）：进水阀 FILL 经 STOP_OK 常闭独立硬切，报警 ALARM 保持独立
    out07 = _latest_output(TASK07)
    eng07 = json.loads((out07 / "engineering_model.json").read_text(encoding="utf8"))
    spec07 = json.loads((out07 / "control_spec.json").read_text(encoding="utf8"))
    cut_branch = next(b for b in eng07["load_branches"] if b["cutoff_inputs"])
    free_branch = next(b for b in eng07["load_branches"] if not b["cutoff_inputs"])
    cutoff_sig = cut_branch["cutoff_inputs"][0]
    all_in07 = {i["id"] if isinstance(i, dict) else i for i in spec07["inputs"]}

    dc_both = solve_circuit_conductance(eng07, all_in07, {cut_branch["signal"], free_branch["signal"]})
    assert cut_branch["device"] in dc_both["energized_loads"]
    assert free_branch["device"] in dc_both["energized_loads"]

    # 断开硬切常闭信号：即使 PLC 同时输出 FILL 与 ALARM，带硬切的进水阀必失电，独立报警灯不受影响
    dc_cut = solve_circuit_conductance(eng07, all_in07 - {cutoff_sig}, {cut_branch["signal"], free_branch["signal"]})
    assert cut_branch["device"] not in dc_cut["energized_loads"]
    assert free_branch["device"] in dc_cut["energized_loads"]


def test_in_memory_svg_highlighting_leaves_archive_untouched():
    out09 = _latest_output(TASK09)
    before_hashes = {p.name: sha(p) for p in out09.iterdir() if p.is_file()}

    spec = json.loads((out09 / "control_spec.json").read_text(encoding="utf8"))
    eng = json.loads((out09 / "engineering_model.json").read_text(encoding="utf8"))
    norm = normalize_spec(spec)

    state = init_twin(norm)
    healthy = {"POWER", "SB0", "FR1", "FR2"}
    state = step_twin(norm, state, healthy)
    state = step_twin(norm, state, healthy | {"SB1"})
    assert state.state_id == "RUN_1"
    state = step_twin(norm, state, {"POWER", "SB0", "FR2"})
    assert state.state_id == "WAIT_2"
    state = advance_to_next_timer(norm, state, {"POWER", "SB0", "FR2"})
    assert state.state_id == "RUN_2"

    cond = solve_circuit_conductance(eng, {"POWER", "SB0", "FR2"}, norm["states"][state.state_id]["outputs"])
    main_hl = highlight_circuit_svg((out09 / "main_circuit.svg").read_text(encoding="utf8"), cond, "main")
    ctrl_hl = highlight_circuit_svg((out09 / "control_circuit.svg").read_text(encoding="utf8"), cond, "control")
    fsm_hl = highlight_state_svg((out09 / "control_state_diagram.svg").read_text(encoding="utf8"), state, norm)

    # 合法 XML 且包含实时高亮属性
    assert ET.fromstring(main_hl).findall(".//*[@data-twin-state='energized']")
    assert ET.fromstring(ctrl_hl).findall(".//*[@data-twin-state='open-fault']")
    assert ET.fromstring(fsm_hl).findall(".//*[@data-twin-banner='true']")

    # 磁盘归档文件 SHA-256 零变动
    after_hashes = {p.name: sha(p) for p in out09.iterdir() if p.is_file()}
    assert before_hashes == after_hashes
    assert inspect_control_deliverables(out09) == []


def test_app_digital_twin_renders_and_steps_on_examples():
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not at.exception

    for case_dir in (TASK06, TASK07, TASK09):
        at.selectbox(key="task").set_value(str(case_dir.relative_to(ROOT))).run()
        assert not at.exception
        assert any("交互式数字孪生仿真台" in t.label for t in at.tabs)

    # 在 task_09 上真实点击 脉冲按下 SB1 (1拍) -> M1 运行 -> 扳断 FR1 + 快进定时到期 -> M2 接替
    out09 = _latest_output(TASK09)
    ver = out09.name
    at.button(key=f"twin_{ver}_pulse_SB1").click().run()
    assert not at.exception
    assert any(m.value == "RUN_1" for m in at.metric)
    assert any("M1" in str(m.value) for m in at.metric)

    at.toggle(key=f"twin_{ver}_input_FR1").set_value(False).run()
    at.button(key=f"twin_{ver}_scan").click().run()
    assert not at.exception
    assert any(m.value == "WAIT_2" for m in at.metric)

    at.button(key=f"twin_{ver}_advance").click().run()
    assert not at.exception
    assert any(m.value == "RUN_2" for m in at.metric)
    assert any("M2" in str(m.value) for m in at.metric)
    assert inspect_control_deliverables(out09) == []
