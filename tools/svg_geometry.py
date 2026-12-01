"""独立解析 SVG 符号几何与导线拓扑，不依赖绘图端符号定义。"""
import math
import re

TOL = 1e-3
NS = "{http://www.w3.org/2000/svg}"
TOKEN_RE = re.compile(r"[MLHVZmlhvz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
TRANSLATE_RE = re.compile(
    r"^\s*translate\(\s*([-+]?(?:\d+\.?\d*|\.\d+))(?:\s*[\s,]\s*([-+]?(?:\d+\.?\d*|\.\d+)))?\s*\)\s*$"
)


def parse_translate(value):
    if value is None or not value.strip():
        return 0.0, 0.0
    m = TRANSLATE_RE.match(value)
    if not m:
        raise ValueError(f"不支持的 transform: {value}")
    return float(m.group(1)), float(m.group(2) or 0.0)


def parse_path_segments(d, transform=None):
    if not d or not d.strip():
        raise ValueError("空路径")
    tx, ty = parse_translate(transform)
    tokens = TOKEN_RE.findall(d)
    if not tokens:
        raise ValueError("路径无有效命令")
    # Confirm no unsupported commands or garbage characters were skipped.
    cleaned = re.sub(r"[\s,]+", "", d)
    if "".join(tokens) != cleaned:
        raise ValueError("路径包含不支持的命令或字符")

    idx = 0
    cmd = None
    cx = cy = 0.0
    sx = sy = 0.0
    segments = []

    def read_num():
        nonlocal idx
        if idx >= len(tokens):
            raise ValueError("路径参数不足")
        val = float(tokens[idx])
        if not math.isfinite(val):
            raise ValueError("路径包含非有限数值")
        idx += 1
        return val

    def add_seg(x1, y1, x2, y2):
        if math.hypot(x2 - x1, y2 - y1) > TOL:
            segments.append(((x1 + tx, y1 + ty), (x2 + tx, y2 + ty)))

    while idx < len(tokens):
        tok = tokens[idx]
        if tok.isalpha():
            cmd = tok
            idx += 1
            if cmd in ("Z", "z"):
                add_seg(cx, cy, sx, sy)
                cx, cy = sx, sy
                continue
        elif cmd is None:
            raise ValueError("路径必须以命令开头")

        if cmd in ("M", "m"):
            x, y = read_num(), read_num()
            if cmd == "m":
                x, y = cx + x, cy + y
            cx, cy = x, y
            sx, sy = x, y
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l"):
            x, y = read_num(), read_num()
            if cmd == "l":
                x, y = cx + x, cy + y
            add_seg(cx, cy, x, y)
            cx, cy = x, y
        elif cmd in ("H", "h"):
            x = read_num()
            if cmd == "h":
                x = cx + x
            add_seg(cx, cy, x, cy)
            cx = x
        elif cmd in ("V", "v"):
            y = read_num()
            if cmd == "v":
                y = cy + y
            add_seg(cx, cy, cx, y)
            cy = y
        else:
            raise ValueError(f"不支持的路径命令: {cmd}")
    if not segments:
        raise ValueError("路径未形成有效线段")
    return segments


def parse_points(raw):
    if not raw or not raw.strip():
        raise ValueError("导线缺少坐标点")
    pts = []
    for token in raw.strip().split():
        parts = token.split(",")
        if len(parts) != 2:
            raise ValueError(f"无效点坐标: {token}")
        x, y = float(parts[0]), float(parts[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"非有限坐标: {token}")
        pts.append((x, y))
    if len(pts) < 2:
        raise ValueError("导线顶点数不足")
    return pts


def close_pt(a, b, tol=TOL):
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= tol


def point_to_segment_distance(pt, seg):
    (x1, y1), (x2, y2) = seg
    px, py = pt
    dx, dy = x2 - x1, y2 - y1
    len2 = dx * dx + dy * dy
    if len2 <= TOL * TOL:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def point_on_segment_param(pt, seg, tol=TOL):
    """若点落在线段上返回参数 t in [0, 1]，否则返回 None。"""
    if point_to_segment_distance(pt, seg) > tol:
        return None
    (x1, y1), (x2, y2) = seg
    dx, dy = x2 - x1, y2 - y1
    len2 = dx * dx + dy * dy
    if len2 <= tol * tol:
        return 0.0
    t = ((pt[0] - x1) * dx + (pt[1] - y1) * dy) / len2
    return max(0.0, min(1.0, t))


def segment_relation(s1, s2, tol=TOL):
    """
    判定两条线段的关系，返回 (kind, point):
    - ("disjoint", None)
    - ("overlap", None): 共线且存在正长度重合
    - ("endpoint", pt): 在至少一条线段的端点相交（T 型接触或共端点）
    - ("interior_cross", pt): 在两条线段严格内部单点相交（普通跨线）
    """
    (x1, y1), (x2, y2) = s1
    (x3, y3), (x4, y4) = s2
    dx1, dy1 = x2 - x1, y2 - y1
    dx2, dy2 = x4 - x3, y4 - y3
    cross = dx1 * dy2 - dy1 * dx2
    scale = math.hypot(dx1, dy1) * math.hypot(dx2, dy2)

    if abs(cross) <= tol * max(1.0, scale):
        # 平行或共线：检查点到直线距离
        if point_to_segment_distance((x3, y3), s1) > tol and point_to_segment_distance((x4, y4), s1) > tol \
                and point_to_segment_distance((x1, y1), s2) > tol and point_to_segment_distance((x2, y2), s2) > tol:
            return "disjoint", None
        # 投影到主方向轴
        use_x = abs(dx1) >= abs(dy1)
        p1, p2 = (x1, x2) if use_x else (y1, y2)
        q1, q2 = (x3, x4) if use_x else (y3, y4)
        a_lo, a_hi = min(p1, p2), max(p1, p2)
        b_lo, b_hi = min(q1, q2), max(q1, q2)
        lo, hi = max(a_lo, b_lo), min(a_hi, b_hi)
        if hi - lo > tol:
            return "overlap", None
        if abs(hi - lo) <= tol:
            # 仅单端点接触
            for cand in ((x1, y1), (x2, y2)):
                if close_pt(cand, (x3, y3), tol) or close_pt(cand, (x4, y4), tol):
                    return "endpoint", cand
        return "disjoint", None

    rx, ry = x3 - x1, y3 - y1
    t = (rx * dy2 - ry * dx2) / cross
    u = (rx * dy1 - ry * dx1) / cross
    t_eps = tol / max(1.0, math.hypot(dx1, dy1))
    u_eps = tol / max(1.0, math.hypot(dx2, dy2))
    if -t_eps <= t <= 1.0 + t_eps and -u_eps <= u <= 1.0 + u_eps:
        pt = (x1 + max(0.0, min(1.0, t)) * dx1, y1 + max(0.0, min(1.0, t)) * dy1)
        if t <= t_eps or t >= 1.0 - t_eps or u <= u_eps or u >= 1.0 - u_eps:
            return "endpoint", pt
        return "interior_cross", pt
    return "disjoint", None


def _norm_seg(seg):
    (x1, y1), (x2, y2) = seg
    if (x2, y2) < (x1, y1):
        return (x2, y2), (x1, y1)
    return (x1, y1), (x2, y2)


def _is_vertical(seg, x_target=None):
    (x1, y1), (x2, y2) = seg
    if abs(x1 - x2) > TOL or abs(y2 - y1) <= TOL:
        return False
    if x_target is not None and abs((x1 + x2) / 2.0 - x_target) > TOL:
        return False
    return True


def _is_horizontal(seg):
    (x1, y1), (x2, y2) = seg
    return abs(y1 - y2) <= TOL and abs(x2 - x1) > TOL


def _is_oblique(seg):
    (x1, y1), (x2, y2) = seg
    return abs(x2 - x1) > TOL and abs(y2 - y1) > TOL


def classify_part_geometry(segments, pin_a, pin_b):
    """
    根据绝对坐标线段集合及部件上下两端子坐标，独立识别电气符号种类。
    返回值属于 {"no", "nc", "coil", "thermal", "load", "breaker", "terminal_link", "driver", "unknown"}。
    """
    if not segments:
        return "unknown"
    ax, ay = pin_a
    bx, by = pin_b
    if abs(ax - bx) > TOL:
        return "unknown"
    top_y, bot_y = min(ay, by), max(ay, by)
    half_h = (bot_y - top_y) / 2.0
    if half_h <= 2.0:
        return "unknown"
    cx, cy = (ax + bx) / 2.0, (top_y + bot_y) / 2.0

    # 平移到部件局部坐标系：上端子 (0, -half_h)，下端子 (0, +half_h)
    local = [_norm_seg(((x1 - cx, y1 - cy), (x2 - cx, y2 - cy))) for (x1, y1), (x2, y2) in segments]

    top_pin = (0.0, -half_h)
    bot_pin = (0.0, half_h)

    # 校验两个端子都必须有几何端点准确相连
    endpoints = [p for seg in local for p in seg]
    if not any(close_pt(p, top_pin) for p in endpoints) or not any(close_pt(p, bot_pin) for p in endpoints):
        return "unknown"

    # 1. 直通连线 terminal_link：所有线段均为 x=0 的竖线段，且连续贯通 [-half_h, +half_h]
    if all(_is_vertical(s, 0.0) for s in local):
        intervals = sorted((min(s[0][1], s[1][1]), max(s[0][1], s[1][1])) for s in local)
        cur_lo, cur_hi = intervals[0]
        continuous = True
        for lo, hi in intervals[1:]:
            if lo > cur_hi + TOL:
                continuous = False
                break
            cur_hi = max(cur_hi, hi)
        if continuous and abs(cur_lo + half_h) <= TOL and abs(cur_hi - half_h) <= TOL:
            return "terminal_link"
        return "unknown"

    # 提取连接上端子和下端子的中心竖直引线
    top_leads = [s for s in local if _is_vertical(s, 0.0) and close_pt(s[0], top_pin)]
    bot_leads = [s for s in local if _is_vertical(s, 0.0) and close_pt(s[1], bot_pin)]
    if len(top_leads) != 1 or len(bot_leads) != 1:
        return "unknown"
    top_lead = top_leads[0]
    bot_lead = bot_leads[0]
    if top_lead == bot_lead:
        return "unknown"
    y_top = top_lead[1][1]
    y_bot = bot_lead[0][1]
    if not (-half_h + TOL < y_top < 0.0 and 0.0 < y_bot < half_h - TOL):
        return "unknown"

    body = [s for s in local if s is not top_lead and s is not bot_lead]
    if not body:
        return "unknown"

    # 2. 断路器 breaker：仅有一条斜向动触头刀片，无水平极板且不闭合
    if len(body) == 1 and _is_oblique(body[0]):
        s = body[0]
        p1, p2 = s
        attached_top = close_pt(p1, (0.0, y_top)) or close_pt(p2, (0.0, y_top))
        attached_bot = close_pt(p1, (0.0, y_bot)) or close_pt(p2, (0.0, y_bot))
        if attached_top ^ attached_bot:
            other = p2 if (close_pt(p1, (0.0, y_top)) or close_pt(p1, (0.0, y_bot))) else p1
            if abs(other[0]) > 2.0:
                return "breaker"
        return "unknown"

    # 3. 触点 no / nc：上下各一条对称水平极板位于 y_top 和 y_bot
    h_plates = [s for s in body if _is_horizontal(s)]
    rest = [s for s in body if not _is_horizontal(s)]
    if len(h_plates) == 2:
        ys = sorted(s[0][1] for s in h_plates)
        if abs(ys[0] - y_top) <= TOL and abs(ys[1] - y_bot) <= TOL:
            plates_ok = all(
                min(s[0][0], s[1][0]) < -2.0 and max(s[0][0], s[1][0]) > 2.0
                and abs(s[0][0] + s[1][0]) <= TOL
                for s in h_plates
            )
            if plates_ok:
                if not rest:
                    return "no"
                if len(rest) == 1 and _is_oblique(rest[0]):
                    (x1, y1), (x2, y2) = rest[0]
                    # 常闭斜杠必须斜向跨过触点间隙 [y_top, y_bot] 且横跨 x=0
                    if (min(y1, y2) <= y_top + TOL and max(y1, y2) >= y_bot - TOL
                            and min(x1, x2) < -2.0 and max(x1, x2) > 2.0):
                        return "nc"
                return "unknown"

    # 4. 闭合菱形驱动接口 driver：4 条斜边依次连接 (0, y_top), (+w, 0), (0, y_bot), (-w, 0)
    if len(body) == 4 and all(_is_oblique(s) for s in body):
        verts = []
        for s in body:
            for p in s:
                if not any(close_pt(p, v) for v in verts):
                    verts.append(p)
        if len(verts) == 4:
            xs = sorted(v[0] for v in verts)
            ys = sorted(v[1] for v in verts)
            half_w = (xs[-1] - xs[0]) / 2.0
            expected = [
                (0.0, y_top),
                (half_w, 0.0),
                (0.0, y_bot),
                (-half_w, 0.0),
            ]
            if half_w > 2.0 and all(any(close_pt(v, e) for v in verts) for e in expected):
                edges_expected = [
                    _norm_seg((expected[i], expected[(i + 1) % 4])) for i in range(4)
                ]
                if all(any(close_pt(s[0], e[0]) and close_pt(s[1], e[1]) for s in body) for e in edges_expected):
                    return "driver"

    # 4.5 折线限流电阻 resistor：>=5 条连续斜线段从 (0, y_top) 交替左右折返连至 (0, y_bot)
    if len(body) >= 5 and all(_is_oblique(s) for s in body):
        remaining = list(body)
        cur = (0.0, y_top)
        chain = [cur]
        while remaining:
            nxt_idx = next(
                (i for i, s in enumerate(remaining) if close_pt(s[0], cur) or close_pt(s[1], cur)),
                None,
            )
            if nxt_idx is None:
                break
            seg = remaining.pop(nxt_idx)
            cur = seg[1] if close_pt(seg[0], cur) else seg[0]
            chain.append(cur)
        if not remaining and close_pt(cur, (0.0, y_bot)):
            inner = chain[1:-1]
            y_mono = all(chain[i + 1][1] > chain[i][1] + TOL for i in range(len(chain) - 1))
            alternates = (
                len(inner) >= 4
                and all(abs(pt[0]) > 2.0 for pt in inner)
                and all(inner[i][0] * inner[i + 1][0] < 0 for i in range(len(inner) - 1))
            )
            if y_mono and alternates:
                return "resistor"

    # 5. 闭合矩形框按宽高区分 coil / thermal / load
    if all(_is_horizontal(s) or _is_vertical(s) for s in body):
        h_segs = [s for s in body if _is_horizontal(s)]
        v_segs = [s for s in body if _is_vertical(s)]
        if len(v_segs) == 2 and len(h_segs) in (2, 3):
            vx = sorted(s[0][0] for s in v_segs)
            half_w = (vx[1] - vx[0]) / 2.0
            rect_h = y_bot - y_top
            if half_w > 1.0 and abs(vx[0] + vx[1]) <= TOL:
                v_ok = all(
                    abs(min(s[0][1], s[1][1]) - y_top) <= TOL
                    and abs(max(s[0][1], s[1][1]) - y_bot) <= TOL
                    for s in v_segs
                )
                top_h = [s for s in h_segs if abs(s[0][1] - y_top) <= TOL]
                bot_h = [s for s in h_segs if abs(s[0][1] - y_bot) <= TOL]
                if v_ok and top_h and bot_h and len(top_h) + len(bot_h) == len(h_segs):
                    def covers_width(segs):
                        iv = sorted((min(s[0][0], s[1][0]), max(s[0][0], s[1][0])) for s in segs)
                        lo, hi = iv[0]
                        for a, b in iv[1:]:
                            if a > hi + TOL:
                                return False
                            hi = max(hi, b)
                        return abs(lo + half_w) <= TOL and abs(hi - half_w) <= TOL
                    if covers_width(top_h) and covers_width(bot_h):
                        width = 2.0 * half_w
                        if width > rect_h + TOL:
                            return "coil"
                        if rect_h > width + TOL:
                            return "thermal"
                        return "load"

    return "unknown"


def _snap_key(pt):
    return (round(pt[0], 3), round(pt[1], 3))


def find_same_net_junctions(net_wires, terminal_coords):
    """
    计算单个网络内所有非端子 T 型 / 十字汇合结点坐标集合（按 0.001 精度归一化）。
    net_wires: list[list[(x, y)]] — 同网每条导线的折线顶点列表。
    terminal_coords: set[(round_x, round_y)] — 同图页所有端子中心坐标。
    """
    segments = []
    for pts in net_wires:
        for i in range(len(pts) - 1):
            if not close_pt(pts[i], pts[i + 1]):
                segments.append((pts[i], pts[i + 1]))

    # 收集所有候选点：折线顶点及两两线段交点
    candidates = {}
    for seg in segments:
        for pt in seg:
            candidates.setdefault(_snap_key(pt), pt)
    for i in range(len(segments)):
        for j in range(i + 1, len(segments)):
            kind, pt = segment_relation(segments[i], segments[j])
            if pt is not None and kind in ("endpoint", "interior_cross"):
                candidates.setdefault(_snap_key(pt), pt)

    junctions = set()
    for key, pt in candidates.items():
        if any(close_pt(pt, t) for t in terminal_coords):
            continue
        # 统计从该点向外发出的互异单位方向向量数量
        dirs = []
        for (x1, y1), (x2, y2) in segments:
            t = point_on_segment_param(pt, ((x1, y1), (x2, y2)))
            if t is None:
                continue
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy)
            if length <= TOL:
                continue
            ux, uy = dx / length, dy / length
            # 朝终点方向
            if (1.0 - t) * length > TOL:
                if not any(abs(ux - d[0]) < 1e-2 and abs(uy - d[1]) < 1e-2 for d in dirs):
                    dirs.append((ux, uy))
            # 朝起点方向
            if t * length > TOL:
                if not any(abs(-ux - d[0]) < 1e-2 and abs(-uy - d[1]) < 1e-2 for d in dirs):
                    dirs.append((-ux, -uy))
        if len(dirs) >= 3:
            junctions.add(key)
    return junctions


def check_wire_topology(wire_records, pin_circles, junction_circles):
    """
    独立校验导线折线拓扑：
    1. 禁止中间折线段经过或触及任意非起止端子圆区域；
    2. 禁止不同网络导线共线重叠或在端点接触；允许不同网络严格内部单点普通跨线；
    3. 校验连接结点圆：严禁落在不同网络交点/跨网导线上；同网 T/十字汇合点必须有对应结点，禁止孤立结点。
    """
    errors = []
    # wire_records: list[dict(id, net, a, b, points)]
    # pin_circles: dict[pid, (cx, cy, r)]
    # junction_circles: list[dict(net, cx, cy, r)]

    wire_segs = []
    by_net = {}
    for w in wire_records:
        pts = w["points"]
        segs = []
        for i in range(len(pts) - 1):
            if close_pt(pts[i], pts[i + 1]):
                errors.append(f"{w['id']} 包含零长度退化线段")
                continue
            segs.append((pts[i], pts[i + 1]))
        wire_segs.append((w, segs))
        by_net.setdefault(w["net"], []).append(pts)

        # 1. 禁止误穿/触及任意无关端子圆
        for seg in segs:
            for pid, (tx, ty, tr) in pin_circles.items():
                if pid in (w["a"], w["b"]):
                    continue
                if point_to_segment_distance((tx, ty), seg) <= max(tr, 0.0) + TOL:
                    errors.append(f"{w['id']} 折线经过或触及无关端子 {pid}")

    # 2. 不同网络之间的线段拓扑关系（允许单点内部跨线，禁止共线重叠或端点/T 型接触）
    cross_net_points = []
    for i in range(len(wire_segs)):
        w1, segs1 = wire_segs[i]
        for j in range(i + 1, len(wire_segs)):
            w2, segs2 = wire_segs[j]
            if w1["net"] == w2["net"]:
                continue
            for s1 in segs1:
                for s2 in segs2:
                    kind, pt = segment_relation(s1, s2)
                    if kind == "overlap":
                        errors.append(f"{w1['id']} 与 {w2['id']} 不同网络导线共线重叠")
                    elif kind == "endpoint":
                        errors.append(f"{w1['id']} 与 {w2['id']} 不同网络导线存在端点接触")
                    elif kind == "interior_cross" and pt is not None:
                        cross_net_points.append((pt, w1["net"], w2["net"]))

    # 3. 同网汇合结点与非端子连接结点圆校验
    terminal_pts = [(cx, cy) for cx, cy, _ in pin_circles.values()]
    expected_junctions = {}
    for net_id, net_pts in by_net.items():
        for key in find_same_net_junctions(net_pts, terminal_pts):
            expected_junctions[(net_id, key)] = True

    seen_junctions = set()
    for jc in junction_circles:
        jnet = jc["net"]
        jpt = (jc["cx"], jc["cy"])
        jr = max(jc["r"], 0.0)
        if not jnet:
            errors.append(f"非端子圆 ({jpt[0]:g},{jpt[1]:g}) 缺少有效 data-junction 网络标识")
            continue
        # 检查是否落在不同网跨线交点或任意非同网导线上
        hits_foreign = False
        for c_pt, n1, n2 in cross_net_points:
            if math.hypot(jpt[0] - c_pt[0], jpt[1] - c_pt[1]) <= jr + TOL:
                errors.append(f"不同网络 {n1}/{n2} 跨线交点 ({c_pt[0]:g},{c_pt[1]:g}) 禁止放置连接结点")
                hits_foreign = True
                break
        if not hits_foreign:
            for w, segs in wire_segs:
                if w["net"] == jnet:
                    continue
                if any(point_to_segment_distance(jpt, s) <= jr + TOL for s in segs):
                    errors.append(f"结点 {jnet} ({jpt[0]:g},{jpt[1]:g}) 触及非同网导线 {w['id']}")
                    hits_foreign = True
                    break
        if hits_foreign:
            continue
        key = _snap_key(jpt)
        if (jnet, key) not in expected_junctions:
            errors.append(f"结点 {jnet} ({jpt[0]:g},{jpt[1]:g}) 不在同网有效汇合点上")
        elif (jnet, key) in seen_junctions:
            errors.append(f"结点 {jnet} ({jpt[0]:g},{jpt[1]:g}) 重复绘制")
        else:
            seen_junctions.add((jnet, key))

    for (net_id, key) in expected_junctions:
        if (net_id, key) not in seen_junctions:
            errors.append(f"网络 {net_id} 汇合点 ({key[0]:g},{key[1]:g}) 缺少连接结点")

    return errors
