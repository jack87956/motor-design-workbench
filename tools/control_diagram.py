"""模型驱动的通用控制状态机 SVG 绘图器（零模板特判，直接由声明式 control_spec 生成）。"""
import math
from xml.etree import ElementTree as ET

from .control_spec import normalize_spec


def _el(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


def _guard_summary(tr):
    guard = tr["guard"]
    parts = []
    if guard["rising"]:
        parts.append("↑" + ",".join(sorted(guard["rising"])))
    if guard["falling"]:
        parts.append("↓" + ",".join(sorted(guard["falling"])))
    if guard["timers_done"]:
        parts.append("✓" + ",".join(sorted(guard["timers_done"])))
    for key, prefix in (("counters_done", "✓"), ("counters_not_done", "未满 ")):
        if guard[key]:
            parts.append(prefix + ",".join(sorted(guard[key])))
    if guard["any_false"]:
        parts.append("¬(" + "∧".join(sorted(guard["any_false"])) + ")")
    if guard["any_true"]:
        parts.append("(" + "∨".join(sorted(guard["any_true"])) + ")")
    if guard["all_true"]:
        # 避免过长，优先展示非电源类关键条件或精简展示
        items = sorted(guard["all_true"])
        parts.append("&".join(items[:4]) + ("…" if len(items) > 4 else ""))
    if guard["all_false"]:
        parts.append("!" + ",!".join(sorted(guard["all_false"])))
    text = " ".join(parts) if parts else "always"
    text = text if len(text) <= 36 else text[:35] + "…"
    actions = ["+" + cid for cid in sorted(tr["inc_counters"])]
    actions += ["↺" + cid for cid in sorted(tr["reset_counters"])]
    return " ".join([text, *actions])


def draw_state_machine(spec):
    """根据任意合法 control_spec 绘制状态机转移 SVG，并绑定 data-spec-sha256。"""
    norm = normalize_spec(spec)
    states = norm["state_order"]
    n = len(states)
    box_w, box_h = 196, 86
    cols = min(max(n, 1), 3)
    rows = math.ceil(n / cols)
    h_gap, v_gap = 120, 125
    margin_x, margin_y = 60, 118

    global_tr = [t for t in norm["transitions"] if len(t["from_states"]) == n and n > 1]
    local_tr = [t for t in norm["transitions"] if t not in global_tr]

    width = max(860, margin_x * 2 + cols * box_w + max(0, cols - 1) * h_gap)
    extra_footer = 36 + len(global_tr) * 24
    height = max(360, margin_y + rows * box_h + max(0, rows - 1) * v_gap + 70 + extra_footer)

    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=str(width),
        height=str(height),
        viewBox=f"0 0 {width} {height}",
        attrib={"data-spec-sha256": norm["sha256"], "data-spec-name": norm["name"]},
    )
    _el(root, "style").text = (
        "text{font:13px 'Microsoft YaHei',sans-serif;fill:#173248}"
        ".title{font-size:20px;font-weight:bold}"
        ".sub{font-size:12px;fill:#4d687d}"
        ".state-box{fill:#f7fbff;stroke:#245072;stroke-width:2}"
        ".state-init{fill:#edf7f1;stroke:#1d6f42;stroke-width:2.6}"
        ".state-name{font-size:14px;font-weight:bold;fill:#102a43}"
        ".state-out{font-size:12px;fill:#1d5b8c}"
        ".state-tmr{font-size:11px;fill:#8a4b08}"
        ".edge{fill:none;stroke:#385b74;stroke-width:1.7}"
        ".edge-safety{fill:none;stroke:#b42318;stroke-width:1.8;stroke-dasharray:5,3}"
        ".edge-lbl{font-size:11px;fill:#22384a}"
        ".banner{fill:#fff5f5;stroke:#e5a5a5;stroke-width:1.2}"
    )
    defs = _el(root, "defs")
    for mid, color in (("arrow", "#385b74"), ("arrow-safe", "#b42318")):
        mk = _el(defs, "marker", id=mid, viewBox="0 0 10 10", refX="9", refY="5",
                 markerWidth="7", markerHeight="7", orient="auto-start-reverse")
        _el(mk, "path", d="M 0 1 L 10 5 L 0 9 z", fill=color)

    _el(root, "rect", width=width, height=height, fill="white")
    t1 = _el(root, "text", x=24, y=32, **{"class": "title"})
    t1.text = f"声明式控制状态机 · {norm['name']}"
    t2 = _el(root, "text", x=24, y=54, **{"class": "sub"})
    t2.text = (
        f"输入 {len(norm['inputs'])} · 输出 {len(norm['outputs'])} · "
        f"定时器 {len(norm['timer_order'])} · 计数器 {len(norm['counter_order'])} · "
        f"状态 {n} · 转移 {len(norm['transitions'])} · "
        f"SHA256 {norm['sha256'][:12]}"
    )

    # 计算状态节点中心坐标
    centers = {}
    for idx, sid in enumerate(states):
        r, c = divmod(idx, cols)
        cx = margin_x + c * (box_w + h_gap) + box_w / 2.0
        cy = margin_y + r * (box_h + v_gap) + box_h / 2.0
        centers[sid] = (cx, cy)

    # 先绘转移边（位于状态框底层）
    edge_group = _el(root, "g", id="transitions")
    pair_counts = {}
    for tr in local_tr:
        for src in sorted(tr["from_states"]):
            dst = tr["to"]
            if src == dst:
                if tr["inc_counters"] or tr["reset_counters"]:
                    x, y = centers[src]
                    top = y - box_h / 2
                    _el(edge_group, "path", d=f"M {x-50} {top} Q {x} {top-72} {x+50} {top}",
                        **{"class": "edge", "marker-end": "url(#arrow)", "data-transition": tr["id"], "data-from": src})
                    lbl = _el(edge_group, "text", x=x, y=top-41,
                              **{"class": "edge-lbl", "text-anchor": "middle", "data-transition": tr["id"], "data-from": src})
                    lbl.text = f"[p{tr['priority']}] {_guard_summary(tr)}"
                continue
            key = (src, dst)
            rev_exists = any(dst in t2["from_states"] and t2["to"] == src for t2 in local_tr)
            seq = pair_counts.get(key, 0)
            pair_counts[key] = seq + 1

            x1, y1 = centers[src]
            x2, y2 = centers[dst]
            dx, dy = x2 - x1, y2 - y1
            dist = max(math.hypot(dx, dy), 1.0)
            ux, uy = dx / dist, dy / dist

            # 从源框边缘出发到目标框边缘
            sx = x1 + ux * (box_w / 2.0 if abs(ux) * box_h >= abs(uy) * box_w else (box_h / 2.0) * abs(ux / max(abs(uy), 1e-6)))
            sy = y1 + uy * (box_h / 2.0 if abs(uy) * box_w >= abs(ux) * box_h else (box_w / 2.0) * abs(uy / max(abs(ux), 1e-6)))
            ex = x2 - ux * (box_w / 2.0 if abs(ux) * box_h >= abs(uy) * box_w else (box_h / 2.0) * abs(ux / max(abs(uy), 1e-6)))
            ey = y2 - uy * (box_h / 2.0 if abs(uy) * box_w >= abs(ux) * box_h else (box_w / 2.0) * abs(uy / max(abs(ux), 1e-6)))

            # 法向量偏移避免重边和双向边重叠
            nx, ny = -uy, ux
            curve = (28.0 if rev_exists else 0.0) + seq * 24.0
            mx = (sx + ex) / 2.0 + nx * curve
            my = (sy + ey) / 2.0 + ny * curve

            is_safe = tr["priority"] <= 2
            cls = "edge-safety" if is_safe else "edge"
            mk_id = "url(#arrow-safe)" if is_safe else "url(#arrow)"
            _el(
                edge_group,
                "path",
                d=f"M {sx:.1f} {sy:.1f} Q {mx:.1f} {my:.1f} {ex:.1f} {ey:.1f}",
                **{"class": cls, "marker-end": mk_id, "data-transition": tr["id"], "data-from": src},
            )
            lbl = _el(edge_group, "text", x=f"{mx:.1f}", y=f"{my - 5:.1f}",
                      **{"class": "edge-lbl", "text-anchor": "middle", "data-transition": tr["id"], "data-from": src})
            lbl.text = f"[p{tr['priority']}] {_guard_summary(tr)}"

    # 绘制状态节点
    state_group = _el(root, "g", id="states")
    for sid in states:
        cx, cy = centers[sid]
        x, y = cx - box_w / 2.0, cy - box_h / 2.0
        st = norm["states"][sid]
        is_init = sid == norm["initial_state"]
        g = _el(state_group, "g", **{"data-state": sid})
        _el(g, "rect", x=f"{x:.1f}", y=f"{y:.1f}", width=box_w, height=box_h, rx="10",
            **{"class": "state-init" if is_init else "state-box"})
        name_el = _el(g, "text", x=f"{cx:.1f}", y=f"{y + 24:.1f}", **{"class": "state-name", "text-anchor": "middle"})
        name_el.text = f"● {sid}" if is_init else sid

        outs = ", ".join(sorted(st["outputs"])) if st["outputs"] else "ALL OFF"
        out_el = _el(g, "text", x=f"{cx:.1f}", y=f"{y + 48:.1f}", **{"class": "state-out", "text-anchor": "middle"})
        out_el.text = f"OUT: {outs}"

        if st["active_timers"]:
            tmr_desc = ", ".join(
                f"{tid}({norm['timers'][tid]['preset_ms']:g}ms)" for tid in sorted(st["active_timers"])
            )
            tmr_el = _el(g, "text", x=f"{cx:.1f}", y=f"{y + 70:.1f}", **{"class": "state-tmr", "text-anchor": "middle"})
            tmr_el.text = f"TMR: {tmr_desc}"
        else:
            tmr_el = _el(g, "text", x=f"{cx:.1f}", y=f"{y + 70:.1f}", **{"class": "sub", "text-anchor": "middle"})
            tmr_el.text = "初始安全态" if is_init else "无运行定时器"

    # 全局安全复位横幅（from="*"）
    banner_y = height - extra_footer - 12
    _el(root, "rect", x=24, y=banner_y, width=width - 48, height=extra_footer, rx="6", **{"class": "banner"})
    bh = _el(root, "text", x=36, y=banner_y + 22, **{"class": "state-name"})
    bh.text = "全局高优先安全复位规则（任意状态触发）："
    if global_tr:
        for i, tr in enumerate(global_tr):
            line = _el(root, "text", x=44, y=banner_y + 44 + i * 22, **{"class": "edge-lbl", "data-transition": tr["id"]})
            line.text = f"• [p{tr['priority']}] {tr['id']}：{_guard_summary(tr)}  →  {tr['to']}"
    else:
        line = _el(root, "text", x=44, y=banner_y + 44, **{"class": "sub"})
        line.text = "（无通配全局转移，所有安全复位均显式标注于状态边）"

    return ET.tostring(root, encoding="unicode")
