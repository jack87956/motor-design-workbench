"""高优先级代码审查问题的复现与回归测试（FX2N 定时精度、制动电阻阻值来源、冲击电流工况区分）。"""
from __future__ import annotations

import copy
import csv
import json
from pathlib import Path

import pytest
from test_design import Script

from agent.loop import run_agent
from tools.control_export import export_control_deliverables, inspect_control_deliverables, load_property_pack
from tools.control_verify import verify_spec
from tools.design import ROOT
from tools.fx2n_stage3 import compile_spec_to_fx2n
from tools.spec_to_project import synthesize_project_from_spec


def _p1_speed_spec(dead_ms=300):
    return {
        "schema_version": 1,
        "name": f"p1_speed_plug_{dead_ms}ms",
        "description": "15 kW 单向运转与速度继电器 KS 反接制动",
        "inputs": [
            {"id": "POWER", "label": "控制电源健康"},
            {"id": "SB0", "label": "总急停常闭健康"},
            {"id": "FR", "label": "热继电器健康"},
            {"id": "SB1", "label": "正向启动按钮"},
            {"id": "SB2", "label": "停机反接制动按钮"},
            {"id": "KS", "label": "速度继电器正转触点"},
        ],
        "outputs": ["KM1", "KM2"],
        "timers": [
            {"id": "T_DEAD", "preset_ms": dead_ms, "description": "运行切反接制动灭弧死区"},
            {"id": "T_BRAKE_MAX", "preset_ms": 3000, "description": "KS 粘连超时强制切除"},
        ],
        "states": [
            {"id": "IDLE", "outputs": [], "active_timers": []},
            {"id": "RUN", "outputs": ["KM1"], "active_timers": []},
            {"id": "BRAKE_DEAD", "outputs": [], "active_timers": ["T_DEAD"]},
            {"id": "BRAKE", "outputs": ["KM2"], "active_timers": ["T_BRAKE_MAX"]},
        ],
        "initial_state": "IDLE",
        "transitions": [
            {"id": "fault_stop", "from": "*", "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0", "FR"]}},
            {"id": "brake_zero_cutoff", "from": ["BRAKE"], "to": "IDLE", "priority": 1, "guard": {"all_false": ["KS"]}},
            {"id": "brake_stuck_timeout", "from": ["BRAKE"], "to": "IDLE", "priority": 2, "guard": {"timers_done": ["T_BRAKE_MAX"]}},
            {"id": "dead_zero_abort", "from": ["BRAKE_DEAD"], "to": "IDLE", "priority": 3, "guard": {"all_false": ["KS"]}},
            {"id": "run_stop_brake", "from": ["RUN"], "to": "BRAKE_DEAD", "priority": 4, "reset_timers": ["T_DEAD"],
             "guard": {"all_true": ["POWER", "SB0", "FR", "SB2", "KS"], "all_false": ["SB1"]}},
            {"id": "run_stop_zero", "from": ["RUN"], "to": "IDLE", "priority": 5,
             "guard": {"all_true": ["POWER", "SB0", "FR", "SB2"], "all_false": ["KS"]}},
            {"id": "dead_to_brake", "from": ["BRAKE_DEAD"], "to": "BRAKE", "priority": 6, "reset_timers": ["T_BRAKE_MAX"],
             "guard": {"all_true": ["POWER", "SB0", "FR", "KS"], "timers_done": ["T_DEAD"]}},
            {"id": "start_run", "from": ["IDLE"], "to": "RUN", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR"], "all_false": ["SB2"], "rising": ["SB1"], "prev_all_true": ["POWER", "SB0", "FR"]}},
        ],
    }


def _p2_time_spec():
    return {
        "schema_version": 1,
        "name": "p2_time_plug_4kw",
        "description": "4 kW 小功率单向运转与时间原则反接制动（不串电阻）",
        "inputs": [
            {"id": "POWER", "label": "控制电源健康"},
            {"id": "SB0", "label": "总急停常闭健康"},
            {"id": "FR", "label": "热继电器健康"},
            {"id": "SB1", "label": "启动按钮"},
            {"id": "SB2", "label": "停机定时反接制动按钮"},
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
            {"id": "fault_stop", "from": "*", "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0", "FR"]}},
            {"id": "brake_done", "from": ["BRAKE"], "to": "IDLE", "priority": 1, "guard": {"timers_done": ["T_BRAKE"]}},
            {"id": "run_to_dead", "from": ["RUN"], "to": "BRAKE_DEAD", "priority": 4, "reset_timers": ["T_DEAD"],
             "guard": {"all_true": ["POWER", "SB0", "FR", "SB2"], "all_false": ["SB1"]}},
            {"id": "dead_to_brake", "from": ["BRAKE_DEAD"], "to": "BRAKE", "priority": 6, "reset_timers": ["T_BRAKE"],
             "guard": {"all_true": ["POWER", "SB0", "FR"], "timers_done": ["T_DEAD"]}},
            {"id": "start_run", "from": ["IDLE"], "to": "RUN", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR"], "all_false": ["SB2"], "rising": ["SB1"], "prev_all_true": ["POWER", "SB0", "FR"]}},
        ],
    }


def _p3_reverse_spec():
    out11 = sorted((ROOT / "examples/task_11_reverse_plug_braking/output").glob("*/run_meta.json"), reverse=True)[0].parent
    return json.loads((out11 / "control_spec.json").read_text(encoding="utf8"))


def _read_bom_map(folder: Path):
    with (folder / "bom.csv").open(encoding="utf-8-sig", newline="") as f:
        return {row["器件"]: row for row in csv.DictReader(f)}


def test_fx2n_blocks_unrepresentable_250ms_timer_and_allows_300ms(tmp_path):
    """问题 1：250 ms 死区无法由 FX2N 100 ms 时基定时器精确表达，必须阻止编译/导出而非静默取整为 K2(200 ms)。"""
    pack_250 = copy.deepcopy(load_property_pack("pack_plug_braking_speed_v1"))
    for prop in pack_250["properties"]:
        if prop["id"] == "T1-DEAD-TIME":
            prop["min_ms"] = 250
    spec_250 = _p1_speed_spec(dead_ms=250)
    rep_250 = verify_spec(spec_250, pack_250)
    assert rep_250["passed"], rep_250["reason_codes"]

    # 当前版本会静默 round(250/100)=2 -> OUT T0 K2 (200ms)，修复后必须明确报错拦截
    with pytest.raises(ValueError, match="100 ms|无法精确表达|FX2N"):
        compile_spec_to_fx2n(spec_250)
    with pytest.raises(ValueError, match="100 ms|无法精确表达|FX2N"):
        export_control_deliverables(tmp_path / "out_250", spec_250, pack_250, rep_250, [], note="250ms死区测试")
    assert not (tmp_path / "out_250" / "fx2n_program.txt").exists()

    # 可精确表达的 300 ms 正常编译与导出，指令必须为 OUT T0 K3
    pack_300 = load_property_pack("pack_plug_braking_speed_v1")
    spec_300 = _p1_speed_spec(dead_ms=300)
    rep_300 = verify_spec(spec_300, pack_300)
    assert rep_300["passed"]
    out_300 = tmp_path / "out_300"
    export_control_deliverables(out_300, spec_300, pack_300, rep_300, [], note="300ms死区正常导出")
    il_text = (out_300 / "fx2n_program.txt").read_text(encoding="utf8")
    assert "OUT T0 K3" in il_text
    assert inspect_control_deliverables(out_300) == []


def test_braking_resistor_calculation_not_overridden_by_template_default(tmp_path):
    """问题 2：P1/P3 本轮计算得 2.92 Ω/相，BOM 与报告不得被模板固定值 3.85 覆盖；无计算依据时标「待核」。"""
    # P1: 15 kW 单向速度反接制动（调用 evaluate_plug_braking 后使用内置包 pack_plug_braking_speed_v1）
    p1_dir = tmp_path / "p1"
    (p1_dir / "materials").mkdir(parents=True)
    (p1_dir / "task.md").write_text("# 15 kW 单向速度反接制动\n\n15 kW / 380 V / 30.1 A，启动倍率 6.5。", encoding="utf8")
    folder1, meta1 = run_agent(
        p1_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_plug_braking_speed_v1", "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "P1 15 kW 单向反接制动导出"}),
        ]),
    )
    assert meta1["status"] == "complete"
    bom1 = _read_bom_map(folder1)
    report1 = (folder1 / "design_report.md").read_text(encoding="utf8")
    assert "2.92" in bom1["R"]["规格"], bom1["R"]
    assert "3.85" not in bom1["R"]["规格"], bom1["R"]
    assert "2.92" in report1 and "3.85" not in report1
    assert inspect_control_deliverables(folder1) == []

    # P3: 15 kW 正反转双向反接制动（调用 evaluate_plug_braking 后使用内置包 pack_reverse_plug_braking_v1）
    p3_dir = tmp_path / "p3"
    (p3_dir / "materials").mkdir(parents=True)
    (p3_dir / "task.md").write_text("# 15 kW 双向反接制动\n\n15 kW / 380 V / 30.1 A，启动倍率 6.5，频繁制动。", encoding="utf8")
    folder3, meta3 = run_agent(
        p3_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": True, "control_principle": "speed",
                "duty": "frequent", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_reverse_plug_braking_v1", "spec": _p3_reverse_spec()}),
            ("export_control_spec", {"note": "P3 15 kW 双向反接制动导出"}),
        ]),
    )
    assert meta3["status"] == "complete"
    bom3 = _read_bom_map(folder3)
    report3 = (folder3 / "design_report.md").read_text(encoding="utf8")
    assert "2.92" in bom3["R"]["规格"], bom3["R"]
    assert "3.85" not in bom3["R"]["规格"], bom3["R"]
    assert "2.92" in report3 and "3.85" not in report3
    assert inspect_control_deliverables(folder3) == []

    # 无本轮铭牌计算依据时：不得填固定阻值，必须标「待核」
    no_calc_dir = tmp_path / "no_calc"
    pack_speed = load_property_pack("pack_plug_braking_speed_v1")
    spec_s = _p1_speed_spec(300)
    rep_s = verify_spec(spec_s, pack_speed)
    export_control_deliverables(no_calc_dir, spec_s, pack_speed, rep_s, [], note="无铭牌依据导出")
    bom_nc = _read_bom_map(no_calc_dir)
    report_nc = (no_calc_dir / "design_report.md").read_text(encoding="utf8")
    assert "待核" in bom_nc["R"]["规格"]
    assert "3.85" not in bom_nc["R"]["规格"]
    assert "待核" in report_nc and "3.85" not in report_nc
    assert inspect_control_deliverables(no_calc_dir) == []


def test_plug_braking_sizing_distinguishes_normal_start_from_plug_braking(tmp_path):
    """问题 3：P2（4 kW 不串电阻时间反接制动）配电计算须区分普通启动与反接制动两个工况并写明依据和边界。"""
    pack_p2 = copy.deepcopy(load_property_pack("pack_plug_braking_time_v1"))
    pack_p2["motors"] = [{
        "id": "M1",
        "outputs": ["KM1", "KM2"],
        "power_kw": 4.0,
        "voltage_v": 380,
        "current_a": 8.8,
        "efficiency": None,
        "cos_phi": None,
        "start_factor": 6.5,
        "evidence": {"file": "task.md", "quote": "4 kW / 380 V / 8.8 A，启动倍率 6.5"},
    }]
    spec_p2 = _p2_time_spec()
    model = synthesize_project_from_spec(spec_p2, pack_p2)
    sizing = model["sizing"]

    # 1. 普通冷启动工况保留：57.2 A，见证为 IDLE -> RUN
    assert sizing["I_peak"] == pytest.approx(57.2)
    assert sizing["peak_witness"]["from_state"] == "IDLE"
    assert sizing["peak_witness"]["to_state"] == "RUN"

    # 2. 必须独立区分反接制动工况（不把 BRAKE_DEAD -> BRAKE 混同为普通启动，也不直接用单一倍数替代真实核算）
    assert "braking_inrush" in sizing, "sizing 未区分反接制动工况"
    brk = sizing["braking_inrush"]
    assert brk["resistor"] is False
    assert brk["witness"]["from_state"] == "BRAKE_DEAD"
    assert brk["witness"]["to_state"] == "BRAKE"
    assert brk["braking_outputs"] == ["KM2"]
    assert brk["requires_separate_verification"] is True
    assert "basis" in brk and "boundary" in brk
    assert "s" in brk["basis"] or "转差" in brk["basis"]
    assert "待" in brk["boundary"] or "核" in brk["boundary"]

    # 3. 导出报告中须同时清晰展示普通启动工况与反接制动工况的依据与适用边界
    out_p2 = tmp_path / "out_p2"
    rep_p2 = verify_spec(spec_p2, pack_p2)
    assert rep_p2["passed"]
    export_control_deliverables(out_p2, spec_p2, pack_p2, rep_p2, [], note="P2 冲击电流工况区分验证")
    report_p2 = (out_p2 / "design_report.md").read_text(encoding="utf8")
    assert "普通冷启动" in report_p2 or "启动尖峰" in report_p2
    assert "反接制动工况" in report_p2
    assert "适用边界" in report_p2 or "边界" in report_p2
    assert inspect_control_deliverables(out_p2) == []


def test_fx2n_timer_bounds_and_braking_eval_tamper_audit(tmp_path):
    """补充边界校验：FX2N 定时器上下界与 braking_eval / BOM 篡改拦截。"""
    for bad_ms in (0, 50, 250, 3_276_800):
        with pytest.raises(ValueError, match="FX2N 定时编译阻止"):
            compile_spec_to_fx2n(_p1_speed_spec(dead_ms=bad_ms))

    # 篡改导出包中的 braking_eval 阻值或 bom.csv -> 独立审计必须报错
    p1_dir = tmp_path / "tamper_p1"
    (p1_dir / "materials").mkdir(parents=True)
    (p1_dir / "task.md").write_text("# 15 kW 单向速度反接制动\n\n15 kW / 380 V / 30.1 A。", encoding="utf8")
    folder, meta = run_agent(
        p1_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_plug_braking_speed_v1", "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "防篡改审计测试"}),
        ]),
    )
    assert meta["status"] == "complete"
    assert inspect_control_deliverables(folder) == []

    # 篡改 bom.csv 中的 2.92 -> 3.85（即使关闭 manifest 核对也必须被模型重算拦截）
    bom_path = folder / "bom.csv"
    orig_bom = bom_path.read_text(encoding="utf-8-sig")
    bom_path.write_text(orig_bom.replace("2.92", "3.85"), encoding="utf-8-sig")
    errs_bom = inspect_control_deliverables(folder, verify_manifest=False)
    assert any("bom.csv" in e for e in errs_bom), errs_bom
    bom_path.write_text(orig_bom, encoding="utf-8-sig")

    # 篡改 engineering_model.json 中的 braking_eval.result 阻值 -> 独立重算必须拦截
    eng_path = folder / "engineering_model.json"
    eng = json.loads(eng_path.read_text(encoding="utf8"))
    eng["braking_eval"]["result"]["resistor_reference"]["reference_ohm_per_phase"] = 3.85
    eng_path.write_text(json.dumps(eng, ensure_ascii=False, indent=2), encoding="utf8")
    errs_eval = inspect_control_deliverables(folder, verify_manifest=False)
    assert any("braking_eval" in e for e in errs_eval), errs_eval


def test_midstream_requirement_change_and_no_builtin_pack_offline_pipeline(tmp_path):
    """离线端到端核对：中途改需求（4 kW 时间不串电阻 → 15 kW KS 串电阻）与无内置模板自定义草拟-冻结-导出闭环。"""
    from tools.pack_drafting import freeze_property_pack

    # 1. 中途改需求（同一任务目录两轮运行，验证不残留第一轮 4 kW 不串电阻状态）
    mid_dir = tmp_path / "midstream"
    (mid_dir / "materials").mkdir(parents=True)
    (mid_dir / "task.md").write_text("# 4 kW 单向时间反接制动（初版）\n\n4 kW / 380 V / 8.8 A，不串电阻。", encoding="utf8")
    f1, m1 = run_agent(
        mid_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 4.0, "voltage_v": 380, "current_a": 8.8, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "time",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_plug_braking_time_v1", "spec": _p2_time_spec()}),
            ("export_control_spec", {"note": "初版 4 kW 不串电阻导出"}),
        ]),
    )
    assert m1["status"] == "complete"
    assert "R" not in _read_bom_map(f1)
    assert inspect_control_deliverables(f1) == []

    (mid_dir / "task.md").write_text(
        "# 15 kW 单向速度反接制动（中途变更需求）\n\n改为 15 kW / 380 V / 30.1 A 频繁制动，改用 KS 速度原则并核算串电阻。",
        encoding="utf8",
    )
    f2, m2 = run_agent(
        mid_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "frequent", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_plug_braking_speed_v1", "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "变更后 15 kW KS 串电阻导出"}),
        ]),
    )
    assert m2["status"] == "complete"
    bom2 = _read_bom_map(f2)
    assert "R" in bom2 and "2.92" in bom2["R"]["规格"] and "3.85" not in bom2["R"]["规格"]
    assert inspect_control_deliverables(f2) == []

    # 2. 无内置模板（4 kW 正反转双向不串电阻时间原则反接制动：起草草案 -> 人工冻结 -> 验证导出）
    custom_dir = tmp_path / "no_builtin"
    (custom_dir / "materials").mkdir(parents=True)
    (custom_dir / "task.md").write_text("# 4 kW 双向不串电阻时间反接制动\n\n无 KS，仅 KMF/KMR。", encoding="utf8")
    custom_pack = {
        "schema_version": 1,
        "pack_id": "pack_custom_bidir_time_direct_v1",
        "title": "4 kW 正反转双向不串电阻时间原则反接制动",
        "frozen": False,
        "required_inputs": ["POWER", "SB0", "FR", "SB1", "SB2", "SB3"],
        "required_outputs": ["KMF", "KMR"],
        "braking": {
            "mode": "bidirectional",
            "principle": "time",
            "resistor": False,
            "basis": "4 kW 小功率非频繁制动，按时间原则不串电阻双向反接制动。",
        },
        "environment_assumptions": [
            {"id": "E1", "description": "不互斥按压启动与停机键", "expr": {"at_most_one": [{"input": "SB1"}, {"input": "SB2"}, {"input": "SB3"}]}},
        ],
        "requirements": [
            {"id": "REQ-1", "criticality": "safety", "quote": "KMF/KMR 互斥且故障全停防自启", "property_ids": ["S1-MUTEX", "S2-HEALTH", "I1-INIT"]},
            {"id": "REQ-2", "criticality": "timing", "quote": "换相死区 >= 300 ms 且制动定时切除", "property_ids": ["T1-DEAD", "T2-BRAKE-MAX"]},
            {"id": "REQ-3", "criticality": "functional", "quote": "正反转启动与制动可达", "property_ids": ["R1-FWD", "R2-REV"]},
        ],
        "properties": [
            {"id": "S1-MUTEX", "kind": "safety", "check_initial": True, "expr": {"not_both": [{"output": "KMF"}, {"output": "KMR"}]}},
            {"id": "S2-HEALTH", "kind": "safety", "check_initial": True, "expr": {"implies": [{"not": {"and": [{"input": "POWER"}, {"input": "SB0"}, {"input": "FR"}]}}, {"all_outputs_off": True}]}},
            {"id": "I1-INIT", "kind": "initial", "expr": {"all_outputs_off": True}},
            {"id": "T1-DEAD", "kind": "timing", "subtype": "min_delay_between",
             "from_event": {"falling_output": "KMF"}, "to_event": {"rising_output": "KMR"},
             "reset_on": {"or": [{"not": {"input": "POWER"}}, {"not": {"input": "SB0"}}, {"not": {"input": "FR"}}]},
             "min_ms": 300},
            {"id": "T2-BRAKE-MAX", "kind": "timing", "subtype": "max_timeout_to",
             "from_event": {"state_is": "FWD_BRAKE"},
             "while_assumptions": {"and": [{"input": "POWER"}, {"input": "SB0"}, {"input": "FR"}, {"not": {"input": "SB1"}}, {"not": {"input": "SB2"}}]},
             "must_reach": {"all_outputs_off": True}, "min_ms": 1000, "max_ms": 2000},
            {"id": "R1-FWD", "kind": "reachability", "target": {"output": "KMF"}},
            {"id": "R2-REV", "kind": "reachability", "target": {"output": "KMR"}},
        ],
    }
    fdraft, mdraft = run_agent(
        custom_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 4.0, "voltage_v": 380, "current_a": 8.8, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": True, "control_principle": "time",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("propose_property_pack_draft", {"pack": custom_pack}),
        ]),
    )
    assert mdraft["status"] == "needs_input"
    draft_dict = json.loads((fdraft / "draft_property_pack.json").read_text(encoding="utf8"))
    frozen_info = freeze_property_pack(draft_dict, custom_dir)
    custom_spec = {
        "schema_version": 1,
        "name": "custom_bidir_time_direct",
        "description": "4 kW 双向不串电阻时间原则反接制动",
        "inputs": [{"id": i} for i in ["POWER", "SB0", "FR", "SB1", "SB2", "SB3"]],
        "outputs": ["KMF", "KMR"],
        "timers": [{"id": "T_DEAD", "preset_ms": 300}, {"id": "T_BRAKE", "preset_ms": 1500}],
        "states": [
            {"id": "IDLE", "outputs": [], "active_timers": []},
            {"id": "STOP_DEAD", "outputs": [], "active_timers": ["T_DEAD"]},
            {"id": "FWD_RUN", "outputs": ["KMF"], "active_timers": []},
            {"id": "REV_RUN", "outputs": ["KMR"], "active_timers": []},
            {"id": "FWD_DEAD", "outputs": [], "active_timers": ["T_DEAD"]},
            {"id": "FWD_BRAKE", "outputs": ["KMR"], "active_timers": ["T_BRAKE"]},
            {"id": "REV_DEAD", "outputs": [], "active_timers": ["T_DEAD"]},
            {"id": "REV_BRAKE", "outputs": ["KMF"], "active_timers": ["T_BRAKE"]},
        ],
        "initial_state": "IDLE",
        "transitions": [
            {"id": "fault", "from": ["FWD_RUN", "REV_RUN", "FWD_DEAD", "FWD_BRAKE", "REV_DEAD", "REV_BRAKE", "STOP_DEAD"],
             "to": "STOP_DEAD", "priority": 0, "reset_timers": ["T_DEAD"], "guard": {"any_false": ["POWER", "SB0", "FR"]}},
            {"id": "fault_idle", "from": ["IDLE"], "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0", "FR"]}},
            {"id": "fb_done", "from": ["FWD_BRAKE"], "to": "STOP_DEAD", "priority": 1, "reset_timers": ["T_DEAD"], "guard": {"timers_done": ["T_BRAKE"]}},
            {"id": "rb_done", "from": ["REV_BRAKE"], "to": "STOP_DEAD", "priority": 1, "reset_timers": ["T_DEAD"], "guard": {"timers_done": ["T_BRAKE"]}},
            {"id": "sd_done", "from": ["STOP_DEAD"], "to": "IDLE", "priority": 2, "guard": {"all_true": ["POWER", "SB0", "FR"], "timers_done": ["T_DEAD"]}},
            {"id": "fwd_stop", "from": ["FWD_RUN"], "to": "FWD_DEAD", "priority": 4, "reset_timers": ["T_DEAD"],
             "guard": {"all_true": ["POWER", "SB0", "FR", "SB3"], "all_false": ["SB1", "SB2"]}},
            {"id": "rev_stop", "from": ["REV_RUN"], "to": "REV_DEAD", "priority": 4, "reset_timers": ["T_DEAD"],
             "guard": {"all_true": ["POWER", "SB0", "FR", "SB3"], "all_false": ["SB1", "SB2"]}},
            {"id": "fd_to_b", "from": ["FWD_DEAD"], "to": "FWD_BRAKE", "priority": 5, "reset_timers": ["T_BRAKE"],
             "guard": {"all_true": ["POWER", "SB0", "FR"], "timers_done": ["T_DEAD"]}},
            {"id": "rd_to_b", "from": ["REV_DEAD"], "to": "REV_BRAKE", "priority": 5, "reset_timers": ["T_BRAKE"],
             "guard": {"all_true": ["POWER", "SB0", "FR"], "timers_done": ["T_DEAD"]}},
            {"id": "start_f", "from": ["IDLE"], "to": "FWD_RUN", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR"], "all_false": ["SB2", "SB3"], "rising": ["SB1"], "prev_all_true": ["POWER", "SB0", "FR"]}},
            {"id": "start_r", "from": ["IDLE"], "to": "REV_RUN", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR"], "all_false": ["SB1", "SB3"], "rising": ["SB2"], "prev_all_true": ["POWER", "SB0", "FR"]}},
        ],
    }
    fcustom, mcustom = run_agent(
        custom_dir,
        mock=Script([
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": frozen_info["pack_id"], "spec": custom_spec}),
            ("export_control_spec", {"note": "自定义双向时间无电阻反接制动导出"}),
        ]),
    )
    assert mcustom["status"] == "complete"
    assert inspect_control_deliverables(fcustom) == []
    assert "OUT T0 K3" in (fcustom / "fx2n_program.txt").read_text(encoding="utf8")
    assert "OUT T1 K15" in (fcustom / "fx2n_program.txt").read_text(encoding="utf8")
