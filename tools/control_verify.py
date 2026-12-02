"""独立五维形式化验证器（安全不变式、合法输入可达性、功能响应、双层时间约束、需求覆盖硬门禁）。

本模块完全独立于任何具体控制模板，不包含按模式特判的硬编码参考模型。
"""
import heapq
from collections import deque
from .control_exec import (
    TIMER_RUNNING,
    build_reachable_graph,
    counter_context,
    counter_dict,
    reconstruct_trace,
    timer_dict,
)
from .control_spec import COUNTER_PREDICATES, canonical_hash, counter_reference, eval_expr, normalize_spec, validate_spec
from .control_hardware import hardware_errors, hardware_properties
from .motor_sizing import motor_pack_errors


def _edge_eval_kwargs(norm, src, dst, info):
    return dict(
        state=dst[0],
        outputs=norm["states"][dst[0]]["outputs"],
        prev_outputs=norm["states"][src[0]]["outputs"],
        inputs=info["inputs"],
        prev_inputs=src[1],
        timers=info["pre_timers"],
        counters=counter_context(norm, dst[3]),
    )


def _node_eval_kwargs(norm, node):
    return dict(
        state=node[0],
        outputs=norm["states"][node[0]]["outputs"],
        prev_outputs=frozenset(),
        inputs=frozenset(),
        prev_inputs=node[1],
        timers=timer_dict(norm, node[2]),
        counters=counter_context(norm, node[3]),
    )


def _collect_expr_references(expr, previous, counters):
    if not isinstance(expr, dict) or len(expr) != 1:
        return
    op, val = next(iter(expr.items()))
    if op in ("prev_input", "rising_input", "falling_input"):
        previous.add(val)
    elif op in COUNTER_PREDICATES:
        counters.add(counter_reference(op, val))
    elif op == "not":
        _collect_expr_references(val, previous, counters)
    elif op in ("and", "or", "implies", "not_both", "at_most_one") and isinstance(val, list):
        for sub in val:
            _collect_expr_references(sub, previous, counters)


def _collect_pack_references(pack):
    extra, counters = set(), set()
    for a in pack.get("environment_assumptions", []):
        _collect_expr_references(a.get("expr"), extra, counters)
    for prop in pack.get("properties", []):
        for key in ("expr", "target", "input_condition", "when", "trigger", "hold_assumptions",
                    "must_reach", "from_event", "to_event", "reset_on", "while_assumptions"):
            if key in prop:
                _collect_expr_references(prop[key], extra, counters)
    return frozenset(extra), counters


def _check_safety(graph, prop):
    norm = graph["norm_spec"]
    expr = prop["expr"]
    initial_only = prop["kind"] == "initial"

    # 初始态可以有独立于扫描行为的约束。
    if initial_only or prop.get("check_initial", False):
        start = graph["start"]
        if not eval_expr(expr, **_node_eval_kwargs(norm, start)):
            return dict(
                id=prop["id"],
                kind=prop["kind"],
                passed=False,
                reason_code="safety_violation",
                message=f"初始状态 {start[0]} 违反安全不变式 {prop['id']}",
                counterexample=[dict(
                    step=0,
                    from_state=start[0],
                    to_state=start[0],
                    inputs=[],
                    expired_timers=[],
                    transition=None,
                    outputs=sorted(norm["states"][start[0]]["outputs"]),
                    timers=timer_dict(norm, start[2]),
                    counters=counter_dict(norm, start[3]),
                )],
            )
        if initial_only:
            return dict(id=prop["id"], kind="initial", passed=True, reason_code="ok",
                        message="上电初始状态满足输出约束")

    # 2. 按 BFS 顺序检查所有可达边，确保返回的反例最短
    visited = {graph["start"]}
    queue = deque([graph["start"]])
    while queue:
        src = queue.popleft()
        for dst, info in graph["edges"][src]:
            if not eval_expr(expr, **_edge_eval_kwargs(norm, src, dst, info)):
                trace = reconstruct_trace(graph, src, final_edge=(src, dst, info))
                return dict(
                    id=prop["id"],
                    kind="safety",
                    passed=False,
                    reason_code="safety_violation",
                    message=f"在步骤 {len(trace) - 1}（{src[0]} -> {dst[0]}）违反安全不变式 {prop['id']}: {prop.get('description', '')}",
                    counterexample=trace,
                )
            if dst not in visited:
                visited.add(dst)
                queue.append(dst)

    return dict(
        id=prop["id"],
        kind="safety",
        passed=True,
        reason_code="ok",
        message="所有可达状态与转移均满足安全不变式",
    )


def _check_reachability(graph, prop):
    norm = graph["norm_spec"]
    target = prop["target"]
    extra_cond = prop.get("input_condition")

    # 按 BFS 寻找满足目标的最短合法输入轨迹
    start = graph["start"]
    if extra_cond is None and prop.get("allow_initial", False):
        if eval_expr(target, **_node_eval_kwargs(norm, start)):
            return dict(
                id=prop["id"],
                kind="reachability",
                passed=True,
                reason_code="ok",
                message="初始状态即满足可达目标",
                witness=[],
            )

    visited = {start}
    parent = {start: None}
    queue = deque([start])
    while queue:
        src = queue.popleft()
        for dst, info in graph["edges"][src]:
            kw = _edge_eval_kwargs(norm, src, dst, info)
            if extra_cond is not None and not eval_expr(extra_cond, **kw):
                continue
            if eval_expr(target, **kw):
                # 还原局部合法轨迹
                chain = [(src, dst, info)]
                cur = src
                while parent[cur] is not None:
                    pnode, pinfo = parent[cur]
                    chain.append((pnode, cur, pinfo))
                    cur = pnode
                chain.reverse()
                witness = [
                    dict(
                        step=i,
                        from_state=a[0],
                        to_state=b[0],
                        inputs=sorted(inf["inputs"]),
                        expired_timers=sorted(inf["expired"]),
                        transition=inf["transition"],
                        outputs=sorted(norm["states"][b[0]]["outputs"]),
                        timers=timer_dict(norm, b[2]),
                        counters=counter_dict(norm, b[3]),
                    )
                    for i, (a, b, inf) in enumerate(chain)
                ]
                return dict(
                    id=prop["id"],
                    kind="reachability",
                    passed=True,
                    reason_code="ok",
                    message=f"在合法输入约束下经 {len(witness)} 步可达",
                    witness=witness,
                )
            if dst not in visited:
                visited.add(dst)
                parent[dst] = (src, info)
                queue.append(dst)

    return dict(
        id=prop["id"],
        kind="reachability",
        passed=False,
        reason_code="unreachable_target",
        message=f"在合法输入约束下无法到达目标 {prop['id']}: {prop.get('description', '')}",
        counterexample=[],
    )


def _node_matches_when(norm, node, when_expr):
    return eval_expr(when_expr, **_node_eval_kwargs(norm, node))


def _check_response(graph, prop):
    """
    检查带环境假设的功能响应：
    - 必须先确认前置条件 when 可达（防空洞满足）；
    - 若 max_steps == 1：检查所有匹配 when 的可达状态在 trigger 边上必须立即满足 must_reach；
    - 若 max_steps > 1：在 hold_assumptions 下进行带定时器公平进展的有界响应验证（AF must_reach）。
    """
    norm = graph["norm_spec"]
    when_expr = prop["when"]
    trigger_expr = prop["trigger"]
    must_reach = prop["must_reach"]
    max_steps = int(prop.get("max_steps", 1))
    hold_expr = prop.get("hold_assumptions")

    # 1. 找到所有满足前置条件的可达节点（按 BFS 排序确保最短反例）
    ordered_nodes = []
    seen = {graph["start"]}
    q = deque([graph["start"]])
    while q:
        n = q.popleft()
        ordered_nodes.append(n)
        for dst, _ in graph["edges"][n]:
            if dst not in seen:
                seen.add(dst)
                q.append(dst)

    when_nodes = [n for n in ordered_nodes if _node_matches_when(norm, n, when_expr)]
    if not when_nodes:
        return dict(
            id=prop["id"],
            kind="response",
            passed=False,
            reason_code="response_precondition_unreachable",
            message=f"功能响应前置条件永不可达（防止空洞通过）: {prop['id']}",
            counterexample=[],
        )

    matched_triggers = 0
    if max_steps == 1:
        for src in when_nodes:
            for dst, info in graph["edges"][src]:
                kw = _edge_eval_kwargs(norm, src, dst, info)
                if not eval_expr(trigger_expr, **kw):
                    continue
                matched_triggers += 1
                if not eval_expr(must_reach, **kw):
                    trace = reconstruct_trace(graph, src, final_edge=(src, dst, info))
                    return dict(
                        id=prop["id"],
                        kind="response",
                        passed=False,
                        reason_code="response_violation",
                        message=f"单步功能响应 {prop['id']} 失败：{src[0]} -> {dst[0]} 未满足预期响应",
                        counterexample=trace,
                    )
        if matched_triggers == 0:
            return dict(
                id=prop["id"],
                kind="response",
                passed=False,
                reason_code="response_trigger_unmatched",
                message=f"在合法输入约束下未匹配到响应触发条件: {prop['id']}",
                counterexample=[],
            )
        return dict(
            id=prop["id"],
            kind="response",
            passed=True,
            reason_code="ok",
            message=f"已检查 {matched_triggers} 条触发转移，单步功能响应全部满足",
        )

    # max_steps > 1：带环境假设与定时器公平进展的有界响应
    # 从所有 trigger 后的节点出发，在 hold_assumptions 子图里执行定时器公平进展检查
    triggered_entries = []
    for src in when_nodes:
        for dst, info in graph["edges"][src]:
            kw = _edge_eval_kwargs(norm, src, dst, info)
            if eval_expr(trigger_expr, **kw):
                matched_triggers += 1
                if not eval_expr(must_reach, **kw):
                    triggered_entries.append((src, dst, info))

    if matched_triggers == 0:
        return dict(
            id=prop["id"],
            kind="response",
            passed=False,
            reason_code="response_trigger_unmatched",
            message=f"在合法输入约束下未匹配到响应触发条件: {prop['id']}",
            counterexample=[],
        )

    if not triggered_entries:
        return dict(
            id=prop["id"],
            kind="response",
            passed=True,
            reason_code="ok",
            message=f"触发即达成目标（共 {matched_triggers} 条触发转移）",
        )

    # 仅测试去重后的触发目标节点，保留最短前缀来源
    entry_map = {}
    for src, dst, info in triggered_entries:
        entry_map.setdefault(dst, (src, dst, info))

    def fair_next_edges(node):
        """
        在 hold_assumptions 下提取定时器公平推进边：
        - 对仍在等待的状态，以最短预设定时器的到期边表示公平推进。
        - 到期前改变状态或启动、重置定时器的边也可能发生，须纳入验证。
        """
        t_tuple = node[2]
        running = [tid for tid, st in zip(norm["timer_order"], t_tuple) if st == TIMER_RUNNING]
        if running:
            min_p = min(norm["timers"][tid]["preset_ms"] for tid in running)
            expected_exp = frozenset(tid for tid in running if norm["timers"][tid]["preset_ms"] == min_p)
        else:
            expected_exp = frozenset()

        result = []
        for nxt, inf in graph["edges"][node]:
            advances_before_expiry = not inf["expired"] and (nxt[0] != node[0] or inf["started"])
            if inf["expired"] != expected_exp and not advances_before_expiry:
                continue
            if hold_expr is not None:
                kw = _edge_eval_kwargs(norm, node, nxt, inf)
                if not eval_expr(hold_expr, **kw):
                    continue
            result.append((nxt, inf))
        return result

    # 针对每个 entry_node 在 max_steps 步内做公平路径必然到达检查（带反例路径提取）
    for entry_node, (trig_src, trig_dst, trig_info) in entry_map.items():
        # DFS/BFS 查找是否存在长度为 max_steps 仍未到达 must_reach 或进入无目标循环的公平路径
        memo_good = {}

        def find_bad_suffix(cur, depth, stack_set):
            cache_key = (cur, depth)
            if cache_key in memo_good:
                return None
            f_edges = fair_next_edges(cur)
            if not f_edges:
                return []  # 死锁：无合法持续边
            if depth >= max_steps:
                return []  # 超过步数上界仍未达成目标
            for nxt, inf in f_edges:
                kw = _edge_eval_kwargs(norm, cur, nxt, inf)
                if eval_expr(must_reach, **kw):
                    continue  # 该分支成功达成目标
                if nxt in stack_set:
                    return [(cur, nxt, inf)]  # 发现无法抵达目标的公平环
                bad = find_bad_suffix(nxt, depth + 1, stack_set | {nxt})
                if bad is not None:
                    return [(cur, nxt, inf)] + bad
            memo_good[cache_key] = True
            return None

        bad_suffix = find_bad_suffix(entry_node, 1, {entry_node})
        if bad_suffix is not None:
            prefix = reconstruct_trace(graph, trig_src, final_edge=(trig_src, trig_dst, trig_info))
            offset = len(prefix)
            for k, (a, b, inf) in enumerate(bad_suffix):
                prefix.append(dict(
                    step=offset + k,
                    from_state=a[0],
                    to_state=b[0],
                    inputs=sorted(inf["inputs"]),
                    expired_timers=sorted(inf["expired"]),
                    transition=inf["transition"],
                    outputs=sorted(norm["states"][b[0]]["outputs"]),
                    timers=timer_dict(norm, b[2]),
                    counters=counter_dict(norm, b[3]),
                ))
            return dict(
                id=prop["id"],
                kind="response",
                passed=False,
                reason_code="response_violation",
                message=f"有界功能响应 {prop['id']} 失败：在环境假设保持下存在无法到达目标的轨迹",
                counterexample=prefix,
            )

    return dict(
        id=prop["id"],
        kind="response",
        passed=True,
        reason_code="ok",
        message=f"在环境假设与定时器公平进展下，全部 {matched_triggers} 条触发入口均必然到达目标",
    )


def _expr_has_post_state_ops(expr):
    """判断谓词是否依赖转移后状态/输出（如 state_is、output、all_outputs_off）。"""
    if isinstance(expr, dict) and len(expr) == 1:
        op, val = next(iter(expr.items()))
        if op in ("state_is", "output", "all_outputs_off", "rising_output", "falling_output", "prev_output"):
            return True
        if op == "not":
            return _expr_has_post_state_ops(val)
        if op in ("and", "or", "implies", "not_both", "at_most_one") and isinstance(val, list):
            return any(_expr_has_post_state_ops(sub) for sub in val)
    return False


def _check_timing_min_delay(graph, prop):
    """
    第二层时间约束验证：Fresh-Timer Dijkstra 最短物理时间下界证明。
    仅当定时器在 from_event 发生之时或之后重新启动（idle -> running / reset），
    其到期事件才贡献 guaranteed min_dt = preset_ms；
    从而无需逐毫秒展开即可严密检出 preset_ms=0、preset_ms 偏小、绕过定时器或提前启动定时器等全部缺陷。
    """
    norm = graph["norm_spec"]
    from_event = prop["from_event"]
    to_event = prop["to_event"]
    min_ms = float(prop["min_ms"])
    reset_on = prop.get("reset_on")
    # 纯输入中止条件（如急停/失电/过载）优先豁免本拍，避免急停同拍断电被误判为正常顺序停机 0 ms 违规；
    # 依赖转移后状态/输出的 reset_on（如 not state_is(WAIT_1)）则在 to_event 之后判定，确保到达目标态不被提前截断。
    reset_is_input_abort = reset_on is not None and not _expr_has_post_state_ops(reset_on)
    require_pair = prop.get("require_reachable_pair", True)

    # 收集所有可达的 from_event 边作为 Dijkstra 源点
    starts = []
    seen_nodes = {graph["start"]}
    q = deque([graph["start"]])
    while q:
        src = q.popleft()
        for dst, info in graph["edges"][src]:
            kw = _edge_eval_kwargs(norm, src, dst, info)
            if eval_expr(from_event, **kw):
                # 若纯输入中止条件在本拍成立（如急停/故障同拍全断），豁免本拍，不作为正常延时起点或 0 ms 违规
                if not (reset_is_input_abort and eval_expr(reset_on, **kw)):
                    # 如果同一扫描周期内 from_event 与 to_event 同时发生 -> 0 ms 违规！
                    if eval_expr(to_event, **kw) and min_ms > 0:
                        trace = reconstruct_trace(graph, src, final_edge=(src, dst, info))
                        return dict(
                            id=prop["id"],
                            kind="timing",
                            passed=False,
                            reason_code="timing_min_delay_violated",
                            observed_min_ms=0.0,
                            required_min_ms=min_ms,
                            message=f"时间约束 {prop['id']} 失败：起止事件在同一扫描周期发生（最小间隔 0 ms < {min_ms:g} ms）",
                            counterexample=trace,
                        )
                    starts.append((src, dst, info))
            if dst not in seen_nodes:
                seen_nodes.add(dst)
                q.append(dst)

    if not starts:
        return dict(
            id=prop["id"],
            kind="timing",
            passed=False,
            reason_code="timing_source_unreachable",
            message=f"时间约束 {prop['id']} 起始事件永不可达（防空洞满足）",
            counterexample=[],
        )

    # Dijkstra 扩展状态：(node, fresh_timers_frozenset)
    dist = {}
    back = {}  # ext_state -> ("start", (src, dst, info)) | ("edge", prev_ext, (u, v, info))
    heap = []
    tie = 0

    for src, dst, info in starts:
        # 仅保留在 from_event 边上新启动且在 dst 中仍处于 running 的定时器
        dst_tmap = timer_dict(norm, dst[2])
        fresh = frozenset(tid for tid in info["started"] if dst_tmap.get(tid) == TIMER_RUNNING)
        ext = (dst, fresh)
        if ext not in dist:
            dist[ext] = 0.0
            back[ext] = ("start", (src, dst, info))
            heapq.heappush(heap, (0.0, tie, ext))
            tie += 1

    best_reach = None  # (delay_ms, ext, final_edge)

    while heap:
        d, _, ext = heapq.heappop(heap)
        if d > dist[ext] + 1e-9:
            continue
        u, fresh = ext
        for v, info in graph["edges"][u]:
            kw = _edge_eval_kwargs(norm, u, v, info)
            # 纯输入中止条件（急停/故障等）先于 to_event 豁免退出本计时窗口
            if reset_is_input_abort and eval_expr(reset_on, **kw):
                continue

            # 计算本边保证经过的最小物理时间增量
            dt = max((norm["timers"][tid]["preset_ms"] for tid in info["expired"] if tid in fresh), default=0.0)
            nd = d + dt

            if eval_expr(to_event, **kw):
                if best_reach is None or nd < best_reach[0]:
                    best_reach = (nd, ext, (u, v, info))
                if nd < min_ms - 1e-9:
                    # 立即还原反例轨迹
                    suffix = [(u, v, info)]
                    cur_ext = ext
                    while back[cur_ext][0] == "edge":
                        _, prev_ext, edge_item = back[cur_ext]
                        suffix.append(edge_item)
                        cur_ext = prev_ext
                    _, (f_src, f_dst, f_info) = back[cur_ext]
                    suffix.reverse()
                    trace = reconstruct_trace(graph, f_src, final_edge=(f_src, f_dst, f_info))
                    base_idx = len(trace)
                    for k, (a, b, inf) in enumerate(suffix):
                        trace.append(dict(
                            step=base_idx + k,
                            from_state=a[0],
                            to_state=b[0],
                            inputs=sorted(inf["inputs"]),
                            expired_timers=sorted(inf["expired"]),
                            transition=inf["transition"],
                            outputs=sorted(norm["states"][b[0]]["outputs"]),
                            timers=timer_dict(norm, b[2]),
                            counters=counter_dict(norm, b[3]),
                        ))
                    return dict(
                        id=prop["id"],
                        kind="timing",
                        passed=False,
                        reason_code="timing_min_delay_violated",
                        observed_min_ms=nd,
                        required_min_ms=min_ms,
                        message=(
                            f"时间约束 {prop['id']} 失败：最小可保证间隔为 {nd:g} ms，"
                            f"低于要求下限 {min_ms:g} ms"
                        ),
                        counterexample=trace,
                    )
                continue

            # 含转移后状态/输出判定的 reset_on（如 not state_is(WAIT_1)）在未命中 to_event 时中止传播
            if not reset_is_input_abort and reset_on is not None and eval_expr(reset_on, **kw):
                continue

            v_tmap = timer_dict(norm, v[2])
            next_fresh = frozenset(
                tid for tid in ((fresh - info["expired"]) | info["started"])
                if v_tmap.get(tid) == TIMER_RUNNING
            )
            nxt_ext = (v, next_fresh)
            if nd + 1e-9 < dist.get(nxt_ext, float("inf")):
                dist[nxt_ext] = nd
                back[nxt_ext] = ("edge", ext, (u, v, info))
                heapq.heappush(heap, (nd, tie, nxt_ext))
                tie += 1

    if best_reach is None:
        if require_pair:
            return dict(
                id=prop["id"],
                kind="timing",
                passed=False,
                reason_code="timing_target_unreachable",
                message=f"时间约束 {prop['id']} 目标事件从起始事件不可达（防空洞满足）",
                counterexample=[],
            )
        return dict(
            id=prop["id"],
            kind="timing",
            passed=True,
            reason_code="ok",
            observed_min_ms=None,
            required_min_ms=min_ms,
            message="目标事件不可达且允许空洞满足",
        )

    return dict(
        id=prop["id"],
        kind="timing",
        passed=True,
        reason_code="ok",
        observed_min_ms=best_reach[0],
        required_min_ms=min_ms,
        message=f"所有可达路径最小可保证时间间隔为 {best_reach[0]:g} ms >= {min_ms:g} ms",
    )


def _check_timing_max_timeout(graph, prop):
    """检查故障/等待超时约束：在 while_assumptions 持续成立时，系统须在 <= max_ms（且 >= min_ms）内进入 must_reach。"""
    norm = graph["norm_spec"]
    from_event = prop["from_event"]
    while_expr = prop["while_assumptions"]
    must_reach = prop["must_reach"]
    max_ms = float(prop["max_ms"])
    min_ms = float(prop.get("min_ms", 0.0))
    max_steps = int(prop.get("max_steps", 8))

    # 找所有触发 from_event 的可达边
    entries = {}
    seen = {graph["start"]}
    q = deque([graph["start"]])
    while q:
        src = q.popleft()
        for dst, info in graph["edges"][src]:
            kw = _edge_eval_kwargs(norm, src, dst, info)
            if eval_expr(from_event, **kw):
                entries.setdefault(dst, (src, dst, info))
            if dst not in seen:
                seen.add(dst)
                q.append(dst)

    if not entries:
        return dict(
            id=prop["id"],
            kind="timing",
            passed=False,
            reason_code="timing_source_unreachable",
            message=f"超时约束 {prop['id']} 起始事件永不可达",
            counterexample=[],
        )

    observed_max = 0.0
    observed_min = float("inf")

    # 1. 若设定了 min_ms > 0，先用 Fresh-Timer Dijkstra 检查在持续 while_assumptions 下是否存在 < min_ms 过早跳停（例如 0 ms 误跳停）
    if min_ms > 0:
        dist = {}
        back = {}
        heap = []
        tie = 0
        for entry_node, (f_src, f_dst, f_info) in entries.items():
            if eval_expr(must_reach, **_node_eval_kwargs(norm, entry_node)):
                trace = reconstruct_trace(graph, f_src, final_edge=(f_src, f_dst, f_info))
                return dict(
                    id=prop["id"],
                    kind="timing",
                    passed=False,
                    reason_code="timing_timeout_violated",
                    observed_ms=0.0,
                    min_ms=min_ms,
                    max_ms=max_ms,
                    message=f"超时约束 {prop['id']} 过早触发（0 ms < 下限 {min_ms:g} ms）",
                    counterexample=trace,
                )
            tmap = timer_dict(norm, entry_node[2])
            fresh = frozenset(tid for tid in f_info["started"] if tmap.get(tid) == TIMER_RUNNING)
            ext = (entry_node, fresh)
            if ext not in dist:
                dist[ext] = 0.0
                back[ext] = ("start", (f_src, f_dst, f_info))
                heapq.heappush(heap, (0.0, tie, ext))
                tie += 1

        while heap:
            d, _, ext = heapq.heappop(heap)
            if d > dist[ext] + 1e-9 or d >= min_ms - 1e-9:
                continue
            u, fresh = ext
            for v, inf in graph["edges"][u]:
                kw = _edge_eval_kwargs(norm, u, v, inf)
                if not eval_expr(while_expr, **kw):
                    continue
                dt = max((norm["timers"][tid]["preset_ms"] for tid in inf["expired"] if tid in fresh), default=0.0)
                nd = d + dt
                if eval_expr(must_reach, **kw):
                    if nd < min_ms - 1e-9:
                        suffix = [(u, v, inf)]
                        cur_ext = ext
                        while back[cur_ext][0] == "edge":
                            _, prev_ext, edge_item = back[cur_ext]
                            suffix.append(edge_item)
                            cur_ext = prev_ext
                        _, (f_src, f_dst, f_info) = back[cur_ext]
                        suffix.reverse()
                        trace = reconstruct_trace(graph, f_src, final_edge=(f_src, f_dst, f_info))
                        base_idx = len(trace)
                        for k, (a, b, ei) in enumerate(suffix):
                            trace.append(dict(
                                step=base_idx + k,
                                from_state=a[0],
                                to_state=b[0],
                                inputs=sorted(ei["inputs"]),
                                expired_timers=sorted(ei["expired"]),
                                transition=ei["transition"],
                                outputs=sorted(norm["states"][b[0]]["outputs"]),
                                timers=timer_dict(norm, b[2]),
                                counters=counter_dict(norm, b[3]),
                            ))
                        return dict(
                            id=prop["id"],
                            kind="timing",
                            passed=False,
                            reason_code="timing_timeout_violated",
                            observed_ms=nd,
                            min_ms=min_ms,
                            max_ms=max_ms,
                            message=(
                                f"超时约束 {prop['id']} 过早触发：持续未收到反馈时仅 {nd:g} ms"
                                f"（< 下限 {min_ms:g} ms）即跳停，未能等待定时器超时窗口"
                            ),
                            counterexample=trace,
                        )
                    continue
                v_tmap = timer_dict(norm, v[2])
                next_fresh = frozenset(
                    tid for tid in ((fresh - inf["expired"]) | inf["started"])
                    if v_tmap.get(tid) == TIMER_RUNNING
                )
                nxt_ext = (v, next_fresh)
                if nd + 1e-9 < dist.get(nxt_ext, float("inf")):
                    dist[nxt_ext] = nd
                    back[nxt_ext] = ("edge", ext, (u, v, inf))
                    heapq.heappush(heap, (nd, tie, nxt_ext))
                    tie += 1

    # 2. 沿定时器公平进展追踪持续 while_assumptions 下的所有超时上界路径（<= max_ms）
    for entry_node, (f_src, f_dst, f_info) in entries.items():
        if eval_expr(must_reach, **_node_eval_kwargs(norm, entry_node)):
            observed_min = min(observed_min, 0.0)
            continue

        stack = [(entry_node, 0.0, 0, {entry_node}, [])]
        while stack:
            cur, elapsed, depth, path_set, suffix = stack.pop()
            t_tuple = cur[2]
            running = [tid for tid, st in zip(norm["timer_order"], t_tuple) if st == TIMER_RUNNING]
            if running:
                min_p = min(norm["timers"][tid]["preset_ms"] for tid in running)
                expected_exp = frozenset(tid for tid in running if norm["timers"][tid]["preset_ms"] == min_p)
                step_dt = min_p
            else:
                expected_exp = frozenset()
                step_dt = 0.0

            matching = []
            for nxt, inf in graph["edges"][cur]:
                if inf["expired"] != expected_exp:
                    continue
                if eval_expr(while_expr, **_edge_eval_kwargs(norm, cur, nxt, inf)):
                    matching.append((nxt, inf))

            if not matching:
                trace = reconstruct_trace(graph, f_src, final_edge=(f_src, f_dst, f_info))
                return dict(
                    id=prop["id"],
                    kind="timing",
                    passed=False,
                    reason_code="timing_timeout_violated",
                    message=f"超时约束 {prop['id']} 下无持续匹配边",
                    counterexample=trace,
                )

            for nxt, inf in matching:
                new_elapsed = elapsed + step_dt
                new_suffix = suffix + [(cur, nxt, inf)]
                kw = _edge_eval_kwargs(norm, cur, nxt, inf)
                if eval_expr(must_reach, **kw):
                    observed_max = max(observed_max, new_elapsed)
                    observed_min = min(observed_min, new_elapsed)
                    if new_elapsed > max_ms + 1e-9 or new_elapsed < min_ms - 1e-9:
                        trace = reconstruct_trace(graph, f_src, final_edge=(f_src, f_dst, f_info))
                        base_idx = len(trace)
                        for k, (a, b, ei) in enumerate(new_suffix):
                            trace.append(dict(
                                step=base_idx + k,
                                from_state=a[0],
                                to_state=b[0],
                                inputs=sorted(ei["inputs"]),
                                expired_timers=sorted(ei["expired"]),
                                transition=ei["transition"],
                                outputs=sorted(norm["states"][b[0]]["outputs"]),
                                timers=timer_dict(norm, b[2]),
                                counters=counter_dict(norm, b[3]),
                            ))
                        return dict(
                            id=prop["id"],
                            kind="timing",
                            passed=False,
                            reason_code="timing_timeout_violated",
                            observed_ms=new_elapsed,
                            max_ms=max_ms,
                            min_ms=min_ms,
                            message=f"超时约束 {prop['id']} 超出区间 [{min_ms:g}, {max_ms:g}] ms（实测 {new_elapsed:g} ms）",
                            counterexample=trace,
                        )
                    continue
                if nxt in path_set or depth + 1 >= max_steps or new_elapsed > max_ms + 1e-9:
                    trace = reconstruct_trace(graph, f_src, final_edge=(f_src, f_dst, f_info))
                    base_idx = len(trace)
                    for k, (a, b, ei) in enumerate(new_suffix):
                        trace.append(dict(
                            step=base_idx + k,
                            from_state=a[0],
                            to_state=b[0],
                            inputs=sorted(ei["inputs"]),
                            expired_timers=sorted(ei["expired"]),
                            transition=ei["transition"],
                            outputs=sorted(norm["states"][b[0]]["outputs"]),
                            timers=timer_dict(norm, b[2]),
                            counters=counter_dict(norm, b[3]),
                        ))
                    return dict(
                        id=prop["id"],
                        kind="timing",
                        passed=False,
                        reason_code="timing_timeout_violated",
                        message=f"超时约束 {prop['id']} 失败：持续故障条件下未在 {max_ms:g} ms 内进入安全状态",
                        counterexample=trace,
                    )
                stack.append((nxt, new_elapsed, depth + 1, path_set | {nxt}, new_suffix))

    return dict(
        id=prop["id"],
        kind="timing",
        passed=True,
        reason_code="ok",
        observed_max_ms=observed_max,
        observed_min_ms=0.0 if observed_min == float("inf") else observed_min,
        message=f"超时动作在 [{min_ms:g}, {max_ms:g}] ms 内必然进入安全态",
    )


def _check_timing(graph, prop):
    subtype = prop.get("subtype", "min_delay_between")
    if subtype == "min_delay_between":
        return _check_timing_min_delay(graph, prop)
    if subtype == "max_timeout_to":
        return _check_timing_max_timeout(graph, prop)
    raise ValueError(f"不支持的时间约束子类型: {subtype}")


def verify_spec(spec, property_pack, max_nodes=25000):
    """
    独立五维验证主入口：
    1. 规格 Schema 静态校验
    2. 外部接口信号完整性校验
    3. 环境约束下的可达符号图构建
    4. 安全不变式 / 合法输入可达性 / 功能响应 / 双层时间约束独立检验
    5. 需求覆盖硬门禁（关键安全需求未转化为可检查性质直接阻断通过）
    """
    pack_sha = canonical_hash(property_pack)
    schema_errors = validate_spec(spec)
    if schema_errors:
        return dict(
            passed=False,
            status="fail",
            reason_codes=["schema_error"],
            schema_errors=schema_errors,
            interface_errors=[],
            property_results=[],
            requirement_coverage=[],
            pack_sha256=pack_sha,
            spec_sha256=canonical_hash(spec) if isinstance(spec, dict) else None,
        )

    norm = normalize_spec(spec)
    interface_errors = []
    req_in = set(property_pack.get("required_inputs", ()))
    req_out = set(property_pack.get("required_outputs", ()))
    missing_in = sorted(req_in - set(norm["inputs"]))
    missing_out = sorted(req_out - set(norm["outputs"]))
    extra_out = sorted(set(norm["outputs"]) - req_out)
    if missing_in:
        interface_errors.append(f"缺少必需输入信号: {', '.join(missing_in)}")
    if missing_out:
        interface_errors.append(f"缺少必需输出信号: {', '.join(missing_out)}")
    if extra_out:
        interface_errors.append(f"性质包未登记的输出信号: {', '.join(extra_out)}")
    if "hardware" in property_pack:
        interface_errors.extend(hardware_errors(property_pack))
        extra_in = sorted(set(norm["inputs"]) - req_in)
        if extra_in:
            interface_errors.append("候选规格包含未经审核的设备输入信号: " + ", ".join(extra_in))
    interface_errors.extend(motor_pack_errors(property_pack))
    try:
        extra_prev, counter_refs = _collect_pack_references(property_pack)
        missing_counters = sorted(counter_refs - norm["counters"].keys())
        if missing_counters:
            interface_errors.append("缺少验收性质引用的计数器: " + ", ".join(missing_counters))
    except (ValueError, TypeError) as exc:
        interface_errors.append(str(exc))
    if interface_errors:
        return dict(
            passed=False,
            status="fail",
            reason_codes=["interface_mismatch"],
            schema_errors=[],
            interface_errors=interface_errors,
            property_results=[],
            requirement_coverage=[],
            pack_sha256=pack_sha,
            spec_sha256=norm["sha256"],
        )

    graph = build_reachable_graph(
        norm,
        env_assumptions=property_pack.get("environment_assumptions", ()),
        extra_prev_inputs=extra_prev,
        max_nodes=max_nodes,
    )
    if graph["truncated"]:
        return dict(
            passed=False,
            status="fail",
            reason_codes=["state_space_truncated"],
            schema_errors=[],
            interface_errors=[],
            property_results=[],
            requirement_coverage=[],
            pack_sha256=pack_sha,
            spec_sha256=norm["sha256"],
            stats=dict(reachable_nodes=len(graph["nodes"]), legal_inputs=graph["legal_input_count"]),
        )

    prop_results = []
    by_prop_id = {}
    for prop in property_pack.get("properties", []):
        kind = prop["kind"]
        if kind in ("safety", "initial"):
            res = _check_safety(graph, prop)
        elif kind == "reachability":
            res = _check_reachability(graph, prop)
        elif kind == "response":
            res = _check_response(graph, prop)
        elif kind == "timing":
            res = _check_timing(graph, prop)
        else:
            raise ValueError(f"不支持的性质类型: {kind}")
        prop_results.append(res)
        by_prop_id[prop["id"]] = res

    if "hardware" in property_pack:
        prop_results.extend(_check_safety(graph, prop) for prop in hardware_properties(property_pack["hardware"]))

    # 5. 需求覆盖硬门禁
    coverage_rows = []
    coverage_failure_codes = []
    for req in property_pack.get("requirements", []):
        rid = req["id"]
        quote = (req.get("quote") or "").strip()
        crit = req.get("criticality", "functional")
        pids = list(req.get("property_ids") or [])
        valid_pids = [pid for pid in pids if pid in by_prop_id]

        if not quote or not pids or len(valid_pids) != len(pids):
            status = "unverified"
            reason = "缺少原文引用或未映射有效可检查性质"
            coverage_failure_codes.append(
                "uncovered_safety_requirement" if crit == "safety" else "uncovered_requirement"
            )
        elif all(by_prop_id[pid]["passed"] for pid in valid_pids):
            status = "pass"
            reason = "全部映射性质验证通过"
        else:
            status = "fail"
            failed_pids = [pid for pid in valid_pids if not by_prop_id[pid]["passed"]]
            reason = "以下映射性质未通过: " + ", ".join(failed_pids)

        coverage_rows.append(dict(
            id=rid,
            criticality=crit,
            quote=quote,
            property_ids=pids,
            status=status,
            reason=reason,
        ))

    reason_codes = []
    for res in prop_results:
        if not res["passed"] and res["reason_code"] not in reason_codes:
            reason_codes.append(res["reason_code"])
    for code in coverage_failure_codes:
        if code not in reason_codes:
            reason_codes.append(code)

    all_props_ok = all(r["passed"] for r in prop_results)
    all_reqs_ok = all(r["status"] == "pass" for r in coverage_rows)
    passed = all_props_ok and all_reqs_ok and len(prop_results) > 0

    return dict(
        passed=passed,
        status="pass" if passed else "fail",
        reason_codes=reason_codes,
        schema_errors=[],
        interface_errors=[],
        property_results=prop_results,
        requirement_coverage=coverage_rows,
        pack_sha256=pack_sha,
        spec_sha256=norm["sha256"],
        stats=dict(
            reachable_nodes=len(graph["nodes"]),
            legal_inputs=graph["legal_input_count"],
            properties_checked=len(prop_results),
            requirements_total=len(coverage_rows),
            requirements_passed=sum(1 for r in coverage_rows if r["status"] == "pass"),
        ),
    )
