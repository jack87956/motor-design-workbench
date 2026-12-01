"""Stage 5 状态机耦合多电机分级配电计算与目录选型验收测试。"""
import copy
import json
import shutil

import pytest

from tools.control_export import inspect_control_deliverables
from tools.design import ROOT
from tools.motor_sizing import (
    analyze_concurrent_loads,
    check_motor_evidence,
    motor_pack_errors,
    size_multi_motor_distribution,
)

TASK09 = ROOT / "examples" / "task_09_alternating_dual_pump"


def _two_75kw_motors():
    return [
        {
            "id": "M1",
            "outputs": ["KM1"],
            "power_kw": 7.5,
            "voltage_v": 380,
            "current_a": 15.2,
            "efficiency": None,
            "cos_phi": None,
            "start_factor": 6.5,
            "evidence": {"file": "task.md", "quote": "7.5 kW / 380 V / 15.2 A"},
        },
        {
            "id": "M2",
            "outputs": ["KM2"],
            "power_kw": 7.5,
            "voltage_v": 380,
            "current_a": 15.2,
            "efficiency": None,
            "cos_phi": None,
            "start_factor": 6.5,
            "evidence": {"file": "task.md", "quote": "7.5 kW / 380 V / 15.2 A"},
        },
    ]


def _sequential_dual_motor_spec():
    return {
        "schema_version": 1,
        "name": "dual_motor_seq_sized",
        "inputs": ["POWER", "SB0", "FR1", "FR2", "SB1"],
        "outputs": ["KM1", "KM2"],
        "timers": [{"id": "T_SEQ", "preset_ms": 5000}],
        "initial_state": "IDLE",
        "states": [
            {"id": "IDLE", "outputs": []},
            {"id": "M1_ONLY", "outputs": ["KM1"], "active_timers": ["T_SEQ"]},
            {"id": "BOTH_RUN", "outputs": ["KM1", "KM2"]},
        ],
        "transitions": [
            {"id": "STOP", "from": "*", "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0", "FR1", "FR2"]}},
            {"id": "START_M1", "from": "IDLE", "to": "M1_ONLY", "priority": 10, "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2"], "rising": ["SB1"]}},
            {"id": "START_M2", "from": "M1_ONLY", "to": "BOTH_RUN", "priority": 10, "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2"], "timers_done": ["T_SEQ"]}},
        ],
    }


def test_mutex_vs_concurrent_staggered_sizing():
    motors = _two_75kw_motors()

    # 1. 互斥双泵（task_09）：永不同时运行 -> 持续电流 15.2 A，启动尖峰 98.8 A，总开关 25 A 档
    spec_mutex = json.loads((TASK09 / "materials" / "reference_control_spec.json").read_text(encoding="utf8"))
    s_mutex = size_multi_motor_distribution(spec_mutex, motors)
    assert s_mutex["max_concurrent_motors"] == 1
    assert s_mutex["I_bus_cont"] == pytest.approx(15.2)
    assert s_mutex["I_peak"] == pytest.approx(15.2 * 6.5)
    assert s_mutex["I_calc"] == pytest.approx(19.0)
    assert s_mutex["main_breaker"]["model"] == "NSX100F TM25D"
    assert all("LC1D18" in b["contactor"]["spec"] for b in s_mutex["branches"])
    assert all("LRD21" in b["overload"]["spec"] for b in s_mutex["branches"])
    assert all(b["breaker"]["model"] == "GV2ME20" for b in s_mutex["branches"])
    assert all(b["wire"]["cross_section_mm2"] == 2.5 for b in s_mutex["branches"])

    # 2. 顺序双机并运：存在 BOTH_RUN 同时态（30.4 A），且错峰启动尖峰 15.2 + 98.8 = 114.0 A（远低于双机同启 197.6 A）
    s_seq = size_multi_motor_distribution(_sequential_dual_motor_spec(), motors)
    assert s_seq["max_concurrent_motors"] == 2
    assert s_seq["I_bus_cont"] == pytest.approx(30.4)
    assert s_seq["I_peak"] == pytest.approx(15.2 + 15.2 * 6.5)
    assert s_seq["I_peak"] < 2 * 15.2 * 6.5
    assert s_seq["I_calc"] == pytest.approx(38.0)
    assert s_seq["main_breaker"]["rated_a"] > s_mutex["main_breaker"]["rated_a"]
    assert s_seq["main_breaker"]["model"] == "NSX100F TM40D"


def test_relay_catalog_gap_nameplate_plausibility_and_forged_quote(tmp_path):
    # 1. 热继电器目录缺口（21 A 落入 18–23 A 缺口）须如实提示待核
    gap_motors = _two_75kw_motors()
    gap_motors[0]["power_kw"] = 11.0
    gap_motors[0]["current_a"] = 21.0
    gap_motors[0]["evidence"]["quote"] = "11 kW / 380 V / 21 A"
    sized = size_multi_motor_distribution(_sequential_dual_motor_spec(), gap_motors)
    assert "缺口" in sized["branches"][0]["overload"]["spec"]
    assert "待核" in sized["branches"][0]["overload"]["spec"]

    # 2. 物理矛盾铭牌（7.5 kW / 380 V / 2 A：输出功率 > 视在功率）必须报错
    bad_pack = {
        "required_outputs": ["KM1", "KM2"],
        "motors": copy.deepcopy(_two_75kw_motors()),
    }
    bad_pack["motors"][0]["current_a"] = 2.0
    bad_pack["motors"][0]["evidence"]["quote"] = "7.5 kW / 380 V / 2 A"
    errs = motor_pack_errors(bad_pack)
    assert any("视在功率" in e for e in errs), errs

    # 3. 伪造原文引文（task.md 中不存在该引文）必须被 check_motor_evidence 拦截
    (tmp_path / "materials").mkdir()
    (tmp_path / "task.md").write_text("# 铭牌测试\n电机功率为 5.5 kW / 380 V / 11.6 A。", encoding="utf8")
    forged_pack = {
        "required_outputs": ["KM1", "KM2"],
        "motors": _two_75kw_motors(),
    }
    with pytest.raises(ValueError, match="原文不符"):
        check_motor_evidence(forged_pack, tmp_path)


def test_sizing_and_bom_tamper_caught_by_independent_audit(tmp_path):
    summary = json.loads((TASK09 / "acceptance_summary.json").read_text(encoding="utf8"))
    src_dir = TASK09 / summary["output"]
    assert inspect_control_deliverables(src_dir) == []

    # 篡改 bom.csv
    bad_bom = tmp_path / "bad_bom"
    shutil.copytree(src_dir, bad_bom)
    bom_txt = (bad_bom / "bom.csv").read_text(encoding="utf-8-sig")
    (bad_bom / "bom.csv").write_text(bom_txt.replace("NSX100F TM25D", "FAKE-999A"), encoding="utf-8-sig")
    errs_bom = inspect_control_deliverables(bad_bom, verify_manifest=False)
    assert any("bom.csv" in e for e in errs_bom), errs_bom

    # 篡改 engineering_model.json["sizing"]
    bad_sizing = tmp_path / "bad_sizing"
    shutil.copytree(src_dir, bad_sizing)
    eng = json.loads((bad_sizing / "engineering_model.json").read_text(encoding="utf8"))
    eng["sizing"]["I_bus_cont"] = 999.0
    (bad_sizing / "engineering_model.json").write_text(json.dumps(eng, ensure_ascii=False, indent=2), encoding="utf8")
    errs_sz = inspect_control_deliverables(bad_sizing, verify_manifest=False)
    assert any("sizing" in e or "engineering_model.json" in e for e in errs_sz), errs_sz

    # 快速核验 analyze_concurrent_loads 独立接口
    load = analyze_concurrent_loads(_sequential_dual_motor_spec(), _two_75kw_motors())
    assert load["max_concurrent_motors"] == 2
