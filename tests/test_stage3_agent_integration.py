"""Stage 3 接入智能体工具闭环与工作台网页的端到端集成测试。"""
import copy
import json
import shutil

from streamlit.testing.v1 import AppTest
from test_design import Script
from test_stage3_verifier import _dual_motor_reference_spec

from agent.loop import run_agent
from tools.control_export import inspect_control_deliverables
from tools.design import ROOT
from tools.files import save_upload


def test_agent_loop_stage3_counterexample_repair_export_and_tamper_gate(tmp_path):
    (tmp_path / "materials").mkdir()
    (tmp_path / "task.md").write_text(
        "# 双电机顺序启停\n\n使用 Stage 3 冻结性质包 pack_dual_motor_seq_v1 设计并验证双电机顺序启停逻辑。",
        encoding="utf8",
    )

    broken = _dual_motor_reference_spec()
    broken["timers"][0]["preset_ms"] = 0
    fixed = _dual_motor_reference_spec()

    script = Script([
        ("list_property_packs", {}),
        ("verify_control_spec", {"pack_id": "pack_dual_motor_seq_v1", "spec": broken}),
        # 未通过验证时企图直接导出，必须被拦截
        ("export_control_spec", {"note": "试图绕过验证导出"}),
        ("verify_control_spec", {"pack_id": "pack_dual_motor_seq_v1", "spec": fixed}),
        ("export_control_spec", {"note": "根据反例修复 T_SEQ=5000ms 后五维验证全部通过。"}),
    ])

    folder, meta = run_agent(tmp_path, mock=script)
    assert meta["status"] == "complete"
    assert meta["artifact_kind"] == "stage3_control_spec"
    assert meta["deliverables_schema"] == 3
    assert meta["pack_id"] == "pack_dual_motor_seq_v1"
    assert meta["verification"]["stages"]["simulated"] is True
    assert meta["verification"]["rounds_used"] == 2
    assert inspect_control_deliverables(folder) == []

    # 确认拦截日志和两轮审计轨迹落盘
    trace_text = (folder / "trace.jsonl").read_text(encoding="utf8")
    assert "timing_min_delay_violated" in trace_text
    assert "未通过独立五维验证" in trace_text

    audit = json.loads((folder / "audit_trail.json").read_text(encoding="utf8"))
    assert len(audit) == 2
    assert not audit[0]["passed"] and audit[1]["passed"]
    assert "--- prev_spec.json" in audit[1]["diff_from_prev"]

    # 故障注入 1：篡改磁盘上的 control_spec.json 使定时归零 -> 独立复验必拦截
    bad_dir = tmp_path / "tampered_spec"
    shutil.copytree(folder, bad_dir)
    sp = json.loads((bad_dir / "control_spec.json").read_text(encoding="utf8"))
    sp["timers"][0]["preset_ms"] = 0
    (bad_dir / "control_spec.json").write_text(json.dumps(sp, ensure_ascii=False), encoding="utf8")
    errs = inspect_control_deliverables(bad_dir, verify_manifest=False)
    assert any("timing_min_delay_violated" in e for e in errs), errs

    # 故障注入 2：删掉状态机 SVG 中的一个状态节点 -> 独立核对必拦截
    bad_svg = tmp_path / "tampered_svg"
    shutil.copytree(folder, bad_svg)
    svg_text = (bad_svg / "control_state_diagram.svg").read_text(encoding="utf8")
    (bad_svg / "control_state_diagram.svg").write_text(
        svg_text.replace('data-state="M1_M2_RUN"', 'data-state="FAKE_STATE"'),
        encoding="utf8",
    )
    errs2 = inspect_control_deliverables(bad_svg, verify_manifest=False)
    assert any("状态节点集合" in e for e in errs2), errs2


def test_agent_custom_uploaded_property_pack(tmp_path):
    (tmp_path / "task.md").write_text("# 自定义包验证\n\n请读取自定义冻结性质包。", encoding="utf8")
    custom_pack = json.loads((ROOT / "data/control_specs/direct_pack.json").read_text(encoding="utf8"))
    custom_pack = copy.deepcopy(custom_pack)
    custom_pack["pack_id"] = "custom_uploaded_direct_v1"
    save_upload(tmp_path, "custom_pack.json", json.dumps(custom_pack, ensure_ascii=False).encode("utf8"))
    direct_spec = json.loads((ROOT / "data/control_specs/direct_spec.json").read_text(encoding="utf8"))

    script = Script([
        ("list_property_packs", {}),
        ("verify_control_spec", {"pack_id": "materials/custom_pack.json", "spec": direct_spec}),
        ("export_control_spec", {"note": "自定义冻结性质包验证通过。"}),
    ])
    folder, meta = run_agent(tmp_path, mock=script)
    assert meta["status"] == "complete"
    assert meta["pack_id"] == "custom_uploaded_direct_v1"
    assert inspect_control_deliverables(folder) == []


def test_web_stage3_console_and_preview_and_tamper_block(tmp_path, monkeypatch):
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    (tmp_path / "examples").mkdir()
    task = tmp_path / "tasks" / "stage3-demo-001"
    (task / "materials").mkdir(parents=True)
    (task / "task.md").write_text("# 双电机顺序启停 Stage 3 演示\n\n使用 pack_dual_motor_seq_v1。", encoding="utf8")

    fixed = _dual_motor_reference_spec()
    folder, meta = run_agent(
        task,
        mock=Script([
            ("verify_control_spec", {"pack_id": "pack_dual_motor_seq_v1", "spec": fixed}),
            ("export_control_spec", {"note": "网页预览验证"}),
        ]),
    )
    assert meta["status"] == "complete"
    display = task / "output" / folder.name
    display.parent.mkdir(parents=True)
    shutil.copytree(folder, display)

    # 1. 统一入口直接选择冻结性质包，无独立“工作模式”单选框，且自动预填需求
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not at.exception
    assert not list(at.radio)
    at.selectbox(key="create_pack_pick").set_value("pack_dual_motor_seq_v1").run()
    assert not at.exception
    assert "pack_dual_motor_seq_v1" in at.text_area[0].value

    # 2. 直接在统一任务列表打开已生成的 Stage 3 成果页，确认预览与下载正常（无任何模式跳转）
    at.selectbox(key="task").set_value(str(task.relative_to(tmp_path))).run()
    assert not at.exception
    assert at.get("download_button")
    assert any("五维形式化验证全部通过" in s.value for s in at.success)

    # 3. 篡改已发布成果后刷新页面，确认前端门禁拦截预览与下载
    (display / "control_state_diagram.svg").write_text("<svg/>", encoding="utf8")
    at2 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    at2.selectbox(key="task").set_value(str(task.relative_to(tmp_path))).run()
    assert not at2.exception
    assert any("独立核对失败" in e.value for e in at2.error)
    assert not at2.get("download_button")
