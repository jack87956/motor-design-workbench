"""Stage 4 半自动性质包起草、语义/非空真核查与人工 SHA-256 冻结封印门禁。"""
from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path

from .braking_calc import braking_pack_errors
from .control_hardware import check_hardware_evidence, hardware_errors, hardware_properties
from .control_spec import COUNTER_PREDICATES, canonical_hash, counter_reference, eval_expr
from .motor_sizing import check_motor_evidence, motor_pack_errors


_VALID_CRIT = {"safety", "timing", "functional"}
_VALID_KIND = {"safety", "initial", "reachability", "response", "timing"}
_INPUT_OPS = {"input", "prev_input", "rising_input", "falling_input"}
_OUTPUT_OPS = {"output", "prev_output", "rising_output", "falling_output"}
_TIMER_OPS = {"timer_done", "timer_running", "timer_idle"}
_STOP_NAMES = {"SB0", "STOP", "E_STOP", "ESTOP", "EMERGENCY_STOP"}


def _contains_invalid_when_op(expr):
    """检查 response.when 中是否误用了节点上不可用或恒假的谓词（当拍输入、prev/rising/falling_output）。"""
    return _find_op(
        expr,
        {"input", "rising_input", "falling_input", "prev_output", "rising_output", "falling_output"},
    )


def _collect_positive_inputs(expr, negated=False):
    if isinstance(expr, bool) or not isinstance(expr, dict) or len(expr) != 1:
        return set()
    op, val = next(iter(expr.items()))
    if op == "input" and not negated:
        return {val}
    if op == "not":
        return _collect_positive_inputs(val, not negated)
    if op in ("and", "or") and isinstance(val, list):
        out = set()
        for item in val:
            out |= _collect_positive_inputs(item, negated)
        return out
    return set()


def _mentions_output_on(expr, negated=False):
    if isinstance(expr, bool) or not isinstance(expr, dict) or len(expr) != 1:
        return False
    op, val = next(iter(expr.items()))
    if op == "output" and not negated:
        return True
    if op == "not":
        return _mentions_output_on(val, not negated)
    if op in ("and", "or") and isinstance(val, list):
        return any(_mentions_output_on(item, negated) for item in val)
    return False


def _find_op(expr, ops):
    """递归查找表达式中是否出现指定操作符集合，返回首个命中的操作符。"""
    if isinstance(expr, bool) or not isinstance(expr, dict) or len(expr) != 1:
        return None
    op, val = next(iter(expr.items()))
    if op in ops:
        return op
    if op == "not":
        return _find_op(val, ops)
    if op in ("and", "or", "at_most_one", "not_both", "implies") and isinstance(val, list):
        for item in val:
            found = _find_op(item, ops)
            if found:
                return found
    return None


def _contains_post_state_op(expr):
    return _find_op(expr, {"output", "all_outputs_off", "state_is"})


def _contains_rising_input(expr):
    return _find_op(expr, {"rising_input"}) is not None


def _collect_prev_positive_inputs(expr, negated=False):
    if isinstance(expr, bool) or not isinstance(expr, dict) or len(expr) != 1:
        return set()
    op, val = next(iter(expr.items()))
    if op == "prev_input" and not negated:
        return {val}
    if op == "not":
        return _collect_prev_positive_inputs(val, not negated)
    if op == "and" and isinstance(val, list):
        out = set()
        for item in val:
            out |= _collect_prev_positive_inputs(item, negated)
        return out
    return set()


def _check_expr_symbols(expr, declared_inputs, declared_outputs, path, errors):
    if isinstance(expr, bool):
        return
    if not isinstance(expr, dict) or len(expr) != 1:
        errors.append(f"{path}: 谓词必须为单键对象或布尔值")
        return
    op, val = next(iter(expr.items()))
    if op in _INPUT_OPS:
        if val not in declared_inputs:
            errors.append(f"{path}: 引用了未在 required_inputs 声明的输入信号 '{val}'")
    elif op in _OUTPUT_OPS:
        if val not in declared_outputs:
            errors.append(f"{path}: 引用了未在 required_outputs 声明的输出信号 '{val}'")
    elif op in _TIMER_OPS:
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{path}: 定时器标识无效")
    elif op in COUNTER_PREDICATES:
        try:
            counter_reference(op, val)
        except ValueError as exc:
            errors.append(f"{path}: {exc}")
    elif op == "not":
        _check_expr_symbols(val, declared_inputs, declared_outputs, f"{path}.not", errors)
    elif op in ("and", "or", "at_most_one", "not_both"):
        if not isinstance(val, list):
            errors.append(f"{path}.{op}: 参数必须为列表")
            return
        for idx, item in enumerate(val):
            if isinstance(item, str):
                if item not in declared_outputs:
                    errors.append(f"{path}.{op}[{idx}]: 引用了未在 required_outputs 声明的信号 '{item}'")
            else:
                _check_expr_symbols(item, declared_inputs, declared_outputs, f"{path}.{op}[{idx}]", errors)
    elif op == "implies":
        if not isinstance(val, list) or len(val) != 2:
            errors.append(f"{path}.implies: 必须为二元列表 [前件, 后件]")
            return
        _check_expr_symbols(val[0], declared_inputs, declared_outputs, f"{path}.implies[0]", errors)
        _check_expr_symbols(val[1], declared_inputs, declared_outputs, f"{path}.implies[1]", errors)
    elif op in ("const", "state_is", "all_outputs_off"):
        pass
    else:
        errors.append(f"{path}: 不支持的谓词操作符 '{op}'")


def _dry_run_expr(expr, inputs=(), prev_inputs=(), outputs=(), prev_outputs=()):
    return eval_expr(
        expr,
        state="__DRY__",
        outputs=frozenset(outputs),
        inputs=frozenset(inputs),
        prev_inputs=frozenset(prev_inputs),
        prev_outputs=frozenset(prev_outputs),
        timers={},
    )


def _sample_subsets(items, max_count=64):
    seq = list(items)
    if (1 << len(seq)) <= max_count:
        out = []
        for bits in itertools.product((False, True), repeat=len(seq)):
            out.append(tuple(name for name, b in zip(seq, bits) if b))
        return out
    seen = {(), tuple(seq)}
    out = [(), tuple(seq)]
    for x in seq:
        for s in ((x,), tuple(y for y in seq if y != x)):
            if s not in seen:
                seen.add(s)
                out.append(s)
    for r in (2, 3):
        for comb in itertools.combinations(seq, r):
            if len(out) >= max_count:
                return out
            if comb not in seen:
                seen.add(comb)
                out.append(comb)
    return out


def _extract_mutex_output_pairs(props):
    pairs = set()
    for prop in props:
        if not isinstance(prop, dict) or prop.get("kind") != "safety":
            continue
        expr = prop.get("expr")
        if not isinstance(expr, dict) or len(expr) != 1:
            continue
        op, val = next(iter(expr.items()))
        if op in ("not_both", "at_most_one") and isinstance(val, list):
            outs = [
                item["output"]
                for item in val
                if isinstance(item, dict) and list(item.keys()) == ["output"] and isinstance(item["output"], str)
            ]
            for i in range(len(outs)):
                for j in range(i + 1, len(outs)):
                    pairs.add(tuple(sorted((outs[i], outs[j]))))
    return sorted(pairs)


def _extract_single_target_output(expr):
    if isinstance(expr, dict) and list(expr.keys()) == ["output"] and isinstance(expr["output"], str):
        return expr["output"]
    return None


def _collect_trigger_buttons(expr, health_set):
    found = set()
    if not isinstance(expr, dict) or len(expr) != 1:
        return found
    op, val = next(iter(expr.items()))
    if op in ("input", "rising_input") and isinstance(val, str) and val not in health_set:
        found.add(val)
    elif op == "and" and isinstance(val, list):
        for item in val:
            found |= _collect_trigger_buttons(item, health_set)
    return found


def _collect_state_refs_local(expr, out):
    if isinstance(expr, dict):
        if "state_is" in expr and isinstance(expr["state_is"], str):
            out.add(expr["state_is"])
        for val in expr.values():
            _collect_state_refs_local(val, out)
    elif isinstance(expr, list):
        for item in expr:
            _collect_state_refs_local(item, out)


def _collect_counter_refs_local(expr, out):
    if isinstance(expr, dict):
        for k, val in expr.items():
            if k in COUNTER_PREDICATES:
                try:
                    out.add(counter_reference(k, val))
                except ValueError:
                    pass
            else:
                _collect_counter_refs_local(val, out)
    elif isinstance(expr, list):
        for item in expr:
            _collect_counter_refs_local(item, out)


def _collect_falling_outputs(expr):
    found = set()
    if isinstance(expr, dict):
        if "falling_output" in expr and isinstance(expr["falling_output"], str):
            found.add(expr["falling_output"])
        for val in expr.values():
            found |= _collect_falling_outputs(val)
    elif isinstance(expr, list):
        for item in expr:
            found |= _collect_falling_outputs(item)
    return found


def _collect_input_constraints(expr, op_name="input", negated=False):
    """提取纯合取中显式要求的输入真假集合 (must_true, must_false)。"""
    if not isinstance(expr, dict) or len(expr) != 1:
        return set(), set()
    op, val = next(iter(expr.items()))
    if op == op_name and isinstance(val, str):
        return (set(), {val}) if negated else ({val}, set())
    if op == "rising_input" and op_name == "input" and isinstance(val, str) and not negated:
        return {val}, set()
    if op == "falling_input" and op_name == "input" and isinstance(val, str) and not negated:
        return set(), {val}
    if op == "not":
        return _collect_input_constraints(val, op_name=op_name, negated=not negated)
    if op == "and" and not negated and isinstance(val, list):
        t_all, f_all = set(), set()
        for item in val:
            t_sub, f_sub = _collect_input_constraints(item, op_name=op_name, negated=False)
            t_all |= t_sub
            f_all |= f_sub
        return t_all, f_all
    return set(), set()


def _is_pure_current_io_expr(expr):
    """判断谓词是否仅依赖当前输入与当前输出（不含时序边沿、上一拍、状态名、定时器或计数器）。"""
    forbidden = {
        "prev_input", "rising_input", "falling_input",
        "prev_output", "rising_output", "falling_output",
        "state_is", "timer_done", "timer_running", "timer_idle",
    } | COUNTER_PREDICATES
    return _find_op(expr, forbidden) is None


def analyze_pack_draft_risks(pack):
    """生成供人工审核参考的语义风险提示清单（不替代人工冻结）。"""
    risks = []
    props = pack.get("properties") or []
    decl_in = set(pack.get("required_inputs") or [])
    overload_sigs = sorted(x for x in decl_in if x.upper().startswith(("FR", "OL")))
    mutex_pairs = _extract_mutex_output_pairs(props)
    min_delays = [
        p for p in props if isinstance(p, dict) and p.get("kind") == "timing" and p.get("subtype") == "min_delay_between"
    ]
    for a, b in mutex_pairs:
        for src, dst in ((a, b), (b, a)):
            has_full_edge = any(
                isinstance(p.get("from_event"), dict)
                and p["from_event"].get("falling_output") == src
                and isinstance(p.get("to_event"), dict)
                and p["to_event"].get("rising_output") == dst
                for p in min_delays
            )
            if not has_full_edge:
                risks.append(
                    f"互斥输出 {src} → {dst} 未检出基于 falling_output({src}) → rising_output({dst}) 的全路径 min_delay_between 死区约束，请人工核查非停机键路径是否存在无死区换相风险。"
                )

    state_refs = set()
    _collect_state_refs_local(props, state_refs)
    non_idle = sorted(s for s in state_refs if s != "IDLE")
    if non_idle:
        risks.append(f"草案通过 state_is 固定了非 IDLE 状态名 {non_idle}，人工冻结前请确认状态命名合理且与预期一致。")

    counter_refs = set()
    _collect_counter_refs_local(props, counter_refs)
    if counter_refs:
        risks.append(f"草案引用了有界计数器 {sorted(counter_refs)}，冻结后候选规格须沿用相同计数器 ID 且仅在明确复位转移中清零。")

    if overload_sigs:
        for prop in props:
            if (
                isinstance(prop, dict)
                and prop.get("kind") == "response"
                and int(prop.get("max_steps", 1)) > 1
                and prop.get("hold_assumptions") is not None
                and _mentions_output_on(prop.get("must_reach"))
            ):
                hold_pos = _collect_positive_inputs(prop["hold_assumptions"])
                missing_ov = [s for s in overload_sigs if s not in hold_pos]
                if missing_ov:
                    risks.append(
                        f"响应性质 {prop.get('id')}（max_steps > 1）的 hold_assumptions 未显式保持过载信号 {missing_ov}，若运行中允许过载全停可能导致验证反例，请人工复核。"
                    )
    return risks


def _collect_mutex_positive_inputs(expr):
    """提取 at_most_one / not_both 中以正向 {"input": X} 参与互斥的输入集合（仅当互斥组 >= 2 项）。"""
    found = []
    if not isinstance(expr, dict) or len(expr) != 1:
        return found
    op, val = next(iter(expr.items()))
    if op in ("at_most_one", "not_both") and isinstance(val, list) and len(val) >= 2:
        pos = [
            item["input"]
            for item in val
            if isinstance(item, dict) and list(item.keys()) == ["input"] and isinstance(item["input"], str)
        ]
        if len(pos) >= 2:
            found.append(pos)
    elif op == "and" and isinstance(val, list):
        for sub in val:
            found.extend(_collect_mutex_positive_inputs(sub))
    return found


def _check_semantic_consistency(pack, decl_in, decl_out, legacy_health, errors):
    props = [p for p in (pack.get("properties") or []) if isinstance(p, dict)]
    envs = [e for e in (pack.get("environment_assumptions") or []) if isinstance(e, dict) and "expr" in e]
    braking = pack.get("braking")

    # 1. 双接触器双向不串电阻反接制动中，KMF/KMR 同时承担正常连续运行与反接制动：
    #    max_timeout_to 禁止直接以 output/rising_output 作 from_event，否则会误杀正常连续运行。
    if (
        isinstance(braking, dict)
        and braking.get("mode") == "bidirectional"
        and braking.get("resistor") is False
        and len(decl_out) == 2
    ):
        for prop in props:
            if prop.get("kind") == "timing" and prop.get("subtype") == "max_timeout_to":
                fe = prop.get("from_event")
                if _find_op(fe, {"output", "rising_output"}) and not _find_op(fe, {"state_is"}):
                    errors.append(
                        f"properties[{prop.get('id')}].from_event: 双接触器双向不串电阻反接制动中 {sorted(decl_out)} "
                        "同时用于正常连续运行与反接制动，max_timeout_to 禁止直接以 output/rising_output 作为触发源"
                        "（否则会误将正常连续运行超时强制停机），请改用制动状态 state_is（如 FWD_BRAKE/REV_BRAKE）"
                    )

    # 2. 检查同一前置条件 when 下，互斥目标输出的响应性质是否因 environment_assumptions 未排除双键同按而不可满足
    mutex_pairs = set(_extract_mutex_output_pairs(props))
    health_set = set(legacy_health) | {x for x in decl_in if x.upper().startswith(("FR", "OL"))}
    if mutex_pairs:
        resp_items = []
        for prop in props:
            if prop.get("kind") != "response":
                continue
            target_out = _extract_single_target_output(prop.get("must_reach"))
            if not target_out or int(prop.get("max_steps", 1)) != 1:
                continue
            btns = _collect_trigger_buttons(prop.get("trigger"), health_set)
            if len(btns) == 1:
                resp_items.append((prop, target_out, next(iter(btns))))

        for i in range(len(resp_items)):
            p1, out1, b1 = resp_items[i]
            for j in range(i + 1, len(resp_items)):
                p2, out2, b2 = resp_items[j]
                if b1 == b2 or tuple(sorted((out1, out2))) not in mutex_pairs:
                    continue
                if p1.get("when") != p2.get("when"):
                    continue
                both_in = tuple(sorted(health_set | {b1, b2}))
                prev_in = tuple(sorted(health_set))
                try:
                    env_allows = all(_dry_run_expr(e["expr"], both_in, prev_in, (), ()) for e in envs)
                    t1_fires = _dry_run_expr(p1["trigger"], both_in, prev_in, (), ())
                    t2_fires = _dry_run_expr(p2["trigger"], both_in, prev_in, (), ())
                except Exception:
                    continue
                if env_allows and t1_fires and t2_fires:
                    errors.append(
                        f"properties[{p1.get('id')}] 与 properties[{p2.get('id')}] 存在可满足性冲突："
                        f"二者在同一前置条件 when 下分别由 {b1}/{b2} 触发互斥输出 {out1}/{out2}，"
                        f"但 environment_assumptions 允许 {b1} 与 {b2} 同拍为真且 trigger 未互相排除"
                        "（请改用 at_most_one 约束按键互斥或在 trigger 中排除对向按键）"
                    )

    # 3. 24 V DC 局部硬切防呆：若存在 cutoff_inputs=[] 的独立负载（如声光报警器/独立指示灯），
    #    严禁在 safety 性质中对受切停止信号使用 all_outputs_off 误杀独立负载
    hardware = pack.get("hardware")
    if isinstance(hardware, dict) and isinstance(hardware.get("outputs"), list):
        indep_outs = [
            row["signal"]
            for row in hardware["outputs"]
            if isinstance(row, dict) and not row.get("cutoff_inputs") and isinstance(row.get("signal"), str)
        ]
        cutoff_sigs = sorted({
            sig
            for row in hardware["outputs"]
            if isinstance(row, dict)
            for sig in (row.get("cutoff_inputs") or [])
            if isinstance(sig, str)
        })
        if indep_outs and cutoff_sigs:
            for prop in props:
                if prop.get("kind") != "safety" or "expr" not in prop:
                    continue
                if not _find_op(prop["expr"], {"all_outputs_off"}):
                    continue
                if not _is_pure_current_io_expr(prop["expr"]):
                    continue
                blocked = []
                for ci in cutoff_sigs:
                    ins = tuple(sorted(decl_in - {ci}))
                    for indep in indep_outs:
                        try:
                            if not _dry_run_expr(prop["expr"], ins, tuple(sorted(decl_in)), (indep,), (indep,)):
                                blocked.append((ci, indep))
                        except Exception:
                            continue
                if blocked:
                    ci0, ind0 = blocked[0]
                    errors.append(
                        f"properties[{prop.get('id')}]: 硬件配置中独立负载 {ind0}（cutoff_inputs=[]）不受 {ci0} 硬件切断，"
                        '严禁在 safety 性质中使用 {"all_outputs_off": true} 做全局断电断言（initial 初始态除外），'
                        '请改用 {"not": {"output": "<受切信号>"}}（多路用 and 组合）逐一指定被切断的常规输出以豁免独立支路'
                    )

    # 4. 顺序停机/排空/保压延时防呆：falling_output(A) -> falling_output(B) 若遇急停/故障必须同拍全断，
    #    必须通过 reset_on 豁免急停/故障中止边，否则验证器必然报 0 ms timing_min_delay_violated
    all_safety = [p for p in props if p.get("kind") == "safety" and "expr" in p]
    if isinstance(hardware, dict):
        all_safety = all_safety + hardware_properties(hardware)
    pure_safety = [p for p in all_safety if _is_pure_current_io_expr(p["expr"])]

    if pure_safety and decl_in and len(decl_out) >= 2:
        for prop in props:
            if prop.get("kind") != "timing" or prop.get("subtype") != "min_delay_between":
                continue
            from_falls = _collect_falling_outputs(prop.get("from_event"))
            to_falls = _collect_falling_outputs(prop.get("to_event"))
            if not from_falls or not to_falls or (from_falls & to_falls):
                continue
            pair_a = sorted(from_falls)[0]
            pair_b = sorted(to_falls)[0]
            reset_expr = prop.get("reset_on")
            reset_is_input_abort = (
                reset_expr is not None
                and _find_op(reset_expr, {"state_is", "output", "all_outputs_off", "rising_output", "falling_output", "prev_output"}) is None
            )
            prev_in_all = tuple(sorted(decl_in))
            unexempt_faults = []
            for f_sig in sorted(decl_in):
                fault_ins = tuple(sorted(decl_in - {f_sig}))
                try:
                    # 判定 f_sig=0 是否由 safety 强制同时切断 pair_a 与 pair_b
                    forbids_a = any(not _dry_run_expr(sp["expr"], fault_ins, prev_in_all, (pair_a,), (pair_a, pair_b)) for sp in pure_safety)
                    forbids_b = any(not _dry_run_expr(sp["expr"], fault_ins, prev_in_all, (pair_b,), (pair_a, pair_b)) for sp in pure_safety)
                    if not (forbids_a and forbids_b):
                        continue
                    same_scan_hit = (
                        _dry_run_expr(prop["from_event"], fault_ins, prev_in_all, (), (pair_a, pair_b))
                        and _dry_run_expr(prop["to_event"], fault_ins, prev_in_all, (), (pair_a, pair_b))
                    )
                    wait_abort_hit = _dry_run_expr(prop["to_event"], fault_ins, prev_in_all, (), (pair_b,))
                    if not (same_scan_hit or wait_abort_hit):
                        continue
                    exempt_same = (
                        reset_is_input_abort
                        and _dry_run_expr(reset_expr, fault_ins, prev_in_all, (), (pair_a, pair_b))
                    )
                    exempt_wait = (
                        reset_is_input_abort
                        and _dry_run_expr(reset_expr, fault_ins, prev_in_all, (), (pair_b,))
                    )
                    if (same_scan_hit and not exempt_same) or (wait_abort_hit and not exempt_wait):
                        unexempt_faults.append(f_sig)
                except Exception:
                    continue
            if unexempt_faults:
                errors.append(
                    f"properties[{prop.get('id')}]: 顺序停机/排空/保压延时 falling_output({pair_a}) → falling_output({pair_b}) "
                    f"未对急停/故障信号 {unexempt_faults}=0 设置纯输入 reset_on 豁免，急停或故障同拍全断必然触发 0 ms 违规（timing_min_delay_violated），"
                    f"请在 reset_on 中使用纯输入断开条件（勿写 all_outputs_off）豁免 {unexempt_faults}"
                )

    # 5. 单拍 response 与纯当前输入输出 safety 的直接可满足性冲突检测
    if pure_safety and len(decl_out) <= 6:
        all_out_subsets = _sample_subsets(sorted(decl_out), max_count=64)
        for prop in props:
            if prop.get("kind") != "response" or int(prop.get("max_steps", 1)) != 1:
                continue
            trig = prop.get("trigger")
            must = prop.get("must_reach")
            when = prop.get("when")
            if trig is None or must is None or when is None:
                continue
            if not _is_pure_current_io_expr(must):
                continue
            if _find_op(trig, COUNTER_PREDICATES | _TIMER_OPS | {"state_is"}):
                continue
            req_t, req_f = _collect_input_constraints(trig, op_name="input")
            prev_t, prev_f = _collect_input_constraints(when, op_name="prev_input")
            if req_t & req_f:
                continue
            # 构造几个贴合 trigger 的输入样本：仅满足 req_t（其余未约束输入置 0）、以及除 req_f 外全置 1
            rising_sigs = set()
            if _find_op(trig, {"rising_input"}):
                def _grab_rising(e):
                    if isinstance(e, dict):
                        if "rising_input" in e and isinstance(e["rising_input"], str):
                            rising_sigs.add(e["rising_input"])
                        for v in e.values():
                            _grab_rising(v)
                    elif isinstance(e, list):
                        for v in e:
                            _grab_rising(v)
                _grab_rising(trig)
            prev_base = sorted((prev_t | (decl_in - prev_f - rising_sigs)) - prev_f - rising_sigs)
            cand_inputs = [
                tuple(sorted(req_t)),
                tuple(sorted(decl_in - req_f)),
            ]
            # 对每个未在 trigger 中约束的过载/健康输入额外测试单个断开场景
            for sig in sorted(decl_in - req_t - req_f):
                cand_inputs.append(tuple(sorted((decl_in - req_f) - {sig})))
            seen_in = set()
            for ins in cand_inputs:
                if ins in seen_in:
                    continue
                seen_in.add(ins)
                try:
                    if not all(_dry_run_expr(e["expr"], ins, prev_base, (), ()) for e in envs if _is_pure_current_io_expr(e["expr"])):
                        continue
                    if not _dry_run_expr(trig, ins, prev_base, (), ()):
                        continue
                    # 检验是否存在任一输出组合同时满足 must_reach 与所有纯当前 I/O 安全不变量
                    any_valid_out = False
                    blocking_safe = None
                    for outs in all_out_subsets:
                        if not _dry_run_expr(must, ins, prev_base, outs, ()):
                            continue
                        failed_s = next(
                            (sp["id"] for sp in pure_safety if not _dry_run_expr(sp["expr"], ins, prev_base, outs, ())),
                            None,
                        )
                        if failed_s is None:
                            any_valid_out = True
                            break
                        blocking_safe = failed_s
                    if not any_valid_out and blocking_safe is not None:
                        off_sigs = sorted(decl_in - set(ins))
                        errors.append(
                            f"properties[{prop.get('id')}] 与安全性质 properties[{blocking_safe}] 存在直接可满足性冲突："
                            f"当输入 {list(ins)} 为 1（断开 {off_sigs}）触发该响应时，没有任何输出组合能同时满足 must_reach 与安全不变量"
                            "（请检查 trigger 是否漏写健康/过载前提，或 safety 是否误用 all_outputs_off 冲突了独立负载）"
                        )
                        break
                except Exception:
                    continue

    # 6. 环境假设防呆：严禁将正常运行时恒为 1 的常闭/健康信号（如 STOP_OK/SB0/POWER/FR*）放入 at_most_one/not_both 互斥组
    nc_or_health = set(legacy_health)
    for sig in decl_in:
        up = sig.upper()
        if up in _STOP_NAMES or up == "POWER" or up.endswith("_OK") or up.startswith(("FR", "OL", "STOP_")):
            nc_or_health.add(sig)
    if isinstance(hardware, dict) and isinstance(hardware.get("inputs"), list):
        for row in hardware["inputs"]:
            if isinstance(row, dict) and row.get("contact") == "nc" and isinstance(row.get("signal"), str):
                nc_or_health.add(row["signal"])

    pure_envs = [e for e in envs if _is_pure_current_io_expr(e["expr"])]
    for env in pure_envs:
        for grp in _collect_mutex_positive_inputs(env["expr"]):
            bad_nc = [s for s in grp if s in nc_or_health]
            if bad_nc:
                errors.append(
                    f"env[{env['id']}]: 常闭/健康信号 {bad_nc} 在正常运行时恒为 1，严禁放入 at_most_one/not_both 互斥组 {grp} 中"
                    "（否则将禁止正常运行期间按下启动/复位按钮，导致 response_trigger_unmatched 与 timing_source_unreachable）；"
                    "互斥约束仅用于常开操作按钮（如 START 与 RESET）"
                )

    # 7. 检查 response.trigger 在 environment_assumptions 下是否至少存在一组可满足输入（防止环境假设封死触发条件）
    if pure_envs and decl_in:
        env_in_space = _sample_subsets(sorted(decl_in), max_count=64) if len(decl_in) <= 6 else None
        for prop in props:
            if prop.get("kind") != "response" or "trigger" not in prop:
                continue
            trig = prop["trigger"]
            if _find_op(trig, COUNTER_PREDICATES | _TIMER_OPS | {"state_is"}):
                continue
            req_t, req_f = _collect_input_constraints(trig, op_name="input")
            if req_t & req_f:
                continue
            rising_sigs = set()
            if _find_op(trig, {"rising_input"}):
                def _grab_r2(e):
                    if isinstance(e, dict):
                        if "rising_input" in e and isinstance(e["rising_input"], str):
                            rising_sigs.add(e["rising_input"])
                        for v in e.values():
                            _grab_r2(v)
                    elif isinstance(e, list):
                        for v in e:
                            _grab_r2(v)
                _grab_r2(trig)
            prev_base = tuple(sorted(decl_in - rising_sigs))
            candidates = list(env_in_space) if env_in_space is not None else [
                tuple(sorted(req_t)),
                tuple(sorted(decl_in - req_f)),
                tuple(sorted(req_t | (nc_or_health - req_f))),
            ]
            if tuple(sorted(req_t)) not in candidates:
                candidates.append(tuple(sorted(req_t)))
            sat_any = False
            for ins in candidates:
                try:
                    if all(_dry_run_expr(e["expr"], ins, prev_base, (), ()) for e in pure_envs) and _dry_run_expr(
                        trig, ins, prev_base, (), ()
                    ):
                        sat_any = True
                        break
                except Exception:
                    sat_any = True
                    break
            if not sat_any:
                errors.append(
                    f"properties[{prop.get('id')}].trigger 与 environment_assumptions 不可同时满足："
                    "当前环境假设排除了全部可触发该响应的输入组合，冻结后必然报 response_trigger_unmatched"
                    "（请检查 environment_assumptions 是否误将常闭/健康信号放入互斥组或过度限制输入）"
                )


def validate_property_pack_structure(pack, *, require_frozen=False):
    """对用户/模型起草的性质包执行结构、谓词语法干跑及反空真校验。"""
    errors = []
    if not isinstance(pack, dict):
        return ["性质包必须为 JSON 对象"]
    if pack.get("schema_version") != 1:
        errors.append("schema_version 必须为 1")
    for field in ("pack_id", "title"):
        if not isinstance(pack.get(field), str) or not pack[field].strip():
            errors.append(f"{field}: 必须为非空字符串")
    if require_frozen and pack.get("frozen") is not True:
        errors.append("性质包尚未经人工审核冻结 (frozen!=true)")

    req_in = pack.get("required_inputs")
    req_out = pack.get("required_outputs")
    if not isinstance(req_in, list) or not req_in or not all(isinstance(x, str) and x.strip() for x in req_in):
        errors.append("required_inputs: 必须为非空字符串数组")
        req_in = []
    elif "hardware" not in pack and not any(x.upper() in _STOP_NAMES or x.upper().startswith("SB0") for x in req_in):
        errors.append("required_inputs: 必须包含总急停或停止输入信号（如 SB0）")
    if not isinstance(req_out, list) or not req_out or not all(isinstance(x, str) and x.strip() for x in req_out):
        errors.append("required_outputs: 必须为非空字符串数组")
        req_out = []

    decl_in = set(req_in)
    decl_out = set(req_out)
    legacy_health = [signal for signal in ("POWER", "SB0") if signal in decl_in and "hardware" not in pack]
    errors.extend(hardware_errors(pack))
    errors.extend(motor_pack_errors(pack))
    errors.extend(braking_pack_errors(pack))

    for idx, env in enumerate(pack.get("environment_assumptions") or []):
        if not isinstance(env, dict) or not env.get("id") or "expr" not in env:
            errors.append(f"environment_assumptions[{idx}]: 缺少 id 或 expr")
            continue
        _check_expr_symbols(env["expr"], decl_in, decl_out, f"env[{env['id']}]", errors)
        if _find_op(env["expr"], COUNTER_PREDICATES):
            if env.get("state_dependent") is not True:
                errors.append(f"env[{env['id']}]: 使用计数器须显式设置 state_dependent=true")
            continue
        try:
            _dry_run_expr(env["expr"], req_in, req_in, req_out, req_out)
        except Exception as exc:
            errors.append(f"env[{env['id']}]: 表达式无法求值 ({exc})")
            continue
        # 反空真：环境假设必须真正排除某些输入组合，否则是无效重言式
        env_samples = _sample_subsets(req_in, max_count=32) if req_in else [()]
        try:
            always_true = all(
                _dry_run_expr(env["expr"], ins, prev, req_out if outs else (), ())
                for ins in env_samples
                for prev in ((), tuple(req_in))
                for outs in (False, True)
            )
        except Exception:
            always_true = False
        if always_true:
            errors.append(
                f"env[{env['id']}]: 环境假设恒为 True（无效重言式），请删除空假设（设 environment_assumptions=[]）或改写为真实输入约束"
            )

    props = pack.get("properties")
    if not isinstance(props, list) or not props:
        errors.append("properties: 必须为非空形式化性质数组")
        props = []

    prop_ids = set()
    kind_counts = {k: 0 for k in _VALID_KIND}
    out_samples = _sample_subsets(req_out, max_count=64) if req_out else [()]
    in_samples = _sample_subsets(req_in, max_count=32) if req_in else [()]

    for idx, prop in enumerate(props):
        if not isinstance(prop, dict):
            errors.append(f"properties[{idx}]: 必须为对象")
            continue
        pid = prop.get("id")
        kind = prop.get("kind")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"properties[{idx}]: 缺少有效 id")
            continue
        if pid in prop_ids:
            errors.append(f"properties[{pid}]: 性质 id 重复")
        if "hardware" in pack and pid.startswith("HW-CUTOFF-"):
            errors.append(f"properties[{pid}]: HW-CUTOFF- 保留给系统生成的硬件校验")
        prop_ids.add(pid)
        if kind not in _VALID_KIND:
            errors.append(f"properties[{pid}]: kind 必须属于 {sorted(_VALID_KIND)}")
            continue
        kind_counts[kind] += 1

        try:
            if kind in ("safety", "initial"):
                if "expr" not in prop:
                    errors.append(f"properties[{pid}]: {kind} 性质缺少 expr")
                    continue
                _check_expr_symbols(prop["expr"], decl_in, decl_out, pid, errors)
                if kind == "initial" and _find_op(prop["expr"], _INPUT_OPS | (_OUTPUT_OPS - {"output"}) | _TIMER_OPS):
                    errors.append(f"properties[{pid}]: initial 只检查上电初态和初始输出")
                # 计数器阈值来自待验候选规格，完整性质在可达图上验证。
                if _find_op(prop["expr"], COUNTER_PREDICATES):
                    continue
                # 反空真：不得是任意输入输出组合均恒为 True 的重言式
                can_falsify = False
                for outs in out_samples:
                    for ins in in_samples:
                        if not _dry_run_expr(prop["expr"], ins, (), outs, ()):
                            can_falsify = True
                            break
                        if not _dry_run_expr(prop["expr"], ins, req_in, outs, req_out):
                            can_falsify = True
                            break
                    if can_falsify:
                        break
                if not can_falsify and req_in and req_out:
                    errors.append(f"properties[{pid}]: {kind} 性质疑为空真重言式（在所有采样状态上均恒为 True）")

            elif kind == "reachability":
                if "target" not in prop:
                    errors.append(f"properties[{pid}]: reachability 性质缺少 target")
                    continue
                _check_expr_symbols(prop["target"], decl_in, decl_out, f"{pid}.target", errors)
                if (req_out and not _find_op(prop["target"], COUNTER_PREDICATES | _TIMER_OPS | {"state_is"})
                        and not any(_dry_run_expr(prop["target"], req_in, req_in, outs, ()) for outs in out_samples)):
                    errors.append(f"properties[{pid}]: reachability target 在所有采样输出组合下均不可满足（永假）")

            elif kind == "response":
                for req_k in ("when", "trigger", "must_reach"):
                    if req_k not in prop:
                        errors.append(f"properties[{pid}]: response 性质缺少 {req_k}")
                    else:
                        _check_expr_symbols(prop[req_k], decl_in, decl_out, f"{pid}.{req_k}", errors)
                        _dry_run_expr(prop[req_k], req_in, req_in, req_out, req_out)
                if "when" in prop:
                    bad_op = _contains_invalid_when_op(prop["when"])
                    if bad_op:
                        if bad_op in ("prev_output", "rising_output", "falling_output"):
                            errors.append(
                                f"properties[{pid}].when: 前置条件在转移前节点上求值，节点自身的 'output' 即代表上一周期（转移前）输出，"
                                f"'{bad_op}' 在节点上恒为假（必导致 response_precondition_unreachable），请直接改用 'output' 或 'all_outputs_off'"
                            )
                        else:
                            errors.append(
                                f"properties[{pid}].when: 前置条件在节点上求值（无本周期输入），禁止使用 '{bad_op}'，"
                                "请改用 'prev_input'/'output'/'all_outputs_off'，将本周期条件放入 'trigger'"
                            )
                if "hold_assumptions" in prop and prop["hold_assumptions"] is not None:
                    _check_expr_symbols(prop["hold_assumptions"], decl_in, decl_out, f"{pid}.hold_assumptions", errors)
                    _dry_run_expr(prop["hold_assumptions"], req_in, req_in, req_out, req_out)
                if "trigger" in prop and "must_reach" in prop and _mentions_output_on(prop["must_reach"]):
                    trig_pos = _collect_positive_inputs(prop["trigger"])
                    missing_health = [h for h in legacy_health if h not in trig_pos]
                    if missing_health:
                        errors.append(
                            f"properties[{pid}].trigger: 预期开启输出时，trigger 本身必须明确约束健康前提 {missing_health}，"
                            "否则触发拍允许失电/急停(0)导致与安全全停矛盾"
                        )
                if "trigger" in prop and _contains_post_state_op(prop["trigger"]):
                    errors.append(
                        f"properties[{pid}].trigger: trigger 在转移边上求值时 output 代表转移后输出，"
                        "禁止在 trigger 中写 output/all_outputs_off/state_is（前置输出请写在 when 中，目标输出写在 must_reach 中）"
                    )
                max_steps = prop.get("max_steps", 1)
                try:
                    max_steps = int(max_steps)
                except (TypeError, ValueError):
                    errors.append(f"properties[{pid}]: max_steps 必须为正整数")
                    max_steps = 1
                if max_steps > 1:
                    if not prop.get("hold_assumptions"):
                        errors.append(
                            f"properties[{pid}]: 当 max_steps > 1 时必须提供 hold_assumptions 约束后续扫描周期保持健康条件"
                            "（如 POWER/SB0/备机 FR），若是单拍立即动作请将 max_steps 设为 1"
                        )
                    elif "must_reach" in prop and _mentions_output_on(prop["must_reach"]):
                        hold_pos = _collect_positive_inputs(prop["hold_assumptions"])
                        missing_hold = [h for h in legacy_health if h not in hold_pos]
                        if missing_hold:
                            errors.append(
                                f"properties[{pid}].hold_assumptions: 期望最终开启输出时，hold_assumptions 必须保持健康前提 {missing_hold}"
                            )
                if (
                    "when" in prop
                    and "trigger" in prop
                    and "must_reach" in prop
                    and _mentions_output_on(prop["must_reach"])
                    and _contains_rising_input(prop["trigger"])
                ):
                    prev_pos = _collect_prev_positive_inputs(prop["when"])
                    missing_prev = [h for h in legacy_health if h not in prev_pos]
                    if missing_prev:
                        errors.append(
                            f"properties[{pid}].when: 按键上升沿启动性质的 when 必须包含 prev_input 的健康前提 {missing_prev}，"
                            "否则冷启动首拍(prev_inputs为空)会与防自启规则冲突；同时在可能存在切换死区空输出态的系统中，"
                            "单拍启动按钮响应建议设 max_steps=1 或在状态机死区态同样响应启动按钮"
                        )

            elif kind == "timing":
                sub = prop.get("subtype")
                if sub not in ("min_delay_between", "max_timeout_to"):
                    errors.append(f"properties[{pid}]: timing subtype 必须为 min_delay_between 或 max_timeout_to")
                    continue
                req_ev = ("from_event", "to_event") if sub == "min_delay_between" else ("from_event", "while_assumptions", "must_reach")
                for ev in req_ev:
                    if ev not in prop:
                        errors.append(f"properties[{pid}]: {sub} 缺少必需字段 {ev}")
                    else:
                        _check_expr_symbols(prop[ev], decl_in, decl_out, f"{pid}.{ev}", errors)
                        _dry_run_expr(prop[ev], req_in, req_in, req_out, req_out)
                if "reset_on" in prop and prop["reset_on"] is not None:
                    _check_expr_symbols(prop["reset_on"], decl_in, decl_out, f"{pid}.reset_on", errors)
                    _dry_run_expr(prop["reset_on"], req_in, req_in, req_out, req_out)
                    if not _find_op(prop["reset_on"], COUNTER_PREDICATES | _TIMER_OPS | {"state_is"}):
                        reset_in_samples = list(in_samples)
                        if tuple(req_in) not in reset_in_samples:
                            reset_in_samples.append(tuple(req_in))
                        reset_out_samples = [(), tuple(req_out)] + list(out_samples[:8])
                        try:
                            reset_always_true = all(
                                _dry_run_expr(prop["reset_on"], ins, req_in, outs, req_out)
                                for ins in reset_in_samples
                                for outs in reset_out_samples
                            )
                        except Exception:
                            reset_always_true = False
                        if reset_always_true:
                            errors.append(
                                f"properties[{pid}].reset_on: 中止条件恒为 True（无效空洞豁免），请改为真实急停/故障/停机条件"
                            )
                ms_key = "min_ms" if sub == "min_delay_between" else "max_ms"
                ms_val = prop.get(ms_key)
                if not isinstance(ms_val, int) or isinstance(ms_val, bool) or ms_val <= 0:
                    errors.append(f"properties[{pid}]: {ms_key} 必须为正整数")
        except Exception as exc:
            errors.append(f"properties[{pid}]: 谓词语法试算异常 ({exc})")

    if kind_counts["safety"] < 1:
        errors.append("properties: 至少需要包含 1 条 safety 安全不变量")
    if kind_counts["reachability"] + kind_counts["response"] < 1:
        errors.append("properties: 至少需要包含 1 条 reachability 可达性或 response 响应性质")

    reqs = pack.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        errors.append("requirements: 必须为非空需求条文数组")
    else:
        for idx, req in enumerate(reqs):
            if not isinstance(req, dict) or not req.get("id") or not req.get("quote"):
                errors.append(f"requirements[{idx}]: 缺少 id 或 quote")
                continue
            if req.get("criticality") not in _VALID_CRIT:
                errors.append(f"requirements[{req['id']}]: criticality 必须属于 {sorted(_VALID_CRIT)}")
            pids = req.get("property_ids")
            if not isinstance(pids, list) or not pids:
                errors.append(f"requirements[{req['id']}]: 至少需关联 1 条 property_ids")
            else:
                for p_ref in pids:
                    if p_ref not in prop_ids:
                        errors.append(f"requirements[{req['id']}]: 引用了不存在的性质 '{p_ref}'")

    if not errors:
        _check_semantic_consistency(pack, decl_in, decl_out, legacy_health, errors)

    return errors


def save_property_pack_draft(draft_pack, folder, *, task_root=None):
    """保存 AI 起草的未冻结性质包（强制 frozen=false），供人工审核后再行冻结。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    draft = copy.deepcopy(draft_pack)
    # 物理铁律：智能体永远无权自我冻结验收标准
    draft["frozen"] = False
    errors = validate_property_pack_structure(draft, require_frozen=False)
    if errors:
        raise ValueError("性质包草案未通过结构与语义预检：" + "；".join(errors))
    if task_root is not None:
        check_hardware_evidence(draft, task_root)
        check_motor_evidence(draft, task_root)

    review_risks = analyze_pack_draft_risks(draft)
    target = folder / "draft_property_pack.json"
    target.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
    return {
        "pack_id": draft["pack_id"],
        "title": draft["title"],
        "frozen": False,
        "draft_path": target.name,
        "draft_sha256": canonical_hash(draft),
        "required_inputs": list(draft["required_inputs"]),
        "required_outputs": list(draft["required_outputs"]),
        "requirement_count": len(draft["requirements"]),
        "property_count": len(draft["properties"]),
        "review_risks": review_risks,
    }


def freeze_property_pack(draft_pack, task_root, filename="frozen_pack.json"):
    """人工审核确认后，将性质包草案封印为 frozen=true 并写入任务 materials/ 目录。"""
    task_root = Path(task_root)
    materials = task_root / "materials"
    materials.mkdir(parents=True, exist_ok=True)
    sealed = copy.deepcopy(draft_pack)
    sealed["frozen"] = True
    errors = validate_property_pack_structure(sealed, require_frozen=True)
    if errors:
        raise ValueError("待冻结性质包存在无效条目：" + "；".join(errors))
    check_hardware_evidence(sealed, task_root)
    check_motor_evidence(sealed, task_root)

    dst = materials / filename
    dst.write_text(json.dumps(sealed, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
    return {
        "path": f"materials/{filename}",
        "pack_id": sealed["pack_id"],
        "pack_sha256": canonical_hash(sealed),
        "pack": sealed,
    }
