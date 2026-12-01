"""Stage 4 端到端全链路测试：无模板多电机物理综合与原理图审计、FX2N 编译等价证明、性质包起草与人工冻结门禁。"""
import copy
import json
import shutil

import pytest
from streamlit.testing.v1 import AppTest
from test_design import Script

from agent.loop import run_agent
from scripts import run_stage4_eval
from tools.control_export import STAGE3_CORE_FILES, inspect_control_deliverables
from tools.control_spec import canonical_hash
from tools.design import ROOT
from tools.fx2n_stage3 import verify_fx2n_equivalence
from tools.pack_drafting import freeze_property_pack, save_property_pack_draft, validate_property_pack_structure
from tools.spec_to_project import check_synthesized_project, synthesize_project_from_spec


def _dual_pump_pack_draft():
    return {
        "schema_version": 1,
        "pack_id": "pack_dual_pump_standby_test_v1",
        "title": "一用一备双水泵过载自动切换控制（2000ms死区）",
        "frozen": True,  # 故意传入 True，测试工具层强制改回 False 禁止自冻结
        "required_inputs": ["POWER", "SB0", "FR1", "FR2", "SB1"],
        "required_outputs": ["KM1", "KM2"],
        "environment_assumptions": [],
        "requirements": [
            {
                "id": "REQ-PUMP-SAFE-01",
                "criticality": "safety",
                "quote": "主泵 KM1 与备泵 KM2 严禁同时吸合。",
                "property_ids": ["P_SAFE_MUTEX"],
            },
            {
                "id": "REQ-PUMP-SAFE-02",
                "criticality": "safety",
                "quote": "断电/急停全停且复位后禁止自动重启。",
                "property_ids": ["P_SAFE_HEALTH", "P_RESP_NO_AUTORESTART"],
            },
            {
                "id": "REQ-PUMP-TIME-01",
                "criticality": "timing",
                "quote": "主泵运行过载切换到备泵前须经过 >= 2000 ms 死区延时。",
                "property_ids": ["P_TIME_SWITCHOVER_2000MS"],
            },
            {
                "id": "REQ-PUMP-FUNC-01",
                "criticality": "functional",
                "quote": "主泵 KM1、备泵 KM2 均能到达且待机按 SB1 启动主泵。",
                "property_ids": ["P_REACH_KM1", "P_REACH_KM2", "P_RESP_START_P1"],
            },
        ],
        "properties": [
            {
                "id": "P_SAFE_MUTEX",
                "kind": "safety",
                "check_initial": True,
                "description": "KM1 与 KM2 互斥",
                "expr": {"not_both": [{"output": "KM1"}, {"output": "KM2"}]},
            },
            {
                "id": "P_SAFE_HEALTH",
                "kind": "safety",
                "description": "断电/急停或双泵均过载时全部断开",
                "expr": {
                    "implies": [
                        {
                            "or": [
                                {"not": {"input": "POWER"}},
                                {"not": {"input": "SB0"}},
                                {"and": [{"not": {"input": "FR1"}}, {"not": {"input": "FR2"}}]},
                            ]
                        },
                        {"all_outputs_off": True},
                    ]
                },
            },
            {
                "id": "P_REACH_KM1",
                "kind": "reachability",
                "target": {"and": [{"output": "KM1"}, {"not": {"output": "KM2"}}]},
            },
            {
                "id": "P_REACH_KM2",
                "kind": "reachability",
                "target": {"and": [{"output": "KM2"}, {"not": {"output": "KM1"}}]},
            },
            {
                "id": "P_RESP_START_P1",
                "kind": "response",
                "when": {
                    "and": [
                        {"all_outputs_off": True},
                        {"prev_input": "POWER"},
                        {"prev_input": "SB0"},
                        {"prev_input": "FR1"},
                        {"prev_input": "FR2"},
                        {"not": {"prev_input": "SB1"}},
                    ]
                },
                "trigger": {
                    "and": [
                        {"input": "POWER"},
                        {"input": "SB0"},
                        {"input": "FR1"},
                        {"input": "FR2"},
                        {"rising_input": "SB1"},
                    ]
                },
                "must_reach": {"and": [{"output": "KM1"}, {"not": {"output": "KM2"}}]},
                "max_steps": 1,
            },
            {
                "id": "P_RESP_NO_AUTORESTART",
                "kind": "response",
                "when": {
                    "and": [
                        {"all_outputs_off": True},
                        {"or": [{"not": {"prev_input": "POWER"}}, {"not": {"prev_input": "SB0"}}]},
                    ]
                },
                "trigger": {
                    "and": [
                        {"input": "POWER"},
                        {"input": "SB0"},
                        {"input": "FR1"},
                        {"input": "FR2"},
                        {"input": "SB1"},
                    ]
                },
                "must_reach": {"all_outputs_off": True},
                "max_steps": 1,
            },
            {
                "id": "P_TIME_SWITCHOVER_2000MS",
                "kind": "timing",
                "subtype": "min_delay_between",
                "from_event": {"falling_output": "KM1"},
                "to_event": {"rising_output": "KM2"},
                "reset_on": {"or": [{"not": {"input": "POWER"}}, {"not": {"input": "SB0"}}]},
                "min_ms": 2000,
            },
        ],
    }


def _dual_pump_spec():
    return {
        "schema_version": 1,
        "name": "dual_pump_standby",
        "description": "双水泵一用一备自动切换控制（M1/M2）",
        "inputs": [
            {"id": "POWER", "label": "控制电源"},
            {"id": "SB0", "label": "急停常闭"},
            {"id": "FR1", "label": "1号泵热保护健康"},
            {"id": "FR2", "label": "2号泵热保护健康"},
            {"id": "SB1", "label": "启动按钮"},
        ],
        "outputs": ["KM1", "KM2"],
        "timers": [{"id": "T_WAIT", "preset_ms": 2000}],
        "states": [
            {"id": "IDLE", "outputs": [], "active_timers": []},
            {"id": "P1_RUN", "outputs": ["KM1"], "active_timers": []},
            {"id": "DEAD_GAP", "outputs": [], "active_timers": ["T_WAIT"]},
            {"id": "P2_RUN", "outputs": ["KM2"], "active_timers": []},
        ],
        "initial_state": "IDLE",
        "transitions": [
            {
                "id": "global_off",
                "from": "*",
                "to": "IDLE",
                "priority": 0,
                "guard": {"any_false": ["POWER", "SB0"]},
            },
            {
                "id": "all_fr_off",
                "from": "*",
                "to": "IDLE",
                "priority": 1,
                "guard": {"all_false": ["FR1", "FR2"]},
            },
            {
                "id": "p2_fault_stop",
                "from": ["P2_RUN", "DEAD_GAP"],
                "to": "IDLE",
                "priority": 2,
                "guard": {"all_false": ["FR2"]},
            },
            {
                "id": "p1_fault_to_gap",
                "from": ["P1_RUN"],
                "to": "DEAD_GAP",
                "priority": 3,
                "reset_timers": ["T_WAIT"],
                "guard": {"all_true": ["POWER", "SB0", "FR2"], "all_false": ["FR1"]},
            },
            {
                "id": "p1_fault_no_backup",
                "from": ["P1_RUN"],
                "to": "IDLE",
                "priority": 4,
                "guard": {"all_false": ["FR1"]},
            },
            {
                "id": "start_p1",
                "from": ["IDLE", "DEAD_GAP"],
                "to": "P1_RUN",
                "priority": 4,
                "guard": {
                    "all_true": ["POWER", "SB0", "FR1", "FR2"],
                    "rising": ["SB1"],
                    "prev_all_true": ["POWER", "SB0", "FR1", "FR2"],
                },
            },
            {
                "id": "gap_to_p2",
                "from": ["DEAD_GAP"],
                "to": "P2_RUN",
                "priority": 6,
                "guard": {"all_true": ["POWER", "SB0", "FR2"], "timers_done": ["T_WAIT"]},
            },
            {
                "id": "start_p2_fallback",
                "from": ["IDLE"],
                "to": "DEAD_GAP",
                "priority": 11,
                "reset_timers": ["T_WAIT"],
                "guard": {
                    "all_true": ["POWER", "SB0", "FR2"],
                    "all_false": ["FR1"],
                    "rising": ["SB1"],
                    "prev_all_true": ["POWER", "SB0"],
                },
            },
        ],
    }


def test_synthesis_and_svg_topology_all_layouts():
    spec_pump = _dual_pump_spec()
    m_pump = synthesize_project_from_spec(spec_pump, _dual_pump_pack_draft())
    assert check_synthesized_project(m_pump, spec_pump) == []
    # 主备互斥由状态机自动识别，应生成硬接线互锁并保持每泵支路独立热保护
    assert len(m_pump["interlocks"]) == 2
    assert any(p["id"] == "FR1/trip" for p in m_pump["parts"])
    assert any(p["id"] == "FR2/trip" for p in m_pump["parts"])

    spec_3m = {
        "schema_version": 1,
        "name": "tri_motor_seq",
        "description": "三电机并列顺序启动",
        "inputs": ["POWER", "SB0", "FR1", "FR2", "FR3", "SB1"],
        "outputs": ["KM1", "KM2", "KM3"],
        "timers": [],
        "states": [
            {"id": "IDLE", "outputs": [], "active_timers": []},
            {"id": "ALL_RUN", "outputs": ["KM1", "KM2", "KM3"], "active_timers": []},
        ],
        "initial_state": "IDLE",
        "transitions": [
            {"id": "stop", "from": "*", "to": "IDLE", "priority": 0, "guard": {"any_false": ["POWER", "SB0"]}},
            {"id": "start", "from": ["IDLE"], "to": "ALL_RUN", "priority": 10, "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2", "FR3"], "rising": ["SB1"]}},
        ],
    }
    m_3 = synthesize_project_from_spec(spec_3m)
    assert check_synthesized_project(m_3, spec_3m) == []
    # 三电机并行状态可达，不应误插互斥常闭触点
    assert m_3["interlocks"] == []


def test_fx2n_compiler_and_tamper_detection():
    spec = _dual_pump_spec()
    res = verify_fx2n_equivalence(spec)
    assert res["equivalent"] is True
    assert res["checked_states"] >= 4
    assert res["checked_transitions"] > 0
    assert not res["mismatches"]

    # 篡改 FX2N 指令：去掉 KM2 输出逻辑的一部分或错乱输出
    tampered = res["il_text"].replace("OUT Y1", "OUT Y0")
    res_bad = verify_fx2n_equivalence(spec, il_override=tampered)
    assert res_bad["equivalent"] is False
    assert len(res_bad["mismatches"]) > 0


def test_draft_path_is_relative_to_its_version(tmp_path):
    folder = tmp_path / "output" / "demo"
    info = save_property_pack_draft(_dual_pump_pack_draft(), folder)
    assert info["draft_path"] == "draft_property_pack.json"
    assert (folder / info["draft_path"]).is_file()


def test_pack_drafting_cannot_self_freeze_and_rejects_vacuous(tmp_path):
    draft = _dual_pump_pack_draft()
    info = save_property_pack_draft(draft, tmp_path / "draft_out")
    assert info["frozen"] is False
    saved = json.loads((tmp_path / "draft_out" / "draft_property_pack.json").read_text(encoding="utf8"))
    assert saved["frozen"] is False  # 强校验绝不允许自冻结

    # 反空真拦截 1：恒真安全性质
    bad_taut = copy.deepcopy(draft)
    bad_taut["properties"][0]["expr"] = {"const": True}
    errs_taut = validate_property_pack_structure(bad_taut)
    assert any("重言式" in e for e in errs_taut)

    # 反空真拦截 2：未声明输入符号
    bad_sym = copy.deepcopy(draft)
    bad_sym["properties"][0]["expr"] = {"implies": [{"input": "UNKNOWN_X"}, {"output": "KM1"}]}
    assert any("UNKNOWN_X" in e for e in validate_property_pack_structure(bad_sym))

    # 人工冻结后写入 materials/frozen_pack.json 且 SHA-256 可校验
    with pytest.raises(ValueError):
        save_property_pack_draft(bad_taut, tmp_path / "bad_out")

    sealed = freeze_property_pack(saved, tmp_path / "task_x")
    assert sealed["pack"]["frozen"] is True
    assert (tmp_path / "task_x" / "materials" / "frozen_pack.json").is_file()


def test_stage4_two_phase_agent_pipeline_and_deliverable_tamper_gates(tmp_path):
    task_dir = tmp_path / "pump_task"
    (task_dir / "materials").mkdir(parents=True)
    (task_dir / "task.md").write_text("# 双泵自动切换\n\n设计一用一备双水泵自动切换控制。", encoding="utf8")

    # 阶段 1：智能体调用 propose_property_pack_draft 起草性质包并等待冻结
    folder1, meta1 = run_agent(
        task_dir,
        mock=Script([
            ("list_property_packs", {}),
            ("propose_property_pack_draft", {"pack": _dual_pump_pack_draft()}),
        ]),
    )
    assert meta1["status"] == "needs_input"
    assert meta1["artifact_kind"] == "stage4_pack_draft"
    draft_loaded = json.loads((folder1 / "draft_property_pack.json").read_text(encoding="utf8"))
    assert draft_loaded["frozen"] is False

    # 阶段 2：人工审核通过并 SHA-256 冻结写入 materials/frozen_pack.json
    sealed = freeze_property_pack(draft_loaded, task_dir)
    assert sealed["pack"]["frozen"] is True

    # 阶段 3：智能体加载冻结性质包，完成逻辑验证、物理工程模型综合与 FX2N 等价导出
    spec = _dual_pump_spec()
    folder2, meta2 = run_agent(
        task_dir,
        mock=Script([
            ("list_property_packs", {}),
            ("verify_control_spec", {"pack_id": sealed["pack_id"], "spec": spec}),
            ("export_control_spec", {"note": "双泵一用一备 2000ms 死区切换全链路验证通过。"}),
        ]),
    )
    assert meta2["status"] == "complete"
    assert inspect_control_deliverables(folder2) == []
    for fname in STAGE3_CORE_FILES:
        assert (folder2 / fname).is_file()

    # 故障注入 1：篡改主电路 SVG（破坏器件引脚标识）
    tamper_svg = tmp_path / "tamper_svg"
    shutil.copytree(folder2, tamper_svg)
    main_svg = (tamper_svg / "main_circuit.svg").read_text(encoding="utf8")
    (tamper_svg / "main_circuit.svg").write_text(main_svg.replace('data-part="KM1/L1"', 'data-part="BAD"'), encoding="utf8")
    assert inspect_control_deliverables(tamper_svg, verify_manifest=False)

    # 故障注入 2：篡改 FX2N 指令表文件
    tamper_il = tmp_path / "tamper_il"
    shutil.copytree(folder2, tamper_il)
    il_txt = (tamper_il / "fx2n_program.txt").read_text(encoding="utf8")
    (tamper_il / "fx2n_program.txt").write_text(il_txt.replace("OUT Y1", "OUT Y0"), encoding="utf8")
    errs_il = inspect_control_deliverables(tamper_il, verify_manifest=False)
    assert any("fx2n_program.txt" in e for e in errs_il)


def test_stage4_ui_freeze_gate_and_render(tmp_path, monkeypatch):
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    (tmp_path / "examples").mkdir()
    task_dir = tmp_path / "tasks" / "stage4-ui-pump"
    (task_dir / "materials").mkdir(parents=True)
    (task_dir / "task.md").write_text("# 双泵测试\n\n双泵一用一备切换。", encoding="utf8")

    folder1, _ = run_agent(
        task_dir,
        mock=Script([("propose_property_pack_draft", {"pack": _dual_pump_pack_draft()})]),
    )
    out1 = task_dir / "output" / folder1.name
    out1.parent.mkdir(parents=True)
    shutil.copytree(folder1, out1)

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    at.selectbox(key="task").set_value(str(task_dir.relative_to(tmp_path))).run()
    assert not at.exception
    assert any("冻结性质包" in b.label for b in at.button)

    def complete_ui_task(selected, **kwargs):
        assert selected == task_dir
        sealed = json.loads((selected / "materials" / "frozen_pack.json").read_text(encoding="utf8"))
        assert sealed["frozen"] is True
        folder, meta = run_agent(
            selected,
            mock=Script([
                ("verify_control_spec", {"pack_id": sealed["pack_id"], "spec": _dual_pump_spec()}),
                ("export_control_spec", {"note": "UI 渲染验证"}),
            ]),
        )
        shutil.copytree(folder, selected / "output" / folder.name)
        return folder, meta

    monkeypatch.setattr("agent.loop.run_agent", complete_ui_task)
    next(button for button in at.button if "冻结性质包" in button.label).click().run()
    assert not at.exception
    assert any("五维形式化验证全部通过" in s.value for s in at.success)
    assert any("FX2N" in s.value for s in at.success)


def test_eval_resume_keeps_existing_versions_and_requires_matching_approval(tmp_path, monkeypatch):
    task_dir = tmp_path / "dual_pump_standby_task"
    draft_dir = task_dir / "output" / "draft-v1"
    checkpoint_dir = task_dir / "output" / "phase3-interrupted"
    draft_dir.mkdir(parents=True)
    checkpoint_dir.mkdir(parents=True)
    task_path = task_dir / "task.md"
    task_path.write_text("原任务要求", encoding="utf8")
    checkpoint = checkpoint_dir / "checkpoint.json"
    checkpoint.write_text("此前断点", encoding="utf8")
    pending = save_property_pack_draft(_dual_pump_pack_draft(), draft_dir)
    draft = json.loads((draft_dir / "draft_property_pack.json").read_text(encoding="utf8"))
    (draft_dir / "run_meta.json").write_text(json.dumps({
        "mode": "real", "status": "needs_input", "artifact_kind": "stage4_pack_draft",
        "pending_pack_draft": pending,
    }), encoding="utf8")

    calls = []

    def model_run(task, **kwargs):
        calls.append((task, kwargs["max_steps"]))
        return checkpoint_dir, {"status": "llm_error", "message": "测试中断"}

    monkeypatch.setattr(run_stage4_eval, "run_agent", model_run)
    waiting = run_stage4_eval.run_stage4_real(tmp_path, install_to_tasks=False)
    assert waiting["status"] == "needs_review"
    assert waiting["reviewed_sha256"] == canonical_hash(draft)
    with pytest.raises(ValueError, match="确认摘要"):
        run_stage4_eval.run_stage4_real(tmp_path, install_to_tasks=False, approved_sha256="wrong")
    assert not calls
    assert not (task_dir / "materials" / "frozen_pack.json").exists()

    for approval in ({"approved_sha256": waiting["reviewed_sha256"]}, {}):
        with pytest.raises(RuntimeError, match="测试中断"):
            run_stage4_eval.run_stage4_real(tmp_path, install_to_tasks=False, **approval)
    assert calls == [(task_dir, 16), (task_dir, 16)]
    assert checkpoint.read_text(encoding="utf8") == "此前断点"
    assert task_path.read_text(encoding="utf8").count("【验收性质包已冻结】") == 1
    review = json.loads((tmp_path / "pack_review.json").read_text(encoding="utf8"))
    assert review["method"] == "human_confirmation"
