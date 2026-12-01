from tempfile import TemporaryDirectory
from tools.engineering import index
from tools.project_audit import inspect, wire_row
import hashlib
from tools.fx2n import instructions
import os
import re
import subprocess
import sys
import csv
import json
from pathlib import Path, PureWindowsPath
from tools.design import MODES, STAGE_LABELS, validate_design
from tools.notes import check_note
from tools.schematics import control_diagram, power_diagram


def safe(root, name):
    root = Path(root).resolve()
    win = PureWindowsPath(name)
    if not name or win.drive or win.root or name.startswith("~") or ".." in win.parts or ":" in name:
        raise ValueError("路径超出任务目录")
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("路径超出任务目录")
    return path


def limit(key, default):
    value = int(os.environ.get("MOTOR_" + key, default))
    if value < 1:
        raise ValueError("资料上限配置须为正整数")
    return value


def save_upload(root, name, data):
    if (not name or PureWindowsPath(name).name != name or name.endswith((" ", "."))
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or PureWindowsPath(name).is_reserved()
        or Path(name).suffix.lower() not in {".txt",".csv",".md",".pdf",".json"}):
        raise ValueError("上传文件名称或格式无效")
    if len(data) > limit("FILE_BYTES", 8_000_000):
        raise ValueError("单文件过大")
    folder = safe(root, "materials")
    folder.mkdir(exist_ok=True)
    lock = safe(root, ".upload-lock")
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError("当前任务正在写入，请稍后重试") from None
    try:
        total = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
        if total + len(data) > limit("TASK_BYTES", 32_000_000):
            raise ValueError("任务资料总量超限")
        path = safe(folder, name)
        index = 1
        while path.exists():
            index += 1
            path = safe(folder, f"{Path(name).stem}-{index}{Path(name).suffix}")
        with path.open("xb") as file:
            try:
                file.write(data)
            except OSError:
                file.close()
                path.unlink(missing_ok=True)
                raise
        return path
    finally:
        lock.rmdir()


def read_material(root, name):
    p = safe(root, name)
    if not (p == root / "task.md" or p.is_relative_to(root / "materials")):
        raise ValueError("只读任务与资料")
    if p.stat().st_size > limit("FILE_BYTES", 8_000_000):
        raise ValueError("单文件过大")
    if p.suffix.lower() == ".pdf":
        try:
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("pdf_reader.py")),
                str(p), str(limit("PDF_PAGES",80)), str(limit("TEXT_CHARS",300000))],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=limit("PDF_SECONDS",12))
        except subprocess.TimeoutExpired:
            raise ValueError("PDF 解析超时") from None
        text = result.stdout.decode("utf8")
        if result.returncode:
            raise ValueError(text or "PDF 无法读取")
        return text
    if p.suffix.lower() not in (".txt", ".md", ".csv", ".json"):
        raise ValueError("不支持此格式")
    text = p.read_text(encoding="utf-8-sig")
    if len(text) > limit("TEXT_CHARS",300000):
        raise ValueError("资料文本量超限")
    return text


def dump(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def table(rows):
    keys = list(rows[0])

    def line(values):
        return "| " + " | ".join(str(v).replace("|", "／") for v in values) + " |"

    return "\n".join([line(keys), line(["---"] * len(keys))] + [line(r.values()) for r in rows])


def export(folder, d, validation, note):
    if not validation or not validation["passed"] or validation != validate_design(d):
        raise ValueError("请先校验当前版本")
    check_note(note, d)
    with TemporaryDirectory(dir=folder) as staging:
        temp = Path(staging)
        _write_design(temp, d, validation, note)
        model = json.loads((temp/"design_model.json").read_text(encoding="utf8"))
        if model.get("engineering"):
            errors = inspect(temp, verify_manifest=False)
            if errors:
                raise ValueError("成果校核失败：" + "；".join(errors))
            hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in temp.iterdir()}
            dump(temp/"deliverables.json", dict(revision=model["revision"],files=hashes))
        published = []
        try:
            for path in sorted(temp.iterdir(),key=lambda p:p.name=="deliverables.json"):
                os.link(path,folder/path.name)
                published.append(folder/path.name)
        except OSError as exc:
            for path in published:
                path.unlink()
            raise ValueError("无法发布完整版本；请使用新的版本目录并检查文件权限") from exc


def _write_design(folder, d, validation, note):
    ir = d["ir"]
    model = dict(ir=ir, params=d["params"], intent=d.get("intent"), evidence=d.get("evidence", {}),
                 site_candidates=d.get("site_candidates", []), frequency=d.get("frequency"))
    if d.get("engineering"):
        model["engineering"] = d["engineering"]
    content = json.dumps(model, ensure_ascii=False, sort_keys=True).encode()
    model["revision"] = hashlib.sha256(content).hexdigest()
    model["parent_revision"] = d.get("parent_revision")
    graph = model.get("engineering")
    bom = [item["bom"] for item in graph["devices"] if "bom" in item] if graph else ir["devices"]
    tables = {"bom":bom,"io_table":ir["io"]}
    if graph:
        pins, parts = index(graph,"terminals"),index(graph,"parts")
        tables.update(devices=[{"id":v["id"],"label":v["label"]} for v in graph["devices"]],
                      wiring=[wire_row(w,pins,parts) for w in graph["wires"]])
        validation = dict(validation,model_revision=model["revision"])
    for name, rows in tables.items():
        if graph:
            rows = [dict(row,revision=model["revision"]) for row in rows]
        with (folder / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    (folder / "main_circuit.svg").write_text(power_diagram(d, model["revision"]), encoding="utf8")
    (folder / "control_circuit.svg").write_text(control_diagram(d, model["revision"]), encoding="utf8")
    if d["params"]["plc"] == "FX2N" and validation["stages"]["simulated"]:
        (folder / "fx2n_draft.txt").write_text("\n".join(instructions(d["ir"])) + "\n", encoding="utf8")
    dump(folder / "validation.json", validation)
    dump(folder / "design_model.json", model)
    p = d["params"]
    report = [
        f"# {p['plc']} · {MODES[p['mode']]}设计初稿",
        "工程开发辅助智能体 · 第一阶段单电机控制",
        "**工程设计初稿生成完成｜未完成工程验收**",
        "验证记录：" + "，".join(f"{STAGE_LABELS[k]} {k}（{'已记录' if v else '未验证'}）" for k,v in validation["stages"].items()),
        f"模型修订 {model['revision']}。",
        "## 设计说明",
        note,
        "## 参数与依据",
        f"{p['power_kw']} kW，{p['voltage_v']} V。来源与假设：{p['source']}",
        f"额定线电流 {d['current']:.2f} A。{d['calculation']}",
        f"来源类型 {validation['nameplate']['source_type']}。{validation['nameplate']['condition']}。{validation['nameplate']['warning']}",
        d.get("intent", {}).get("assumption", ""),
        "### 资料引文（真实性待核）",
        "\n".join(f"- {k} · {v['file']} · {v['quote']}" for k,v in d.get("evidence",{}).items()),
        "## 主电路",
        "![主电路](main_circuit.svg)",
        "## 控制电路",
        "![控制电路](control_circuit.svg)",
        "停止及过载常闭触点串入线圈回路。PLC 输入采用独立触点或隔离反馈接口，线圈电压和驱动能力按实际器件核对。",
        "## 元器件选型",
        table(bom),
        "## PLC 分配",
        table(d["io"]),
        "## 梯形图网络思路",
        "\n".join(f"{i}. {s}" for i, s in enumerate(d["logic"], 1)),
        "## 校验与复核",
        "未核实项目须人工核对。",
        "\n".join(f"- {r['status']} · {r['id']} · {r['reason']}" for r in validation["rules"]),
        validation["范围"],
        "图中输出接口驱动能力、触点数量、线圈电源、保护配合和现场时序均需按实机核定。",
    ]
    (folder / "design_report.md").write_text("\n\n".join(report), encoding="utf8")
