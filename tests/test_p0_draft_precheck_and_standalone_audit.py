"""P0 改进验证测试：
1. 无内置模板性质包草案的语义一致性预检（拦截双接触器双向制动误杀正常运行的超时性质、拦截未排除双键同按的互斥响应冲突、生成人工复核风险清单）。
2. 独立导出包随包固化外部铭牌快照（evidence_snapshots/），脱离原任务目录后仍可独立核对铭牌原文并拦截篡改/缺失。
"""
from __future__ import annotations

import copy
import json
import shutil

from test_design import Script
from test_high_priority_review_fixes import _p1_speed_spec

from agent.loop import run_agent
from tools.control_export import inspect_control_deliverables, load_property_pack
from tools.design import ROOT
from tools.pack_drafting import (
    analyze_pack_draft_risks,
    save_property_pack_draft,
    validate_property_pack_structure,
)


def _h1_like_draft(*, bad_timeout_on_output=False, weak_btn_env=False, partial_deadtime=False):
    env_expr = (
        {"or": [{"not": {"input": "SB1"}}, {"not": {"input": "SB2"}}, {"not": {"input": "SB3"}}]}
        if weak_btn_env
        else {"at_most_one": [{"input": "SB1"}, {"input": "SB2"}, {"input": "SB3"}]}
    )
    timeout_from = (
        {"or": [{"output": "KMF"}, {"output": "KMR"}]}
        if bad_timeout_on_output
        else {"state_is": "FWD_BRAKE"}
    )
    dead_prop = (
        {
            "id": "T1-DEAD",
            "kind": "timing",
            "subtype": "min_delay_between",
            "from_event": {"and": [{"state_is": "FWD_RUN"}, {"input": "SB3"}]},
            "to_event": {"output": "KMR"},
            "min_ms": 300,
        }
        if partial_deadtime
        else {
            "id": "T1-DEAD",
            "kind": "timing",
            "subtype": "min_delay_between",
            "from_event": {"falling_output": "KMF"},
            "to_event": {"rising_output": "KMR"},
            "min_ms": 300,
        }
    )
    return {
        "schema_version": 1,
        "pack_id": "pack_h1_semantic_test_v1",
        "title": "4 kW 双接触器双向不串电阻时间原则反接制动",
        "frozen": False,
        "required_inputs": ["POWER", "SB0", "FR", "SB1", "SB2", "SB3"],
        "required_outputs": ["KMF", "KMR"],
        "braking": {"mode": "bidirectional", "principle": "time", "resistor": False, "basis": "4 kW 不串电阻双向反接制动"},
        "environment_assumptions": [{"id": "ENV-BTN", "description": "按键约束", "expr": env_expr}],
        "requirements": [
            {"id": "REQ-1", "criticality": "safety", "quote": "互斥与故障全停", "property_ids": ["S1-MUTEX", "S2-HEALTH", "I1-INIT"]},
            {"id": "REQ-2", "criticality": "timing", "quote": "死区与定时制动", "property_ids": ["T1-DEAD", "T2-BRAKE"]},
            {"id": "REQ-3", "criticality": "functional", "quote": "正反转启动", "property_ids": ["F1-FWD", "F2-REV"]},
        ],
        "properties": [
            {"id": "S1-MUTEX", "kind": "safety", "check_initial": True, "expr": {"not_both": [{"output": "KMF"}, {"output": "KMR"}]}},
            {
                "id": "S2-HEALTH",
                "kind": "safety",
                "check_initial": True,
                "expr": {"implies": [{"or": [{"not": {"input": "POWER"}}, {"not": {"input": "SB0"}}, {"not": {"input": "FR"}}]}, {"all_outputs_off": True}]},
            },
            {"id": "I1-INIT", "kind": "initial", "expr": {"all_outputs_off": True}},
            dead_prop,
            {
                "id": "T2-BRAKE",
                "kind": "timing",
                "subtype": "max_timeout_to",
                "from_event": timeout_from,
                "while_assumptions": {"and": [{"input": "POWER"}, {"input": "SB0"}, {"input": "FR"}]},
                "must_reach": {"state_is": "IDLE"},
                "min_ms": 1500,
                "max_ms": 2500,
            },
            {
                "id": "F1-FWD",
                "kind": "response",
                "max_steps": 1,
                "when": {"and": [{"prev_input": "POWER"}, {"prev_input": "SB0"}, {"prev_input": "FR"}, {"state_is": "IDLE"}]},
                "trigger": {"and": [{"input": "POWER"}, {"input": "SB0"}, {"input": "FR"}, {"rising_input": "SB1"}]},
                "must_reach": {"output": "KMF"},
            },
            {
                "id": "F2-REV",
                "kind": "response",
                "max_steps": 1,
                "when": {"and": [{"prev_input": "POWER"}, {"prev_input": "SB0"}, {"prev_input": "FR"}, {"state_is": "IDLE"}]},
                "trigger": {"and": [{"input": "POWER"}, {"input": "SB0"}, {"input": "FR"}, {"rising_input": "SB2"}]},
                "must_reach": {"output": "KMR"},
            },
        ],
    }


def test_p0_1_rejects_h1_semantic_defects_and_surfaces_review_risks(tmp_path):
    # 1. 同时包含 H1 实测暴露的两处硬语义缺陷：均必须被预检拦截
    bad_both = _h1_like_draft(bad_timeout_on_output=True, weak_btn_env=True, partial_deadtime=True)
    errs = validate_property_pack_structure(bad_both, require_frozen=False)
    assert any("T2-BRAKE" in e and "正常连续运行" in e for e in errs), errs
    assert any("F1-FWD" in e and "F2-REV" in e and "可满足性冲突" in e for e in errs), errs

    # 2. 修复两处硬错误后通过预检，且对仅覆盖局部路径的死区与固定状态名输出人工复核风险提示
    fixed = _h1_like_draft(bad_timeout_on_output=False, weak_btn_env=False, partial_deadtime=True)
    assert validate_property_pack_structure(fixed, require_frozen=False) == []
    info = save_property_pack_draft(fixed, tmp_path / "draft_out")
    risks = info["review_risks"]
    assert risks == analyze_pack_draft_risks(fixed)
    assert any("falling_output(KMF)" in r for r in risks), risks
    assert any("FWD_BRAKE" in r for r in risks), risks


def test_p0_2_standalone_export_bundle_verifies_external_nameplate_without_parent_dir(tmp_path):
    # 1. 外部 materials/nameplate.md 铭牌（task.md 不重复具体电流），导出后脱离父目录独立审计
    task_dir = tmp_path / "task_ext_nameplate"
    (task_dir / "materials").mkdir(parents=True)
    quote = "M1 主轴电机：15 kW / 380 V / 34.6 A，启动倍率 6.5"
    (task_dir / "task.md").write_text("# 15 kW 反接制动\n\n电机铭牌详见 materials/nameplate.md。\n", encoding="utf8")
    (task_dir / "materials" / "nameplate.md").write_text(f"# 铭牌资料\n\n{quote}。\n", encoding="utf8")

    pack = copy.deepcopy(load_property_pack("pack_plug_braking_speed_v1"))
    pack["pack_id"] = "pack_ext_snapshot_34_6a_v1"
    pack["motors"] = [{
        "id": "M1",
        "outputs": ["KM1", "KM2"],
        "power_kw": 15.0,
        "voltage_v": 380,
        "current_a": 34.6,
        "efficiency": None,
        "cos_phi": None,
        "start_factor": 6.5,
        "evidence": {"file": "materials/nameplate.md", "quote": quote},
    }]
    (task_dir / "materials" / "frozen_pack.json").write_text(
        json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf8"
    )

    folder, meta = run_agent(
        task_dir,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 34.6, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": pack["pack_id"], "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "独立导出包外部铭牌快照测试"}),
        ]),
    )
    assert meta["status"] == "complete"
    assert inspect_control_deliverables(folder) == []

    # 将单个输出目录复制到完全脱离原任务目录的隔离路径
    standalone = tmp_path / "isolated_bundle_only"
    shutil.copytree(folder, standalone)
    snap = standalone / "evidence_snapshots" / "materials" / "nameplate.md"
    assert snap.is_file()
    assert b"\r\n" not in snap.read_bytes()
    manifest = json.loads((standalone / "deliverables.json").read_text(encoding="utf8"))
    assert "evidence_snapshots/materials/nameplate.md" in manifest["files"]
    assert inspect_control_deliverables(standalone) == []

    # 篡改独立包内的铭牌快照原文 -> 即使关闭 manifest 核对，引文核查也必须报错
    orig_txt = snap.read_text(encoding="utf8")
    snap.write_text(orig_txt.replace("34.6 A", "30.1 A"), encoding="utf8", newline="\n")
    errs_tamper = inspect_control_deliverables(standalone, verify_manifest=False)
    assert any("原文不符" in e for e in errs_tamper), errs_tamper

    # 删除快照文件 -> 清单摘要核对必须拦截
    snap.unlink()
    errs_missing = inspect_control_deliverables(standalone, verify_manifest=True)
    assert errs_missing

    # 2. 旗舰示例 task_10 / task_11 单独复制到无父目录路径后，同样可直接独立通过审计
    for ex_name in ("task_10_plug_braking", "task_11_reverse_plug_braking"):
        src_out = sorted((ROOT / "examples" / ex_name / "output").glob("*/deliverables.json"))[-1].parent
        iso = tmp_path / f"iso_{ex_name}"
        shutil.copytree(src_out, iso)
        assert (iso / "evidence_snapshots" / "materials" / "nameplate.md").is_file()
        assert inspect_control_deliverables(iso) == []
