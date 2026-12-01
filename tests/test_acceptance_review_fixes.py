"""独立验收发现的两项问题复现与回归测试：
1. 制动计算必须绑定当前已核对电机与铭牌来源：旧电流冲突被识别并按可信当前数据重算，无充分依据标「待核」，审计拦截冲突残留。
2. 导出归档采用确定性 LF 换行且 .gitattributes 保护归档字节，避免干净检出后清单 SHA-256 失配。
"""
from __future__ import annotations

import copy
import csv
import json
import subprocess
from pathlib import Path

import pytest
from test_design import Script
from test_high_priority_review_fixes import _p1_speed_spec

from agent.loop import run_agent
from tools.control_export import (
    STAGE3_CORE_FILES,
    export_control_deliverables,
    inspect_control_deliverables,
    load_property_pack,
)
from tools.control_verify import verify_spec
from tools.design import ROOT


def _read_bom_map(folder: Path):
    with (folder / "bom.csv").open(encoding="utf-8-sig", newline="") as f:
        return {row["器件"]: row for row in csv.DictReader(f)}


def _pack_with_motor(current_a: float, quote: str, evidence_file: str = "materials/nameplate.md"):
    pack = copy.deepcopy(load_property_pack("pack_plug_braking_speed_v1"))
    pack["pack_id"] = f"pack_plug_braking_speed_{str(current_a).replace('.', '_')}a_v1"
    pack["motors"] = [{
        "id": "M1",
        "outputs": ["KM1", "KM2"],
        "power_kw": 15.0,
        "voltage_v": 380,
        "current_a": current_a,
        "efficiency": None,
        "cos_phi": None,
        "start_factor": 6.5,
        "evidence": {"file": evidence_file, "quote": quote},
    }]
    return pack


def test_braking_calc_reconciles_stale_current_against_verified_motor_pack(tmp_path):
    """问题 1A：配电铭牌改为 34.6 A 时，即使模型传入旧值 30.1 A，也必须识别冲突并按 34.6 A 重算得 2.54 Ω/相。"""
    # --- 场景 1：配电已按 34.6 A，模型误传旧值 30.1 A ---
    dir_stale = tmp_path / "stale_30_1_on_34_6_motor"
    (dir_stale / "materials").mkdir(parents=True)
    quote_346 = "M1 主轴电机：15 kW / 380 V / 34.6 A，启动倍率 6.5"
    (dir_stale / "task.md").write_text(f"# 15 kW 单向反接制动\n\n{quote_346}。\n", encoding="utf8")
    (dir_stale / "materials" / "nameplate.md").write_text(f"# 铭牌\n\n{quote_346}。\n", encoding="utf8")
    pack_346 = _pack_with_motor(34.6, quote_346)
    (dir_stale / "materials" / "frozen_pack.json").write_text(
        json.dumps(pack_346, ensure_ascii=False, indent=2), encoding="utf8"
    )

    folder_stale, meta_stale = run_agent(
        dir_stale,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": pack_346["pack_id"], "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "34.6 A 铭牌 + 模型误传 30.1 A 冲突核对"}),
        ]),
    )
    assert meta_stale["status"] == "complete"
    assert inspect_control_deliverables(folder_stale) == []

    eng_stale = json.loads((folder_stale / "engineering_model.json").read_text(encoding="utf8"))
    assert eng_stale["sizing"]["I_bus_cont"] == pytest.approx(34.6)
    assert eng_stale["braking"]["resistor_ohm_ref"] == pytest.approx(2.54)
    assert eng_stale["braking"]["conflict_reconciliation"]["detected"] is True
    assert eng_stale["braking"]["nameplate_binding"]["motor_id"] == "M1"
    assert eng_stale["braking"]["nameplate_binding"]["rated_a"] == pytest.approx(34.6)
    assert eng_stale["braking_eval"]["result"]["rated_a"] == pytest.approx(34.6)

    bom_stale = _read_bom_map(folder_stale)
    report_stale = (folder_stale / "design_report.md").read_text(encoding="utf8")
    assert "34.6 A" in bom_stale["M1"]["规格"]
    assert "2.54" in bom_stale["R"]["规格"], bom_stale["R"]
    assert "2.92" not in bom_stale["R"]["规格"], bom_stale["R"]
    assert "2.54" in report_stale
    assert "冲突" in report_stale or "重算" in report_stale

    # 独立审计防篡改：若磁盘上强行塞回旧的 30.1 A / 2.92 Ω，审计必须报错（不能通过）
    eng_tampered = copy.deepcopy(eng_stale)
    eng_tampered["braking_eval"]["args"]["current_a"] = 30.1
    from tools.braking_calc import evaluate_plug_braking
    eng_tampered["braking_eval"]["result"] = evaluate_plug_braking(**eng_tampered["braking_eval"]["args"])
    (folder_stale / "engineering_model.json").write_text(
        json.dumps(eng_tampered, ensure_ascii=False, indent=2), encoding="utf8"
    )
    tamper_errs = inspect_control_deliverables(folder_stale, verify_manifest=False)
    assert tamper_errs, "磁盘 braking_eval 与 pack.motors 电流冲突时，独立审计不应通过"

    # --- 场景 2：新输入 34.6 A 正常传入 -> 得 2.54 Ω/相，无冲突 ---
    dir_346 = tmp_path / "clean_34_6"
    (dir_346 / "materials").mkdir(parents=True)
    (dir_346 / "task.md").write_text(f"# 15 kW 单向反接制动\n\n{quote_346}。\n", encoding="utf8")
    (dir_346 / "materials" / "nameplate.md").write_text(f"# 铭牌\n\n{quote_346}。\n", encoding="utf8")
    (dir_346 / "materials" / "frozen_pack.json").write_text(
        json.dumps(pack_346, ensure_ascii=False, indent=2), encoding="utf8"
    )
    folder_346, meta_346 = run_agent(
        dir_346,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 34.6, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": pack_346["pack_id"], "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "34.6 A 正常计算导出"}),
        ]),
    )
    assert meta_346["status"] == "complete"
    assert inspect_control_deliverables(folder_346) == []
    bom_346 = _read_bom_map(folder_346)
    report_346 = (folder_346 / "design_report.md").read_text(encoding="utf8")
    assert "2.54" in bom_346["R"]["规格"] and "2.92" not in bom_346["R"]["规格"]
    assert "2.54" in report_346 and "2.92" not in report_346

    # --- 场景 3：原输入 30.1 A 仍稳定得到 2.92 Ω/相 ---
    dir_301 = tmp_path / "orig_30_1"
    (dir_301 / "materials").mkdir(parents=True)
    quote_301 = "M1 主轴电机：15 kW / 380 V / 30.1 A，启动倍率 6.5"
    (dir_301 / "task.md").write_text(f"# 15 kW 单向反接制动\n\n{quote_301}。\n", encoding="utf8")
    (dir_301 / "materials" / "nameplate.md").write_text(f"# 铭牌\n\n{quote_301}。\n", encoding="utf8")
    pack_301 = _pack_with_motor(30.1, quote_301)
    (dir_301 / "materials" / "frozen_pack.json").write_text(
        json.dumps(pack_301, ensure_ascii=False, indent=2), encoding="utf8"
    )
    folder_301, meta_301 = run_agent(
        dir_301,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": pack_301["pack_id"], "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "30.1 A 原铭牌正常导出"}),
        ]),
    )
    assert meta_301["status"] == "complete"
    assert inspect_control_deliverables(folder_301) == []
    bom_301 = _read_bom_map(folder_301)
    report_301 = (folder_301 / "design_report.md").read_text(encoding="utf8")
    assert "2.92" in bom_301["R"]["规格"] and "2.54" not in bom_301["R"]["规格"]
    assert "2.92" in report_301 and "2.54" not in report_301


def test_braking_calc_builtin_pack_reconciles_task_materials_and_blocks_unverified_value(tmp_path):
    """问题 1B：无 motors 数组的内置包也必须核对当前任务铭牌；冲突可唯一重算得 2.54，无充分依据标「待核」不沿用旧值。"""
    # 1. 内置包 + task.md 为 34.6 A，但模型误传 30.1 A -> 自动识别冲突并用 34.6 A 重算为 2.54 Ω/相
    d_recalc = tmp_path / "builtin_recalc_34_6"
    (d_recalc / "materials").mkdir(parents=True)
    (d_recalc / "task.md").write_text("# 15 kW 单向反接制动\n\n电机铭牌：15 kW / 380 V / 34.6 A，启动倍率 6.5。\n", encoding="utf8")
    f_rec, m_rec = run_agent(
        d_recalc,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_plug_braking_speed_v1", "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "内置包冲突核对"}),
        ]),
    )
    assert m_rec["status"] == "complete"
    assert inspect_control_deliverables(f_rec) == []
    bom_rec = _read_bom_map(f_rec)
    rep_rec = (f_rec / "design_report.md").read_text(encoding="utf8")
    assert "2.54" in bom_rec["R"]["规格"] and "2.92" not in bom_rec["R"]["规格"]
    assert "2.54" in rep_rec

    # 2. 内置包 + task.md 缺少额定电流依据，模型硬塞 30.1 A -> 必须标「待核」，严禁把 2.92 写进 BOM/报告
    d_missing = tmp_path / "builtin_missing_current"
    (d_missing / "materials").mkdir(parents=True)
    (d_missing / "task.md").write_text("# 15 kW 单向反接制动\n\n电机 15 kW / 380 V，额定电流待现场补录。\n", encoding="utf8")
    f_mis, m_mis = run_agent(
        d_missing,
        mock=Script([
            ("evaluate_plug_braking", {
                "power_kw": 15.0, "voltage_v": 380, "current_a": 30.1, "efficiency": None, "cos_phi": None,
                "start_factor": 6.5, "bidirectional": False, "control_principle": "speed",
                "duty": "normal", "resistor_preference": "auto",
            }),
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": "pack_plug_braking_speed_v1", "spec": _p1_speed_spec(300)}),
            ("export_control_spec", {"note": "缺少铭牌电流依据测试"}),
        ]),
    )
    assert m_mis["status"] == "complete"
    assert inspect_control_deliverables(f_mis) == []
    bom_mis = _read_bom_map(f_mis)
    rep_mis = (f_mis / "design_report.md").read_text(encoding="utf8")
    assert "待核" in bom_mis["R"]["规格"]
    assert "2.92" not in bom_mis["R"]["规格"]
    assert "待核" in rep_mis and "2.92" not in rep_mis


def test_archive_exports_deterministic_lf_and_git_blobs_match_manifests(tmp_path):
    """问题 2：新导出交付物统一使用确定性 LF 换行，且已归档示例在 Git 中的字节与 deliverables.json 摘要一致。"""
    pack = load_property_pack("pack_plug_braking_speed_v1")
    spec = _p1_speed_spec(300)
    rep = verify_spec(spec, pack)
    out = tmp_path / "lf_export"
    export_control_deliverables(out, spec, pack, rep, [], note="LF 换行测试")
    assert inspect_control_deliverables(out) == []
    for fname in sorted(STAGE3_CORE_FILES | {"deliverables.json"}):
        raw = (out / fname).read_bytes()
        assert b"\r\n" not in raw, f"{fname} 含有平台相关 CRLF 换行"

    # 核对全部 Stage 4 归档示例的磁盘文件均通过独立清单摘要审计；若位于 Git 仓库，同时核对 HEAD 对象字节一致
    import hashlib

    archived_manifests = sorted((ROOT / "examples").glob("task_*/output/*/deliverables.json"))
    assert len(archived_manifests) >= 6
    for meta in archived_manifests:
        assert inspect_control_deliverables(meta.parent) == [], f"{meta.parent} 独立审计失败"
        if (ROOT / ".git").exists():
            rel_out = meta.parent.relative_to(ROOT).as_posix()
            manifest = json.loads(meta.read_text(encoding="utf8"))
            for fname, expected in sorted(manifest["files"].items()):
                proc = subprocess.run(
                    ["git", "show", f"HEAD:{rel_out}/{fname}"],
                    cwd=ROOT,
                    capture_output=True,
                    check=False,
                )
                if proc.returncode != 0:
                    continue
                actual = hashlib.sha256(proc.stdout).hexdigest()
                assert actual == expected, f"HEAD:{rel_out}/{fname} 字节摘要与清单不符（可能被 Git 改写换行）"
