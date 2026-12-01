"""Stage 2.1 回归与故障注入测试：SVG 独立几何符号与导线拓扑校验。"""
from xml.etree import ElementTree as ET

import pytest
from test_design import params
from tools.design import build, validate_design
from tools.files import export
from tools.project_audit import NS, inspect
from tools.svg_geometry import parse_points, segment_relation


def _export_case(tmp_path, mode="reverse"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    p = params()
    p["mode"] = mode
    d = build(p)
    v = validate_design(d)
    assert v["passed"]
    export(tmp_path, d, v, "Stage 2.1 测试")
    assert inspect(tmp_path) == []
    return tmp_path


def _load_svg(folder, filename):
    path = folder / filename
    tree = ET.parse(path)
    return path, tree, tree.getroot()


def _save_svg(path, tree):
    path.write_text(ET.tostring(tree.getroot(), encoding="unicode"), encoding="utf8")


def test_direct_and_reverse_pass_with_real_crossings_and_junctions(tmp_path):
    for mode in ("direct", "reverse"):
        folder = _export_case(tmp_path / mode, mode=mode)
        assert inspect(folder) == []
        _, _, ctrl_root = _load_svg(folder, "control_circuit.svg")
        junctions = ctrl_root.findall(".//*[@data-junction]")
        assert len(junctions) > 0, "多分支同网母线应绘制连接结点"
        if mode == "reverse":
            _, _, main_root = _load_svg(folder, "main_circuit.svg")
            wires = main_root.findall(".//*[@data-wire]")
            crossings = 0
            parsed = [(w.get("data-net"), parse_points(w.get("points"))) for w in wires]
            for i in range(len(parsed)):
                n1, p1 = parsed[i]
                for j in range(i + 1, len(parsed)):
                    n2, p2 = parsed[j]
                    if n1 == n2:
                        continue
                    for a in range(len(p1) - 1):
                        for b in range(len(p2) - 1):
                            kind, _ = segment_relation((p1[a], p1[a + 1]), (p2[b], p2[b + 1]))
                            if kind == "interior_cross":
                                crossings += 1
            assert crossings > 0, "正反转主电路三相换相汇流应存在真实正交跨线且不被误报"
            assert len(main_root.findall(".//*[@data-junction]")) > 0


def test_fault_nc_symbol_replaced_by_no_keeps_data_kind(tmp_path):
    folder = _export_case(tmp_path, mode="reverse")
    path, tree, root = _load_svg(folder, "control_circuit.svg")
    sb0 = root.find(".//*[@data-part='SB0/stop']")
    assert sb0 is not None and sb0.get("data-kind") == "nc"
    sym = sb0.find(NS + "path")
    assert sym is not None
    # 篡改为常开触点几何（去掉跨隙斜线），但保留 data-kind="nc" 与全部 ID
    sym.set("d", "M0 -14V-4M-8 -4H8M-8 4H8M0 4V14")
    _save_svg(path, tree)
    errors = inspect(folder, verify_manifest=False)
    assert any("SB0/stop" in e and "几何" in e for e in errors), errors


def test_fault_no_symbol_replaced_by_nc_keeps_data_kind(tmp_path):
    folder = _export_case(tmp_path, mode="reverse")
    path, tree, root = _load_svg(folder, "control_circuit.svg")
    sb1 = root.find(".//*[@data-part='SB1/feedback']")
    assert sb1 is not None and sb1.get("data-kind") == "no"
    sym = sb1.find(NS + "path")
    sym.set("d", "M0 -14V-4M-8 -4H8M-8 4H8M0 4V14M-9 9L9 -9")
    _save_svg(path, tree)
    errors = inspect(folder, verify_manifest=False)
    assert any("SB1/feedback" in e and "几何" in e for e in errors), errors


def test_fault_driver_replaced_by_no_caught(tmp_path):
    folder = _export_case(tmp_path, mode="reverse")
    path, tree, root = _load_svg(folder, "control_circuit.svg")
    drv = root.find(".//*[@data-part='PLC/Y0']")
    assert drv is not None and drv.get("data-kind") == "driver"
    sym = drv.find(NS + "path")
    sym.set("d", "M0 -14V-4M-8 -4H8M-8 4H8M0 4V14")
    _save_svg(path, tree)
    errors = inspect(folder, verify_manifest=False)
    assert any("PLC/Y0" in e and "几何" in e for e in errors), errors


def test_equivalent_l_command_geometry_passes_not_string_matching(tmp_path):
    folder = _export_case(tmp_path, mode="direct")
    path, tree, root = _load_svg(folder, "control_circuit.svg")
    sb1 = root.find(".//*[@data-part='SB1/feedback']")
    sym = sb1.find(NS + "path")
    # 使用等价的 L 命令改写完全相同的几何线段，验证不是字符串比对
    sym.set("d", "M0 -14L0 -4M-8 -4L8 -4M-8 4L8 4M0 4L0 14")
    _save_svg(path, tree)
    assert inspect(folder, verify_manifest=False) == []


def test_fault_symbol_shifted_or_removed(tmp_path):
    folder1 = _export_case(tmp_path / "shift", mode="direct")
    path, tree, root = _load_svg(folder1, "control_circuit.svg")
    sb0 = root.find(".//*[@data-part='SB0/stop']")
    sym = sb0.find(NS + "path")
    tx, ty = sym.get("transform").replace("translate(", "").replace(")", "").split()
    sym.set("transform", f"translate({float(tx) + 5:g} {ty})")
    _save_svg(path, tree)
    errors = inspect(folder1, verify_manifest=False)
    assert any("SB0/stop" in e for e in errors), errors

    folder2 = _export_case(tmp_path / "remove", mode="direct")
    path, tree, root = _load_svg(folder2, "control_circuit.svg")
    sb0 = root.find(".//*[@data-part='SB0/stop']")
    sb0.remove(sb0.find(NS + "path"))
    _save_svg(path, tree)
    errors2 = inspect(folder2, verify_manifest=False)
    assert any("SB0/stop" in e and "缺少唯一符号路径" in e for e in errors2), errors2


def test_fault_wire_routes_through_unrelated_terminal(tmp_path):
    folder = _export_case(tmp_path, mode="reverse")
    path, tree, root = _load_svg(folder, "control_circuit.svg")
    # 找到所有端子坐标
    pins = {}
    for g in root.findall(".//*[@data-pin]"):
        c = g.find(NS + "circle")
        pins[g.get("data-pin")] = (float(c.get("cx")), float(c.get("cy")))
    wire = root.find(".//*[@data-wire='control.feed/w1']")
    assert wire is not None
    a_id, b_id = wire.get("data-a"), wire.get("data-b")
    unrelated_id, (ux, uy) = next((pid, xy) for pid, xy in pins.items() if pid not in (a_id, b_id))
    pts = parse_points(wire.get("points"))
    # 保持起止端点与 data-a/data-b/data-net 不变，但在中间绕经无关端子坐标
    jog_x = pts[0][0] - 40
    tampered = [pts[0], (jog_x, pts[0][1]), (jog_x, uy), (ux, uy), (jog_x, uy), (jog_x, pts[-1][1]), pts[-1]]
    wire.set("points", " ".join(f"{x:g},{y:g}" for x, y in tampered))
    _save_svg(path, tree)
    errors = inspect(folder, verify_manifest=False)
    assert any(unrelated_id in e and "无关端子" in e for e in errors), errors


def test_fault_different_nets_colinear_overlap(tmp_path):
    folder = _export_case(tmp_path, mode="reverse")
    path, tree, root = _load_svg(folder, "control_circuit.svg")
    w1 = root.find(".//*[@data-wire='di.X0/w1']")
    w2 = root.find(".//*[@data-wire='di.X1/w1']")
    assert w1 is not None and w2 is not None
    p1 = parse_points(w1.get("points"))
    p2 = parse_points(w2.get("points"))
    mid_y1 = p1[0][1] + (p1[-1][1] - p1[0][1]) * 0.3
    mid_y2 = p1[0][1] + (p1[-1][1] - p1[0][1]) * 0.7
    tampered = [p2[0], (p2[0][0], mid_y1), (p1[0][0], mid_y1), (p1[0][0], mid_y2), (p2[-1][0], mid_y2), p2[-1]]
    w2.set("points", " ".join(f"{x:g},{y:g}" for x, y in tampered))
    _save_svg(path, tree)
    errors = inspect(folder, verify_manifest=False)
    assert any("共线重叠" in e for e in errors), errors


@pytest.mark.parametrize("with_attr", [True, False])
def test_fault_junction_placed_on_cross_net_crossing(tmp_path, with_attr):
    folder = _export_case(tmp_path, mode="reverse")
    path, tree, root = _load_svg(folder, "main_circuit.svg")
    wires = root.findall(".//*[@data-wire]")
    cross_pt = None
    cross_net = None
    parsed = [(w.get("data-net"), parse_points(w.get("points"))) for w in wires]
    for i in range(len(parsed)):
        n1, p1 = parsed[i]
        for j in range(i + 1, len(parsed)):
            n2, p2 = parsed[j]
            if n1 == n2:
                continue
            for a in range(len(p1) - 1):
                for b in range(len(p2) - 1):
                    kind, pt = segment_relation((p1[a], p1[a + 1]), (p2[b], p2[b + 1]))
                    if kind == "interior_cross":
                        cross_pt, cross_net = pt, n1
                        break
                if cross_pt:
                    break
            if cross_pt:
                break
        if cross_pt:
            break
    assert cross_pt is not None
    attrs = {"cx": f"{cross_pt[0]:g}", "cy": f"{cross_pt[1]:g}", "r": "2.6", "class": "junction"}
    if with_attr:
        attrs["data-junction"] = cross_net
    ET.SubElement(root, NS + "circle", attrs)
    _save_svg(path, tree)
    errors = inspect(folder, verify_manifest=False)
    assert errors, "在不同网络跨线交点放置连接结点必须被检出"


def test_fault_missing_or_orphan_same_net_junction(tmp_path):
    folder1 = _export_case(tmp_path / "missing_j", mode="reverse")
    path, tree, root = _load_svg(folder1, "control_circuit.svg")
    parent_map = {c: p for p in root.iter() for c in p}
    j = root.find(".//*[@data-junction]")
    assert j is not None
    parent_map[j].remove(j)
    _save_svg(path, tree)
    errors = inspect(folder1, verify_manifest=False)
    assert any("缺少连接结点" in e for e in errors), errors

    folder2 = _export_case(tmp_path / "orphan_j", mode="reverse")
    path, tree, root = _load_svg(folder2, "control_circuit.svg")
    ET.SubElement(
        root,
        NS + "circle",
        {"cx": "10", "cy": "10", "r": "2.6", "class": "junction", "data-junction": "di.feed"},
    )
    _save_svg(path, tree)
    errors2 = inspect(folder2, verify_manifest=False)
    assert any("不在同网有效汇合点" in e for e in errors2), errors2
