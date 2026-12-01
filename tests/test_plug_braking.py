"""通用反接制动（单向/双向、速度/时间原则、串电阻自动计算判别、SVG 符号与数字孪生）测试。"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import pytest
from streamlit.testing.v1 import AppTest
from test_design import Script

from agent.loop import run_agent
from tools.braking_calc import evaluate_plug_braking
from tools.control_export import inspect_control_deliverables, load_property_pack
from tools.control_exec import run_trace
from tools.control_verify import verify_spec
from tools.design import ROOT
from tools.digital_twin import advance_to_next_timer, init_twin, solve_circuit_conductance, step_twin
from tools.fx2n_stage3 import verify_fx2n_equivalence
from tools.pack_drafting import validate_property_pack_structure
from tools.project_audit import check_svg
from tools.project_drawing import draw
from tools.spec_to_project import check_synthesized_project, synthesize_project_from_spec

TASK10 = ROOT / "examples" / "task_10_plug_braking"
TASK11 = ROOT / "examples" / "task_11_reverse_plug_braking"


def _latest_output(case_dir):
    return sorted((case_dir / "output").glob("*/run_meta.json"), reverse=True)[0].parent


def _time_plug_spec():
    return {
        "schema_version": 1,
        "name": "small_motor_time_plug",
        "description": "4 kW 小功率时间原则反接制动（无 KS、不串电阻）",
        "inputs": [
            {"id": "POWER", "label": "控制电源健康"},
            {"id": "SB0", "label": "总急停"},
            {"id": "FR", "label": "热继电器"},
            {"id": "SB1", "label": "启动"},
            {"id": "SB2", "label": "停机制动"},
        ],
        "outputs": ["KM1", "KM2"],
        "timers": [
            {"id": "T_DEAD", "preset_ms": 300},
            {"id": "T_BRAKE", "preset_ms": 1800},
        ],
        "states": [
            {"id": "IDLE", "outputs": [], "active_timers": []},
            {"id": "RUN", "outputs": ["KM1"], "active_timers": []},
            {"id": "BRAKE_DEAD", "outputs": [], "active_timers": ["T_DEAD"]},
            {"id": "BRAKE", "outputs": ["KM2"], "active_timers": ["T_BRAKE"]},
        ],
        "initial_state": "IDLE",
        "transitions": [
            {"id": "fault", "from": "*", "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0", "FR"]}},
            {"id": "brake_done", "from": ["BRAKE"], "to": "IDLE", "priority": 1, "guard": {"timers_done": ["T_BRAKE"]}},
            {"id": "stop_brake", "from": ["RUN"], "to": "BRAKE_DEAD", "priority": 4, "reset_timers": ["T_DEAD"],
             "guard": {"all_true": ["POWER", "SB0", "FR", "SB2"], "all_false": ["SB1"]}},
            {"id": "dead_to_brake", "from": ["BRAKE_DEAD"], "to": "BRAKE", "priority": 6, "reset_timers": ["T_BRAKE"],
             "guard": {"all_true": ["POWER", "SB0", "FR"], "timers_done": ["T_DEAD"]}},
            {"id": "start", "from": ["IDLE"], "to": "RUN", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR"], "all_false": ["SB2"], "rising": ["SB1"], "prev_all_true": ["POWER", "SB0", "FR"]}},
        ],
    }


@pytest.mark.parametrize(("case", "pack_id", "transition", "output"), [
    (None, "pack_plug_braking_time_v1", "start", "KM1"),
    (TASK10, "pack_plug_braking_speed_v1", "start_run", "KM1"),
    (TASK11, "pack_reverse_plug_braking_v1", "start_fwd", "KMF"),
    (TASK11, "pack_reverse_plug_braking_v1", "start_rev", "KMR"),
])
def test_plug_braking_cannot_start_running_without_button_on_second_scan(case, pack_id, transition, output):
    spec = _time_plug_spec() if case is None else json.loads(
        (_latest_output(case) / "control_spec.json").read_text(encoding="utf8")
    )
    pack = load_property_pack(pack_id)
    assert verify_spec(spec, pack)["passed"]

    start = next(item for item in spec["transitions"] if item["id"] == transition)
    start["guard"].pop("rising")
    healthy = {"inputs": ["POWER", "SB0", "FR"]}
    _, restored, second = run_trace(spec, [{"inputs": []}, healthy, healthy])
    assert restored["outputs"] == []
    assert output in second["outputs"]

    report = verify_spec(spec, pack)
    assert not report["passed"]
    assert "safety_violation" in report["reason_codes"]


def test_evaluate_plug_braking_resistor_decisions():
    # 1. 小功率普通制动 -> 自动判别可不串电阻
    small = evaluate_plug_braking(
        power_kw=4.0, voltage_v=380, current_a=8.8, start_factor=6.5,
        bidirectional=False, control_principle="time", duty="normal", resistor_preference="auto",
    )
    assert small["use_resistor"] is False
    assert small["auto_need_resistor"] is False
    assert small["recommended_topology"] == "plug_braking_direct"
    assert small["recommended_outputs"] == ["KM1", "KM2"]
    assert "KS" not in small["recommended_inputs"]
    assert small["warnings"] == []

    # 2. 小功率频繁制动 -> 自动判别需串电阻
    small_freq = evaluate_plug_braking(
        power_kw=4.0, voltage_v=380, current_a=8.8, start_factor=6.5,
        bidirectional=False, control_principle="speed", duty="frequent", resistor_preference="auto",
    )
    assert small_freq["use_resistor"] is True
    assert small_freq["recommended_topology"] == "plug_braking_resistor"
    assert small_freq["resistor_reference"]["reference_ohm_per_phase"] > 0
    assert "KS" in small_freq["recommended_inputs"]

    # 3. 15 kW 大功率单向 -> 自动判别必须串电阻并估算未限流冲击约 2 × I_start
    big = evaluate_plug_braking(
        power_kw=15.0, voltage_v=380, current_a=30.1, start_factor=6.5,
        bidirectional=False, control_principle="speed", duty="normal", resistor_preference="auto",
    )
    assert big["start_current_a"] == 195.65
    assert big["unresisted_plug_current_a"] == 391.3
    assert big["use_resistor"] is True
    assert big["recommended_topology"] == "plug_braking_resistor"
    assert big["resistor_reference"]["reference_ohm_per_phase"] == 2.92

    # 4. 15 kW 用户显式不串电阻 -> 尊重用户选择但给出工程警示
    big_override = evaluate_plug_braking(
        power_kw=15.0, voltage_v=380, current_a=30.1, start_factor=6.5,
        bidirectional=False, control_principle="speed", duty="normal", resistor_preference="without_resistor",
    )
    assert big_override["use_resistor"] is False
    assert big_override["recommended_topology"] == "plug_braking_direct"
    assert len(big_override["warnings"]) == 1

    # 5. 正反转双向：15 kW 串电阻走三接触器，4 kW 不串电阻复用 reverse
    bi_big = evaluate_plug_braking(
        power_kw=15.0, voltage_v=380, current_a=30.1, start_factor=6.5,
        bidirectional=True, control_principle="speed", duty="normal", resistor_preference="auto",
    )
    assert bi_big["recommended_topology"] == "reverse_plug_braking_resistor"
    assert bi_big["recommended_outputs"] == ["KMF", "KMR", "KM3"]
    assert "KS_FWD" in bi_big["recommended_inputs"] and "KS_REV" in bi_big["recommended_inputs"]

    bi_small = evaluate_plug_braking(
        power_kw=4.0, voltage_v=380, current_a=8.8, start_factor=6.5,
        bidirectional=True, control_principle="speed", duty="normal", resistor_preference="auto",
    )
    assert bi_small["recommended_topology"] == "reverse"
    assert bi_small["recommended_outputs"] == ["KMF", "KMR"]


def test_builtin_braking_packs_and_topologies_end_to_end():
    from tools.control_export import pack_summary
    from tools.control_repair import _feedback_payload

    for pid in ("pack_plug_braking_speed_v1", "pack_plug_braking_time_v1", "pack_reverse_plug_braking_v1"):
        pack = load_property_pack(pid)
        assert validate_property_pack_structure(pack, require_frozen=True) == []
        summary = pack_summary(pack)
        assert "IDLE" in summary.get("required_state_ids", [])

    # 验证反例反馈携带失败性质的 property_spec（含 when/trigger），避免修复盲猜
    bad_spec = _time_plug_spec()
    bad_spec["initial_state"] = "STANDBY"
    for s in bad_spec["states"]:
        if s["id"] == "IDLE":
            s["id"] = "STANDBY"
    for tr in bad_spec["transitions"]:
        if tr["to"] == "IDLE":
            tr["to"] = "STANDBY"
        if isinstance(tr["from"], list):
            tr["from"] = ["STANDBY" if x == "IDLE" else x for x in tr["from"]]
    pack_t = load_property_pack("pack_plug_braking_time_v1")
    bad_rep = verify_spec(bad_spec, pack_t)
    fb = _feedback_payload(bad_rep, pack_t)
    f1 = next(item for item in fb["failed_properties"] if item["id"] == "F1-START")
    assert "property_spec" in f1 and "when" in f1["property_spec"]

    # 1. 时间原则无电阻单向反接制动
    spec_t = _time_plug_spec()
    rep_t = verify_spec(spec_t, pack_t)
    assert rep_t["passed"], rep_t["reason_codes"]
    assert verify_fx2n_equivalence(spec_t)["equivalent"] is True
    model_t = synthesize_project_from_spec(spec_t, pack_t)
    assert model_t["spec"]["topology"] == "plug_braking_direct"
    assert not any(p["kind"] == "resistor" for p in model_t["parts"])
    assert check_synthesized_project(model_t, spec_t) == []

    # 2. 双向无电阻反接制动（复用 reverse 拓扑，仅 KMF/KMR）
    out10 = _latest_output(TASK10)
    spec10 = json.loads((out10 / "control_spec.json").read_text(encoding="utf8"))
    pack10 = json.loads((out10 / "property_pack.json").read_text(encoding="utf8"))
    model10 = synthesize_project_from_spec(spec10, pack10)
    assert model10["spec"]["topology"] == "plug_braking_resistor"
    assert sum(1 for p in model10["parts"] if p["kind"] == "resistor") == 3
    assert any(d["id"] == "KS" and "速度继电器" in d["bom"]["规格"] for d in model10["devices"])
    assert check_synthesized_project(model10, spec10) == []

    # 3. 篡改 SVG 电阻符号几何 -> check_svg 必须拦截
    from tools.engineering import revision
    rev10 = revision(model10)
    svg_ok = draw(model10, "main", version=rev10)
    assert check_svg(ET.fromstring(svg_ok), model10, "main", rev10) == []
    svg_tampered = svg_ok.replace("M0 -14V-9L-6 -6L6 -2L-6 2L6 6L0 9V14", "M0 -14V14", 1)
    errs = check_svg(ET.fromstring(svg_tampered), model10, "main", rev10)
    assert any("可见符号几何" in e and "resistor" in e for e in errs), errs

    # 4. 3 接触器双向串电阻拓扑仅在 KMF/KMR 之间建互锁（不误锁 KM3）
    out11 = _latest_output(TASK11)
    spec11 = json.loads((out11 / "control_spec.json").read_text(encoding="utf8"))
    pack11 = json.loads((out11 / "property_pack.json").read_text(encoding="utf8"))
    model11 = synthesize_project_from_spec(spec11, pack11)
    assert model11["spec"]["topology"] == "reverse_plug_braking_resistor"
    assert sum(1 for p in model11["parts"] if p["kind"] == "resistor") == 3
    locked_pairs = {(row["coil"], row["peer"]) for row in model11["interlocks"]}
    assert locked_pairs == {("KMF/coil", "KMR/coil"), ("KMR/coil", "KMF/coil")}
    assert check_synthesized_project(model11, spec11) == []


def test_agent_loop_with_evaluate_plug_braking_tool(tmp_path):
    (tmp_path / "materials").mkdir()
    (tmp_path / "task.md").write_text(
        "# 4 kW 小功率时间原则反接制动\n\n请先评估是否需要串电阻，再按 pack_plug_braking_time_v1 设计并导出。",
        encoding="utf8",
    )
    script = Script([
        ("evaluate_plug_braking", {
            "power_kw": 4.0, "voltage_v": 380, "current_a": 8.8, "efficiency": None, "cos_phi": None,
            "start_factor": 6.5, "bidirectional": False, "control_principle": "time",
            "duty": "normal", "resistor_preference": "auto",
        }),
        ("list_property_packs", {}),
        ("verify_control_spec", {"pack_id": "pack_plug_braking_time_v1", "spec": _time_plug_spec()}),
        ("export_control_spec", {"note": "4 kW 小功率时间原则反接制动通过全部五维验证。"}),
    ])
    folder, meta = run_agent(tmp_path, mock=script)
    assert meta["status"] == "complete"
    assert inspect_control_deliverables(folder) == []
    report_md = (folder / "design_report.md").read_text(encoding="utf8")
    assert "反接制动方式与限流电阻决策依据" in report_md
    assert "时间原则" in report_md


def test_flagship_braking_examples_audit_and_app_digital_twin():
    for case_dir in (TASK10, TASK11):
        out = _latest_output(case_dir)
        assert inspect_control_deliverables(out) == []

    # 数字孪生逻辑 + 主回路导通检验
    out11 = _latest_output(TASK11)
    spec11 = json.loads((out11 / "control_spec.json").read_text(encoding="utf8"))
    model11 = json.loads((out11 / "engineering_model.json").read_text(encoding="utf8"))
    st = init_twin(spec11)
    st = step_twin(spec11, st, {"POWER", "SB0", "FR"})
    st = step_twin(spec11, st, {"POWER", "SB0", "FR", "SB1"})
    assert st.state_id == "FWD_RUN"
    assert "M1" in solve_circuit_conductance(model11, {"POWER", "SB0", "FR"}, {"KMF", "KM3"})["energized_motors"]
    st = step_twin(spec11, st, {"POWER", "SB0", "FR", "KS_FWD", "SB3"})
    assert st.state_id == "FWD_BRAKE_DEAD"
    st = advance_to_next_timer(spec11, st, {"POWER", "SB0", "FR", "KS_FWD"})
    assert st.state_id == "FWD_BRAKE"
    assert "M1" in solve_circuit_conductance(model11, {"POWER", "SB0", "FR", "KS_FWD"}, {"KMR"})["energized_motors"]

    # Streamlit 网页端交互验证（task_10 与 task_11）
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not at.exception

    out10 = _latest_output(TASK10)
    ver10 = out10.name
    at.selectbox(key="task").set_value(str(TASK10.relative_to(ROOT))).run()
    assert not at.exception
    assert any("交互式数字孪生仿真台" in t.label for t in at.tabs)
    at.button(key=f"twin_{ver10}_pulse_SB1").click().run()
    assert any(m.value == "RUN" for m in at.metric)
    at.toggle(key=f"twin_{ver10}_input_KS").set_value(True).run()
    at.button(key=f"twin_{ver10}_pulse_SB2").click().run()
    assert any(m.value == "BRAKE_DEAD" for m in at.metric)
    at.button(key=f"twin_{ver10}_advance").click().run()
    assert any(m.value == "BRAKE" for m in at.metric)
    # 模拟 KS 触点粘连 -> 快进至超时保护自动切除回 IDLE
    at.button(key=f"twin_{ver10}_advance").click().run()
    assert any(m.value == "IDLE" for m in at.metric)

    ver11 = out11.name
    at.selectbox(key="task").set_value(str(TASK11.relative_to(ROOT))).run()
    assert not at.exception
    at.button(key=f"twin_{ver11}_pulse_SB1").click().run()
    assert any(m.value == "FWD_RUN" for m in at.metric)
    at.toggle(key=f"twin_{ver11}_input_KS_FWD").set_value(True).run()
    at.button(key=f"twin_{ver11}_pulse_SB3").click().run()
    assert any(m.value == "FWD_BRAKE_DEAD" for m in at.metric)
    at.button(key=f"twin_{ver11}_advance").click().run()
    assert any(m.value == "FWD_BRAKE" for m in at.metric)
