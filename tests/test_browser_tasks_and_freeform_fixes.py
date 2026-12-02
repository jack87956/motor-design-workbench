"""覆盖本次全链路修复的专项回归测试：
1. 公网访客个人任务的浏览器 IndexedDB 增量同步、冷启动水合守卫、Zip-Slip 拦截与清空缓存；
2. 测试题一（自动送料与破碎机组：预热 3000 ms + 排空 2000 ms + 三次过载计数闭锁 + 双机并发 24 A 母排）；
3. 测试题二（精密点胶工位 24 V DC：三段定时 + YV1/YV2 急停硬切 + HA1 独立报警维持支路 + 数字孪生硬切）；
4. 草案跨性质自相矛盾预检、完整反例修复反馈字段、required_counter_ids；
5. 任务级独立「深度思考」开关、DeepSeek reasoning_content 兼容、五维失败诊断表与人工解锁出口。
"""
from __future__ import annotations

import base64
import copy
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from agent.browser_tasks import (
    _apply_sync_event,
    _compute_delta_mutations,
    entry_fingerprint,
    pack_task_entry,
    scan_workspace_entries,
    unpack_task_entry,
)
from agent.llm import DeepSeek
from agent.loop import _normalize_assistant_msg, run_agent
from tools.control_export import (
    export_control_deliverables,
    inspect_control_deliverables,
    pack_summary,
)
from tools.control_repair import _feedback_payload
from tools.control_spec import normalize_spec
from tools.control_verify import verify_spec
from tools.design import ROOT
from tools.digital_twin import advance_to_next_timer, init_twin, solve_circuit_conductance, step_twin
from tools.pack_drafting import (
    analyze_pack_draft_risks,
    freeze_property_pack,
    save_property_pack_draft,
    validate_property_pack_structure,
)


# ---------------------------------------------------------------------------
# 1. 浏览器 IndexedDB 任务持久化与安全校验
# ---------------------------------------------------------------------------


def test_browser_tasks_pack_unpack_roundtrip_and_zip_slip_guard(tmp_path):
    base = tmp_path / "session_a"
    trash = base / ".trash"
    task = base / "task-demo-001"
    (task / "materials").mkdir(parents=True)
    (task / "output" / "v1").mkdir(parents=True)
    (task / "task.md").write_text("# 自动送料与破碎机组\n\n测试任务正文", encoding="utf8")
    (task / "materials" / "note.txt").write_text("铭牌摘录 7.5 kW", encoding="utf8")
    (task / "output" / "v1" / "run_meta.json").write_text('{"status":"complete"}', encoding="utf8")
    (task / ".task_prefs.json").write_text('{"thinking": true}', encoding="utf8")

    b64, comp_bytes, raw_bytes = pack_task_entry(task)
    assert comp_bytes > 0 and raw_bytes > 0

    # 恢复到全新的会话目录（模拟刷新/重开浏览器）
    base2 = tmp_path / "session_b"
    trash2 = base2 / ".trash"
    restored, used = unpack_task_entry("active/task-demo-001", b64, base2, trash2)
    assert restored is True and used == raw_bytes
    assert entry_fingerprint(base2 / "task-demo-001") == entry_fingerprint(task)
    assert json.loads((base2 / "task-demo-001" / ".task_prefs.json").read_text(encoding="utf8")) == {"thinking": True}

    # 已存在同名目录时不覆盖（merge-safe）
    (base2 / "task-demo-001" / "task.md").write_text("# 新修改", encoding="utf8")
    restored_again, _ = unpack_task_entry("active/task-demo-001", b64, base2, trash2)
    assert restored_again is False
    assert (base2 / "task-demo-001" / "task.md").read_text(encoding="utf8") == "# 新修改"

    # 恶意条目 ID 与 Zip-Slip 穿越路径必须被彻底拦截
    with pytest.raises(ValueError, match="非法"):
        unpack_task_entry("active/../escape", b64, base2, trash2)
    with pytest.raises(ValueError, match="非法"):
        unpack_task_entry("other/task-demo-001", b64, base2, trash2)

    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("task.md", "# ok")
        zf.writestr("../evil.txt", "pwn")
    bad_b64 = base64.b64encode(bad_buf.getvalue()).decode("ascii")
    with pytest.raises(ValueError, match="路径非法"):
        unpack_task_entry("active/evil-task", bad_b64, base2, trash2)
    assert not (base2 / "evil-task").exists()
    assert not list(base2.glob(".restore-*"))


def test_browser_tasks_hydration_guard_and_incremental_delta_sync(tmp_path):
    base = tmp_path / "s1"
    trash = base / ".trash"
    base.mkdir()
    # 先准备一个外部打包的快照，模拟 IndexedDB 中已有历史任务
    seed_root = tmp_path / "seed"
    seed_task = seed_root / "proj-restored"
    seed_task.mkdir(parents=True)
    (seed_task / "task.md").write_text("# 浏览器恢复的任务\n\n内容", encoding="utf8")
    seed_b64, comp_bytes, _ = pack_task_entry(seed_task)

    state = {
        "session": "sess-1",
        "hydrated": False,
        "hydration_batch_id": None,
        "hydration_ack_chunk": -1,
        "hydration_restored_bytes": 0,
        "hydration_restored_count": 0,
        "last_event_seq": -1,
        "synced_hashes": {},
        "pending_op_id": 0,
        "pending_mutations": [],
        "pending_target_hashes": {},
        "clear_nonce": 0,
        "acked_clear_nonce": 0,
        "total_bytes": 0,
        "entry_count": 0,
        "warning": "",
    }
    # 1. 未完成水合前，绝对不发送删除或写入增量
    _compute_delta_mutations(state, base, trash)
    assert state["pending_mutations"] == []

    # 2. 浏览器返回水合块 -> 任务恢复至磁盘且记录 synced_hashes
    _apply_sync_event(
        {
            "kind": "hydrate_chunk",
            "session": "sess-1",
            "seq": 1,
            "batch_id": "b1",
            "chunk_index": 0,
            "chunk_count": 1,
            "entries": [{"id": "active/proj-restored", "zip_b64": seed_b64}],
            "total_bytes": comp_bytes,
            "count": 1,
        },
        state,
        base,
        trash,
    )
    assert state["hydrated"] is True
    assert (base / "proj-restored" / "task.md").is_file()

    # 3. 无文件变更（例如点击数字孪生）-> 0 条增量，零传输开销
    _compute_delta_mutations(state, base, trash)
    assert state["pending_mutations"] == []

    # 4. 新建第二个任务 -> 仅增量推送新增任务，不重传旧任务
    new_task = base / "proj-second"
    new_task.mkdir()
    (new_task / "task.md").write_text("# 第二个任务\n\n新增", encoding="utf8")
    _compute_delta_mutations(state, base, trash)
    assert len(state["pending_mutations"]) == 1
    assert state["pending_mutations"][0]["op"] == "put"
    assert state["pending_mutations"][0]["id"] == "active/proj-second"

    # 5. 浏览器 ack 后清空 pending_mutations；删除旧任务移入回收站 -> 精准生成 delete + put(trash)
    op1 = state["pending_op_id"]
    _apply_sync_event(
        {"kind": "acked", "session": "sess-1", "seq": 2, "op_id": op1, "ok": True, "total_bytes": comp_bytes * 2, "count": 2},
        state,
        base,
        trash,
    )
    assert state["pending_mutations"] == []
    trash.mkdir(exist_ok=True)
    (base / "proj-restored").rename(trash / "proj-restored")
    _compute_delta_mutations(state, base, trash)
    ops = {(m["op"], m["id"]) for m in state["pending_mutations"]}
    assert ops == {("delete", "active/proj-restored"), ("put", "trash/proj-restored")}
    assert sorted(scan_workspace_entries(base, trash)) == ["active/proj-second", "trash/proj-restored"]


# ---------------------------------------------------------------------------
# 2. 测试题一：自动送料与破碎机组（预热3000ms + 排空2000ms + 3次过载闭锁 + 并发24A）
# ---------------------------------------------------------------------------

TEST1_M1_QUOTE = "破碎机 M1（由接触器 KM1 控制）：额定功率 7.5 kW，额定线电压 380 V，额定电流 15.2 A，直接启动电流倍数 6.5。"
TEST1_M2_QUOTE = "给料机 M2（由接触器 KM2 控制）：额定功率 4.0 kW，额定线电压 380 V，额定电流 8.8 A，直接启动电流倍数 6.0。"


def _test1_pack(*, omit_purge_reset_on=False):
    health_all = {"and": [{"input": "POWER"}, {"input": "SB0"}, {"input": "FR1"}, {"input": "FR2"}]}
    fault_any = {"or": [{"not": {"input": "POWER"}}, {"not": {"input": "SB0"}}, {"not": {"input": "FR1"}}, {"not": {"input": "FR2"}}]}
    purge_timing = {
        "id": "T_PURGE_MIN_2000",
        "kind": "timing",
        "subtype": "min_delay_between",
        "description": "正常排空停机先断 KM2 后，KM1 须至少保持运行 2000 ms 再断开（急停/过载同拍全断豁免）",
        "from_event": {"falling_output": "KM2"},
        "to_event": {"falling_output": "KM1"},
        "min_ms": 2000,
    }
    if not omit_purge_reset_on:
        purge_timing["reset_on"] = fault_any

    return {
        "schema_version": 1,
        "pack_id": "pack_crusher_feeder_v1",
        "title": "自动送料与破碎机组多周期联动控制（预热3s/排空2s/3次过载闭锁）",
        "frozen": False,
        "required_inputs": ["POWER", "SB0", "FR1", "FR2", "SB1", "SB2", "RST"],
        "required_outputs": ["KM1", "KM2"],
        "motors": [
            {
                "id": "M1", "outputs": ["KM1"], "power_kw": 7.5, "voltage_v": 380,
                "current_a": 15.2, "efficiency": None, "cos_phi": None, "start_factor": 6.5,
                "evidence": {"file": "task.md", "quote": TEST1_M1_QUOTE},
            },
            {
                "id": "M2", "outputs": ["KM2"], "power_kw": 4.0, "voltage_v": 380,
                "current_a": 8.8, "efficiency": None, "cos_phi": None, "start_factor": 6.0,
                "evidence": {"file": "task.md", "quote": TEST1_M2_QUOTE},
            },
        ],
        "environment_assumptions": [],
        "requirements": [
            {"id": "R1-SAFE", "criticality": "safety", "quote": "失电/急停/过载当拍切断 KM1 与 KM2，复位防自启。",
             "property_ids": ["P_INIT", "P_SAFE_FAULT_OFF", "P_SAFE_KM2_NEEDS_KM1", "P_NO_AUTO"]},
            {"id": "R2-START", "criticality": "timing", "quote": "按 SB1 先启 KM1 预热 3000 ms，再投入 KM2 双机联合运行。",
             "property_ids": ["P_REACH_PREHEAT", "P_REACH_BOTH", "T_PREHEAT_3000", "P_RESP_START_TO_BOTH"]},
            {"id": "R3-PURGE", "criticality": "timing", "quote": "联合运行按 SB2 立即断 KM2，KM1 排空 2000 ms 后再停。",
             "property_ids": ["T_PURGE_MIN_2000", "P_RESP_PURGE_COMPLETE"]},
            {"id": "R4-LOCK", "criticality": "safety", "quote": "过载累计 3 次进入永久闭锁，仅健康时按 RST 上升沿复位。",
             "property_ids": ["P_SAFE_LOCK_OFF", "P_REACH_LOCK", "P_RESP_LOCK_BLOCKS_START", "P_RESP_RST_UNLOCK"]},
        ],
        "properties": [
            {"id": "P_INIT", "kind": "initial", "expr": {"and": [{"all_outputs_off": True}, {"counter_eq": ["C_FAULT", 0]}]}},
            {"id": "P_SAFE_FAULT_OFF", "kind": "safety", "check_initial": True, "expr": {"implies": [fault_any, {"all_outputs_off": True}]}},
            {"id": "P_SAFE_KM2_NEEDS_KM1", "kind": "safety", "check_initial": True, "expr": {"implies": [{"output": "KM2"}, {"output": "KM1"}]}},
            {"id": "P_SAFE_LOCK_OFF", "kind": "safety", "check_initial": True, "expr": {"implies": [{"counter_done": "C_FAULT"}, {"all_outputs_off": True}]}},
            {
                "id": "P_NO_AUTO", "kind": "response", "max_steps": 1,
                "when": {"and": [{"all_outputs_off": True}, {"or": [{"not": {"prev_input": "POWER"}}, {"not": {"prev_input": "SB0"}}]}]},
                "trigger": {"and": [health_all, {"input": "SB1"}]},
                "must_reach": {"all_outputs_off": True},
            },
            {"id": "P_REACH_PREHEAT", "kind": "reachability", "target": {"and": [{"output": "KM1"}, {"not": {"output": "KM2"}}]}},
            {"id": "P_REACH_BOTH", "kind": "reachability", "target": {"and": [{"output": "KM1"}, {"output": "KM2"}]}},
            {"id": "P_REACH_LOCK", "kind": "reachability", "target": {"and": [{"state_is": "FAULT_LOCKOUT"}, {"counter_done": "C_FAULT"}]}},
            {
                "id": "T_PREHEAT_3000", "kind": "timing", "subtype": "min_delay_between",
                "from_event": {"rising_output": "KM1"}, "to_event": {"rising_output": "KM2"},
                "reset_on": fault_any, "min_ms": 3000,
            },
            purge_timing,
            {
                "id": "P_RESP_START_TO_BOTH", "kind": "response", "max_steps": 4,
                "when": {"and": [{"state_is": "IDLE"}, {"not": {"counter_done": "C_FAULT"}}, {"prev_input": "POWER"}, {"prev_input": "SB0"}, {"prev_input": "FR1"}, {"prev_input": "FR2"}, {"not": {"prev_input": "SB1"}}]},
                "trigger": {"and": [health_all, {"rising_input": "SB1"}, {"not": {"input": "SB2"}}]},
                "hold_assumptions": {"and": [health_all, {"not": {"input": "SB2"}}]},
                "must_reach": {"and": [{"output": "KM1"}, {"output": "KM2"}]},
            },
            {
                "id": "P_RESP_PURGE_COMPLETE", "kind": "response", "max_steps": 4,
                "when": {"and": [{"output": "KM1"}, {"output": "KM2"}]},
                "trigger": {"and": [health_all, {"input": "SB2"}]},
                "hold_assumptions": health_all,
                "must_reach": {"all_outputs_off": True},
            },
            {
                "id": "P_RESP_LOCK_BLOCKS_START", "kind": "response", "max_steps": 1,
                "when": {"and": [{"state_is": "FAULT_LOCKOUT"}, {"counter_done": "C_FAULT"}, {"prev_input": "POWER"}, {"prev_input": "SB0"}, {"prev_input": "FR1"}, {"prev_input": "FR2"}, {"not": {"prev_input": "SB1"}}]},
                "trigger": {"and": [health_all, {"rising_input": "SB1"}, {"not": {"input": "RST"}}]},
                "must_reach": {"and": [{"state_is": "FAULT_LOCKOUT"}, {"all_outputs_off": True}]},
            },
            {
                "id": "P_RESP_RST_UNLOCK", "kind": "response", "max_steps": 1,
                "when": {"and": [{"state_is": "FAULT_LOCKOUT"}, {"counter_done": "C_FAULT"}, {"prev_input": "POWER"}, {"prev_input": "SB0"}, {"prev_input": "FR1"}, {"prev_input": "FR2"}, {"not": {"prev_input": "RST"}}]},
                "trigger": {"and": [health_all, {"rising_input": "RST"}]},
                "must_reach": {"and": [{"state_is": "IDLE"}, {"counter_eq": ["C_FAULT", 0]}]},
            },
        ],
    }


def _test1_spec(*, purge_ms=2000):
    return {
        "schema_version": 1,
        "name": "crusher_feeder_system",
        "description": "自动送料与破碎机组：预热3000ms、双机联合、排空2000ms、3次过载闭锁",
        "inputs": [
            {"id": "POWER", "label": "控制电源健康"},
            {"id": "SB0", "label": "总急停常闭健康"},
            {"id": "FR1", "label": "破碎机热继健康"},
            {"id": "FR2", "label": "给料机热继健康"},
            {"id": "SB1", "label": "系统启动按钮"},
            {"id": "SB2", "label": "正常排空停机按钮"},
            {"id": "RST", "label": "三次过载复位按钮"},
        ],
        "outputs": ["KM1", "KM2"],
        "timers": [
            {"id": "T_PRE", "preset_ms": 3000, "description": "破碎机空载预热延时"},
            {"id": "T_PURGE", "preset_ms": purge_ms, "description": "破碎腔逆序排空延时"},
        ],
        "counters": [{"id": "C_FAULT", "preset": 3, "description": "过载故障累计闭锁计数器"}],
        "states": [
            {"id": "IDLE", "outputs": []},
            {"id": "PREHEAT", "outputs": ["KM1"], "active_timers": ["T_PRE"]},
            {"id": "RUN_BOTH", "outputs": ["KM1", "KM2"]},
            {"id": "PURGE", "outputs": ["KM1"], "active_timers": ["T_PURGE"]},
            {"id": "FAULT_LOCKOUT", "outputs": []},
        ],
        "initial_state": "IDLE",
        "transitions": [
            # 急停/失电：全停但不清零 C_FAULT；若已满 3 次仍留 FAULT_LOCKOUT
            {"id": "estop_locked", "from": ["PREHEAT", "RUN_BOTH", "PURGE", "IDLE"], "to": "FAULT_LOCKOUT", "priority": 0,
             "guard": {"any_false": ["POWER", "SB0"], "counters_done": ["C_FAULT"]}},
            {"id": "estop_idle", "from": ["PREHEAT", "RUN_BOTH", "PURGE"], "to": "IDLE", "priority": 0,
             "guard": {"any_false": ["POWER", "SB0"], "counters_not_done": ["C_FAULT"]}},
            # 运行或排空期间任一电机过载 -> 当拍切断 KM1/KM2 且 C_FAULT + 1（满 3 次由下一规则/同拍直达闭锁）
            {"id": "overload_trip_to_lock_check", "from": ["PREHEAT", "RUN_BOTH", "PURGE"], "to": "IDLE", "priority": 1,
             "inc_counters": ["C_FAULT"],
             "guard": {"all_true": ["POWER", "SB0"], "any_false": ["FR1", "FR2"], "counters_not_done": ["C_FAULT"]}},
            # 当 C_FAULT 已达 3 次，任何非闭锁态立刻收敛至 FAULT_LOCKOUT（并在 inc_counters 达 3 时同拍无输出）
            {"id": "enter_lockout_on_done", "from": ["IDLE", "PREHEAT", "RUN_BOTH", "PURGE"], "to": "FAULT_LOCKOUT", "priority": 2,
             "guard": {"counters_done": ["C_FAULT"]}},
            # 闭锁态仅在全健康且 RST 上升沿时清零 C_FAULT 并回 IDLE
            {"id": "reset_lockout", "from": "FAULT_LOCKOUT", "to": "IDLE", "priority": 5,
             "reset_counters": ["C_FAULT"],
             "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2"], "prev_all_true": ["POWER", "SB0", "FR1", "FR2"], "rising": ["RST"]}},
            # 正常错峰启动：IDLE -> PREHEAT -> RUN_BOTH
            {"id": "start_preheat", "from": "IDLE", "to": "PREHEAT", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2"], "all_false": ["SB2"], "prev_all_true": ["POWER", "SB0", "FR1", "FR2"], "rising": ["SB1"], "counters_not_done": ["C_FAULT"]}},
            {"id": "preheat_done_start_feeder", "from": "PREHEAT", "to": "RUN_BOTH", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2"], "all_false": ["SB2"], "timers_done": ["T_PRE"]}},
            # 正常逆序排空：RUN_BOTH 按 SB2 -> PURGE(KM1保持 2000ms) -> IDLE
            {"id": "start_purge", "from": "RUN_BOTH", "to": "PURGE", "priority": 8,
             "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2", "SB2"]}},
            {"id": "purge_done_stop", "from": "PURGE", "to": "IDLE", "priority": 10,
             "guard": {"all_true": ["POWER", "SB0", "FR1", "FR2"], "timers_done": ["T_PURGE"]}},
        ],
    }


def test_test1_crusher_feeder_precheck_verifier_fx2n_and_concurrent_sizing(tmp_path):
    # 1. 漏写排空 reset_on 的草案必须在冻结前就被预检精准拦截
    bad_draft = _test1_pack(omit_purge_reset_on=True)
    errs = validate_property_pack_structure(bad_draft, require_frozen=False)
    assert any("T_PURGE_MIN_2000" in e and "reset_on" in e for e in errs), errs

    # 2. 修正草案通过预检、暴露 required_counter_ids 与 review_risks，人工冻结后全链路五维通过
    task_dir = tmp_path / "test1_crusher"
    (task_dir / "materials").mkdir(parents=True)
    (task_dir / "task.md").write_text(f"# 自动送料与破碎机组\n\n{TEST1_M1_QUOTE}\n{TEST1_M2_QUOTE}\n", encoding="utf8")

    good_draft = _test1_pack(omit_purge_reset_on=False)
    assert validate_property_pack_structure(good_draft, require_frozen=False) == []
    draft_info = save_property_pack_draft(good_draft, task_dir / "draft_v1", task_root=task_dir)
    assert any("C_FAULT" in r for r in draft_info["review_risks"])

    sealed = freeze_property_pack(good_draft, task_dir)["pack"]
    summary = pack_summary(sealed)
    assert summary["required_counter_ids"] == ["C_FAULT"]
    assert "FAULT_LOCKOUT" in summary["required_state_ids"]

    # 验证真缺陷（排空定时器偏小 1000ms < 2000ms）仍会被严密抓出，且反馈包含 reset_on 与 required_counter_ids
    short_report = verify_spec(_test1_spec(purge_ms=1000), sealed)
    assert not short_report["passed"]
    assert "timing_min_delay_violated" in short_report["reason_codes"]
    fb = _feedback_payload(short_report, sealed)
    assert fb["required_counter_ids"] == ["C_FAULT"]
    failed_t = next(p for p in fb["failed_properties"] if p["id"] == "T_PURGE_MIN_2000")
    assert "reset_on" in failed_t["property_spec"]
    assert failed_t["property_spec"]["subtype"] == "min_delay_between"
    assert failed_t["repair_hint"]

    # 正确规格：五维全绿 + FX2N 堆栈机等价证明 + 双机并发 24.0 A 母排计算 + 独立复验零报错
    spec = _test1_spec(purge_ms=2000)
    report = verify_spec(spec, sealed)
    assert report["passed"], report
    out_dir = task_dir / "output" / "v2"
    out_dir.mkdir(parents=True)
    export_control_deliverables(out_dir, spec, sealed, report, [], note="测试题一全链路闭环", task_root=task_dir)
    assert inspect_control_deliverables(out_dir) == []
    eng = json.loads((out_dir / "engineering_model.json").read_text(encoding="utf8"))
    assert eng["sizing"]["max_concurrent_motors"] == 2
    assert eng["sizing"]["I_bus_cont"] == pytest.approx(24.0)


# ---------------------------------------------------------------------------
# 3. 测试题二：精密点胶工位（24 V DC + YV1/YV2 硬切 + HA1 独立维持 + 三段定时）
# ---------------------------------------------------------------------------

TEST2_SUPPLY = "控制回路采用 24 V DC 直流稳压电源供电。"


def _test2_pack(*, bad_all_off=False, omit_hold_reset_on=False):
    abort_cond = {"or": [{"not": {"input": "STOP_OK"}}, {"not": {"input": "PART_IN"}}]}
    safe_stop = (
        {
            "id": "P_SAFE_ESTOP", "kind": "safety", "check_initial": True,
            "expr": {"implies": [{"not": {"input": "STOP_OK"}}, {"all_outputs_off": True}]},
        }
        if bad_all_off
        else {
            "id": "P_SAFE_ESTOP", "kind": "safety", "check_initial": True,
            "expr": {"implies": [{"not": {"input": "STOP_OK"}}, {"and": [{"not": {"output": "YV1"}}, {"not": {"output": "YV2"}}]}]},
        }
    )
    hold_timing = {
        "id": "T_HOLD_1000", "kind": "timing", "subtype": "min_delay_between",
        "from_event": {"falling_output": "YV2"}, "to_event": {"falling_output": "YV1"},
        "min_ms": 1000,
    }
    if not omit_hold_reset_on:
        hold_timing["reset_on"] = abort_cond

    return {
        "schema_version": 1,
        "pack_id": "pack_dispensing_dc24_v1",
        "title": "精密点胶工位气动压紧与独立报警支路控制（24 V DC）",
        "frozen": False,
        "required_inputs": ["STOP_OK", "START", "RESET", "PART_IN"],
        "required_outputs": ["YV1", "YV2", "HA1"],
        "hardware": {
            "profile": "dc24_discrete",
            "supply_evidence": {"file": "task.md", "quote": TEST2_SUPPLY},
            "inputs": [
                {"signal": "STOP_OK", "device": "S0", "label": "急停停止按钮", "contact": "nc"},
                {"signal": "START", "device": "S1", "label": "循环启动按钮", "contact": "no"},
                {"signal": "RESET", "device": "S2", "label": "报警消音复位按钮", "contact": "no"},
                {"signal": "PART_IN", "device": "SQ1", "label": "工件到位传感器", "contact": "no"},
            ],
            "outputs": [
                {"signal": "YV1", "device": "YV1", "label": "气缸压紧电磁阀", "kind": "solenoid", "cutoff_inputs": ["STOP_OK"]},
                {"signal": "YV2", "device": "YV2", "label": "点胶控制电磁阀", "kind": "solenoid", "cutoff_inputs": ["STOP_OK"]},
                {"signal": "HA1", "device": "HA1", "label": "异常声光报警器", "kind": "alarm", "cutoff_inputs": []},
            ],
        },
        "environment_assumptions": [],
        "requirements": [
            {"id": "R1-INIT-SAFE", "criticality": "safety", "quote": "上电待机全关；急停切断 YV1/YV2，HA1 独立维持报警。",
             "property_ids": ["P_INIT", "P_SAFE_ESTOP", "P_SAFE_YV2_NEEDS_YV1", "P_RESP_ESTOP_ALARM"]},
            {"id": "R2-CYCLE", "criticality": "timing", "quote": "预压紧 1000ms → 点胶 2000ms → 保压 1000ms 返回待机。",
             "property_ids": ["P_REACH_DISPENSE", "T_CLAMP_1000", "T_HOLD_1000", "P_RESP_START_DISPENSE"]},
            {"id": "R3-FAULT-RESET", "criticality": "safety", "quote": "动作中工件脱落立即切断阀门并报警锁存；仅 STOP_OK=1 且按 RESET 上升沿消音回待机。",
             "property_ids": ["P_RESP_PART_DROP_ALARM", "P_RESP_ALARM_BLOCKS_START", "P_RESP_RESET_CLEAR"]},
        ],
        "properties": [
            {"id": "P_INIT", "kind": "initial", "expr": {"all_outputs_off": True}},
            safe_stop,
            {"id": "P_SAFE_YV2_NEEDS_YV1", "kind": "safety", "check_initial": True, "expr": {"implies": [{"output": "YV2"}, {"output": "YV1"}]}},
            {"id": "P_REACH_DISPENSE", "kind": "reachability", "target": {"and": [{"output": "YV1"}, {"output": "YV2"}]}},
            {
                "id": "T_CLAMP_1000", "kind": "timing", "subtype": "min_delay_between",
                "from_event": {"rising_output": "YV1"}, "to_event": {"rising_output": "YV2"},
                "reset_on": abort_cond, "min_ms": 1000,
            },
            hold_timing,
            {
                "id": "P_RESP_START_DISPENSE", "kind": "response", "max_steps": 4,
                "when": {"and": [{"state_is": "IDLE"}, {"all_outputs_off": True}, {"prev_input": "STOP_OK"}, {"not": {"prev_input": "START"}}]},
                "trigger": {"and": [{"input": "STOP_OK"}, {"input": "PART_IN"}, {"rising_input": "START"}]},
                "hold_assumptions": {"and": [{"input": "STOP_OK"}, {"input": "PART_IN"}]},
                "must_reach": {"and": [{"output": "YV1"}, {"output": "YV2"}]},
            },
            {
                "id": "P_RESP_ESTOP_ALARM", "kind": "response", "max_steps": 1,
                "when": {"const": True},
                "trigger": {"not": {"input": "STOP_OK"}},
                "must_reach": {"and": [{"not": {"output": "YV1"}}, {"not": {"output": "YV2"}}, {"output": "HA1"}]},
            },
            {
                "id": "P_RESP_PART_DROP_ALARM", "kind": "response", "max_steps": 1,
                "when": {"output": "YV1"},
                "trigger": {"and": [{"input": "STOP_OK"}, {"not": {"input": "PART_IN"}}]},
                "must_reach": {"and": [{"not": {"output": "YV1"}}, {"not": {"output": "YV2"}}, {"output": "HA1"}]},
            },
            {
                "id": "P_RESP_ALARM_BLOCKS_START", "kind": "response", "max_steps": 1,
                "when": {"and": [{"output": "HA1"}, {"prev_input": "STOP_OK"}, {"not": {"prev_input": "START"}}]},
                "trigger": {"and": [{"input": "STOP_OK"}, {"input": "PART_IN"}, {"rising_input": "START"}, {"not": {"input": "RESET"}}]},
                "must_reach": {"and": [{"output": "HA1"}, {"not": {"output": "YV1"}}, {"not": {"output": "YV2"}}]},
            },
            {
                "id": "P_RESP_RESET_CLEAR", "kind": "response", "max_steps": 1,
                "when": {"and": [{"output": "HA1"}, {"prev_input": "STOP_OK"}, {"not": {"prev_input": "RESET"}}]},
                "trigger": {"and": [{"input": "STOP_OK"}, {"rising_input": "RESET"}]},
                "must_reach": {"and": [{"state_is": "IDLE"}, {"all_outputs_off": True}]},
            },
        ],
    }


def _test2_spec():
    return {
        "schema_version": 1,
        "name": "precision_dispensing_station",
        "description": "精密点胶工位：预压紧1s -> 点胶2s -> 保压1s，急停/脱落切断YV1/YV2并独立维持HA1报警",
        "inputs": [
            {"id": "STOP_OK", "label": "急停按钮常闭健康"},
            {"id": "START", "label": "循环启动按钮"},
            {"id": "RESET", "label": "报警消音复位按钮"},
            {"id": "PART_IN", "label": "工件到位传感器"},
        ],
        "outputs": ["YV1", "YV2", "HA1"],
        "timers": [
            {"id": "T_CLAMP", "preset_ms": 1000, "description": "预压紧定时"},
            {"id": "T_DISPENSE", "preset_ms": 2000, "description": "定量点胶定时"},
            {"id": "T_HOLD", "preset_ms": 1000, "description": "保压固化定时"},
        ],
        "states": [
            {"id": "IDLE", "outputs": []},
            {"id": "CLAMP", "outputs": ["YV1"], "active_timers": ["T_CLAMP"]},
            {"id": "DISPENSE", "outputs": ["YV1", "YV2"], "active_timers": ["T_DISPENSE"]},
            {"id": "HOLD", "outputs": ["YV1"], "active_timers": ["T_HOLD"]},
            {"id": "ALARM_LATCH", "outputs": ["HA1"]},
        ],
        "initial_state": "IDLE",
        "transitions": [
            {"id": "estop_to_alarm", "from": "*", "to": "ALARM_LATCH", "priority": 0,
             "guard": {"all_false": ["STOP_OK"]}},
            {"id": "part_drop_to_alarm", "from": ["CLAMP", "DISPENSE", "HOLD"], "to": "ALARM_LATCH", "priority": 1,
             "guard": {"all_true": ["STOP_OK"], "all_false": ["PART_IN"]}},
            {"id": "reset_alarm", "from": "ALARM_LATCH", "to": "IDLE", "priority": 5,
             "guard": {"all_true": ["STOP_OK"], "prev_all_true": ["STOP_OK"], "rising": ["RESET"]}},
            {"id": "start_clamp", "from": "IDLE", "to": "CLAMP", "priority": 10,
             "guard": {"all_true": ["STOP_OK", "PART_IN"], "prev_all_true": ["STOP_OK"], "rising": ["START"]}},
            {"id": "clamp_to_dispense", "from": "CLAMP", "to": "DISPENSE", "priority": 10,
             "guard": {"all_true": ["STOP_OK", "PART_IN"], "timers_done": ["T_CLAMP"]}},
            {"id": "dispense_to_hold", "from": "DISPENSE", "to": "HOLD", "priority": 10,
             "guard": {"all_true": ["STOP_OK", "PART_IN"], "timers_done": ["T_DISPENSE"]}},
            {"id": "hold_to_idle", "from": "HOLD", "to": "IDLE", "priority": 10,
             "guard": {"all_true": ["STOP_OK", "PART_IN"], "timers_done": ["T_HOLD"]}},
        ],
    }


def test_test2_dc24_dispensing_precheck_verifier_wiring_and_twin_isolation(tmp_path):
    # 1. 误用 all_outputs_off 冲突独立报警支路 HA1 -> 必须被预检拦截
    bad_all_off = _test2_pack(bad_all_off=True)
    errs_a = validate_property_pack_structure(bad_all_off, require_frozen=False)
    assert any("HA1" in e and "all_outputs_off" in e for e in errs_a), errs_a
    assert any("P_RESP_ESTOP_ALARM" in e and "冲突" in e for e in errs_a), errs_a

    # 2. 漏写保压 reset_on -> 必须被预检拦截
    bad_hold = _test2_pack(omit_hold_reset_on=True)
    errs_b = validate_property_pack_structure(bad_hold, require_frozen=False)
    assert any("T_HOLD_1000" in e and "reset_on" in e for e in errs_b), errs_b

    # 2b. 环境假设误将常闭健康信号 STOP_OK 放入 at_most_one([STOP_OK, START, RESET]) -> 必须被预检拦截
    bad_env = _test2_pack()
    bad_env["environment_assumptions"] = [
        {
            "id": "ENV-BTN-MUTEX",
            "description": "错误将 STOP_OK 混入按钮互斥",
            "expr": {"at_most_one": [{"input": "STOP_OK"}, {"input": "START"}, {"input": "RESET"}]},
        }
    ]
    errs_c = validate_property_pack_structure(bad_env, require_frozen=False)
    assert any("STOP_OK" in e and "常闭/健康信号" in e for e in errs_c), errs_c
    assert any("P_RESP_START_DISPENSE" in e and "environment_assumptions" in e for e in errs_c), errs_c

    # 2c. response.when 误用 prev_output（节点上 prev_outputs 恒为空）-> 必须被预检拦截
    bad_when = _test2_pack()
    for p in bad_when["properties"]:
        if p["id"] == "P_RESP_PART_DROP_ALARM":
            p["when"] = {"prev_output": "YV1"}
    errs_d = validate_property_pack_structure(bad_when, require_frozen=False)
    assert any("P_RESP_PART_DROP_ALARM" in e and "prev_output" in e for e in errs_d), errs_d

    # 3. 正确草案冻结 -> 五维全绿 + 原理图硬切隔离 + 数字孪生急停时 YV1/YV2 失电而 HA1 保持得电
    task_dir = tmp_path / "test2_dispensing"
    (task_dir / "materials").mkdir(parents=True)
    (task_dir / "task.md").write_text(f"# 精密点胶工位\n\n{TEST2_SUPPLY}\n", encoding="utf8")

    good_draft = _test2_pack()
    assert validate_property_pack_structure(good_draft, require_frozen=False) == []
    sealed = freeze_property_pack(good_draft, task_dir)["pack"]
    spec = _test2_spec()
    report = verify_spec(spec, sealed)
    assert report["passed"], report

    out_dir = task_dir / "output" / "v1"
    out_dir.mkdir(parents=True)
    export_control_deliverables(out_dir, spec, sealed, report, [], note="测试题二24VDC全链路闭环", task_root=task_dir)
    assert inspect_control_deliverables(out_dir) == []

    eng = json.loads((out_dir / "engineering_model.json").read_text(encoding="utf8"))
    part_ids = {p["id"] for p in eng["parts"]}
    assert "S0/cut_Y0" in part_ids and "S0/cut_Y1" in part_ids
    assert "S0/cut_Y2" not in part_ids

    # 数字孪生仿真：启动 -> 压紧1s -> 点胶中按急停(STOP_OK=0) -> YV1/YV2 失电、HA1 仍保持物理得电！
    norm = normalize_spec(spec)
    st0 = init_twin(norm)
    st1 = step_twin(norm, st0, {"STOP_OK", "PART_IN"})
    st2 = step_twin(norm, st1, {"STOP_OK", "PART_IN", "START"})
    assert st2.state_id == "CLAMP"
    st3 = advance_to_next_timer(norm, st2, {"STOP_OK", "PART_IN"})
    assert st3.state_id == "DISPENSE"
    st4 = step_twin(norm, st3, {"PART_IN"})  # STOP_OK=0 急停按下
    assert st4.state_id == "ALARM_LATCH"
    cond = solve_circuit_conductance(eng, {"PART_IN"}, norm["states"][st4.state_id]["outputs"])
    assert "HA1" in cond["energized_loads"]
    assert "YV1" not in cond["energized_loads"] and "YV2" not in cond["energized_loads"]


# ---------------------------------------------------------------------------
# 4. 任务级独立「深度思考」开关、reasoning_content 兼容与失败诊断/人工解锁 UI
# ---------------------------------------------------------------------------


def test_deepseek_thinking_flag_and_reasoning_content_serialization(monkeypatch):
    monkeypatch.delenv("LLM_EXTRA_BODY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    fast = DeepSeek(key="dummy-key", thinking=False)
    deep = DeepSeek(key="dummy-key", thinking=True)
    assert fast.extra_body["thinking"] == {"type": "disabled"}
    assert deep.extra_body["thinking"] == {"type": "enabled"}
    assert fast.request_timeout == 90.0 and deep.request_timeout == 90.0

    class FakeMsg:
        def __init__(self):
            self.reasoning_content = "先推导安全不变式与死区"

        def model_dump(self, exclude_none=True):
            return {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]}

    dumped = _normalize_assistant_msg(FakeMsg())
    assert dumped["reasoning_content"] == "先推导安全不变式与死区"


def test_per_task_independent_thinking_toggle_and_failure_diagnostics_unfreeze_ui(tmp_path, monkeypatch):
    import tools.design

    monkeypatch.setattr(tools.design, "ROOT", tmp_path)
    (tmp_path / "examples").mkdir()

    # 准备两个独立个人任务：任务 A（含一个五维验证失败版本与已冻结包）、任务 B（普通任务）
    task_a = tmp_path / "tasks" / "proj-alpha"
    task_b = tmp_path / "tasks" / "proj-beta"
    for td, title in ((task_a, "任务A"), (task_b, "任务B")):
        (td / "materials").mkdir(parents=True)
        (td / "task.md").write_text(f"# {title}\n\n测试需求。", encoding="utf8")

    # 为任务 A 写入一个已冻结性质包及一个五维未通过的版本
    pack_a = copy.deepcopy(_test2_pack())
    (task_a / "task.md").write_text(f"# 任务A\n\n{TEST2_SUPPLY}\n", encoding="utf8")
    freeze_property_pack(pack_a, task_a)

    ver_a = task_a / "output" / "20261202-100000-fail"
    ver_a.mkdir(parents=True)
    meta_a = {
        "status": "needs_input",
        "thinking": False,
        "message": "声明式控制规格连续七轮未通过独立五维验证：timing_min_delay_violated",
        "verification": {
            "verified": [{"id": "P_INIT", "kind": "initial", "passed": True, "reason_code": "ok", "message": "ok"}],
            "failed": [
                {
                    "id": "T_HOLD_1000",
                    "kind": "timing",
                    "passed": False,
                    "reason_code": "timing_min_delay_violated",
                    "message": "保压最小间隔不足",
                }
            ],
            "rounds_used": 7,
            "warnings": ["timing_min_delay_violated"],
        },
    }
    (ver_a / "run_meta.json").write_text(json.dumps(meta_a, ensure_ascii=False), encoding="utf8")
    (ver_a / "trace.jsonl").write_text(
        json.dumps(
            {
                "tool": "verify_control_spec",
                "result": {
                    "failed_properties": [
                        {
                            "id": "T_HOLD_1000",
                            "kind": "timing",
                            "reason_code": "timing_min_delay_violated",
                            "message": "保压最小间隔不足",
                            "repair_hint": "检查定时器与 reset_on",
                            "property_spec": {"min_ms": 1000},
                            "counterexample": [{"step": 0, "from_state": "DISPENSE", "to_state": "IDLE", "inputs": [], "outputs": []}],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf8",
    )

    recorded_calls = []

    def fake_run_agent(tdir, **kwargs):
        recorded_calls.append((Path(tdir).name, kwargs.get("thinking")))
        out = Path(tdir) / "output" / f"20261202-11000{len(recorded_calls)}-stub"
        out.mkdir(parents=True)
        m = {"status": "needs_input", "thinking": bool(kwargs.get("thinking")), "message": "模拟执行完成"}
        (out / "run_meta.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf8")
        (out / "trace.jsonl").write_text("{}\n", encoding="utf8")
        return out, m

    monkeypatch.setattr("agent.loop.run_agent", fake_run_agent)

    rel_a = str(task_a.relative_to(tmp_path))
    rel_b = str(task_b.relative_to(tmp_path))

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not at.exception
    # 新建任务页右侧存在独立深度思考开关（默认关闭）
    assert at.toggle(key="think_mode::__new__").value is False

    # 打开任务 A -> 开启任务 A 的深度思考，确认仅持久化在任务 A，不影响任务 B 与新建任务
    at.selectbox(key="task").set_value(rel_a).run()
    assert not at.exception
    assert any("五维形式化验证未通过诊断" in s.value for s in at.subheader)
    assert at.button(key=f"diag_deep_retry_{ver_a.name}")
    assert at.button(key=f"diag_unfreeze_redraft_{ver_a.name}")

    at.toggle(key=f"think_mode::{rel_a}").set_value(True).run()
    assert not at.exception
    assert json.loads((task_a / ".task_prefs.json").read_text(encoding="utf8")) == {"thinking": True}
    assert not (task_b / ".task_prefs.json").exists()

    # 切到任务 B -> 开关必须独立保持为 False，且执行时传入 thinking=False
    at.selectbox(key="task").set_value(rel_b).run()
    assert not at.exception
    assert at.toggle(key=f"think_mode::{rel_b}").value is False
    at.chat_input[0].set_value("继续任务B").run()
    assert not at.exception
    assert recorded_calls[-1] == ("proj-beta", False)

    # 切回任务 A -> 开关保持 True；点击「人工解锁性质包并让 AI 重新起草」应归档原冻结包并传入 thinking=True
    at.selectbox(key="task").set_value(rel_a).run()
    assert not at.exception
    assert at.toggle(key=f"think_mode::{rel_a}").value is True
    at.button(key=f"diag_unfreeze_redraft_{ver_a.name}").click().run()
    assert not at.exception
    assert not (task_a / "materials" / "frozen_pack.json").exists()
    assert list((task_a / ".pack_history").glob("unfrozen_pack_*.json"))
    assert recorded_calls[-1] == ("proj-alpha", True)
