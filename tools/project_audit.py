"""从磁盘独立读取交付物，对照工程对象及可见 SVG 端点。"""
import csv
import hashlib
import json
from collections import Counter
from xml.etree import ElementTree as ET
from .engineering import index, revision, terminal_label
from .motor_project import check_project
from .svg_geometry import (
    check_wire_topology,
    classify_part_geometry,
    close_pt,
    parse_path_segments,
    parse_points,
)

NS = "{http://www.w3.org/2000/svg}"
SHEETS = {"main":"main_circuit.svg","control":"control_circuit.svg"}
CORE = {"design_model.json","validation.json","design_report.md","wiring.csv","devices.csv",
        "bom.csv","io_table.csv",*SHEETS.values()}


def wire_row(wire, pins, parts):
    row = {"wire":wire["id"],"net":wire["net"]}
    for side in ("a","b"):
        pin = pins[wire[side]]
        row[side] = pin["id"]
        row[side+"_label"] = terminal_label(pin)
        row[side+"_device"] = parts[pin["part"]]["device"]
    return row


def check_svg(root, m, sheet, rev):
    problems = []
    parts = {p["id"]:p for p in m["parts"] if p["sheet"]==sheet}
    pins = {p["id"]:p for p in m["terminals"] if p["part"] in parts}
    wires = {w["id"]:w for w in m["wires"] if w["a"] in pins}
    devices = index(m,"devices")
    pin_circles = {}
    pin_circle_elems = set()
    if root.get("data-revision")!=rev:
        problems.append("图版次不符")
    for attr, expected in (("data-part",parts),("data-pin",pins),("data-wire",wires)):
        found = Counter(g.get(attr) for g in root.findall(f".//*[@{attr}]"))
        if found != Counter(expected.keys()):
            problems.append(attr+" 对象集合不符")
    for group in root.findall(".//*[@data-part]"):
        key = group.get("data-part")
        if key not in parts:
            continue
        part = parts[key]
        if (group.get("data-device")!=part["device"] or group.get("data-kind")!=part["kind"]
            or group.findtext(NS+"text[@class='part']")!=part["label"]
            or group.findtext(NS+"text[@class='device']")!=devices[part["device"]]["label"]):
            problems.append(key+" 图面器件不符")
        part_pins = []
        for node in group.findall("./*[@data-pin]"):
            pid = node.get("data-pin")
            pin = pins.get(pid)
            marker = node.find(NS+"circle")
            if not pin or pin["part"]!=key or node.findtext(NS+"text")!=terminal_label(pin) or marker is None:
                problems.append(str(pid)+" 图面端子不符")
            else:
                try:
                    cx = float(marker.get("cx"))
                    cy = float(marker.get("cy"))
                    r = float(marker.get("r", "3"))
                except (TypeError, ValueError):
                    problems.append(str(pid)+" 端子坐标无效")
                    continue
                pin_circles[pid] = (cx, cy, r)
                pin_circle_elems.add(marker)
                part_pins.append((cx, cy))
        # 独立几何校验：所有两端口部件的可见图形必须与模型 part["kind"] 一致
        paths = group.findall(NS+"path")
        if len(part_pins) == 2:
            if len(paths) != 1:
                problems.append(key+" 缺少唯一符号路径")
            else:
                try:
                    segs = parse_path_segments(paths[0].get("d"), paths[0].get("transform"))
                except ValueError as exc:
                    problems.append(key+" 符号路径解析失败："+str(exc))
                else:
                    actual_kind = classify_part_geometry(segs, part_pins[0], part_pins[1])
                    if actual_kind != part["kind"]:
                        problems.append(f"{key} 可见符号几何({actual_kind})与模型类型({part['kind']})不符")
        elif paths:
            problems.append(key+" 单端口部件存在多余符号路径")

    wire_records = []
    for line in root.findall(".//*[@data-wire]"):
        key = line.get("data-wire")
        if key not in wires:
            continue
        w = wires[key]
        if line.tag != NS+"polyline" or any(line.get("data-"+k)!=w[k] for k in ("a","b","net")):
            problems.append(key+" 实际线端或网络不符")
            continue
        try:
            pts = parse_points(line.get("points",""))
        except ValueError as exc:
            problems.append(key+" 导线点列无效："+str(exc))
            continue
        pa = pin_circles.get(w["a"])
        pb = pin_circles.get(w["b"])
        if pa is None or pb is None or not close_pt(pts[0], (pa[0], pa[1])) or not close_pt(pts[-1], (pb[0], pb[1])):
            problems.append(key+" 实际线端或网络不符")
            continue
        wire_records.append(dict(id=key, net=w["net"], a=w["a"], b=w["b"], points=pts))

    junction_circles = []
    for circle in root.findall(".//"+NS+"circle"):
        if circle in pin_circle_elems:
            continue
        try:
            cx = float(circle.get("cx"))
            cy = float(circle.get("cy"))
            r = float(circle.get("r", "0"))
        except (TypeError, ValueError):
            problems.append("存在坐标无效的非端子圆")
            continue
        junction_circles.append(dict(net=circle.get("data-junction"), cx=cx, cy=cy, r=r))

    if wire_records:
        problems.extend(check_wire_topology(wire_records, pin_circles, junction_circles))
    return problems


def rows(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def inspect(folder, verify_manifest=True):
    try:
        model = json.loads((folder/"design_model.json").read_text(encoding="utf8"))
        rev = model["revision"]
        errors = []
        if revision({k:v for k,v in model.items() if k not in ("revision","parent_revision")}) != rev:
            errors.append("design_model.json 内容摘要不符")
        m, ir = model["engineering"],model["ir"]
        errors.extend(check_project(m,ir))
        if errors:
            return errors
        for sheet,name in SHEETS.items():
            errors += [name+" "+e for e in check_svg(ET.parse(folder/name).getroot(),m,sheet,rev)]
        pins, parts = index(m,"terminals"), index(m,"parts")
        expected = {
            "bom.csv":[d["bom"] for d in m["devices"] if "bom" in d],
            "devices.csv":[{"id":d["id"],"label":d["label"]} for d in m["devices"]],
            "io_table.csv":ir["io"],
        }
        for name, values in expected.items():
            desired = [{**{k:str(v) for k,v in r.items()},"revision":rev} for r in values]
            if rows(folder/name) != desired:
                errors.append(name+" 清单内容或版次不符")
        wiring = rows(folder/"wiring.csv")
        if len(wiring)!=len(m["wires"]):
            errors.append("wiring.csv 数量不符")
        for w,row in zip(m["wires"],wiring):
            if (row.get("revision")!=rev or row.get("wire")!=w["id"] or row.get("net")!=w["net"]
                or any((row.get(k),row.get(k+"_label"),row.get(k+"_device")) !=
                       (w[k],terminal_label(pins[w[k]]),parts[pins[w[k]]["part"]]["device"]) for k in ("a","b"))):
                errors.append(w["id"]+" 接线表不符")
        validation = json.loads((folder/"validation.json").read_text(encoding="utf8"))
        if validation.get("model_revision")!=rev or not validation["passed"]:
            errors.append("validation.json 版次或校核状态不符")
        if verify_manifest:
            manifest = json.loads((folder/"deliverables.json").read_text(encoding="utf8"))
            files = CORE | ({"fx2n_draft.txt"} if model["params"]["plc"]=="FX2N" and validation["stages"]["simulated"] else set())
            if manifest["revision"]!=rev or set(manifest["files"])!=files:
                errors.append("成果清单版次或文件集合不符")
            if (folder/"run_meta.json").exists():
                meta = json.loads((folder/"run_meta.json").read_text(encoding="utf8"))
                if meta.get("status")=="complete" and (meta.get("model_revision")!=rev
                    or meta.get("parent_revision")!=model.get("parent_revision")):
                    errors.append("run_meta.json 修订链不符")
                if meta.get("mode")=="offline_edit":
                    changes = json.loads((folder/"change_set.json").read_text(encoding="utf8"))
                    if (changes["revision"]!=rev or changes["parent_revision"]!=model["parent_revision"]
                        or manifest.get("change_set_sha256")!=hashlib.sha256((folder/"change_set.json").read_bytes()).hexdigest()):
                        errors.append("change_set.json 修订链或差异摘要不符")
            for name in files:
                if manifest["files"].get(name)!=hashlib.sha256((folder/name).read_bytes()).hexdigest():
                    errors.append(name+" 文件摘要不符")
        return errors
    except (ValueError, OSError, ET.ParseError, KeyError, TypeError, AttributeError, csv.Error) as exc:
        return ["工程成果无法核对："+str(exc)]
