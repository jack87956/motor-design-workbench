"""Stage 5 有界计数器（C0..Cn）全链路验收测试：Schema、形式化验证、变异拦截与 FX2N 上升沿硬件等价证明。"""
import copy
import json
import shutil

from tools.control_exec import run_trace
from tools.control_export import inspect_control_deliverables
from tools.control_spec import MAX_COUNTER_PRESET, validate_spec
from tools.control_verify import verify_spec
from tools.design import ROOT
from tools.fx2n_stage3 import verify_fx2n_equivalence

TASK09 = ROOT / "examples" / "task_09_alternating_dual_pump"


def _load_task09():
    spec = json.loads((TASK09 / "materials" / "reference_control_spec.json").read_text(encoding="utf8"))
    pack = json.loads((TASK09 / "materials" / "frozen_pack.json").read_text(encoding="utf8"))
    summary = json.loads((TASK09 / "acceptance_summary.json").read_text(encoding="utf8"))
    out_dir = TASK09 / summary["output"]
    return spec, pack, summary, out_dir


def test_counter_schema_validation_rules():
    base = {
        "schema_version": 1,
        "name": "counter_validation_test",
        "inputs": ["POWER", "SB0", "SB1", "RST"],
        "outputs": ["KM1"],
        "counters": [{"id": "C0", "preset": 3}],
        "initial_state": "IDLE",
        "states": [{"id": "IDLE", "outputs": []}, {"id": "RUN", "outputs": ["KM1"]}],
        "transitions": [
            {"id": "T1", "from": "IDLE", "to": "RUN", "priority": 1, "guard": {"rising": ["SB1"]}, "inc_counters": ["C0"]},
        ],
    }
    assert validate_spec(base) == []

    # preset 越界、非整数或布尔值
    for bad_preset in (0, -1, MAX_COUNTER_PRESET + 1, 2.5, True):
        bad = copy.deepcopy(base)
        bad["counters"][0]["preset"] = bad_preset
        assert any("preset" in e for e in validate_spec(bad))

    # 同一转移既递增又复位同一计数器
    conflict = copy.deepcopy(base)
    conflict["transitions"][0]["reset_counters"] = ["C0"]
    assert any("同时递增和复位" in e for e in validate_spec(conflict))

    # 引用未声明计数器
    undecl = copy.deepcopy(base)
    undecl["transitions"][0]["guard"]["counters_done"] = ["C_UNKNOWN"]
    assert any("C_UNKNOWN" in e for e in validate_spec(undecl))

    # 计数器标识与输入冲突
    clash = copy.deepcopy(base)
    clash["counters"].append({"id": "SB1", "preset": 2})
    assert any("重复或与其他接口冲突" in e for e in validate_spec(clash))


def test_task09_alternation_switchover_and_three_fault_lockout_trace():
    spec, pack, summary, out_dir = _load_task09()
    assert summary["mode"] == "offline_reference"
    assert inspect_control_deliverables(out_dir) == []

    report = verify_spec(spec, pack)
    assert report["passed"] is True
    assert report["stats"]["properties_checked"] >= 20

    healthy = {"POWER", "SB0", "FR1", "FR2"}
    events = [
        {"inputs": healthy},  # 0: 稳定待机
        {"inputs": healthy | {"SB1"}},  # 1: 首次启动 -> RUN_1 (KM1)
        {"inputs": healthy | {"SB2"}},  # 2: 正常停机 -> IDLE, C_ALT=1
        {"inputs": healthy},  # 3: 释放按钮
        {"inputs": healthy | {"SB1"}},  # 4: 第二次启动自动轮换 -> RUN_2 (KM2)
        {"inputs": healthy | {"SB2"}},  # 5: 正常停机 -> IDLE, C_ALT=0
        {"inputs": healthy},  # 6: 释放按钮
        {"inputs": healthy | {"SB1"}},  # 7: 第三次启动轮回 -> RUN_1 (KM1)
        {"inputs": {"POWER", "SB0", "FR2"}},  # 8: 过载 1 (FR1=0) -> WAIT_2, C_FAULT=1
        {"inputs": {"POWER", "SB0", "FR2"}, "dt_ms": 2000},  # 9: 死区 2000ms -> RUN_2
        {"inputs": {"POWER", "SB0", "FR1"}},  # 10: 过载 2 (FR2=0) -> WAIT_1, C_FAULT=2
        {"inputs": {"POWER", "SB0", "FR1"}, "dt_ms": 2000},  # 11: 死区 2000ms -> RUN_1
        {"inputs": {"POWER", "SB0", "FR2"}},  # 12: 过载 3 (FR1=0) -> 当拍直接 FAULT_LOCKOUT, C_FAULT=3
        {"inputs": healthy},  # 13: 恢复健康但未按 RST -> 仍闭锁
        {"inputs": healthy | {"SB1"}},  # 14: 闭锁期间按 SB1 必须无效
        {"inputs": healthy | {"RST"}},  # 15: 按 RST 上升沿清零 C_FAULT 返回 IDLE
        {"inputs": healthy},  # 16: 释放 RST
        {"inputs": healthy | {"SB1"}},  # 17: 解除闭锁后可重新启动
    ]
    hist = run_trace(spec, events)
    assert hist[1]["state"] == "RUN_1" and hist[1]["outputs"] == ["KM1"]
    assert hist[2]["state"] == "IDLE" and hist[2]["counters"]["C_ALT"] == 1
    assert hist[4]["state"] == "RUN_2" and hist[4]["outputs"] == ["KM2"]
    assert hist[5]["state"] == "IDLE" and hist[5]["counters"]["C_ALT"] == 0
    assert hist[7]["state"] == "RUN_1"
    assert hist[8]["state"] == "WAIT_2" and hist[8]["counters"]["C_FAULT"] == 1
    assert hist[9]["state"] == "RUN_2"
    assert hist[10]["state"] == "WAIT_1" and hist[10]["counters"]["C_FAULT"] == 2
    assert hist[11]["state"] == "RUN_1"
    assert hist[12]["state"] == "FAULT_LOCKOUT" and hist[12]["outputs"] == [] and hist[12]["counters"]["C_FAULT"] == 3
    assert hist[14]["state"] == "FAULT_LOCKOUT" and hist[14]["outputs"] == []
    assert hist[15]["state"] == "IDLE" and hist[15]["counters"]["C_FAULT"] == 0
    assert hist[17]["outputs"] in (["KM1"], ["KM2"])


def test_counter_mutations_caught_by_verifier():
    spec, pack, _, _ = _load_task09()

    # 变异 1：篡改 C_FAULT 预置值为 1（第一次过载就错误锁死）
    bad_preset = copy.deepcopy(spec)
    for c in bad_preset["counters"]:
        if c["id"] == "C_FAULT":
            c["preset"] = 1
    r1 = verify_spec(bad_preset, pack)
    assert r1["passed"] is False

    # 变异 2：删除复位转移中的 reset_counters（无法解除闭锁）
    bad_reset = copy.deepcopy(spec)
    for tr in bad_reset["transitions"]:
        if tr["id"] == "RESET_LOCKOUT":
            tr["reset_counters"] = []
    r2 = verify_spec(bad_reset, pack)
    assert r2["passed"] is False


def test_fx2n_counter_equivalence_tamper_and_consecutive_scan_edge_loss(tmp_path):
    spec, pack, _, out_dir = _load_task09()

    # 1. 篡改已导出目录中的 OUT C0 K3 -> OUT C0 K2，等价验证与独立审计必拦截
    tamper_k = tmp_path / "tamper_k"
    shutil.copytree(out_dir, tamper_k)
    il = (tamper_k / "fx2n_program.txt").read_text(encoding="utf8")
    assert "OUT C0 K3" in il and "RST C0" in il
    (tamper_k / "fx2n_program.txt").write_text(il.replace("OUT C0 K3", "OUT C0 K2"), encoding="utf8")
    errs_k = inspect_control_deliverables(tamper_k, verify_manifest=False)
    assert any("fx2n_program.txt" in e for e in errs_k), errs_k

    # 2. 删除 RST C0 指令，独立审计必拦截
    tamper_rst = tmp_path / "tamper_rst"
    shutil.copytree(out_dir, tamper_rst)
    (tamper_rst / "fx2n_program.txt").write_text(
        "\n".join(line for line in il.splitlines() if line.strip() != "RST C0") + "\n",
        encoding="utf8",
    )
    errs_rst = inspect_control_deliverables(tamper_rst, verify_manifest=False)
    assert any("fx2n_program.txt" in e for e in errs_rst), errs_rst

    # 3. 硬件边沿忠实性：连续两拍高电平自环递增同一计数器，真实 FX2N 线圈不回零将丢失第二次计数
    level_inc_spec = {
        "schema_version": 1,
        "name": "consecutive_level_inc",
        "inputs": ["SB0", "SB1"],
        "outputs": ["KM1"],
        "counters": [{"id": "C0", "preset": 2}],
        "initial_state": "IDLE",
        "states": [{"id": "IDLE", "outputs": []}, {"id": "DONE", "outputs": ["KM1"]}],
        "transitions": [
            {"id": "T_STOP", "from": "*", "to": "IDLE", "priority": 0, "guard": {"all_false": ["SB0"]}, "reset_counters": ["C0"]},
            {"id": "T_DONE", "from": "IDLE", "to": "DONE", "priority": 1, "guard": {"all_true": ["SB0"], "counters_done": ["C0"]}},
            # 故意用纯电平 all_true 而非 rising 连续两拍递增 C0
            {"id": "T_BAD_INC", "from": "IDLE", "to": "IDLE", "priority": 2, "guard": {"all_true": ["SB0", "SB1"], "counters_not_done": ["C0"]}, "inc_counters": ["C0"]},
        ],
    }
    eq_bad = verify_fx2n_equivalence(level_inc_spec)
    assert eq_bad["equivalent"] is False
    assert len(eq_bad["mismatches"]) > 0
    assert any(m["previous_counter_coils"] == ["C0"] for m in eq_bad["mismatches"])
