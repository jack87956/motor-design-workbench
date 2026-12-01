"""Stage 3 通用控制规格 -> 三菱 FX2N 指令表编译器与独立堆栈虚拟机等价性证明器。

支持：
- 任意有限状态、多输入、多输出、多定时器规格；
- 上升沿（rising）/ 下降沿（falling）/ 上周期状态 / 任意定时器状态（idle / running / done）；
- 优先级排他转移与同扫描周期状态/输出/定时器原子更新；
- 独立解析生成文本并按所有可达状态与合法输入/超时组合逐边证明严格行为等价。
"""
from __future__ import annotations

from collections import Counter, deque
import re

from .control_exec import (
    TIMER_DONE,
    TIMER_IDLE,
    TIMER_RUNNING,
    build_reachable_graph,
)
from .control_spec import normalize_spec


def _ensure_norm(spec):
    if isinstance(spec, dict) and isinstance(spec.get("states"), dict) and "state_order" in spec:
        return spec
    return normalize_spec(spec)


def allocate_fx2n_map(spec, io_table=None):
    """为规范化规格分配三菱 FX2N 软元件地址表。"""
    norm = _ensure_norm(spec)
    in_override = {}
    out_override = {}
    if io_table:
        for row in io_table:
            if row.get("direction") == "输入" and row.get("signal") and row.get("address"):
                in_override[row["signal"]] = row["address"]
            elif row.get("direction") == "输出" and row.get("signal") and row.get("address"):
                out_override[row["signal"]] = row["address"]

    input_map = {inp: in_override.get(inp, f"X{i:o}") for i, inp in enumerate(norm["inputs"])}
    output_map = {out: out_override.get(out, f"Y{i:o}") for i, out in enumerate(norm["outputs"])}
    state_map = {sid: f"M{i}" for i, sid in enumerate(norm["state_order"])}
    timer_map = {}
    for i, tid in enumerate(norm["timer_order"]):
        preset_ms = norm["timers"][tid]["preset_ms"]
        if preset_ms <= 0:
            raise ValueError(
                f"FX2N 定时编译阻止：定时器 {tid} 预置值 {preset_ms:g} ms 非正数，无法由 FX2N 100 ms 时基定时器表达"
            )
        k_exact = preset_ms / 100.0
        k_int = round(k_exact)
        if abs(k_exact - k_int) > 1e-6 or k_int < 1 or k_int > 32767:
            raise ValueError(
                f"FX2N 定时编译阻止：定时器 {tid} 预置值 {preset_ms:g} ms 无法由 FX2N 100 ms 时基定时器"
                "（T0~T199，K1~K32767，须为 100 ms 整数倍）精确表达；禁止静默取整，请调整预置值为 100 ms 整数倍或更换支持更高分辨率的定时方案"
            )
        timer_map[tid] = {
            "device": f"T{i}",
            "preset_ms": preset_ms,
            "k": k_int,
            "active_bit": f"M{220 + i}",
        }
    prev_input_map = {inp: f"M{100 + i}" for i, inp in enumerate(norm["inputs"])}
    bases = {"trig_base": 300, "next_base": 400, "any_true_base": 500, "any_false_base": 600}
    reserved = {
        *state_map.values(), *prev_input_map.values(), "M200", "M201",
        *(info["active_bit"] for info in timer_map.values()),
    }
    for name, base in bases.items():
        count = len(state_map) if name == "next_base" else len(norm["transitions"])
        reserved.update(f"M{base + i}" for i in range(count))

    # 在首选地址与触发位或其他计数器辅助位冲突时使用空闲位。
    spare_addresses = (f"M{i}" for i in range(700, 3072))

    def counter_bit(preferred):
        bit = preferred
        if bit in reserved:
            bit = next((item for item in spare_addresses if item not in reserved), None)
            if bit is None:
                raise ValueError("FX2N 计数器辅助位超出可用地址")
        reserved.add(bit)
        return bit

    counter_map = {
        cid: {"device": f"C{i}", "preset": norm["counters"][cid]["preset"],
              "inc_bit": counter_bit(f"M{250 + i}"), "rst_bit": counter_bit(f"M{280 + i}")}
        for i, cid in enumerate(norm["counter_order"])
    }
    return {
        "inputs": input_map,
        "outputs": output_map,
        "states": state_map,
        "timers": timer_map,
        "counters": counter_map,
        "prev_inputs": prev_input_map,
        "init_flag": "M200",
        "fired_flag": "M201",
        **bases,
    }


def compile_spec_to_fx2n(spec, io_table=None):
    """将任意通过校验的 Stage 3 control_spec 编译为三菱 FX2N 指令表文本及寄存器映射。"""
    norm = _ensure_norm(spec)
    amap = allocate_fx2n_map(norm, io_table=io_table)

    in_m = amap["inputs"]
    out_m = amap["outputs"]
    st_m = amap["states"]
    tm_m = amap["timers"]
    ct_m = amap["counters"]
    prev_m = amap["prev_inputs"]
    init_flag = amap["init_flag"]
    fired_flag = amap["fired_flag"]

    lines = [
        f"; FX2N IL compiled from Stage 3 spec '{norm['name']}' (sha256={norm['sha256'][:12]})",
        "; Inputs: " + ", ".join(f"{k}={v}" for k, v in in_m.items()),
        "; Outputs: " + ", ".join(f"{k}={v}" for k, v in out_m.items()),
        "; Timers: " + (", ".join(f"{k}={v['device']}(K{v['k']}={v['preset_ms']}ms)" for k, v in tm_m.items()) or "None"),
        "; States: " + ", ".join(f"{k}={v}" for k, v in st_m.items()),
        "",
        "; --- 1. 冷启动初始状态建立 ---",
        f"LDI {init_flag}",
        f"SET {st_m[norm['initial_state']]}",
        f"SET {init_flag}",
        "",
        "; --- 2. 定时器当前激活区映射（区分 IDLE 与 RUNNING/DONE）---",
    ]

    if ct_m:
        lines.insert(4, "; Counters: " + ", ".join(f"{cid}={c['device']}(K{c['preset']})" for cid, c in ct_m.items()))

    for tid in norm["timer_order"]:
        tinfo = tm_m[tid]
        holders = [sid for sid in norm["state_order"] if tid in norm["states"][sid]["active_timers"]]
        if holders:
            lines.append(f"LD {st_m[holders[0]]}")
            for h in holders[1:]:
                lines.append(f"OR {st_m[h]}")
            lines.append(f"OUT {tinfo['active_bit']}")
        else:
            lines.append(f"LD {init_flag}")
            lines.append(f"ANI {init_flag}")
            lines.append(f"OUT {tinfo['active_bit']}")

    lines.append("")
    lines.append("; --- 3. 按优先级排他评估状态转移 ---")
    lines.append(f"LD {init_flag}")
    lines.append(f"RST {fired_flag}")

    for idx, tr in enumerate(norm["transitions"]):
        g = tr["guard"]
        trig_bit = f"M{amap['trig_base'] + idx}"
        lines.append(f"; T{idx}: priority={tr['priority']} from={sorted(tr['from_states'])} -> {tr['to']}")

        any_t_bit = f"M{amap['any_true_base'] + idx}"
        if g["any_true"]:
            seq = sorted(g["any_true"])
            lines.append(f"LD {in_m[seq[0]]}")
            for s in seq[1:]:
                lines.append(f"OR {in_m[s]}")
            lines.append(f"OUT {any_t_bit}")

        any_f_bit = f"M{amap['any_false_base'] + idx}"
        if g["any_false"]:
            seq = sorted(g["any_false"])
            lines.append(f"LDI {in_m[seq[0]]}")
            for s in seq[1:]:
                lines.append(f"ORI {in_m[s]}")
            lines.append(f"OUT {any_f_bit}")

        from_list = sorted(tr["from_states"], key=lambda s: norm["state_order"].index(s))
        if len(from_list) == 1:
            lines.append(f"LD {st_m[from_list[0]]}")
        else:
            lines.append(f"LD {st_m[from_list[0]]}")
            for fs in from_list[1:]:
                lines.append(f"OR {st_m[fs]}")

        lines.append(f"ANI {fired_flag}")
        for inp in sorted(g["all_true"]):
            lines.append(f"AND {in_m[inp]}")
        for inp in sorted(g["all_false"]):
            lines.append(f"ANI {in_m[inp]}")
        if g["any_true"]:
            lines.append(f"AND {any_t_bit}")
        if g["any_false"]:
            lines.append(f"AND {any_f_bit}")
        for inp in sorted(g["rising"]):
            lines.append(f"AND {in_m[inp]}")
            lines.append(f"ANI {prev_m[inp]}")
        for inp in sorted(g["falling"]):
            lines.append(f"ANI {in_m[inp]}")
            lines.append(f"AND {prev_m[inp]}")
        for inp in sorted(g["prev_all_true"]):
            lines.append(f"AND {prev_m[inp]}")
        for inp in sorted(g["prev_all_false"]):
            lines.append(f"ANI {prev_m[inp]}")
        for tid in sorted(g["timers_done"]):
            lines.append(f"AND {tm_m[tid]['device']}")
        for tid in sorted(g["timers_running"]):
            lines.append(f"AND {tm_m[tid]['active_bit']}")
            lines.append(f"ANI {tm_m[tid]['device']}")
        for tid in sorted(g["timers_idle"]):
            lines.append(f"ANI {tm_m[tid]['active_bit']}")
        for cid in sorted(g["counters_done"]):
            lines.append(f"AND {ct_m[cid]['device']}")
        for cid in sorted(g["counters_not_done"]):
            lines.append(f"ANI {ct_m[cid]['device']}")

        lines.append(f"OUT {trig_bit}")
        lines.append(f"LD {trig_bit}")
        lines.append(f"SET {fired_flag}")

    lines.append("")
    lines.append("; --- 4. 计算下一扫描周期目标状态锁存 ---")
    for s_idx, sid in enumerate(norm["state_order"]):
        next_bit = f"M{amap['next_base'] + s_idx}"
        incoming = [
            f"M{amap['trig_base'] + t_idx}"
            for t_idx, tr in enumerate(norm["transitions"])
            if tr["to"] == sid
        ]
        # 保持当前状态（当没有任何转移触发时） OR 由有效转移进入本状态
        lines.append(f"LD {st_m[sid]}")
        lines.append(f"ANI {fired_flag}")
        for trig_bit in incoming:
            lines.append(f"OR {trig_bit}")
        lines.append(f"OUT {next_bit}")

    lines.append("")
    lines.append("; --- 5. 更新状态寄存器与显式复位定时器 ---")
    for s_idx, sid in enumerate(norm["state_order"]):
        next_bit = f"M{amap['next_base'] + s_idx}"
        lines.append(f"LD {next_bit}")
        lines.append(f"SET {st_m[sid]}")
        lines.append(f"LDI {next_bit}")
        lines.append(f"RST {st_m[sid]}")

    for t_idx, tr in enumerate(norm["transitions"]):
        if not tr["reset_timers"]:
            continue
        trig_bit = f"M{amap['trig_base'] + t_idx}"
        lines.append(f"LD {trig_bit}")
        for tid in sorted(tr["reset_timers"]):
            lines.append(f"RST {tm_m[tid]['device']}")

    lines.append("")
    if ct_m:
        lines.append("; --- 计数器复位与上升沿驱动 ---")
        for cid, counter in ct_m.items():
            for action, bit in (("reset_counters", counter["rst_bit"]), ("inc_counters", counter["inc_bit"])):
                triggers = [
                    f"M{amap['trig_base'] + i}" for i, tr in enumerate(norm["transitions"]) if cid in tr[action]
                ]
                if triggers:
                    lines.append(f"LD {triggers[0]}")
                    lines.extend(f"OR {trigger}" for trigger in triggers[1:])
                else:
                    lines.extend((f"LD {init_flag}", f"ANI {init_flag}"))
                lines.extend((f"OUT {bit}", f"LD {bit}"))
                if action == "reset_counters":
                    lines.append(f"RST {counter['device']}")
                else:
                    lines.append(f"OUT {counter['device']} K{counter['preset']}")
        lines.append("")
    lines.append("; --- 6. Moore 输出线圈与定时器驱动 ---")
    for out_dev in norm["outputs"]:
        holders = [sid for sid in norm["state_order"] if out_dev in norm["states"][sid]["outputs"]]
        if holders:
            lines.append(f"LD {st_m[holders[0]]}")
            for h in holders[1:]:
                lines.append(f"OR {st_m[h]}")
            lines.append(f"OUT {out_m[out_dev]}")
        else:
            lines.append(f"LD {init_flag}")
            lines.append(f"ANI {init_flag}")
            lines.append(f"OUT {out_m[out_dev]}")

    for tid in norm["timer_order"]:
        tinfo = tm_m[tid]
        holders = [sid for sid in norm["state_order"] if tid in norm["states"][sid]["active_timers"]]
        if holders:
            lines.append(f"LD {st_m[holders[0]]}")
            for h in holders[1:]:
                lines.append(f"OR {st_m[h]}")
            lines.append(f"OUT {tinfo['device']} K{tinfo['k']}")

    lines.append("")
    lines.append("; --- 7. 锁存本周期输入供下一周期边沿检测 ---")
    for inp in norm["inputs"]:
        lines.append(f"LD {in_m[inp]}")
        lines.append(f"OUT {prev_m[inp]}")

    lines.append("END")
    il_text = "\n".join(lines) + "\n"
    return {"il_text": il_text, "io_map": amap, "instruction_count": sum(1 for ln in lines if ln and not ln.startswith(";"))}


def parse_fx2n_il(il_text):
    """独立解析 FX2N 指令表文本为指令序列。"""
    instructions = []
    for lineno, raw in enumerate(il_text.splitlines(), 1):
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        op = parts[0].upper()
        arg = parts[1].upper() if len(parts) >= 2 else None
        extra = parts[2].upper() if len(parts) >= 3 else None
        if op not in {"LD", "LDI", "AND", "ANI", "OR", "ORI", "ANB", "ORB", "OUT", "SET", "RST", "END"}:
            raise ValueError(f"第 {lineno} 行包含不支持的 FX2N 指令: {op}")
        if op == "OUT" and arg and arg.startswith(("C", "T")):
            if len(parts) != 3 or not re.fullmatch(r"K[1-9]\d*", extra or ""):
                raise ValueError(f"第 {lineno} 行 {arg} 缺少合法的 K 预置值")
        if arg and arg.startswith("C") and not re.fullmatch(r"C\d+", arg):
            raise ValueError(f"第 {lineno} 行计数器地址无效: {arg}")
        instructions.append((op, arg, extra))
        if op == "END":
            break
    if not instructions or instructions[-1][0] != "END":
        raise ValueError("FX2N 指令表缺少 END 结束指令")
    return instructions


def simulate_fx2n_scan(instructions, inputs_state, mem_bits, timer_states, *, timer_presets=None,
                      counter_vals=None, counter_presets=None, counter_prev_coil=None):
    """独立 FX2N 堆栈机单扫描周期求值器。

    遵循三菱 FX2N 梯形图逻辑流约定：输出指令（OUT/SET/RST）保持当前支路逻辑电平以便同梯级并联多输出，
    下一条 LD/LDI 在紧跟输出指令之后开启新梯级（清空旧堆栈），否则压栈构成逻辑块。
    返回输出、内存、定时器、计数值及本拍计数器线圈状态。
    """
    mem = dict(mem_bits)
    outputs = {}
    timers = dict(timer_states)
    vals = dict(counter_vals or {})
    presets = dict(counter_presets or {})
    previous_coils = counter_prev_coil or {}
    presets.update({arg: int(extra[1:]) for op, arg, extra in instructions if op == "OUT" and arg.startswith("C")})
    coils = {}
    acc_stack = []
    after_output = False

    def read_bit(operand):
        if operand.startswith("X"):
            return bool(inputs_state.get(operand, False))
        if operand.startswith("T"):
            return timers.get(operand, TIMER_IDLE) == TIMER_DONE
        if operand.startswith("C"):
            return operand in presets and vals.get(operand, 0) >= presets[operand]
        if operand.startswith("Y"):
            return bool(outputs.get(operand, mem.get(operand, False)))
        return bool(mem.get(operand, False))

    for op, arg, _ in instructions:
        if op == "LD":
            if after_output:
                acc_stack.clear()
                after_output = False
            acc_stack.append(read_bit(arg))
        elif op == "LDI":
            if after_output:
                acc_stack.clear()
                after_output = False
            acc_stack.append(not read_bit(arg))
        elif op == "AND":
            after_output = False
            acc_stack[-1] = acc_stack[-1] and read_bit(arg)
        elif op == "ANI":
            after_output = False
            acc_stack[-1] = acc_stack[-1] and (not read_bit(arg))
        elif op == "OR":
            after_output = False
            acc_stack[-1] = acc_stack[-1] or read_bit(arg)
        elif op == "ORI":
            after_output = False
            acc_stack[-1] = acc_stack[-1] or (not read_bit(arg))
        elif op == "ANB":
            after_output = False
            b = acc_stack.pop()
            acc_stack[-1] = acc_stack[-1] and b
        elif op == "ORB":
            after_output = False
            b = acc_stack.pop()
            acc_stack[-1] = acc_stack[-1] or b
        elif op == "OUT":
            val = bool(acc_stack[-1])
            after_output = True
            if arg.startswith("Y"):
                outputs[arg] = val
                mem[arg] = val
            elif arg.startswith("T"):
                if not val:
                    timers[arg] = TIMER_IDLE
                else:
                    if timers.get(arg, TIMER_IDLE) != TIMER_DONE:
                        timers[arg] = TIMER_RUNNING
            elif arg.startswith("C"):
                if val and not previous_coils.get(arg, False):
                    vals[arg] = min(vals.get(arg, 0) + 1, presets[arg])
                coils[arg] = val
            else:
                mem[arg] = val
        elif op == "SET":
            val = bool(acc_stack[-1])
            after_output = True
            if val:
                if arg.startswith("Y"):
                    outputs[arg] = True
                    mem[arg] = True
                else:
                    mem[arg] = True
        elif op == "RST":
            val = bool(acc_stack[-1])
            after_output = True
            if val:
                if arg.startswith("Y"):
                    outputs[arg] = False
                    mem[arg] = False
                elif arg.startswith("T"):
                    timers[arg] = TIMER_IDLE
                elif arg.startswith("C"):
                    vals[arg] = 0
                else:
                    mem[arg] = False
        elif op == "END":
            break

    return outputs, mem, timers, vals, coils


def _device_instruction_contract(instructions):
    """读取由定时器及计数器实际预置值决定的指令。"""
    return Counter(
        (op, arg, extra) for op, arg, extra in instructions
        if arg and ((op == "OUT" and arg.startswith(("T", "C"))) or (op == "RST" and arg.startswith("C")))
    )


def verify_fx2n_equivalence(spec, env_assumptions=(), *, io_table=None, max_nodes=25000, il_override=None):
    """比对所有可达扫描以及可能不同的上一拍计数器线圈状态。"""
    norm = normalize_spec(spec)
    compiled = compile_spec_to_fx2n(norm, io_table=io_table)
    il_text = il_override if il_override is not None else compiled["il_text"]
    instructions = parse_fx2n_il(il_text)
    amap = compiled["io_map"]

    mismatches = []
    if il_override is not None:
        expected = _device_instruction_contract(parse_fx2n_il(compiled["il_text"]))
        actual = _device_instruction_contract(instructions)
        if actual != expected:
            mismatches.append({
                "reason": "preset_or_counter_reset_mismatch",
                "missing": list((expected - actual).elements()),
                "unexpected": list((actual - expected).elements()),
            })

    graph = build_reachable_graph(norm, env_assumptions=env_assumptions, max_nodes=max_nodes)
    rev_state = {v: k for k, v in amap["states"].items()}
    rev_output = {v: k for k, v in amap["outputs"].items()}
    counter_devices = [amap["counters"][cid]["device"] for cid in norm["counter_order"]]

    # 同一逻辑状态可能有多种上一拍计数器线圈值。所有可达组合均须通过。
    start = (graph["start"], frozenset())
    explored = {start}
    queue = deque([start])
    truncated = graph["truncated"]
    checked_edges = 0
    while queue and len(mismatches) < 10:
        src_node, previous_coils = queue.popleft()
        u_sid, u_prev_in, u_tm, u_ct = src_node
        mem_init = {amap["init_flag"]: True, amap["states"][u_sid]: True}
        mem_init.update({amap["prev_inputs"][inp]: True for inp in u_prev_in})
        counter_vals = dict(zip(counter_devices, u_ct))
        previous_bits = dict.fromkeys(previous_coils, True)

        for dst_node, info in graph["edges"][src_node]:
            v_sid, _, v_tm, v_ct = dst_node
            exp_outputs = set(norm["states"][v_sid]["outputs"])
            now_inputs = info["inputs"]
            x_bits = {amap["inputs"][inp]: (inp in now_inputs) for inp in norm["inputs"]}
            exp_tids = info["expired"]
            tm_init = {
                amap["timers"][tid]["device"]: TIMER_DONE if status == TIMER_RUNNING and tid in exp_tids else status
                for tid, status in zip(norm["timer_order"], u_tm)
            }
            y_bits, mem_next, tm_next, ct_next, coils = simulate_fx2n_scan(
                instructions, x_bits, mem_init, tm_init,
                counter_vals=counter_vals, counter_prev_coil=previous_bits,
            )
            checked_edges += 1

            active_states = [rev_state[bit] for bit in rev_state if mem_next.get(bit)]
            actual_outputs = {rev_output[y] for y, val in y_bits.items() if val and y in rev_output}
            actual_timers = tuple(tm_next.get(amap["timers"][tid]["device"], TIMER_IDLE) for tid in norm["timer_order"])
            actual_counters = tuple(ct_next.get(device, 0) for device in counter_devices)

            if (active_states != [v_sid] or actual_outputs != exp_outputs or
                    actual_timers != v_tm or actual_counters != v_ct):
                mismatches.append({
                    "from_state": u_sid,
                    "transition": info["transition"],
                    "inputs": sorted(now_inputs),
                    "expired": sorted(exp_tids),
                    "expected_state": v_sid,
                    "actual_states": active_states,
                    "expected_outputs": sorted(exp_outputs),
                    "actual_outputs": sorted(actual_outputs),
                    "expected_timers": list(v_tm),
                    "actual_timers": list(actual_timers),
                    "expected_counters": dict(zip(norm["counter_order"], v_ct)),
                    "actual_counters": dict(zip(norm["counter_order"], actual_counters)),
                    "previous_counter_coils": sorted(previous_coils),
                })
                if len(mismatches) >= 10:
                    break
                continue
            successor = dst_node, frozenset(device for device, active in coils.items() if active)
            if successor in explored:
                continue
            if len(explored) >= max_nodes or dst_node not in graph["edges"]:
                truncated = True
                continue
            explored.add(successor)
            queue.append(successor)

    return {
        "equivalent": not mismatches and not truncated,
        "truncated": truncated,
        "checked_states": len(graph["nodes"]),
        "checked_hardware_states": len(explored),
        "checked_transitions": checked_edges,
        "instruction_count": len(instructions),
        "mismatches": mismatches,
        "io_map": amap,
        "il_text": il_text,
    }
