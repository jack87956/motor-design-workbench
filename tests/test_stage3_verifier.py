"""Stage 3 全面验收与精确归因变异测试套件。"""
import copy
import json
from pathlib import Path

import pytest

from tools.control_exec import build_reachable_graph, run_trace
from tools.control_repair import run_repair_loop
from tools.control_spec import extract_interface_summary, normalize_spec, validate_spec
from tools.control_verify import _check_response, verify_spec

ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = ROOT / "data" / "control_specs"


def _load(name):
    return json.loads((SPEC_DIR / name).read_text(encoding="utf8"))


def test_unregistered_output_fails_interface_validation():
    spec = _load("direct_spec.json")
    pack = _load("direct_pack.json")
    assert verify_spec(spec, pack)["passed"]

    spec["outputs"].append("KM_EXTRA")
    result = verify_spec(spec, pack)
    assert not result["passed"]
    assert "interface_mismatch" in result["reason_codes"]
    assert any("KM_EXTRA" in error for error in result["interface_errors"])


def test_stage3_eval_records_relative_audit_paths(tmp_path, monkeypatch):
    from scripts import run_stage3_eval

    class OfflineProposer:
        def __init__(self, **kwargs):
            self.model = "offline-test"
            self.raw_replies = []

        def __call__(self, **kwargs):
            return _dual_motor_reference_spec()

    monkeypatch.setattr(run_stage3_eval, "DeepSeekSpecProposer", OfflineProposer)
    summary = run_stage3_eval.run_real_acceptance(["dual_motor_seq"], tmp_path)
    repair = run_stage3_eval.run_injected_fault_repair("dual_motor_seq", _dual_motor_reference_spec(), tmp_path)
    for evaluation, expected in [
        (summary["results"][0], "dual_motor_seq_audit_trail.json"),
        (repair, "dual_motor_seq_injected_fault_repair_audit.json"),
    ]:
        assert evaluation["audit_file"] == expected
        assert (tmp_path / evaluation["audit_file"]).is_file()


@pytest.mark.parametrize("with_timer", [False, True], ids=["shared-state-depth", "transition-before-expiry"])
def test_bounded_response_checks_all_progress_branches(with_timer):
    def transition(name, source, destination, **guard):
        return {"id": name, "from": source, "to": destination, "priority": 10, "guard": guard}

    spec = {
        "schema_version": 1,
        "name": "response_regression",
        "inputs": [{"id": "ALT", "label": "分支"}, {"id": "START", "label": "开始"}],
        "outputs": ["K"],
        "initial_state": "IDLE",
        "timers": [{"id": "T", "preset_ms": 2000}] if with_timer else [],
        "states": [
            {"id": "IDLE", "outputs": []},
            {"id": "WAIT", "outputs": [], "active_timers": ["T"] if with_timer else []},
            {"id": "LONG", "outputs": []},
            {"id": "DONE", "outputs": ["K"]},
        ],
        "transitions": [transition("BEGIN", "IDLE", "WAIT", all_true=["START"])],
    }
    if with_timer:
        spec["transitions"].extend([
            transition("GIVEUP", "WAIT", "LONG", all_true=["ALT"], timers_running=["T"]),
            transition("FINISH", "WAIT", "DONE", timers_done=["T"]),
        ])
    else:
        spec["states"].append({"id": "SHARED", "outputs": []})
        spec["transitions"].extend([
            transition("FAST", "WAIT", "SHARED", all_false=["ALT"]),
            transition("SLOW", "WAIT", "LONG", all_true=["ALT"]),
            transition("JOIN", "LONG", "SHARED"),
            transition("FINISH", "SHARED", "DONE"),
        ])

    property_to_check = {
        "id": "response", "kind": "response", "when": {"state_is": "IDLE"},
        "trigger": {"input": "START"}, "must_reach": {"output": "K"}, "max_steps": 3,
    }
    graph = build_reachable_graph(normalize_spec(spec))
    result = _check_response(graph, property_to_check)
    assert result["reason_code"] == "response_violation"
    assert any(row["to_state"] == "LONG" for row in result["counterexample"])


def _dual_motor_reference_spec():
    """纯数据控制规格：双电机顺序启停带延时联锁（原代码无任何预置模板）。"""
    return {
        "schema_version": 1,
        "name": "dual_motor_sequence_v1",
        "description": "双电机顺序启停：M1启动延时5000ms投入M2，逆序停机，任一过载全停，复位不自启",
        "inputs": [
            {"id": "POWER", "label": "控制电源健康"},
            {"id": "SB0", "label": "总急停常闭健康"},
            {"id": "FR1", "label": "M1热继电器健康"},
            {"id": "FR2", "label": "M2热继电器健康"},
            {"id": "SB1", "label": "M1启动按钮"},
            {"id": "SB2", "label": "M2停止按钮"},
            {"id": "SB3", "label": "M1停止按钮"},
        ],
        "outputs": ["KM1", "KM2"],
        "timers": [
            {"id": "T_SEQ", "preset_ms": 5000, "description": "M1启动后投入M2的顺序延时"},
        ],
        "states": [
            {"id": "STOPPED", "outputs": []},
            {"id": "M1_STARTING", "outputs": ["KM1"], "active_timers": ["T_SEQ"]},
            {"id": "M1_M2_RUN", "outputs": ["KM1", "KM2"]},
            {"id": "M1_ONLY_HOLD", "outputs": ["KM1"]},
        ],
        "initial_state": "STOPPED",
        "transitions": [
            {
                "id": "safety_trip_all",
                "from": "*",
                "to": "STOPPED",
                "priority": 0,
                "guard": {"any_false": ["POWER", "SB0", "FR1", "FR2"]},
            },
            {
                "id": "start_m1",
                "from": "STOPPED",
                "to": "M1_STARTING",
                "priority": 10,
                "guard": {
                    "rising": ["SB1"],
                    "all_true": ["POWER", "SB0", "FR1", "FR2"],
                    "all_false": ["SB3"],
                    "prev_all_true": ["POWER", "SB0", "FR1", "FR2"],
                },
            },
            {
                "id": "stop_m1_during_starting",
                "from": "M1_STARTING",
                "to": "STOPPED",
                "priority": 5,
                "guard": {"all_true": ["SB3"]},
            },
            {
                "id": "seq_delay_done_start_m2",
                "from": "M1_STARTING",
                "to": "M1_M2_RUN",
                "priority": 10,
                "guard": {
                    "all_true": ["POWER", "SB0", "FR1", "FR2"],
                    "all_false": ["SB2", "SB3"],
                    "timers_done": ["T_SEQ"],
                },
            },
            {
                "id": "stop_m2_first",
                "from": "M1_M2_RUN",
                "to": "M1_ONLY_HOLD",
                "priority": 5,
                "guard": {"all_true": ["SB2"]},
            },
            {
                "id": "stop_m1_after_m2_off",
                "from": "M1_ONLY_HOLD",
                "to": "STOPPED",
                "priority": 5,
                "guard": {"all_true": ["SB3"]},
            },
        ],
    }


def _prop_by_id(report, pid):
    return next(r for r in report["property_results"] if r["id"] == pid)


@pytest.mark.parametrize(("scenario", "transition", "ready", "output"), [
    ("direct", "start_direct", ["FR"], "KM1"),
    ("reverse", "start_fwd", ["FR", "ZS"], "KMF"),
    ("reverse", "start_rev", ["FR", "ZS"], "KMR"),
    ("star_delta", "start_star", ["FR", "KMY_FB", "KMD_FB"], "KMY"),
    ("dual_motor_seq", "start_m1", ["FR1", "FR2"], "KM1"),
])
def test_uncommanded_start_on_second_scan_is_blocked(scenario, transition, ready, output):
    spec = _dual_motor_reference_spec() if scenario == "dual_motor_seq" else _load(f"{scenario}_spec.json")
    pack = _load(f"{scenario}_pack.json")
    assert verify_spec(spec, pack)["passed"]

    start = next(item for item in spec["transitions"] if item["id"] == transition)
    start["guard"].pop("rising")
    healthy = {"inputs": ["POWER", "SB0", *ready]}
    _, restored, second = run_trace(spec, [{"inputs": []}, healthy, healthy])
    assert restored["outputs"] == []
    assert output in second["outputs"]

    report = verify_spec(spec, pack)
    assert not report["passed"]
    assert "safety_violation" in report["reason_codes"]


def test_generic_engine_contains_zero_template_mode_branches():
    forbidden = ("star_delta", "dual_motor", "mode ==", 'mode=="', "mode in (")
    for rel in (
        "tools/control_spec.py",
        "tools/control_exec.py",
        "tools/control_verify.py",
        "tools/control_repair.py",
    ):
        text = (ROOT / rel).read_text(encoding="utf8")
        for token in forbidden:
            assert token not in text, f"通用引擎 {rel} 不应包含特定模板硬编码: {token}"


def test_all_four_pure_data_specs_pass_generic_five_dim_verifier():
    cases = [
        (_load("direct_spec.json"), _load("direct_pack.json")),
        (_load("reverse_spec.json"), _load("reverse_pack.json")),
        (_load("star_delta_spec.json"), _load("star_delta_pack.json")),
        (_dual_motor_reference_spec(), _load("dual_motor_seq_pack.json")),
    ]
    for spec, pack in cases:
        assert validate_spec(spec) == []
        iface = extract_interface_summary(spec)
        assert set(pack["required_outputs"]) <= set(iface["outputs"])
        report = verify_spec(spec, pack)
        assert report["passed"], f"{spec['name']} 验证失败: {report['reason_codes']} -> {report['property_results']}"
        assert report["reason_codes"] == []
        assert all(r["status"] == "pass" for r in report["requirement_coverage"])


def test_star_delta_real_clock_trace_simulation():
    spec = _load("star_delta_spec.json")
    trace = run_trace(spec, [
        {"inputs": ["POWER", "SB0", "FR", "KMY_FB", "KMD_FB"], "dt_ms": 10},
        {"inputs": ["POWER", "SB0", "FR", "KMY_FB", "KMD_FB", "SB1"], "dt_ms": 10},
        {"inputs": ["POWER", "SB0", "FR", "KMD_FB"], "dt_ms": 4000},
        {"inputs": ["POWER", "SB0", "FR", "KMD_FB"], "dt_ms": 4000},
        {"inputs": ["POWER", "SB0", "FR", "KMY_FB", "KMD_FB"], "dt_ms": 10},
        {"inputs": ["POWER", "SB0", "FR", "KMY_FB", "KMD_FB"], "dt_ms": 150},
        {"inputs": ["POWER", "SB0", "FR", "KMY_FB", "KMD_FB"], "dt_ms": 150},
    ])
    assert trace[1]["state"] == "STAR_RUN"
    assert trace[2]["state"] == "STAR_RUN"  # 4000 ms < 8000 ms 仍在星形
    assert trace[3]["state"] == "GAP_WAIT_KMY_OFF"  # 8000 ms 到期释放 KMY
    assert trace[4]["state"] == "GAP_DELAY"  # 收到 KMY_FB 后进入 300 ms 死区
    assert trace[5]["state"] == "GAP_DELAY"  # 150 ms < 300 ms 仍禁止吸合 KMD
    assert trace[6]["state"] == "DELTA_RUN"  # 300 ms 到期吸合 KMD
    assert trace[6]["outputs"] == ["KMD", "KML"]


def test_mutation_delete_interlock_detected_with_exact_safety_reason():
    # 1) 正反转：允许直接换向且新增同时吸合态
    rev_spec = _load("reverse_spec.json")
    rev_pack = _load("reverse_pack.json")
    rev_spec["states"].append({"id": "BOTH_ON", "outputs": ["KMF", "KMR"]})
    rev_spec["transitions"].append({
        "id": "bad_both",
        "from": "FWD_RUN",
        "to": "BOTH_ON",
        "priority": 5,
        "guard": {"all_true": ["POWER", "SB0", "FR", "SB2"]},
    })
    rep = verify_spec(rev_spec, rev_pack)
    assert not rep["passed"]
    assert rep["schema_errors"] == []
    assert "safety_violation" in rep["reason_codes"]
    p = _prop_by_id(rep, "P_SAFE_INTERLOCK")
    assert not p["passed"] and p["reason_code"] == "safety_violation"
    assert len(p["counterexample"]) >= 2

    # 2) 星三角：跳过开路释放直接从 STAR_RUN 跳 DELTA_RUN
    sd_spec = _load("star_delta_spec.json")
    sd_pack = _load("star_delta_pack.json")
    for tr in sd_spec["transitions"]:
        if tr["id"] == "star_done_release_kmy":
            tr["to"] = "DELTA_RUN"
    rep2 = verify_spec(sd_spec, sd_pack)
    assert not rep2["passed"]
    assert rep2["schema_errors"] == []
    assert _prop_by_id(rep2, "P_SAFE_OPEN_TRANSITION")["reason_code"] == "safety_violation"


def test_mutation_zero_and_short_timer_preset_caught_by_timing_layer():
    sd_pack = _load("star_delta_pack.json")
    for bad_ms in (0, 150):
        sd_spec = _load("star_delta_spec.json")
        for t in sd_spec["timers"]:
            if t["id"] == "T_GAP":
                t["preset_ms"] = bad_ms
        rep = verify_spec(sd_spec, sd_pack)
        assert not rep["passed"]
        assert rep["schema_errors"] == []
        # 逻辑安全性质仍然通过，必须由第二层时间约束精确检出！
        assert _prop_by_id(rep, "P_SAFE_INTERLOCK")["passed"]
        assert _prop_by_id(rep, "P_SAFE_OPEN_TRANSITION")["passed"]
        pt = _prop_by_id(rep, "P_TIME_GAP_300MS")
        assert not pt["passed"]
        assert pt["reason_code"] == "timing_min_delay_violated"
        assert pt["observed_min_ms"] == float(bad_ms)
        assert pt["required_min_ms"] == 300.0
        assert len(pt["counterexample"]) >= 3


def test_mutation_premature_timer_start_before_kmy_release_caught():
    """隐蔽缺陷：T_GAP 预设值仍是 300 ms，但错误地提前在 STAR_RUN 期间启动，导致 KMY 释放后 0 ms 即可吸合 KMD。"""
    sd_spec = _load("star_delta_spec.json")
    sd_pack = _load("star_delta_pack.json")
    for s in sd_spec["states"]:
        if s["id"] in ("STAR_RUN", "GAP_WAIT_KMY_OFF"):
            s.setdefault("active_timers", []).append("T_GAP")
    rep = verify_spec(sd_spec, sd_pack)
    assert not rep["passed"]
    assert rep["schema_errors"] == []
    pt = _prop_by_id(rep, "P_TIME_GAP_300MS")
    assert not pt["passed"]
    assert pt["reason_code"] == "timing_min_delay_violated"
    assert pt["observed_min_ms"] == 0.0


def test_mutation_missing_feedback_timeout_caught():
    sd_spec = _load("star_delta_spec.json")
    sd_pack = _load("star_delta_pack.json")
    sd_spec["transitions"] = [t for t in sd_spec["transitions"] if t["id"] != "kmy_release_timeout"]
    rep = verify_spec(sd_spec, sd_pack)
    assert not rep["passed"]
    assert rep["schema_errors"] == []
    pt = _prop_by_id(rep, "P_TIME_KMY_FB_TIMEOUT")
    assert not pt["passed"]
    assert pt["reason_code"] == "timing_timeout_violated"


def test_mutation_premature_zero_ms_feedback_trip_caught():
    """真实 DeepSeek 审计中发现的微妙缺陷：在等待释放反馈态 0 ms 立即因 KMY_FB=0 误跳停，未等待超时定时窗口。"""
    sd_spec = _load("star_delta_spec.json")
    sd_pack = _load("star_delta_pack.json")
    sd_spec["transitions"].append({
        "id": "bad_instant_trip_while_waiting_kmy_release",
        "from": "GAP_WAIT_KMY_OFF",
        "to": "STOPPED",
        "priority": 1,
        "guard": {"all_false": ["KMY_FB"]},
    })
    rep = verify_spec(sd_spec, sd_pack)
    assert not rep["passed"]
    assert rep["schema_errors"] == []
    pt = _prop_by_id(rep, "P_TIME_KMY_FB_TIMEOUT")
    assert not pt["passed"]
    assert pt["reason_code"] == "timing_timeout_violated"
    assert pt["observed_ms"] == 0.0


def test_mutation_never_start_dead_system_cannot_vacuously_pass():
    sd_spec = _load("star_delta_spec.json")
    sd_pack = _load("star_delta_pack.json")
    sd_spec["transitions"] = [t for t in sd_spec["transitions"] if t["id"] != "start_star"]
    rep = verify_spec(sd_spec, sd_pack)
    assert not rep["passed"]
    assert rep["schema_errors"] == []
    assert _prop_by_id(rep, "P_SAFE_INTERLOCK")["passed"]  # 死系统空洞满足安全不变式
    assert _prop_by_id(rep, "P_REACH_STAR")["reason_code"] == "unreachable_target"
    assert _prop_by_id(rep, "P_REACH_DELTA")["reason_code"] == "unreachable_target"
    assert _prop_by_id(rep, "P_RESP_STOP")["reason_code"] == "response_precondition_unreachable"
    assert _prop_by_id(rep, "P_TIME_GAP_300MS")["reason_code"] == "timing_source_unreachable"


def test_mutation_swap_sequence_and_illegal_input_reachability_in_dual_motor():
    pack = _load("dual_motor_seq_pack.json")

    # 变异 A：颠倒顺序（允许先启 KM2 不启 KM1）
    bad_order = _dual_motor_reference_spec()
    for s in bad_order["states"]:
        if s["id"] == "M1_STARTING":
            s["outputs"] = ["KM2"]
    rep_a = verify_spec(bad_order, pack)
    assert not rep_a["passed"]
    assert rep_a["schema_errors"] == []
    assert _prop_by_id(rep_a, "P_SAFE_KM2_REQUIRES_KM1")["reason_code"] == "safety_violation"

    # 变异 B：双机运行时按 SB3 直接停了 KM1/KM2（违反逆序停机联锁）
    bad_stop = _dual_motor_reference_spec()
    bad_stop["transitions"].append({
        "id": "bad_stop_m1_while_m2_on",
        "from": "M1_M2_RUN",
        "to": "STOPPED",
        "priority": 4,
        "guard": {"all_true": ["SB3"]},
    })
    rep_b = verify_spec(bad_stop, pack)
    assert not rep_b["passed"]
    assert rep_b["schema_errors"] == []
    assert _prop_by_id(rep_b, "P_RESP_BLOCK_M1_STOP_WHILE_M2_ON")["reason_code"] == "response_violation"

    # 变异 C：只有物理上被环境约束禁止的非法输入组合 (SB1=1 且 SB3=1) 才能启动 -> 合法输入可达性必失败！
    bad_env = _dual_motor_reference_spec()
    for tr in bad_env["transitions"]:
        if tr["id"] == "start_m1":
            tr["guard"]["all_false"] = []
            tr["guard"]["all_true"].append("SB3")
    rep_c = verify_spec(bad_env, pack)
    assert not rep_c["passed"]
    assert rep_c["schema_errors"] == []
    assert _prop_by_id(rep_c, "P_REACH_KM1_ONLY")["reason_code"] == "unreachable_target"
    assert _prop_by_id(rep_c, "P_REACH_BOTH")["reason_code"] == "unreachable_target"

    # 变异 D：删掉 prev_all_true 导致故障复位周期按住 SB1 自动重启
    bad_reset = _dual_motor_reference_spec()
    for tr in bad_reset["transitions"]:
        if tr["id"] == "start_m1":
            tr["guard"].pop("prev_all_true", None)
            tr["guard"].pop("rising", None)
            tr["guard"]["all_true"].append("SB1")
    rep_d = verify_spec(bad_reset, pack)
    assert not rep_d["passed"]
    assert rep_d["schema_errors"] == []
    assert _prop_by_id(rep_d, "P_RESP_NO_AUTORESTART")["reason_code"] == "response_violation"


def test_requirement_coverage_hard_blocks_unmapped_safety_requirement():
    spec = _load("direct_spec.json")
    pack = _load("direct_pack.json")
    # 故意把一条关键安全需求设为未映射可检查性质
    pack["requirements"][0]["property_ids"] = []
    rep = verify_spec(spec, pack)
    assert not rep["passed"]
    assert "uncovered_safety_requirement" in rep["reason_codes"]
    cov = next(r for r in rep["requirement_coverage"] if r["id"] == "REQ-DIR-SAFE-01")
    assert cov["status"] == "unverified"


def test_auditable_mock_repair_loop_blocks_pack_tampering_and_repairs_from_counterexamples(tmp_path):
    pack = _load("dual_motor_seq_pack.json")
    req_text = "双电机顺序启停：M1启动后延时5000ms投入M2，逆序停机，任一过载全停，复位不自启。"

    # 构造 3 轮 Mock 提议器：第 1 轮含定时=0 + 恶意企图删冻结性质；第 2 轮修好定时但漏防自启；第 3 轮全部修复
    def mock_proposer(*, round_idx, requirement_text, property_pack, prev_spec, feedback):
        if round_idx == 1:
            # 模拟恶意/越权 AI 企图删掉冻结性质包里的安全与时间性质
            property_pack["properties"].clear()
            bad1 = _dual_motor_reference_spec()
            bad1["timers"][0]["preset_ms"] = 0
            for tr in bad1["transitions"]:
                if tr["id"] == "start_m1":
                    tr["guard"].pop("prev_all_true", None)
                    tr["guard"].pop("rising", None)
                    tr["guard"]["all_true"].append("SB1")
            return bad1
        if round_idx == 2:
            assert "timing_min_delay_violated" in feedback["reason_codes"]
            assert "response_violation" in feedback["reason_codes"]
            bad2 = copy.deepcopy(prev_spec)
            bad2["timers"][0]["preset_ms"] = 5000
            return bad2
        assert "response_violation" in feedback["reason_codes"]
        fixed = copy.deepcopy(prev_spec)
        for tr in fixed["transitions"]:
            if tr["id"] == "start_m1":
                tr["guard"]["all_true"] = [x for x in tr["guard"]["all_true"] if x != "SB1"]
                tr["guard"]["rising"] = ["SB1"]
                tr["guard"]["prev_all_true"] = ["POWER", "SB0", "FR1", "FR2"]
        return fixed

    audit_file = tmp_path / "dual_motor_audit_trail.json"
    result = run_repair_loop(req_text, pack, mock_proposer, max_rounds=4, audit_path=audit_file)
    assert result["passed"]
    assert result["rounds_used"] == 3
    assert result["audit_trail"][0]["pack_tamper_attempt"] is True
    assert not result["audit_trail"][0]["passed"]
    assert not result["audit_trail"][1]["passed"]
    assert result["audit_trail"][2]["passed"]
    assert "--- prev_spec.json" in result["audit_trail"][1]["diff_from_prev"]
    assert audit_file.exists()
    saved = json.loads(audit_file.read_text(encoding="utf8"))
    assert len(saved["audit_trail"]) == 3
    assert saved["pack_sha256"] == result["pack_sha256"]
