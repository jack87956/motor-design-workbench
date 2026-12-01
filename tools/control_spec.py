"""声明式控制规格 Schema v1 与通用布尔谓词求值（不含任何特定控制模板分支）。"""
import hashlib
import json

SPEC_SCHEMA_VERSION = 1
MAX_COUNTERS = 32
MAX_COUNTER_PRESET = 32
COUNTER_PREDICATES = {"counter_done", "counter_eq", "counter_at_least"}


def canonical_hash(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf8")
    return hashlib.sha256(raw).hexdigest()


def _is_nonempty_str(val):
    return isinstance(val, str) and bool(val.strip())


def _check_str_list(items, label, allowed=None):
    errors = []
    if not isinstance(items, list):
        return [f"{label}: 必须为字符串数组"]
    for i, item in enumerate(items):
        if not _is_nonempty_str(item):
            errors.append(f"{label}[{i}]: 必须为非空字符串")
        elif allowed is not None and item not in allowed:
            errors.append(f"{label}[{i}]: 引用了未声明的标识 {item}")
    return errors


def validate_spec(spec):
    """静态校验声明式控制规格结构完整性；返回错误列表，空列表表示合法。"""
    if not isinstance(spec, dict):
        return ["spec: 必须为 JSON 对象"]
    errors = []
    if spec.get("schema_version") != SPEC_SCHEMA_VERSION:
        errors.append(f"schema_version: 必须为 {SPEC_SCHEMA_VERSION}")
    if not _is_nonempty_str(spec.get("name")):
        errors.append("name: 缺少非空规格名称")

    # Inputs
    raw_inputs = spec.get("inputs")
    input_ids = set()
    if not isinstance(raw_inputs, list) or not raw_inputs:
        errors.append("inputs: 必须为非空数组")
    else:
        for i, item in enumerate(raw_inputs):
            if isinstance(item, str) and item.strip():
                iid = item.strip()
            elif isinstance(item, dict) and _is_nonempty_str(item.get("id")):
                iid = item["id"].strip()
            else:
                errors.append(f"inputs[{i}]: 缺少有效输入标识")
                continue
            if iid in input_ids:
                errors.append(f"inputs/{iid}: 输入标识重复")
            input_ids.add(iid)

    # Outputs
    raw_outputs = spec.get("outputs")
    output_ids = set()
    if not isinstance(raw_outputs, list) or not raw_outputs:
        errors.append("outputs: 必须为非空数组")
    else:
        for i, item in enumerate(raw_outputs):
            if isinstance(item, str) and item.strip():
                oid = item.strip()
            elif isinstance(item, dict) and _is_nonempty_str(item.get("id")):
                oid = item["id"].strip()
            else:
                errors.append(f"outputs[{i}]: 缺少有效输出标识")
                continue
            if oid in output_ids:
                errors.append(f"outputs/{oid}: 输出标识重复")
            if oid in input_ids:
                errors.append(f"outputs/{oid}: 输出标识与输入标识冲突")
            output_ids.add(oid)

    # Timers
    raw_timers = spec.get("timers", [])
    timer_ids = set()
    if not isinstance(raw_timers, list):
        errors.append("timers: 必须为数组")
    else:
        for i, t in enumerate(raw_timers):
            if not isinstance(t, dict) or not _is_nonempty_str(t.get("id")):
                errors.append(f"timers[{i}]: 缺少有效定时器 id")
                continue
            tid = t["id"].strip()
            if tid in timer_ids:
                errors.append(f"timers/{tid}: 定时器标识重复")
            timer_ids.add(tid)
            preset = t.get("preset_ms")
            if isinstance(preset, bool) or not isinstance(preset, (int, float)) or preset < 0:
                errors.append(f"timers/{tid}: preset_ms 必须为非负数值")

    # States
    raw_counters = spec.get("counters", [])
    counter_ids = set()
    if not isinstance(raw_counters, list) or len(raw_counters) > MAX_COUNTERS:
        errors.append(f"counters: 必须为最多 {MAX_COUNTERS} 项的数组")
    else:
        for i, counter in enumerate(raw_counters):
            if not isinstance(counter, dict) or not _is_nonempty_str(counter.get("id")):
                errors.append(f"counters[{i}]: 缺少有效计数器 id")
                continue
            cid = counter["id"].strip()
            if cid in counter_ids or cid in input_ids | output_ids | timer_ids:
                errors.append(f"counters/{cid}: 计数器标识重复或与其他接口冲突")
            counter_ids.add(cid)
            preset = counter.get("preset")
            if type(preset) is not int or not 1 <= preset <= MAX_COUNTER_PRESET:
                errors.append(f"counters/{cid}.preset: 必须为 1 至 {MAX_COUNTER_PRESET} 的整数")

    raw_states = spec.get("states")
    state_ids = set()
    if not isinstance(raw_states, list) or not raw_states:
        errors.append("states: 必须为非空状态数组")
    else:
        for i, s in enumerate(raw_states):
            if not isinstance(s, dict) or not _is_nonempty_str(s.get("id")):
                errors.append(f"states[{i}]: 缺少有效状态 id")
                continue
            sid = s["id"].strip()
            if sid in state_ids:
                errors.append(f"states/{sid}: 状态标识重复")
            state_ids.add(sid)
            errors.extend(_check_str_list(s.get("outputs", []), f"states/{sid}.outputs", output_ids))
            if "active_timers" in s:
                errors.extend(_check_str_list(s["active_timers"], f"states/{sid}.active_timers", timer_ids))

    init_state = spec.get("initial_state")
    if not _is_nonempty_str(init_state) or init_state not in state_ids:
        errors.append("initial_state: 必须引用已声明的状态 id")

    # Transitions
    raw_trans = spec.get("transitions")
    trans_ids = set()
    if not isinstance(raw_trans, list) or not raw_trans:
        errors.append("transitions: 必须为非空转移数组")
    else:
        allowed_guard_keys = {
            "all_true", "all_false", "any_true", "any_false",
            "rising", "falling", "prev_all_true", "prev_all_false",
            "timers_done", "timers_running", "timers_idle",
            "counters_done", "counters_not_done",
        }
        for i, tr in enumerate(raw_trans):
            if not isinstance(tr, dict):
                errors.append(f"transitions[{i}]: 必须为对象")
                continue
            tid = tr.get("id", f"t_{i}")
            if not _is_nonempty_str(tid):
                errors.append(f"transitions[{i}]: id 必须为非空字符串")
            elif tid in trans_ids:
                errors.append(f"transitions/{tid}: 转移 id 重复")
            if _is_nonempty_str(tid):
                trans_ids.add(tid)

            src = tr.get("from")
            if isinstance(src, str):
                if src != "*" and src not in state_ids:
                    errors.append(f"transitions/{tid}.from: 未声明状态 {src}")
            elif isinstance(src, list) and src:
                for s in src:
                    if not isinstance(s, str) or s not in state_ids:
                        errors.append(f"transitions/{tid}.from: 未声明状态 {s}")
            else:
                errors.append(f"transitions/{tid}.from: 必须为状态 id、'*' 或非空状态列表")

            dst = tr.get("to")
            if not _is_nonempty_str(dst) or dst not in state_ids:
                errors.append(f"transitions/{tid}.to: 未声明目标状态 {dst}")

            prio = tr.get("priority", 10)
            if isinstance(prio, bool) or not isinstance(prio, int):
                errors.append(f"transitions/{tid}.priority: 必须为整数")

            if "reset_timers" in tr:
                errors.extend(_check_str_list(tr["reset_timers"], f"transitions/{tid}.reset_timers", timer_ids))

            counter_actions = {}
            for action in ("inc_counters", "reset_counters"):
                ids = tr.get(action, [])
                action_errors = _check_str_list(ids, f"transitions/{tid}.{action}", counter_ids)
                errors.extend(action_errors)
                counter_actions[action] = set() if action_errors else set(ids)
            if counter_actions["inc_counters"] & counter_actions["reset_counters"]:
                errors.append(f"transitions/{tid}: 同一扫描不能同时递增和复位同一计数器")

            guard = tr.get("guard", {})
            if not isinstance(guard, dict):
                errors.append(f"transitions/{tid}.guard: 必须为对象")
                continue
            unknown_keys = set(guard.keys()) - allowed_guard_keys
            if unknown_keys:
                errors.append(f"transitions/{tid}.guard: 不支持的守卫字段 {sorted(unknown_keys)}")
            for gk in ("all_true", "all_false", "any_true", "any_false",
                       "rising", "falling", "prev_all_true", "prev_all_false"):
                if gk in guard:
                    errors.extend(_check_str_list(guard[gk], f"transitions/{tid}.guard.{gk}", input_ids))
            for gk in ("timers_done", "timers_running", "timers_idle"):
                if gk in guard:
                    errors.extend(_check_str_list(guard[gk], f"transitions/{tid}.guard.{gk}", timer_ids))
            for gk in ("counters_done", "counters_not_done"):
                if gk in guard:
                    errors.extend(_check_str_list(guard[gk], f"transitions/{tid}.guard.{gk}", counter_ids))

    return errors


def normalize_spec(spec):
    """将合法规格规整为内部不可变查询结构（假设已通过 validate_spec）。"""
    errors = validate_spec(spec)
    if errors:
        raise ValueError("控制规格无效：" + "；".join(errors))

    inputs = [i["id"].strip() if isinstance(i, dict) else i.strip() for i in spec["inputs"]]
    outputs = [o["id"].strip() if isinstance(o, dict) else o.strip() for o in spec["outputs"]]
    timers = {}
    timer_order = []
    for t in spec.get("timers", []):
        tid = t["id"].strip()
        timer_order.append(tid)
        timers[tid] = dict(id=tid, preset_ms=float(t["preset_ms"]), description=t.get("description", ""))

    counters = {c["id"].strip(): dict(id=c["id"].strip(), preset=c["preset"], description=c.get("description", ""))
                for c in spec.get("counters", [])}
    states = {}
    state_order = []
    for s in spec["states"]:
        sid = s["id"].strip()
        state_order.append(sid)
        states[sid] = dict(
            id=sid,
            outputs=frozenset(s.get("outputs", [])),
            active_timers=frozenset(s.get("active_timers", [])),
        )

    transitions = []
    for i, tr in enumerate(spec["transitions"]):
        src = tr["from"]
        if src == "*":
            from_states = frozenset(state_order)
        elif isinstance(src, str):
            from_states = frozenset([src])
        else:
            from_states = frozenset(src)
        g = tr.get("guard", {})
        transitions.append(dict(
            id=tr.get("id", f"t_{i}"),
            order=i,
            from_states=from_states,
            to=tr["to"],
            priority=tr.get("priority", 10),
            reset_timers=frozenset(tr.get("reset_timers", [])),
            inc_counters=frozenset(tr.get("inc_counters", [])),
            reset_counters=frozenset(tr.get("reset_counters", [])),
            guard=dict(
                all_true=frozenset(g.get("all_true", [])),
                all_false=frozenset(g.get("all_false", [])),
                any_true=frozenset(g.get("any_true", [])),
                any_false=frozenset(g.get("any_false", [])),
                rising=frozenset(g.get("rising", [])),
                falling=frozenset(g.get("falling", [])),
                prev_all_true=frozenset(g.get("prev_all_true", [])),
                prev_all_false=frozenset(g.get("prev_all_false", [])),
                timers_done=frozenset(g.get("timers_done", [])),
                timers_running=frozenset(g.get("timers_running", [])),
                timers_idle=frozenset(g.get("timers_idle", [])),
                counters_done=frozenset(g.get("counters_done", [])),
                counters_not_done=frozenset(g.get("counters_not_done", [])),
            ),
        ))
    transitions.sort(key=lambda t: (t["priority"], t["order"]))

    return dict(
        schema_version=SPEC_SCHEMA_VERSION,
        name=spec["name"],
        description=spec.get("description", ""),
        inputs=tuple(inputs),
        outputs=tuple(outputs),
        timer_order=tuple(timer_order),
        timers=timers,
        counter_order=tuple(counters),
        counters=counters,
        state_order=tuple(state_order),
        states=states,
        initial_state=spec["initial_state"],
        transitions=tuple(transitions),
        raw=spec,
        sha256=canonical_hash(spec),
    )


def counter_reference(op, val):
    if op == "counter_done" and _is_nonempty_str(val):
        return val
    if op != "counter_done" and isinstance(val, list) and len(val) == 2:
        cid, value = val
        if _is_nonempty_str(cid) and type(value) is int and 0 <= value <= MAX_COUNTER_PRESET:
            return cid
    raise ValueError(f"{op}: 需要计数器 ID 或 [计数器 ID, 0 至 {MAX_COUNTER_PRESET} 的整数]")


def eval_expr(expr, *, state=None, outputs=frozenset(), inputs=frozenset(),
              prev_inputs=frozenset(), timers=None, prev_outputs=frozenset(), counters=None):
    """
    通用声明式布尔谓词求值器。支持：
    - {"const": true/false}
    - {"output": "KMD"} / {"input": "SB1"} / {"prev_input": "FR"} / {"prev_output": "KMY"}
    - {"rising_input": "SB1"} / {"falling_input": "SB0"}
    - {"rising_output": "KMD"} / {"falling_output": "KMY"}
    - {"state_is": "STAR_RUN"} / {"all_outputs_off": true}
    - {"timer_done": "T_GAP"} / {"timer_running": "T_GAP"} / {"timer_idle": "T_GAP"}
    - {"counter_done": "C0"} / {"counter_eq": ["C0", 2]} / {"counter_at_least": ["C0", 1]}
    - {"not": expr}
    - {"and": [expr, ...]} / {"or": [expr, ...]}
    - {"implies": [ante, cons]}
    - {"not_both": [expr_or_out, expr_or_out]}
    - {"at_most_one": [expr_or_out, ...]}
    """
    if timers is None:
        timers = {}
    if counters is None:
        counters = {}
    if isinstance(expr, bool):
        return expr
    if not isinstance(expr, dict) or len(expr) != 1:
        raise ValueError(f"谓词表达式必须是单键字典或布尔值: {expr}")
    op, val = next(iter(expr.items()))
    kw = dict(state=state, outputs=outputs, inputs=inputs,
              prev_inputs=prev_inputs, timers=timers, prev_outputs=prev_outputs, counters=counters)

    if op == "const":
        return bool(val)
    if op == "output":
        return val in outputs
    if op == "prev_output":
        return val in prev_outputs
    if op == "input":
        return val in inputs
    if op == "prev_input":
        return val in prev_inputs
    if op == "rising_input":
        return val in inputs and val not in prev_inputs
    if op == "falling_input":
        return val in prev_inputs and val not in inputs
    if op == "rising_output":
        return val in outputs and val not in prev_outputs
    if op == "falling_output":
        return val in prev_outputs and val not in outputs
    if op == "state_is":
        return state == val
    if op == "all_outputs_off":
        return (len(outputs) == 0) == bool(val)
    if op == "timer_done":
        return timers.get(val) == "done"
    if op == "timer_running":
        return timers.get(val) == "running"
    if op == "timer_idle":
        return timers.get(val, "idle") == "idle"
    if op in COUNTER_PREDICATES:
        reading = counters.get(counter_reference(op, val))
        if reading is None:
            return False
        if op == "counter_done":
            return isinstance(reading, tuple) and reading[0] >= reading[1]
        count = reading[0] if isinstance(reading, tuple) else reading
        return count == val[1] if op == "counter_eq" else count >= val[1]
    if op == "not":
        return not eval_expr(val, **kw)
    if op == "and":
        return all(eval_expr(sub, **kw) for sub in val)
    if op == "or":
        return any(eval_expr(sub, **kw) for sub in val)
    if op == "implies":
        if not isinstance(val, list) or len(val) != 2:
            raise ValueError("implies 必须包含两个子表达式")
        return (not eval_expr(val[0], **kw)) or eval_expr(val[1], **kw)
    if op == "not_both":
        if not isinstance(val, list) or len(val) != 2:
            raise ValueError("not_both 必须包含两个子表达式")
        return not (eval_expr(val[0], **kw) and eval_expr(val[1], **kw))
    if op == "at_most_one":
        return sum(1 for sub in val if eval_expr(sub, **kw)) <= 1
    raise ValueError(f"不支持的谓词运算符: {op}")


def extract_interface_summary(spec):
    """
    控制逻辑规格与 Stage 2 物理工程模型的显式解耦接口：
    暴露输入、输出、定时器、计数器接口清单。
    """
    norm = normalize_spec(spec)
    return dict(
        spec_name=norm["name"],
        spec_sha256=norm["sha256"],
        inputs=list(norm["inputs"]),
        outputs=list(norm["outputs"]),
        timers=[dict(id=tid, preset_ms=norm["timers"][tid]["preset_ms"]) for tid in norm["timer_order"]],
        counters=[dict(id=cid, preset=norm["counters"][cid]["preset"]) for cid in norm["counter_order"]],
        state_count=len(norm["state_order"]),
        transition_count=len(norm["transitions"]),
    )
