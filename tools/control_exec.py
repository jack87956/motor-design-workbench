"""通用定时有限状态扫描执行器（零控制模板分支，支持双层时间抽象与可达图构建）。"""
import itertools
import math
from collections import deque
from .control_spec import eval_expr, normalize_spec

TIMER_IDLE = "idle"
TIMER_RUNNING = "running"
TIMER_DONE = "done"


def _guard_satisfied(guard, prev_inputs, now_inputs, timer_map, counters_done):
    if not guard["all_true"] <= now_inputs:
        return False
    if guard["all_false"] & now_inputs:
        return False
    if guard["any_true"] and not (guard["any_true"] & now_inputs):
        return False
    if guard["any_false"] and guard["any_false"] <= now_inputs:
        return False
    if not guard["rising"] <= (now_inputs - prev_inputs):
        return False
    if not guard["falling"] <= (prev_inputs - now_inputs):
        return False
    if not guard["prev_all_true"] <= prev_inputs:
        return False
    if guard["prev_all_false"] & prev_inputs:
        return False
    for tid in guard["timers_done"]:
        if timer_map.get(tid, TIMER_IDLE) != TIMER_DONE:
            return False
    for tid in guard["timers_running"]:
        if timer_map.get(tid, TIMER_IDLE) != TIMER_RUNNING:
            return False
    for tid in guard["timers_idle"]:
        if timer_map.get(tid, TIMER_IDLE) != TIMER_IDLE:
            return False
    return guard["counters_done"] <= counters_done and not (guard["counters_not_done"] & counters_done)


def initial_config(norm_spec):
    """返回初始状态、上一拍输入、定时器状态及计数值。"""
    init = norm_spec["initial_state"]
    active = norm_spec["states"][init]["active_timers"]
    timers = tuple(TIMER_RUNNING if tid in active else TIMER_IDLE for tid in norm_spec["timer_order"])
    return init, frozenset(), timers, (0,) * len(norm_spec["counter_order"])


def timer_dict(norm_spec, timer_tuple):
    return dict(zip(norm_spec["timer_order"], timer_tuple))


def counter_dict(norm_spec, counter_tuple):
    return dict(zip(norm_spec["counter_order"], counter_tuple))


def counter_context(norm_spec, counter_tuple):
    return {cid: (value, norm_spec["counters"][cid]["preset"])
            for cid, value in zip(norm_spec["counter_order"], counter_tuple)}


def step_scan(norm_spec, state_id, prev_inputs, timer_tuple, now_inputs,
              expired_timers=frozenset(), *, counter_tuple=()):
    """
    执行单次扫描周期（纯逻辑层非确定性到期语义）：
    1. 若某定时器当前处于 running 且包含在 expired_timers 中，在守卫求值前转为 done；
    2. 按优先级选取第一条在当前状态使能的转移；
    3. 根据新状态的 active_timers 与 reset_timers 更新定时器状态：
       - 不在新状态 active_timers 中 -> idle；
       - 在 reset_timers 且在新状态 active_timers 中 -> 重新启动为 running；
       - 原本为 idle 且在新状态 active_timers 中 -> 启动为 running；
       - 原本已在运行/到期且继续处于新状态 active_timers 中 -> 保持原状态。
    守卫读取扫描前计数，命中转移后一次性执行饱和递增或清零。
    返回下一状态、定时器、计数器、触发转移、重新开始计时的集合和扫描前定时器映射。
    """
    if len(counter_tuple) != len(norm_spec["counter_order"]):
        raise ValueError("计数器配置与规格不匹配")
    counters_done = frozenset(cid for cid, (value, preset) in counter_context(norm_spec, counter_tuple).items()
                              if value >= preset)
    order = norm_spec["timer_order"]
    pre_map = {}
    for tid, status in zip(order, timer_tuple):
        if status == TIMER_RUNNING and tid in expired_timers:
            pre_map[tid] = TIMER_DONE
        else:
            pre_map[tid] = status

    fired = None
    for tr in norm_spec["transitions"]:
        if state_id not in tr["from_states"]:
            continue
        if _guard_satisfied(tr["guard"], prev_inputs, now_inputs, pre_map, counters_done):
            fired = tr
            break

    next_state = fired["to"] if fired is not None else state_id
    reset_set = fired["reset_timers"] if fired is not None else frozenset()
    next_active = norm_spec["states"][next_state]["active_timers"]

    next_timers = []
    started = []
    for tid in order:
        if tid not in next_active:
            next_timers.append(TIMER_IDLE)
        elif tid in reset_set or pre_map[tid] == TIMER_IDLE:
            next_timers.append(TIMER_RUNNING)
            started.append(tid)
        else:
            next_timers.append(pre_map[tid])

    next_counters = counter_tuple
    if fired is not None and counter_tuple:
        next_counters = tuple(
            0 if cid in fired["reset_counters"] else
            min(value + int(cid in fired["inc_counters"]), norm_spec["counters"][cid]["preset"])
            for cid, value in zip(norm_spec["counter_order"], counter_tuple)
        )
    return (
        next_state,
        tuple(next_timers),
        next_counters,
        fired["id"] if fired is not None else None,
        frozenset(started),
        pre_map,
    )


def step_timed_scan(norm, config, elapsed_ms, now_inputs, dt_ms=0, expired=()):
    """推进扫描前的时钟，再执行一次状态转移。返回新配置及本拍事件。"""
    state, prev_inputs, timers, counters = config
    elapsed = dict(elapsed_ms)
    due = set(expired)
    if dt_ms is not None:
        if not math.isfinite(dt_ms) or dt_ms < 0:
            raise ValueError("dt_ms 必须为有限非负数")
        for tid, status in zip(norm["timer_order"], timers):
            if status == TIMER_RUNNING:
                elapsed[tid] = (elapsed.get(tid) or 0.0) + dt_ms
                if elapsed[tid] >= norm["timers"][tid]["preset_ms"]:
                    due.add(tid)
    state, timers, counters, transition, started, _ = step_scan(
        norm, state, prev_inputs, timers, now_inputs, frozenset(due), counter_tuple=counters,
    )
    for tid, status in zip(norm["timer_order"], timers):
        if status == TIMER_IDLE:
            elapsed[tid] = None
        elif tid in started:
            elapsed[tid] = 0.0
        elif status == TIMER_DONE:
            elapsed[tid] = norm["timers"][tid]["preset_ms"]
    return (state, now_inputs, timers, counters), elapsed, transition, due


def run_trace(spec, events):
    """
    按给定离散事件序列执行仿真轨迹（支持真实时间 dt_ms 或显式 expired 集合）。
    每项 event 为 dict:
      - inputs: iterable[str] (本扫描高电平输入)
      - dt_ms: 可选数值（若提供，则按真实时钟推进所有正在运行的定时器，达到 preset_ms 即到期）
      - expired: 可选 iterable[str]（显式指定本扫描到期的 running 定时器，用于逻辑层回放）
    """
    norm = normalize_spec(spec)
    config = initial_config(norm)
    elapsed_ms = {tid: (0.0 if st == TIMER_RUNNING else None) for tid, st in zip(norm["timer_order"], config[2])}
    history = []

    for step_idx, ev in enumerate(events):
        now_inputs = frozenset(ev.get("inputs", ()))
        dt = ev.get("dt_ms")
        state_id = config[0]
        config, elapsed_ms, fired_id, expired = step_timed_scan(
            norm, config, elapsed_ms, now_inputs, dt, ev.get("expired", ()),
        )
        next_state, _, next_timers, next_counters = config
        history.append(dict(
            step=step_idx,
            prev_state=state_id,
            state=next_state,
            inputs=sorted(now_inputs),
            expired=sorted(expired),
            transition=fired_id,
            outputs=sorted(norm["states"][next_state]["outputs"]),
            timers=timer_dict(norm, next_timers),
            counters=counter_dict(norm, next_counters),
            dt_ms=dt,
        ))
    return history


def tracked_prev_inputs(norm_spec, extra_inputs=frozenset()):
    """提取所有在转移守卫（rising/falling/prev_*）或性质中依赖上一周期的输入子集，保持抽象完全精确。"""
    tracked = set(extra_inputs)
    for tr in norm_spec["transitions"]:
        g = tr["guard"]
        tracked |= g["rising"] | g["falling"] | g["prev_all_true"] | g["prev_all_false"]
    return frozenset(tracked)


def legal_input_vectors(norm_spec, env_assumptions=()):
    """在环境约束下枚举所有合法输入组合（剔除物理不可能出现的输入组合）。"""
    names = norm_spec["inputs"]
    vectors = []
    for bits in itertools.product((False, True), repeat=len(names)):
        vec = frozenset(n for n, b in zip(names, bits) if b)
        if all(eval_expr(a["expr"], inputs=vec) for a in env_assumptions):
            vectors.append(vec)
    return vectors


def _state_legal_inputs(all_vectors, state_id, outputs, timer_map, counters, state_assumptions):
    if not state_assumptions:
        return all_vectors
    return [
        vec for vec in all_vectors
        if all(
            eval_expr(a["expr"], state=state_id, outputs=outputs, inputs=vec, timers=timer_map, counters=counters)
            for a in state_assumptions
        )
    ]


def build_reachable_graph(norm_spec, env_assumptions=(), extra_prev_inputs=frozenset(), max_nodes=25000):
    """
    在环境约束下构造精确可达符号状态图：
    - 节点 node = (state_id, tracked_prev_inputs, timer_tuple, counter_tuple)
    - 边 edge = (src_node, dst_node, edge_info)
      其中 edge_info 包含 now_inputs, expired_timers, transition_id, started_timers, pre_timers。
    所有输入仅限满足 env_assumptions 的合法组合；定时器采用非确定性到期抽象（允许当前 running 的任意子集到期）。
    """
    input_only_assumptions = [a for a in env_assumptions if not a.get("state_dependent")]
    state_dep_assumptions = [a for a in env_assumptions if a.get("state_dependent")]

    base_vectors = legal_input_vectors(norm_spec, input_only_assumptions)
    prev_mask = tracked_prev_inputs(norm_spec, extra_prev_inputs)

    init_state, init_prev, init_timers, init_counters = initial_config(norm_spec)
    start_node = (init_state, init_prev & prev_mask, init_timers, init_counters)

    nodes = {start_node}
    edges = {start_node: []}
    parent = {start_node: None}
    queue = deque([start_node])
    truncated = False

    while queue:
        node = queue.popleft()
        state_id, prev_in, t_tuple, c_tuple = node
        outputs = norm_spec["states"][state_id]["outputs"]
        t_map = timer_dict(norm_spec, t_tuple)
        running_ids = [tid for tid, st in zip(norm_spec["timer_order"], t_tuple) if st == TIMER_RUNNING]

        # 非确定性到期集合：running 定时器的所有子集
        expire_subsets = [frozenset()]
        for r in range(1, len(running_ids) + 1):
            for comb in itertools.combinations(running_ids, r):
                expire_subsets.append(frozenset(comb))

        allowed_inputs = _state_legal_inputs(
            base_vectors, state_id, outputs, t_map, counter_context(norm_spec, c_tuple), state_dep_assumptions,
        )
        node_edges = edges[node]

        for exp_set in expire_subsets:
            for now_in in allowed_inputs:
                next_state, next_timers, next_counters, fired_id, started, pre_map = step_scan(
                    norm_spec, state_id, prev_in, t_tuple, now_in, exp_set, counter_tuple=c_tuple,
                )
                dst_node = (next_state, now_in & prev_mask, next_timers, next_counters)
                info = dict(
                    inputs=now_in,
                    expired=exp_set,
                    transition=fired_id,
                    started=started,
                    pre_timers=pre_map,
                )
                node_edges.append((dst_node, info))
                if dst_node not in nodes:
                    if len(nodes) >= max_nodes:
                        truncated = True
                        continue
                    nodes.add(dst_node)
                    edges[dst_node] = []
                    parent[dst_node] = (node, info)
                    queue.append(dst_node)

    return dict(
        norm_spec=norm_spec,
        start=start_node,
        nodes=nodes,
        edges=edges,
        parent=parent,
        prev_mask=prev_mask,
        legal_input_count=len(base_vectors),
        truncated=truncated,
    )


def reconstruct_trace(graph, target_node, final_edge=None):
    """将从 start 到 target_node（及可选末尾违规边）的父指针链还原为人类可读的反例/见证轨迹。"""
    norm = graph["norm_spec"]
    chain = []
    cur = target_node
    while graph["parent"][cur] is not None:
        prev_node, info = graph["parent"][cur]
        chain.append((prev_node, cur, info))
        cur = prev_node
    chain.reverse()
    if final_edge is not None:
        chain.append(final_edge)

    trace = []
    for idx, (src, dst, info) in enumerate(chain):
        trace.append(dict(
            step=idx,
            from_state=src[0],
            to_state=dst[0],
            inputs=sorted(info["inputs"]),
            expired_timers=sorted(info["expired"]),
            transition=info["transition"],
            outputs=sorted(norm["states"][dst[0]]["outputs"]),
            timers=timer_dict(norm, dst[2]),
            counters=counter_dict(norm, dst[3]),
        ))
    return trace
