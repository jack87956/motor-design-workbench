"""模型驱动的电气功能原理图布局。

严格保持 100% 由 engineering 模型驱动（全部 data-part / data-pin / data-wire / data-junction / data-revision），
并通过 project_audit 与 svg_geometry 的独立几何及导线拓扑校核。
"""
import math
from xml.etree import ElementTree as ET

from .control_hardware import DC24
from .engineering import index, revision, terminal_label

SYMBOL = {
    "no": "M0 -14V-4M-8 -4H8M-8 4H8M0 4V14",
    "nc": "M0 -14V-4M-8 -4H8M-8 4H8M0 4V14M-9 9L9 -9",
    "coil": "M0 -14V-9H14V9H-14V-9H0M0 9V14",
    "load": "M0 -14V-10H10V10H-10V-10H0M0 10V14",
    "thermal": "M0 -14V-8H5V8H-5V-8H0M0 8V14",
    "breaker": "M0 -14V-6L8 5M0 6V14",
    "terminal_link": "M0 -14V14",
    "driver": "M0 -14V-9L11 0L0 9L-11 0L0 -9M0 9V14",
    "resistor": "M0 -14V-9L-6 -6L6 -2L-6 2L6 6L0 9V14",
}

STYLES = (
    "text{font:13px 'Microsoft YaHei','Noto Sans CJK SC',sans-serif;fill:#172b42}"
    ".heading{font-size:22px;font-weight:bold;fill:#102a43}"
    ".sub{font-size:13px;fill:#486581}"
    ".zone{font-size:16px;font-weight:bold;fill:#164e78}"
    ".device{font-size:12px;font-weight:bold;fill:#164e78}"
    ".device-muted{font-size:10px;fill:#829ab1}"
    ".part{font-size:11px;fill:#334e68}"
    ".part-bold{font-size:13px;font-weight:bold;fill:#102a43}"
    ".pin-lbl{font-size:10px;fill:#627d98}"
    "polyline,path{fill:none;stroke:#243b53;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}"
    ".frame{fill:#f6f9fc;stroke:#9fb3c8;stroke-width:1.4}"
    ".mech-link{fill:none;stroke:#829ab1;stroke-width:1.3;stroke-dasharray:4,4}"
    ".divider{fill:none;stroke:#d9e2ec;stroke-width:1.2}"
    "circle{fill:#fff;stroke:#243b53;stroke-width:1.6}"
    "circle.junction{fill:#243b53;stroke:none}"
)


def _el(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


def _txt(parent, x, y, value, **attrs):
    node = _el(parent, "text", x=x, y=y, **attrs)
    node.text = value
    return node


def _dedup_points(pts):
    out = []
    for pt in pts:
        if not out or math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > 1e-3:
            out.append(pt)
    return out


def _point_on_seg(pt, seg, tol=1e-3):
    (x1, y1), (x2, y2) = seg
    dx, dy = x2 - x1, y2 - y1
    len2 = dx * dx + dy * dy
    if len2 <= tol * tol:
        return None
    t = ((pt[0] - x1) * dx + (pt[1] - y1) * dy) / len2
    if t < -tol or t > 1.0 + tol:
        return None
    t_clamped = max(0.0, min(1.0, t))
    if math.hypot(pt[0] - (x1 + t_clamped * dx), pt[1] - (y1 + t_clamped * dy)) > tol:
        return None
    return t_clamped


def _seg_intersect_pt(s1, s2, tol=1e-3):
    (x1, y1), (x2, y2) = s1
    (x3, y3), (x4, y4) = s2
    dx1, dy1 = x2 - x1, y2 - y1
    dx2, dy2 = x4 - x3, y4 - y3
    cross = dx1 * dy2 - dy1 * dx2
    if abs(cross) <= tol:
        return None
    rx, ry = x3 - x1, y3 - y1
    t = (rx * dy2 - ry * dx2) / cross
    u = (rx * dy1 - ry * dx1) / cross
    if -tol <= t <= 1.0 + tol and -tol <= u <= 1.0 + tol:
        return (x1 + max(0.0, min(1.0, t)) * dx1, y1 + max(0.0, min(1.0, t)) * dy1)
    return None


def _compute_net_junctions(polylines, terminal_set):
    """根据本网实际折线段几何，计算所有非端子的三向/四向真实汇合点。"""
    segs = []
    candidates = {}
    for pts in polylines:
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-3:
                segs.append((a, b))
                candidates.setdefault((round(a[0], 3), round(a[1], 3)), a)
                candidates.setdefault((round(b[0], 3), round(b[1], 3)), b)
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            pt = _seg_intersect_pt(segs[i], segs[j])
            if pt is not None:
                candidates.setdefault((round(pt[0], 3), round(pt[1], 3)), pt)

    junctions = []
    for key, pt in sorted(candidates.items()):
        if any(math.hypot(pt[0] - tx, pt[1] - ty) <= 1e-3 for tx, ty in terminal_set):
            continue
        dirs = []
        for a, b in segs:
            t = _point_on_seg(pt, (a, b))
            if t is None:
                continue
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy)
            ux, uy = dx / L, dy / L
            if (1.0 - t) * L > 1e-3 and not any(abs(ux - d[0]) < 1e-2 and abs(uy - d[1]) < 1e-2 for d in dirs):
                dirs.append((ux, uy))
            if t * L > 1e-3 and not any(abs(-ux - d[0]) < 1e-2 and abs(-uy - d[1]) < 1e-2 for d in dirs):
                dirs.append((-ux, -uy))
        if len(dirs) >= 3:
            junctions.append(key)
    return junctions


def _draw_part(root, part, dev_label, pins, cx, cy, *, label_side="right"):
    """
    绘制单个部件与端子。注意 project_audit.py 严格查找：
      group.findtext(NS+"text[@class='device']") == dev_label
      group.findtext(NS+"text[@class='part']") == part["label"]
    因此 class 必须精确保持 'device' 与 'part'，用内联 style 微调局部字号与淡化显示。
    """
    key = part["id"]
    group = _el(root, "g", **{"data-part": key, "data-device": part["device"], "data-kind": part["kind"]})
    if len(pins) == 2:
        _el(
            group,
            "path",
            d=SYMBOL.get(part["kind"], "M0 -14V-8H12V8H-12V-8H0M0 8V14"),
            transform=f"translate({cx:g} {cy:g})",
        )

    pin_side = "left"
    if label_side == "supply_top":
        _txt(group, cx, cy - 28, dev_label, **{"class": "device", "text-anchor": "middle", "style": "font-size:10px;fill:#829ab1"})
        _txt(group, cx, cy - 12, part["label"], **{"class": "part", "text-anchor": "middle", "style": "font-size:13px;font-weight:bold;fill:#102a43"})
        pin_side = "right"
    elif label_side == "motor_pin":
        _txt(group, cx - 10, cy + 20, part["label"], **{"class": "part", "text-anchor": "end", "style": "font-size:13px;font-weight:bold;fill:#102a43"})
        _txt(group, cx - 10, cy + 33, dev_label, **{"class": "device", "text-anchor": "end", "style": "font-size:9px;fill:#9fb3c8"})
        pin_side = "above_right"
    elif label_side == "plc_in":
        _txt(group, cx, cy + 20, part["label"], **{"class": "part", "text-anchor": "middle", "style": "font-size:13px;font-weight:bold;fill:#164e78"})
        _txt(group, cx, cy + 35, dev_label, **{"class": "device", "text-anchor": "middle", "style": "font-size:10px;fill:#829ab1"})
        pin_side = "above_right"
    elif label_side == "rail_left":
        _txt(group, cx - 10, cy - 17, dev_label, **{"class": "device", "text-anchor": "end", "style": "font-size:10px;fill:#829ab1"})
        _txt(group, cx - 10, cy - 2, part["label"], **{"class": "part", "text-anchor": "end", "style": "font-size:12px;font-weight:bold;fill:#102a43"})
        pin_side = "below_left"
    elif label_side == "rail_right":
        _txt(group, cx + 10, cy - 17, dev_label, **{"class": "device", "style": "font-size:10px;fill:#829ab1"})
        _txt(group, cx + 10, cy - 2, part["label"], **{"class": "part", "style": "font-size:12px;font-weight:bold;fill:#102a43"})
        pin_side = "below_right"
    else:
        dx = 18 if part["kind"] in ("coil", "load") else 14
        _txt(group, cx + dx, cy - 3, dev_label, **{"class": "device"})
        same_txt = part["label"] == dev_label
        _txt(
            group,
            cx + dx,
            cy + 11,
            part["label"],
            **({"class": "part", "style": "font-size:9px;fill:#bcccdc"} if same_txt else {"class": "part"}),
        )
        pin_side = "left"

    pin_pos = {}
    for j, pin in enumerate(pins):
        py = cy if len(pins) == 1 else cy + (-14 if j == 0 else 14)
        pin_pos[pin["id"]] = (cx, py)
        tnode = _el(group, "g", **{"data-pin": pin["id"]})
        _el(tnode, "circle", cx=f"{cx:g}", cy=f"{py:g}", r="3")
        if len(pins) == 2 and pin_side == "left":
            lbl_y = py - 4 if j == 0 else py + 11
            _txt(tnode, cx - 7, lbl_y, terminal_label(pin), **{"class": "pin-lbl", "text-anchor": "end"})
        elif pin_side == "below_left":
            _txt(tnode, cx - 10, py + 13, terminal_label(pin), **{"class": "pin-lbl", "text-anchor": "end"})
        elif pin_side == "below_right":
            _txt(tnode, cx + 10, py + 13, terminal_label(pin), **{"class": "pin-lbl"})
        elif pin_side == "above_right":
            _txt(tnode, cx + 7, py - 6, terminal_label(pin), **{"class": "pin-lbl"})
        else:
            _txt(tnode, cx + 7, py + 4, terminal_label(pin), **{"class": "pin-lbl"})
    return pin_pos


def _clear_vertical(x, y1, y2, all_pins, allowed_ids):
    lo, hi = min(y1, y2), max(y1, y2)
    for pid, (px, py) in all_pins.items():
        if pid in allowed_ids:
            continue
        if abs(px - x) <= 3.5 and lo - 3.5 <= py <= hi + 3.5:
            return False
    return True


def _nat_key(text):
    import re

    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", str(text))]


def _part_suffix(part_id):
    return part_id.split("/", 1)[1] if "/" in part_id else part_id


def _assign_bus_tracks(model, sheet, coords, existing_tracks, pin_offsets=None):
    """为同一张图内跨列多端子网自动分配互不冲突的水平走线轨道 y。"""
    pin_offsets = pin_offsets or {}
    part_of_pin = {t["id"]: t["part"] for t in model["terminals"]}
    net_wires = {}
    for w in model["wires"]:
        net_wires.setdefault(w["net"], []).append(w)

    sheet_nets = [n["id"] for n in model["nets"] if n["sheet"] == sheet]
    tracks = dict(existing_tracks)
    used_ys = set(tracks.values())
    for p in model["parts"]:
        if p["sheet"] == sheet and p["id"] in coords:
            _, cy = coords[p["id"]]
            used_ys.update({cy, cy - 14, cy + 14})

    for net_id in sheet_nets:
        if net_id in tracks:
            continue
        wires = net_wires.get(net_id, [])
        if not wires:
            continue
        xs, ys = [], []
        needs_horizontal = False
        for w in wires:
            pa, pb = part_of_pin.get(w["a"]), part_of_pin.get(w["b"])
            if pa in coords and pb in coords:
                xa, ya = coords[pa]
                xb, yb = coords[pb]
                ya += pin_offsets.get(w["a"], 0)
                yb += pin_offsets.get(w["b"], 0)
                xs.extend([xa, xb])
                ys.extend([ya, yb])
                if abs(xa - xb) > 1e-3:
                    needs_horizontal = True
        if not needs_horizontal and len(wires) <= 1:
            continue
        if not ys:
            continue
        mid_y = round((min(ys) + max(ys)) / 2.0)
        cand = mid_y
        step = 0
        while any(abs(cand - uy) < 12 for uy in used_ys):
            step += 1
            offset = ((step + 1) // 2) * 14 * (1 if step % 2 else -1)
            cand = mid_y + offset
        tracks[net_id] = cand
        used_ys.add(cand)
    return tracks


def _layout_main(model):
    parts = [p for p in model["parts"] if p["sheet"] == "main"]
    devices = index(model, "devices")
    sized = "sizing" in model
    outputs = [b["device"] for b in model["bindings"] if b["direction"] == "输出"]
    if not outputs:
        outputs = ["KM1"]

    motor_devs = sorted(
        {p["device"] for p in parts if devices.get(p["device"], {}).get("kind") == "motor"},
        key=_nat_key,
    )
    if not motor_devs:
        motor_devs = ["M"]

    pin_to_part = {t["id"]: t["part"] for t in model["terminals"]}
    part_adj = {}
    for w in model["wires"]:
        pa, pb = pin_to_part.get(w["a"]), pin_to_part.get(w["b"])
        if pa and pb:
            part_adj.setdefault(pa, set()).add(pb)
            part_adj.setdefault(pb, set()).add(pa)

    coords = {}
    label_sides = {}
    net_tracks = {}
    motor_phase_map = {"U": "L1", "V": "L2", "W": "L3", "U1": "L1", "V1": "L2", "W1": "L3"}
    delta_phase_map = {"U2": "L1", "V2": "L2", "W2": "L3"}

    if len(motor_devs) <= 1:
        col_step = 118
        fwd_cols = {"L1": 150, "L2": 150 + col_step, "L3": 150 + col_step * 2}
        rev_cols = {"L1": 540, "L2": 540 + col_step, "L3": 540 + col_step * 2}
        star_cols = {"L1": 930, "L2": 930 + col_step, "L3": 930 + col_step * 2}

        km_devs = [d for d in outputs if any(p["device"] == d for p in parts)]
        extra_kms = sorted(
            {
                p["device"]
                for p in parts
                if devices.get(p["device"], {}).get("kind") == "contactor" and p["device"] not in km_devs
            },
            key=_nat_key,
        )
        km_devs.extend(extra_kms)
        has_second = len(km_devs) >= 2
        has_third = len(km_devs) >= 3
        rightmost_l3 = star_cols["L3"] if has_third else (rev_cols["L3"] if has_second else fwd_cols["L3"])
        pe_x = rightmost_l3 + 135

        m_dev = motor_devs[0]
        m_suffixes = {_part_suffix(p["id"]) for p in parts if p["device"] == m_dev}
        has_six_leads = any(s in delta_phase_map for s in m_suffixes)
        topology = model.get("spec", {}).get("topology", "")
        is_uni_res_brake = topology == "plug_braking_resistor"
        is_bi_res_brake = topology == "reverse_plug_braking_resistor"

        if is_bi_res_brake and isinstance(model.get("spec", {}).get("braking_contactors"), dict):
            bc = model["spec"]["braking_contactors"]
            km_devs = [bc["fwd"], bc["rev"], bc["bypass"]]

        standard_prefixes = {"SUPPLY", "QF", "FR", m_dev, *km_devs}
        if sized:
            standard_prefixes.add("QF1")
        if is_uni_res_brake or is_bi_res_brake:
            standard_prefixes.add("R")
        extra_parts = [p for p in parts if p["device"] not in standard_prefixes]
        has_extra = len(extra_parts) > 0

        y_supply = 142
        y_qf = 232
        y_km = 372
        if is_uni_res_brake:
            y_r = 462
            y_fr = 586
            y_extra = 676
            y_motor = 766 if has_extra else 676
        elif is_bi_res_brake:
            y_r = 522
            y_fr = 650
            y_extra = 740
            y_motor = 830 if has_extra else 740
        else:
            y_r = 462
            y_fr = 512
            y_extra = 602
            y_motor = 698 if has_extra else (620 if has_six_leads else 602)

        for p in parts:
            pid = p["id"]
            dev = p["device"]
            suffix = _part_suffix(pid)
            if dev == "SUPPLY":
                coords[pid] = (fwd_cols[suffix], y_supply) if suffix in fwd_cols else (pe_x, y_supply)
                label_sides[pid] = "supply_top"
            elif dev == "QF" and suffix in fwd_cols:
                coords[pid] = (fwd_cols[suffix], y_qf)
            elif sized and dev == "QF1" and suffix in fwd_cols:
                coords[pid] = (fwd_cols[suffix], 282)
            elif km_devs and dev == km_devs[0] and suffix in fwd_cols:
                coords[pid] = (fwd_cols[suffix], y_km)
            elif has_second and dev == km_devs[1] and suffix in rev_cols:
                coords[pid] = (rev_cols[suffix], y_km)
            elif has_third and dev == km_devs[2] and suffix in star_cols:
                coords[pid] = (star_cols[suffix], y_r if is_bi_res_brake else y_km)
            elif dev == "R" and suffix in fwd_cols:
                coords[pid] = (rev_cols[suffix] if is_uni_res_brake else fwd_cols[suffix], y_r)
            elif dev == "FR" and suffix in fwd_cols:
                coords[pid] = (fwd_cols[suffix], y_fr)
            elif dev == m_dev:
                if suffix in motor_phase_map:
                    coords[pid] = (fwd_cols[motor_phase_map[suffix]], y_motor)
                elif suffix in delta_phase_map:
                    coords[pid] = (rev_cols[delta_phase_map[suffix]], y_motor)
                else:
                    coords[pid] = (pe_x, y_motor)
                label_sides[pid] = "motor_pin"

        used_extra_x = set()
        for idx_e, ep in enumerate(extra_parts):
            epid = ep["id"]
            cand_x = None
            for other in sorted(part_adj.get(epid, ()), key=_nat_key):
                if other in coords and coords[other][0] not in used_extra_x:
                    cand_x = coords[other][0]
                    break
            if cand_x is None:
                cand_x = pe_x + 120 * (idx_e + 1)
            used_extra_x.add(cand_x)
            coords[epid] = (cand_x, y_extra)

        fallback_idx = 0
        for p in parts:
            if p["id"] not in coords:
                coords[p["id"]] = (pe_x + 120 * (fallback_idx + 1), y_qf + fallback_idx * 90)
                fallback_idx += 1

        if is_uni_res_brake:
            net_tracks = {
                "branch.L1": 278,
                "branch.L2": 298,
                "branch.L3": 318,
                "load.1": 508,
                "load.2": 526,
                "load.3": 544,
            }
        elif is_bi_res_brake:
            net_tracks = {
                "branch.L1": 278,
                "branch.L2": 298,
                "branch.L3": 318,
                "load.1": 420,
                "load.2": 440,
                "load.3": 460,
                "stator.1": 568,
                "stator.2": 586,
                "stator.3": 604,
            }
        else:
            net_tracks = {
                "branch.L1": 278,
                "branch.L2": 298,
                "branch.L3": 318,
                "load.1": 418,
                "load.2": 438,
                "load.3": 458,
            }
        if sized:
            net_tracks.update({"m1.branch.L1": 308, "m1.branch.L2": 326, "m1.branch.L3": 344})
        net_tracks = _assign_bus_tracks(model, "main", coords, net_tracks)

        mech_groups = [(list(fwd_cols.values()), y_qf - 2), (list(fwd_cols.values()), y_km)]
        if sized:
            mech_groups.append((list(fwd_cols.values()), 282))
        if has_second:
            mech_groups.append((list(rev_cols.values()), y_km))
        if has_third:
            mech_groups.append((list(star_cols.values()), y_r if is_bi_res_brake else y_km))

        interlock_links = []
        if has_second and not has_six_leads:
            interlock_links.append((fwd_cols["L3"] + 22, rev_cols["L1"] - 22, y_km, "MI 机械联锁"))

        motor_boxes = [{
            "left_x": fwd_cols["L1"] - 54,
            "right_x": pe_x + 58,
            "center_x": fwd_cols["L2"],
            "pe_x": pe_x,
            "y_motor": y_motor,
            "label": m_dev,
        }]
        if is_uni_res_brake:
            rev_note = (rev_cols["L1"], y_fr + 5, "反接制动支路换相（L1↔L3）并串限流电阻 R")
        elif is_bi_res_brake:
            rev_note = (rev_cols["L1"], y_fr + 5, "换相支路（L1↔L3）· 公共限流电阻 R 由短接接触器运行旁路")
        elif swapped_phases(model):
            rev_note = (rev_cols["L1"], y_fr + 5, "反转支路交换 L1 与 L3")
        else:
            rev_note = None
        decor = {
            "mech_groups": mech_groups,
            "interlock_links": interlock_links,
            "motor_boxes": motor_boxes,
            "rev_note": rev_note,
        }
    else:
        # 多台电机自动分仓拓扑布局（每台电机分配独立 3 相列 + PE 符号框）
        col_step = 104
        bay_stride = 430
        bays = [
            {"L1": 150 + i * bay_stride, "L2": 150 + i * bay_stride + col_step, "L3": 150 + i * bay_stride + col_step * 2, "PE": 150 + i * bay_stride + col_step * 2 + 88}
            for i in range(len(motor_devs))
        ]
        breaker_devs = sorted(
            {p["device"] for p in parts if devices.get(p["device"], {}).get("kind") == "breaker"},
            key=_nat_key,
        )
        shared_qf = len(breaker_devs) == 1
        y_supply = 136
        y_qf = 236
        y_km = 464 if sized else 382
        y_fr = 580 if sized else 498
        y_extra = 670 if sized else 588

        # 基于图拓扑把接触器/热继电器/断路器归属到各自电机仓位
        bay_of_dev = {m_dev: idx for idx, m_dev in enumerate(motor_devs)}
        # 先通过电机直接连接的器件建立邻接归属
        part_owner = {}
        queue = []
        for idx, m_dev in enumerate(motor_devs):
            for p in parts:
                if p["device"] == m_dev:
                    part_owner[p["id"]] = idx
                    queue.append((p["id"], idx))
        while queue:
            cur, owner = queue.pop(0)
            for nb in sorted(part_adj.get(cur, ()), key=_nat_key):
                if nb in part_owner:
                    continue
                nb_dev = next((p["device"] for p in parts if p["id"] == nb), None)
                if nb_dev is None or nb_dev == "SUPPLY":
                    continue
                if sized and nb_dev == "QF":
                    continue
                if shared_qf and nb_dev in breaker_devs:
                    continue
                part_owner[nb] = owner
                bay_of_dev.setdefault(nb_dev, owner)
                queue.append((nb, owner))

        extra_parts = [
            p for p in parts
            if p["device"] != "SUPPLY"
            and devices.get(p["device"], {}).get("kind") not in {"motor", "breaker", "contactor", "thermal"}
        ]
        has_extra = len(extra_parts) > 0
        y_motor = y_fr + (182 if has_extra else 100)

        pe_x_supply = bays[-1]["PE"]
        for p in parts:
            pid = p["id"]
            dev = p["device"]
            kind = devices.get(dev, {}).get("kind")
            suffix = _part_suffix(pid)
            if dev == "SUPPLY":
                coords[pid] = (bays[0]["L1" if suffix == "L1" else ("L2" if suffix == "L2" else ("L3" if suffix == "L3" else "PE"))], y_supply)
                if suffix not in ("L1", "L2", "L3"):
                    coords[pid] = (pe_x_supply, y_supply)
                label_sides[pid] = "supply_top"
            elif kind == "breaker" and suffix in ("L1", "L2", "L3"):
                b_idx = 0 if shared_qf else bay_of_dev.get(dev, 0)
                coords[pid] = (bays[b_idx][suffix], 366 if sized and dev != "QF" else y_qf)
            elif kind == "contactor" and suffix in ("L1", "L2", "L3"):
                b_idx = bay_of_dev.get(dev, 0)
                coords[pid] = (bays[b_idx][suffix], y_km)
            elif kind == "thermal" and suffix in ("L1", "L2", "L3"):
                b_idx = bay_of_dev.get(dev, 0)
                coords[pid] = (bays[b_idx][suffix], y_fr)
            elif kind == "motor":
                b_idx = bay_of_dev.get(dev, 0)
                phase = motor_phase_map.get(suffix, "PE")
                coords[pid] = (bays[b_idx][phase], y_motor)
                label_sides[pid] = "motor_pin"

        used_extra_x = set()
        for idx_e, ep in enumerate(extra_parts):
            epid = ep["id"]
            cand_x = None
            for other in sorted(part_adj.get(epid, ()), key=_nat_key):
                if other in coords and coords[other][0] not in used_extra_x:
                    cand_x = coords[other][0]
                    break
            if cand_x is None:
                cand_x = pe_x_supply + 120 * (idx_e + 1)
            used_extra_x.add(cand_x)
            coords[epid] = (cand_x, y_extra)

        fallback_idx = 0
        for p in parts:
            if p["id"] not in coords:
                coords[p["id"]] = (pe_x_supply + 120 * (fallback_idx + 1), y_qf + fallback_idx * 90)
                fallback_idx += 1

        if sized or shared_qf:
            net_tracks = {"feed.L1": 286, "feed.L2": 304, "feed.L3": 322, "feed.PE": 192}
        else:
            net_tracks = {"feed.L1": 176, "feed.L2": 192, "feed.L3": 208, "feed.PE": 224}
        net_tracks = _assign_bus_tracks(model, "main", coords, net_tracks)

        mech_groups = []
        if sized:
            mech_groups.append(([bays[0][ph] for ph in ("L1", "L2", "L3")], y_qf - 2))
            mech_groups.extend(([bay[ph] for ph in ("L1", "L2", "L3")], 366) for bay in bays)
        elif shared_qf:
            mech_groups.append(([bays[0]["L1"], bays[0]["L2"], bays[0]["L3"]], y_qf - 2))
        else:
            for b_idx in range(len(motor_devs)):
                if any(devices.get(p["device"], {}).get("kind") == "breaker" and bay_of_dev.get(p["device"], 0) == b_idx for p in parts):
                    mech_groups.append(([bays[b_idx]["L1"], bays[b_idx]["L2"], bays[b_idx]["L3"]], y_qf - 2))
        for b_idx in range(len(motor_devs)):
            mech_groups.append(([bays[b_idx]["L1"], bays[b_idx]["L2"], bays[b_idx]["L3"]], y_km))

        motor_boxes = [
            {
                "left_x": bays[i]["L1"] - 48,
                "right_x": bays[i]["PE"] + 48,
                "center_x": bays[i]["L2"],
                "pe_x": bays[i]["PE"],
                "y_motor": y_motor,
                "label": m_dev,
            }
            for i, m_dev in enumerate(motor_devs)
        ]
        decor = {
            "mech_groups": mech_groups,
            "interlock_links": [],
            "motor_boxes": motor_boxes,
            "rev_note": None,
        }

    max_x = max(x for x, _ in coords.values())
    max_y = max(y for _, y in coords.values())
    width = max(720, max_x + 170)
    height = max(max_y + 125, decor["motor_boxes"][0]["y_motor"] + 125)
    return width, height, coords, label_sides, net_tracks, decor


def _layout_dc_main(model):
    coords = {"SUPPLY/feed": (150, 156)}
    label_sides = {"SUPPLY/feed": "rail_left", "SUPPLY/return": "rail_right"}
    for i, branch in enumerate(model["load_branches"]):
        x = 260 + 244 * i
        for step, part in enumerate(branch["series"]):
            coords[part] = (x, 228 + 94 * step)
    return_x = max(x for x, _ in coords.values()) + 124
    coords["SUPPLY/return"] = (return_x, 485)
    net_tracks = {"load.positive": 156, "load.negative": 485}
    return max(770, return_x + 170), 556, coords, label_sides, net_tracks


def _layout_control(model):
    parts = [p for p in model["parts"] if p["sheet"] == "control"]
    part_map = {p["id"]: p for p in parts}
    bindings = model["bindings"]
    in_binds = [b for b in bindings if b["direction"] == "输入" and b["part"] in part_map and b["interface"] in part_map]
    out_binds = [b for b in bindings if b["direction"] == "输出" and b["part"] in part_map and b["interface"] in part_map]

    # 构建控制回路网表邻接：part -> [(wire_net, other_part, my_pin_role)]
    pin_info = {t["id"]: t for t in model["terminals"]}
    net_degree = {}
    part_wires = {}
    for w in model["wires"]:
        net_degree[w["net"]] = net_degree.get(w["net"], 0) + 1
        ta, tb = pin_info.get(w["a"]), pin_info.get(w["b"])
        if ta and tb and ta["part"] in part_map and tb["part"] in part_map:
            part_wires.setdefault(ta["part"], []).append((w["net"], tb["part"], ta.get("role")))
            part_wires.setdefault(tb["part"], []).append((w["net"], ta["part"], tb.get("role")))

    coords = {}
    label_sides = {}
    dc24 = model.get("spec", {}).get("topology") == DC24

    # 左区：PLC 输入并列支路
    x_di_supply = 95
    di_step = 224 if dc24 else (152 if len(in_binds) <= 4 else 132)
    di_cols = []
    for k, b in enumerate(in_binds):
        col_x = 185 + k * di_step
        di_cols.append((col_x, b["address"]))
        coords[b["part"]] = (col_x, 250)
        coords[b["interface"]] = (col_x, 385)
        label_sides[b["interface"]] = "plc_in"
    if "INPUT_SUPPLY/feed" in part_map:
        coords["INPUT_SUPPLY/feed"] = (x_di_supply, 155)
        label_sides["INPUT_SUPPLY/feed"] = "rail_left"

    # 右区：公共上游干线（从 CONTROL/feed 出发沿单路串联走至扇出网 control.permit）
    right_start = (di_cols[-1][0] + (232 if dc24 else 195)) if di_cols else 220
    out_step = 225 if dc24 else (185 if len(out_binds) <= 3 else 168)
    stem_chain = []
    permit_net = "control.permit"
    if "CONTROL/feed" in part_map:
        cur = "CONTROL/feed"
        visited = {cur}
        while True:
            nxt = None
            for net_id, other, _ in part_wires.get(cur, ()):
                if other in visited or other == "CONTROL/return":
                    continue
                # 到达公共使能母线（连向 >=2 条支路或 interface）时停止干线延伸
                if net_id == "control.permit" or net_degree.get(net_id, 0) > 1:
                    permit_net = net_id
                    nxt = None
                    break
                nxt = other
                break
            if nxt is None:
                break
            stem_chain.append(nxt)
            visited.add(nxt)
            cur = nxt

    out_cols = [(right_start + m_idx * out_step, b["device"]) for m_idx, b in enumerate(out_binds)]
    stem_x = out_cols[0][0] if out_cols else right_start
    if "CONTROL/feed" in part_map:
        coords["CONTROL/feed"] = (stem_x, 148)
        label_sides["CONTROL/feed"] = "rail_left"

    y_stem = 218
    for item_id in stem_chain:
        coords[item_id] = (stem_x, y_stem)
        y_stem += 78

    y_permit = max(350, (y_stem - 78 + 48) if stem_chain else 250)
    y_branch_start = y_permit + 55

    # 为每条输出支路沿着真实导线拓扑追踪 PLC/Y -> ...串联触点... -> 线圈
    max_coil_y = 580
    out_iface_set = {b["interface"] for b in out_binds}
    for m_idx, b in enumerate(out_binds):
        col_x = out_cols[m_idx][0]
        chain = [b["interface"]]
        cur = b["interface"]
        seen = {cur}
        while cur != b["part"]:
            nxt = None
            for net_id, other, _ in part_wires.get(cur, ()):
                if other in seen or other in out_iface_set or other == "CONTROL/return" or other in coords:
                    continue
                if net_id in (permit_net, "control.return"):
                    continue
                nxt = other
                break
            if nxt is None:
                break
            chain.append(nxt)
            seen.add(nxt)
            cur = nxt
        if b["part"] not in chain:
            chain.append(b["part"])

        for step_idx, pid in enumerate(chain):
            cy = y_branch_start + step_idx * 84
            coords[pid] = (col_x, cy)
            max_coil_y = max(max_coil_y, cy)

    y_return = max(642, max_coil_y + 62)
    ret_x = (out_cols[-1][0] + 110) if out_cols else (stem_x + 140)
    if "CONTROL/return" in part_map:
        coords["CONTROL/return"] = (ret_x, y_return)
        label_sides["CONTROL/return"] = "rail_right"

    if dc24:
        coords["INPUT_SUPPLY/return"] = (x_di_supply, 520)
        coords["PLC/DI_COMMON"] = (di_cols[-1][0], 520)
        label_sides["INPUT_SUPPLY/return"] = "rail_left"
        label_sides["PLC/DI_COMMON"] = "plc_in"

    extra_idx = 0
    for p in parts:
        if p["id"] not in coords:
            coords[p["id"]] = (ret_x + 130 * (extra_idx + 1), 250 + extra_idx * 90)
            extra_idx += 1

    max_x = max(x for x, _ in coords.values())
    width = max(960, max_x + 155)
    height = max(705, y_return + 63)

    net_tracks = {
        "di.feed": 155,
        permit_net: y_permit,
        "control.return": y_return,
    }
    if dc24:
        net_tracks["di.return"] = 520
    net_tracks = _assign_bus_tracks(model, "control", coords, net_tracks)
    decor = {
        "di_cols": di_cols,
        "right_start": right_start,
        "out_cols": out_cols,
        "ret_x": ret_x,
        "dc24": dc24,
    }
    return width, height, coords, label_sides, net_tracks, decor


def _route_wire(a, b, net_id, net_tracks, dynamic_tracks, all_pins, allowed_ids, fallback_y_start):
    ax, ay = a
    bx, by = b
    if abs(ax - bx) <= 1e-3 and _clear_vertical(ax, ay, by, all_pins, allowed_ids):
        return _dedup_points([(ax, ay), (bx, by)])

    if net_id in net_tracks:
        ty = net_tracks[net_id]
        if abs(ay - ty) <= 1e-3:
            return _dedup_points([(ax, ay), (bx, ty), (bx, by)])
        if abs(by - ty) <= 1e-3:
            return _dedup_points([(ax, ay), (ax, ty), (bx, by)])
        sx = ax if _clear_vertical(ax, ay, ty, all_pins, allowed_ids) else ax - 24
        ex = bx if _clear_vertical(bx, ty, by, all_pins, allowed_ids) else bx - 24
        return _dedup_points([(ax, ay), (sx, ay), (sx, ty), (ex, ty), (ex, by), (bx, by)])

    if net_id not in dynamic_tracks:
        used_ys = set(net_tracks.values()) | set(dynamic_tracks.values()) | {py for _, py in all_pins.values()}
        cand = fallback_y_start
        while any(abs(cand - uy) < 12 for uy in used_ys):
            cand += 16
        dynamic_tracks[net_id] = cand
    ty = dynamic_tracks[net_id]
    sx = ax if _clear_vertical(ax, ay, ty, all_pins, allowed_ids) else ax - 24
    ex = bx if _clear_vertical(bx, ty, by, all_pins, allowed_ids) else bx - 24
    return _dedup_points([(ax, ay), (sx, ay), (sx, ty), (ex, ty), (ex, by), (bx, by)])


def _draw_main_decorations(bg, decor, swapped):
    for cols, ly in decor["mech_groups"]:
        _el(bg, "line", x1=cols[0] - 10, y1=ly, x2=cols[-1] + 10, y2=ly, **{"class": "mech-link"})
    for x1, x2, ly, label in decor["interlock_links"]:
        _el(bg, "line", x1=x1, y1=ly, x2=x2, y2=ly, **{"class": "mech-link"})
        _txt(bg, (x1 + x2) / 2, ly - 8, label, **{"class": "sub", "text-anchor": "middle"})

    for box in decor["motor_boxes"]:
        left_x, right_x = box["left_x"], box["right_x"]
        ym, mcx, gx = box["y_motor"], box["center_x"], box["pe_x"]
        _el(bg, "rect", x=left_x, y=ym, width=right_x - left_x, height=96, rx="8", **{"class": "frame"})
        mcy, mr = ym + 52, 20
        _el(bg, "path", d=f"M {mcx} {mcy - mr} A {mr} {mr} 0 1 0 {mcx} {mcy + mr} A {mr} {mr} 0 1 0 {mcx} {mcy - mr}")
        _txt(bg, mcx, mcy + 5, box["label"], **{"class": "zone", "text-anchor": "middle"})
        _txt(bg, mcx + 28, mcy + 5, "3~", **{"class": "sub"})
        gy = ym + 40
        _el(bg, "path", d=f"M {gx} {ym} V {gy} M {gx - 11} {gy} H {gx + 11} M {gx - 7} {gy + 5} H {gx + 7} M {gx - 3} {gy + 10} H {gx + 3}")

    if decor.get("rev_note"):
        rx, ry, rtxt = decor["rev_note"]
        _txt(bg, rx, ry, rtxt, **{"class": "sub"})


def _draw_control_decorations(bg, decor, height):
    di_cols = decor["di_cols"]
    sep_x = decor["right_start"] - 78
    _el(bg, "line", x1=sep_x, y1=88, x2=sep_x, y2=height - 38, **{"class": "divider"})
    _txt(bg, 28, 102, "Ⅰ · PLC 输入采样回路", **{"class": "zone"})
    title = "Ⅱ · 继电器线圈驱动与切断回路" if decor["dc24"] else "Ⅱ · 接触器线圈与硬件保护互锁回路"
    _txt(bg, sep_x + 24, 102, title, **{"class": "zone"})
    if di_cols:
        lx = di_cols[0][0] - 52
        rx = di_cols[-1][0] + 62
        _el(bg, "rect", x=lx, y=362, width=rx - lx, height=74, rx="6", **{"class": "frame"})
        _txt(bg, (lx + rx) / 2, 456, "PLC 数字量输入模块", **{"class": "sub", "text-anchor": "middle"})


def draw(model, sheet, version=None):
    devices = index(model, "devices")
    parts = [p for p in model["parts"] if p["sheet"] == sheet]
    nets = [n["id"] for n in model["nets"] if n["sheet"] == sheet]
    dc_main = sheet == "main" and model.get("spec", {}).get("topology") == DC24

    if dc_main:
        width, height, coords, label_sides, net_tracks = _layout_dc_main(model)
        fallback_track = 156
    elif sheet == "main":
        width, height, coords, label_sides, net_tracks, decor = _layout_main(model)
        fallback_track = 542
    else:
        width, height, coords, label_sides, net_tracks, decor = _layout_control(model)
        fallback_track = 415

    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=str(width),
        height=str(height),
        viewBox=f"0 0 {width} {height}",
        attrib={"data-revision": version or revision(model)},
    )
    _el(root, "style").text = STYLES
    _el(root, "rect", width=width, height=height, fill="white")
    _txt(root, 28, 34, ("主电路" if sheet == "main" else "控制回路") + " · 功能接线原理图", **{"class": "heading"})
    _txt(root, 28, 58, "实心圆点为同网连接结点，正交无圆点为跨线；端子为功能标识，厂家端号与现场接线待核。", **{"class": "sub"})
    _el(root, "line", x1=28, y1=72, x2=width - 28, y2=72, **{"class": "divider"})

    bg = _el(root, "g", id="backdrop")
    if dc_main:
        _txt(bg, 28, 98, "24 V DC 负载与支路保护", **{"class": "zone"})
    elif sheet == "main":
        _draw_main_decorations(bg, decor, swapped_phases(model))
    else:
        _draw_control_decorations(bg, decor, height)

    traces = _el(root, "g", id="wires")
    comp_layer = _el(root, "g", id="components")

    positions = {}
    for part in parts:
        key = part["id"]
        cx, cy = coords[key]
        pins = [p for p in model["terminals"] if p["part"] == key]
        positions.update(
            _draw_part(
                comp_layer,
                part,
                devices[part["device"]]["label"],
                pins,
                cx,
                cy,
                label_side=label_sides.get(key, "right"),
            )
        )

    net_set = set(nets)
    dynamic_tracks = {}
    polylines_by_net = {}
    for wire in model["wires"]:
        if wire["net"] not in net_set:
            continue
        a, b = positions[wire["a"]], positions[wire["b"]]
        pts = _route_wire(
            a,
            b,
            wire["net"],
            net_tracks,
            dynamic_tracks,
            positions,
            {wire["a"], wire["b"]},
            fallback_track,
        )
        polylines_by_net.setdefault(wire["net"], []).append(pts)
        line = _el(
            traces,
            "polyline",
            points=" ".join(f"{px:g},{py:g}" for px, py in pts),
            **{"data-wire": wire["id"], "data-net": wire["net"], "data-a": wire["a"], "data-b": wire["b"]},
        )
        _el(line, "title").text = f"{wire['id']} · {wire['a']} → {wire['b']}"

    all_terminal_pts = list(positions.values())
    for net_id, net_polys in polylines_by_net.items():
        for jx, jy in _compute_net_junctions(net_polys, all_terminal_pts):
            _el(traces, "circle", cx=f"{jx:g}", cy=f"{jy:g}", r="2.8", **{"class": "junction", "data-junction": net_id})

    if sheet == "control" and model["interlocks"]:
        _txt(
            root,
            28,
            height - 16,
            "机械与电气互锁 · " + " / ".join(r["peer"] + " → " + r["coil"] for r in model["interlocks"]),
            **{"class": "sub"},
        )
    return ET.tostring(root, encoding="unicode")


def swapped_phases(model):
    outputs = [b["device"] for b in model["bindings"] if b["direction"] == "输出"]
    if len(outputs) != 2:
        return False
    nets = {w[side]: w["net"] for w in model["wires"] for side in ("a", "b")}
    phases = [[nets.get(f"{tag}/{phase}/out") for phase in ("L1", "L2", "L3")] for tag in outputs]
    return None not in phases[0] and len(set(phases[0])) == 3 and phases[0] == phases[1][::-1]
