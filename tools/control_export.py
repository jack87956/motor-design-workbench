"""Stage 3/4 冻结验收性质包加载、全链路成果原子导出与独立完整性审计。"""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from .braking_calc import evaluate_plug_braking
from .control_diagram import draw_state_machine
from .control_spec import COUNTER_PREDICATES, canonical_hash, counter_reference, extract_interface_summary
from .control_verify import verify_spec
from .design import calc_rated_current
from .engineering import revision, validate as validate_engineering
from .evidence import excerpts
from .files import read_material, safe
from .fx2n_stage3 import verify_fx2n_equivalence
from .project_audit import check_svg
from .project_drawing import draw
from .spec_to_project import extract_deliverable_tables, synthesize_project_from_spec

ROOT = Path(__file__).resolve().parents[1]
BUILTIN_PACK_DIR = ROOT / "data" / "control_specs"
STAGE3_CORE_FILES = {
    "control_spec.json",
    "property_pack.json",
    "verification_report.json",
    "audit_trail.json",
    "control_state_diagram.svg",
    "design_report.md",
    "engineering_model.json",
    "main_circuit.svg",
    "control_circuit.svg",
    "fx2n_program.txt",
    "fx2n_equivalence.json",
    "bom.csv",
    "io_table.csv",
    "wiring.csv",
    "devices.csv",
}


def list_builtin_packs():
    """列出内置的所有只读冻结验收性质包。"""
    packs = []
    if not BUILTIN_PACK_DIR.exists():
        return packs
    for path in sorted(BUILTIN_PACK_DIR.glob("*_pack.json")):
        data = json.loads(path.read_text(encoding="utf8"))
        if data.get("frozen"):
            packs.append(data)
    return packs


def _collect_state_refs(obj, out):
    if isinstance(obj, dict):
        if "state_is" in obj and isinstance(obj["state_is"], str):
            out.add(obj["state_is"])
        for val in obj.values():
            _collect_state_refs(val, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_state_refs(item, out)


def _collect_counter_refs(obj, out):
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key in COUNTER_PREDICATES:
                try:
                    out.add(counter_reference(key, val))
                except ValueError:
                    pass
            else:
                _collect_counter_refs(val, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_counter_refs(item, out)


def pack_summary(pack):
    """返回发给智能体或界面展示的只读性质包摘要（不含修改权限）。"""
    state_refs = set()
    counter_refs = set()
    _collect_state_refs(pack.get("properties", []), state_refs)
    _collect_counter_refs(pack.get("properties", []), counter_refs)
    _collect_counter_refs(pack.get("environment_assumptions", []), counter_refs)
    return {
        "pack_id": pack["pack_id"],
        "title": pack.get("title", pack["pack_id"]),
        "frozen": bool(pack.get("frozen")),
        "pack_sha256": canonical_hash(pack),
        "required_inputs": list(pack.get("required_inputs", [])),
        "required_outputs": list(pack.get("required_outputs", [])),
        **({"required_state_ids": sorted(state_refs)} if state_refs else {}),
        **({"required_counter_ids": sorted(counter_refs)} if counter_refs else {}),
        "environment_assumptions": [
            {"id": a.get("id"), "description": a.get("description", "")}
            for a in pack.get("environment_assumptions", [])
        ],
        "requirements": [
            {"id": r["id"], "criticality": r.get("criticality", "functional"), "quote": r.get("quote", "")}
            for r in pack.get("requirements", [])
        ],
        "property_count": len(pack.get("properties", [])),
        **({"hardware": pack["hardware"]} if "hardware" in pack else {}),
        **({"motors": pack["motors"]} if "motors" in pack else {}),
        **({"braking": pack["braking"]} if "braking" in pack else {}),
    }


def load_property_pack(pack_id_or_path, task_root=None):
    """按 pack_id 加载内置/任务已冻结包，或从任务 materials 目录读取用户上传的冻结 JSON 性质包。"""
    for pack in list_builtin_packs():
        if pack["pack_id"] == pack_id_or_path:
            return pack
    if task_root is not None:
        from .files import safe
        mat_dir = Path(task_root) / "materials"
        if mat_dir.is_dir():
            for p in sorted(mat_dir.rglob("*.json")):
                try:
                    data = json.loads(p.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and data.get("frozen") is True and data.get("pack_id") == pack_id_or_path and data.get("properties"):
                    return data
        candidate = safe(task_root, pack_id_or_path)
        if candidate.is_file() and candidate.suffix.lower() == ".json":
            data = json.loads(candidate.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict) or not data.get("frozen"):
                raise ValueError("自定义性质包必须为合法 JSON 且显式设置 frozen=true")
            if not data.get("pack_id") or not data.get("properties"):
                raise ValueError("自定义性质包缺少 pack_id 或 properties")
            return data
    raise ValueError(f"未找到冻结验收性质包：{pack_id_or_path}")


def list_task_packs(task_root=None):
    """列出内置冻结性质包及任务 materials 中的自定义冻结性质包摘要。"""
    items = [pack_summary(p) for p in list_builtin_packs()]
    if task_root is not None:
        mat_dir = Path(task_root) / "materials"
        if mat_dir.is_dir():
            for p in sorted(mat_dir.rglob("*.json")):
                try:
                    data = json.loads(p.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and data.get("frozen") and data.get("properties"):
                    rel = p.relative_to(Path(task_root)).as_posix()
                    summary = pack_summary(data)
                    summary["source_file"] = rel
                    items.append(summary)
    return items


def _md_table(headers, rows):
    def fmt(vals):
        return "| " + " | ".join(str(v).replace("|", "／").replace("\n", " ") for v in vals) + " |"
    return "\n".join([fmt(headers), fmt(["---"] * len(headers))] + [fmt(r) for r in rows])


def _write_csv(path, headers, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=headers, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({h: row.get(h, "") for h in headers})


def _distribution_report(sizing):
    steady = sizing["continuous_witness"]
    start = sizing["peak_witness"]
    sections = [
        "## 多电机分级配电与并发负载计算书",
        (f"最大并发持续母排电流 **{sizing['I_bus_cont']:g} A**，最多同时运行 "
         f"**{sizing['max_concurrent_motors']} 台**。持续电流见证为 {steady['state']}，"
         f"运行电机为 {', '.join(steady['motors']) or '无'}。"),
        (f"普通冷启动尖峰 **{sizing['I_peak']:g} A**。见证为 {start['from_state']} → {start['to_state']} "
         f"（{start['transition'] or '保持'}），已有负载 {', '.join(start['running_motors']) or '无'}，"
         f"新启 {', '.join(start['new_motors']) or '无'}。"),
    ]
    if "braking_inrush" in sizing:
        brk = sizing["braking_inrush"]
        regime_zh = "串限流电阻反接制动" if brk["resistor"] else "不串电阻直接反接制动"
        w = brk.get("witness")
        w_txt = f"{w['from_state']} → {w['to_state']}（{w['transition'] or '保持'}）" if w else "未检出可达制动边"
        outs_txt = ", ".join(brk.get("braking_outputs") or ()) or "无"
        sections.extend([
            "### 启动工况与反接制动工况冲击电流区分",
            (
                f"- 普通冷启动工况（转差率 s = 1）：启动尖峰 **{sizing['I_peak']:g} A**（见证：{start['from_state']} → {start['to_state']}）。\n"
                f"- 反接制动工况（{regime_zh}）：见证 {w_txt}，投入输出 `{outs_txt}`，独立核定要求：**须按现场参数单独核算**。\n"
                f"- 计算依据：{brk['basis']}\n"
                f"- {brk['boundary']}"
            ),
        ])
    sections.extend([
        _md_table(
            ["电机", "功率 kW", "线电压 V", "额定电流 A", "启动倍率", "电流依据", "铭牌引文"],
            [[m["id"], m["power_kw"], m["voltage_v"], f"{m['rated_a']:g}", m["start_factor"],
              m["rated_basis"], f"{m['evidence']['file']} · {m['evidence']['quote']}"]
             for m in sizing["branches"]],
        ),
        _md_table(
            ["支路", "接触器", "热继电器", "支路开关", "支路导线"],
            [[m["id"], m["contactor"]["spec"], m["overload"]["spec"], m["breaker"]["spec"], m["wire"]["spec"]]
             for m in sizing["branches"]],
        ),
        (f"总进线计算电流 **{sizing['I_calc']:g} A**，按持续母排电流乘 1.25。"
         f"总开关为 {sizing['main_breaker']['spec']}，主干为 {sizing['main_wire']['spec']}。"
         f"{sizing['main_breaker']['basis']}"),
        "\n".join(f"- {item}" for item in sizing["assumptions"]),
    ])
    return sections


def _build_stage3_report(spec, pack, report, audit_trail, note, *, eng_model=None, tables=None, fx2n_eq=None):
    iface = extract_interface_summary(spec)
    prop_rows = [
        [r["id"], r["kind"], "通过" if r["passed"] else "失败", r["reason_code"], r["message"]]
        for r in report["property_results"]
    ]
    req_rows = [
        [r["id"], r["criticality"], r["status"], ", ".join(r["property_ids"]), r["quote"]]
        for r in report["requirement_coverage"]
    ]
    round_rows = [
        [
            r["round"],
            "通过" if r["passed"] else "失败",
            ", ".join(r["reason_codes"]) or "无",
            "是" if r.get("pack_tamper_attempt") else "否",
            (r.get("spec_sha256") or "")[:12],
        ]
        for r in audit_trail
    ]
    tmr_text = (
        "、".join(f"{t['id']} ({t['preset_ms']:g} ms)" for t in iface["timers"])
        if iface["timers"]
        else "无"
    )
    sections = [
        f"# 声明式控制与物理工程综合报告 · {spec['name']}",
        "**工程开发辅助智能体 · 形式化控制逻辑 + FX2N PLC 指令表 + 物理原理图全链路初稿｜未完成现场及实机验收**",
        (
            f"- 冻结性质包：`{pack['pack_id']}`（{pack.get('title', '')}，SHA-256 `{report['pack_sha256'][:12]}`）\n"
            f"- 候选规格指纹：`{report['spec_sha256'][:12]}`\n"
            f"- 迭代轮次：`{len(audit_trail)}` 轮；形式化结论：**全部五维验证通过**"
        ),
        "## 设计说明",
        note.strip() or spec.get("description", "基于独立冻结性质包生成并经五维形式化验证通过。"),
        "## 控制接口摘要",
        (
            f"- 输入信号（{len(iface['inputs'])}）：`{', '.join(iface['inputs'])}`\n"
            f"- 输出信号（{len(iface['outputs'])}）：`{', '.join(iface['outputs'])}`\n"
            f"- 定时器（{len(iface['timers'])}）：{tmr_text}\n"
            f"- 状态数 / 转移数：{iface['state_count']} / {iface['transition_count']}"
        ),
        "## 控制状态机图",
        "![控制状态机图](control_state_diagram.svg)",
    ]
    if eng_model is not None and tables is not None:
        sections.extend([
            "## 主电路与控制回路原理图",
            "![主电路原理图](main_circuit.svg)",
            "![控制回路原理图](control_circuit.svg)",
            "## 物料清单 BOM",
            _md_table(
                ["器件", "数量", "规格", "依据"],
                [[r["器件"], r["数量"], r["规格"], r["依据"]] for r in tables["bom"]],
            ),
            "## PLC I/O 地址分配表",
            _md_table(
                ["方向", "信号", "PLC地址", "对应器件", "控制端子"],
                [[r["方向"], r["信号"], r["PLC地址"], r["对应器件"], r["控制端子"]] for r in tables["io"]],
            ),
        ])
        if "hardware" in pack:
            source = pack["hardware"]["supply_evidence"]
            sections.extend([
                "## 负载与切断接点",
                f"电源依据为 {source['file']} 中的「{source['quote']}」。",
                _md_table(
                    ["输出信号", "PLC 地址", "中间继电器", "负载", "独立常闭切断输入"],
                    [[b["signal"], b["address"], b["relay"], b["device"], ", ".join(b["cutoff_inputs"]) or "无"]
                     for b in eng_model["load_branches"]],
                ),
            ])
    if eng_model is not None and "sizing" in eng_model:
        sections.extend(_distribution_report(eng_model["sizing"]))
    if eng_model is not None and "braking" in eng_model:
        brk = eng_model["braking"]
        mode_zh = "正反转双向反接制动" if brk.get("mode") == "bidirectional" else "单向运转反接制动"
        prin_zh = "速度原则（速度继电器 KS）" if brk.get("principle") == "speed" else "时间原则（定时切除）"
        ohm = brk.get("resistor_ohm_ref")
        if brk.get("resistor"):
            if isinstance(ohm, (int, float)) and not isinstance(ohm, bool) and ohm > 0:
                src = brk.get("resistor_source")
                src_zh = (
                    "本轮计算教学参考约"
                    if src in ("current_run_calc", "reconciled_from_motor_nameplate", "reconciled_from_task_materials", "verified_motor_nameplate")
                    else "教学参考约"
                )
                res_zh = f"串联三相限流电阻 R（{src_zh} {ohm:g} Ω/相，实际阻值与短时热容量待核）"
            else:
                res_zh = "串联三相限流电阻 R（阻值与短时热容量待核，缺少已核对的当前电机铭牌依据）"
        else:
            res_zh = "不串限流电阻（小功率直接换相制动）"
        brk_lines = [
            f"- 制动模式：**{mode_zh}**（主回路拓扑 `{eng_model['spec'].get('topology', '')}`）",
            f"- 结束判据：**{prin_zh}**",
            f"- 限流电阻配置：**{res_zh}**",
        ]
        binding = brk.get("nameplate_binding")
        if isinstance(binding, dict):
            if binding.get("motor_id"):
                ev = binding.get("evidence") or {}
                brk_lines.append(
                    f"- 铭牌绑定来源：电机 `{binding['motor_id']}`（{binding.get('power_kw'):g} kW / {binding.get('voltage_v'):g} V / "
                    f"{binding.get('rated_a'):g} A，启动倍率 {binding.get('start_factor'):g}，资料 `{ev.get('file', '')}` · {ev.get('quote', '')}）"
                )
            elif binding.get("source") == "task_materials":
                ev_items = [
                    f"{k}={v.get('quote', '')}（{v.get('file', '')}）"
                    for k, v in (binding.get("evidence") or {}).items()
                    if isinstance(v, dict)
                ]
                brk_lines.append(
                    f"- 铭牌绑定来源：{binding.get('power_kw'):g} kW / {binding.get('voltage_v'):g} V / {binding.get('rated_a'):g} A"
                    + (f"（核对摘录：{'；'.join(ev_items)}）" if ev_items else "")
                )
        conflict = brk.get("conflict_reconciliation")
        if isinstance(conflict, dict) and conflict.get("detected"):
            diffs = "、".join(
                f"{item.get('field')}: 传入 {item.get('submitted')} → 当前铭牌 {item.get('verified')}"
                for item in (conflict.get("mismatches") or ())
            )
            sub_ohm = conflict.get("submitted_ohm_ref")
            rec_ohm = conflict.get("recalculated_ohm_ref")
            ohm_delta = (
                f"（旧估算 {sub_ohm:g} Ω/相已作废，重算为 {rec_ohm:g} Ω/相）"
                if isinstance(sub_ohm, (int, float)) and isinstance(rec_ohm, (int, float))
                else ""
            )
            brk_lines.append(f"- 铭牌参数冲突核对与重算：检测到传入制动参数与当前已核对铭牌冲突（{diffs}），已按当前铭牌重算{ohm_delta}，未沿用旧值。")
        if brk.get("basis"):
            brk_lines.append(f"- 计算与选型依据：{brk['basis']}")
        if brk.get("resistor_basis"):
            brk_lines.append(f"- 限流电阻估算说明：{brk['resistor_basis']}")
        if "braking_eval" in eng_model and "sizing" not in eng_model:
            ev = eng_model["braking_eval"]["result"]
            brk_lines.append(
                f"- 冲击电流工况区分：普通冷启动工况（s = 1）估算电流约 {ev['start_current_a']:g} A；"
                "反接制动工况投入瞬间转差率接近 s ≈ 2，不可直接按普通启动电流或单一通用倍数替代断路器瞬动整定与接触器 AC-4 核算（适用边界：须按实际死区后残余转速、等效阻抗及厂家保护曲线另行核定，待核）。"
            )
        sections.extend([
            "## 反接制动方式与限流电阻决策依据",
            "\n".join(brk_lines),
        ])
    if iface["counters"]:
        sections.extend([
            "## 有界计数器",
            _md_table(["计数器", "预置值"], [[c["id"], c["preset"]] for c in iface["counters"]]),
        ])
    if fx2n_eq is not None:
        sections.extend([
            "## 三菱 FX2N 指令表编译与逐边等价性证明",
            (
                f"- 有效指令条数：`{fx2n_eq['instruction_count']}`\n"
                f"- 独立堆栈虚拟机全可达图等价性核验：**{'通过（完全等价）' if fx2n_eq['equivalent'] else '失败'}** "
                f"（遍历 `{fx2n_eq['checked_states']}` 个符号状态、`{fx2n_eq['checked_transitions']}` 条合法转移边，零偏差）"
            ),
        ])
    sections.extend([
        "## 五维独立形式化验证结果",
        _md_table(["性质 ID", "类别", "结果", "原因码", "验证说明"], prop_rows),
        "## 需求覆盖矩阵（硬阻断门禁）",
        _md_table(["需求 ID", "级别", "状态", "映射性质", "工程需求原文引用"], req_rows),
        "## 可审计迭代轨迹",
        _md_table(["轮次", "验证状态", "失败原因码", "篡改企图", "规格摘要"], round_rows),
        "## 工程边界与待核事项",
        "\n".join(f"- {item}" for item in eng_model["pending"])
        if eng_model and ("hardware" in pack or "sizing" in eng_model) else
        "本成果已在离线符号模型、双层时间约束、FX2N 堆栈语义等价及 SVG 图元拓扑审计下全链路通过。真实电机功率选型、厂家端子定义及现场工况仍须授权工程人员核定。",
    ])
    return "\n\n".join(sections)


EVIDENCE_SNAPSHOT_DIR = "evidence_snapshots"


def _referenced_external_evidence_files(pack, eng_model=None):
    files = set()
    for motor in (pack or {}).get("motors") or ():
        ev = motor.get("evidence") if isinstance(motor, dict) else None
        if isinstance(ev, dict) and isinstance(ev.get("file"), str) and ev["file"].strip():
            files.add(ev["file"].replace("\\", "/"))
    hw = (pack or {}).get("hardware")
    if isinstance(hw, dict):
        ev = hw.get("supply_evidence")
        if isinstance(ev, dict) and isinstance(ev.get("file"), str) and ev["file"].strip():
            files.add(ev["file"].replace("\\", "/"))
    braking_eval = (eng_model or {}).get("braking_eval")
    if isinstance(braking_eval, dict):
        binding = braking_eval.get("nameplate_binding")
        ev = binding.get("evidence") if isinstance(binding, dict) else None
        if isinstance(ev, dict):
            if isinstance(ev.get("file"), str) and ev["file"].strip():
                files.add(ev["file"].replace("\\", "/"))
            else:
                for item in ev.values():
                    if isinstance(item, dict) and isinstance(item.get("file"), str) and item["file"].strip():
                        files.add(item["file"].replace("\\", "/"))
    return sorted(f for f in files if f != "task.md")


def _read_bundle_evidence_text(folder, rel_path):
    rel = rel_path.replace("\\", "/")
    if rel == "task.md":
        snap = folder / "task_snapshot.md"
        return snap.read_text(encoding="utf8") if snap.is_file() else None
    snap_root = folder / EVIDENCE_SNAPSHOT_DIR
    if not snap_root.is_dir():
        return None
    target = safe(snap_root, rel)
    if not target.is_file():
        return None
    return read_material(snap_root.resolve(), rel)


def _stage_evidence_snapshots(temp, task_root, rel_paths):
    if task_root is None or not rel_paths:
        return []
    root = Path(task_root).resolve()
    snap_root = temp / EVIDENCE_SNAPSHOT_DIR
    staged = []
    for rel in rel_paths:
        src = safe(root, rel)
        if not src.is_file():
            raise ValueError(f"无法快照引用的铭牌/电源资料：{rel}")
        dst = safe(snap_root, rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix.lower() in {".md", ".txt", ".csv", ".json"}:
            text = src.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
            dst.write_text(text, encoding="utf8", newline="\n")
        else:
            dst.write_bytes(src.read_bytes())
        staged.append(f"{EVIDENCE_SNAPSHOT_DIR}/{rel}")
    return sorted(staged)


def _verify_bundle_evidence_snapshots(folder, pack, eng_model, errors):
    snap_root = folder / EVIDENCE_SNAPSHOT_DIR
    expected_ext = _referenced_external_evidence_files(pack, eng_model)
    if not snap_root.is_dir():
        return

    for rel in expected_ext:
        try:
            target = safe(snap_root, rel)
        except ValueError as exc:
            errors.append(f"evidence_snapshots 路径非法（{rel}）：{exc}")
            continue
        if not target.is_file():
            errors.append(f"独立导出包缺少引用的铭牌/电源快照：{EVIDENCE_SNAPSHOT_DIR}/{rel}")

    for motor in pack.get("motors") or ():
        ev = motor.get("evidence") or {}
        rel, quote = ev.get("file", ""), ev.get("quote", "")
        text = _read_bundle_evidence_text(folder, rel)
        if text is not None and quote not in text:
            errors.append(f"独立导出包快照核对失败：{motor.get('id')} 铭牌引文与 {rel} 原文不符")
        elif rel != "task.md" and text is None:
            errors.append(f"独立导出包缺少 {motor.get('id')} 铭牌快照：{rel}")

    hw = pack.get("hardware")
    if isinstance(hw, dict):
        ev = hw.get("supply_evidence") or {}
        rel, quote = ev.get("file", ""), ev.get("quote", "")
        text = _read_bundle_evidence_text(folder, rel)
        if text is not None and quote not in text:
            errors.append(f"独立导出包快照核对失败：24 V DC 电源引文与 {rel} 原文不符")
        elif rel != "task.md" and text is None:
            errors.append(f"独立导出包缺少电源依据快照：{rel}")

    braking_eval = eng_model.get("braking_eval")
    if isinstance(braking_eval, dict):
        binding = braking_eval.get("nameplate_binding")
        if isinstance(binding, dict):
            ev = binding.get("evidence")
            if binding.get("source") == "verified_motor_pack" and isinstance(ev, dict) and isinstance(ev.get("file"), str):
                text = _read_bundle_evidence_text(folder, ev["file"])
                if text is not None and ev.get("quote", "") not in text:
                    errors.append(f"独立导出包快照核对失败：braking_eval 铭牌引文与 {ev['file']} 原文不符")
            elif binding.get("source") == "task_materials" and isinstance(ev, dict):
                for field_key, ev_item in ev.items():
                    if isinstance(ev_item, dict) and isinstance(ev_item.get("file"), str) and ev_item["file"] != "task.md":
                        text = _read_bundle_evidence_text(folder, ev_item["file"])
                        val = (braking_eval.get("args") or {}).get(field_key)
                        if text is None:
                            errors.append(f"独立导出包缺少 braking_eval 引用的铭牌快照：{ev_item['file']}")
                        elif val is not None and not any(excerpts(field_key, val, text)):
                            errors.append(
                                f"独立导出包快照核对失败：braking_eval 绑定参数 {field_key}={val} 与 {ev_item['file']} 原文不符"
                            )


def inspect_control_deliverables(folder, verify_manifest=True):
    """独立从磁盘读取交付包，重新执行五维形式化验证、SVG 图元拓扑审计与 FX2N 等价性核对。"""
    folder = Path(folder)
    errors = []
    try:
        spec = json.loads((folder / "control_spec.json").read_text(encoding="utf8"))
        pack = json.loads((folder / "property_pack.json").read_text(encoding="utf8"))
        saved_report = json.loads((folder / "verification_report.json").read_text(encoding="utf8"))
        audit = json.loads((folder / "audit_trail.json").read_text(encoding="utf8"))

        if not pack.get("frozen"):
            errors.append("property_pack.json 未标记 frozen=true")
        rechecked = verify_spec(spec, pack)
        if not rechecked["passed"]:
            errors.append("独立复验未通过：" + ", ".join(rechecked["reason_codes"]))
        if saved_report.get("spec_sha256") != rechecked["spec_sha256"]:
            errors.append("verification_report.json 规格摘要与 control_spec.json 不符")
        if saved_report.get("pack_sha256") != rechecked["pack_sha256"]:
            errors.append("verification_report.json 性质包摘要与 property_pack.json 不符")
        if not saved_report.get("passed"):
            errors.append("verification_report.json 状态非通过")
        if not isinstance(audit, list) or not audit or not audit[-1].get("passed"):
            errors.append("audit_trail.json 缺少最终通过记录")
        elif audit[-1].get("spec_sha256") != rechecked["spec_sha256"]:
            errors.append("audit_trail.json 终版规格摘要不符")

        svg_root = ET.parse(folder / "control_state_diagram.svg").getroot()
        if svg_root.get("data-spec-sha256") != rechecked["spec_sha256"]:
            errors.append("control_state_diagram.svg 规格摘要不符")
        drawn_states = {g.get("data-state") for g in svg_root.findall(".//*[@data-state]")}
        expected_states = {s["id"] for s in spec.get("states", [])}
        if drawn_states != expected_states:
            errors.append("control_state_diagram.svg 状态节点集合与规格不符")

        # Stage 4 全链路核对：工程模型 + 两张电气原理图 SVG + FX2N 指令表独立等价性证明
        eng_model = json.loads((folder / "engineering_model.json").read_text(encoding="utf8"))
        if (eng_model.get("spec") or {}).get("sha256") != rechecked["spec_sha256"]:
            errors.append("engineering_model.json 关联规格摘要与 control_spec.json 不符")
        eng_errs = validate_engineering(eng_model)
        if eng_errs:
            errors.extend("engineering_model.json 拓扑无效：" + e for e in eng_errs)
        braking_eval = eng_model.get("braking_eval")
        if braking_eval is not None:
            binding = braking_eval.get("nameplate_binding") if isinstance(braking_eval, dict) else None
            if (
                not isinstance(braking_eval, dict)
                or not isinstance(braking_eval.get("args"), dict)
                or not isinstance(braking_eval.get("result"), dict)
                or not isinstance(binding, dict)
                or binding.get("source") not in ("task_materials", "verified_motor_pack")
                or not isinstance(binding.get("evidence"), dict)
                or not binding["evidence"]
            ):
                errors.append("engineering_model.json 的 braking_eval 格式无效或缺少铭牌来源绑定")
            else:
                recalc = evaluate_plug_braking(**braking_eval["args"])
                if recalc != braking_eval["result"]:
                    errors.append("engineering_model.json 的 braking_eval 计算结果与独立重算不符")
                if "motors" in pack and len(pack["motors"]) == 1:
                    motor_row = pack["motors"][0]
                    m_rated, _ = calc_rated_current(motor_row)
                    for fname, expected_val in (
                        ("power_kw", motor_row["power_kw"]),
                        ("voltage_v", motor_row["voltage_v"]),
                        ("rated_a", m_rated),
                        ("start_factor", motor_row["start_factor"]),
                    ):
                        actual_val = braking_eval["result"].get(fname)
                        if not isinstance(actual_val, (int, float)) or not math.isclose(actual_val, expected_val, rel_tol=1e-6):
                            errors.append(
                                f"engineering_model.json 的 braking_eval 与冻结电机铭牌参数冲突（{fname}: {actual_val} != {expected_val}）"
                            )
                elif binding.get("source") == "task_materials" and (folder / "task_snapshot.md").is_file():
                    snap_text = (folder / "task_snapshot.md").read_text(encoding="utf8")
                    for field_key, ev_item in binding["evidence"].items():
                        if isinstance(ev_item, dict) and ev_item.get("file") == "task.md":
                            val = braking_eval["args"].get(field_key)
                            if val is not None and not any(excerpts(field_key, val, snap_text)):
                                errors.append(f"engineering_model.json 的 braking_eval 绑定参数 {field_key}={val} 与 task_snapshot.md 原文不符")
        if "hardware" in pack or "motors" in pack or "braking" in pack or braking_eval is not None:
            expected_model = synthesize_project_from_spec(spec, pack, braking_eval=braking_eval)
            if eng_model != expected_model:
                errors.append("engineering_model.json 与冻结设备定义、制动核算或接线约束不符")
            if "motors" in pack and eng_model.get("sizing") != expected_model["sizing"]:
                errors.append("engineering_model.json 的 sizing 与重新计算的分级配电结果不符")
            tables = extract_deliverable_tables(expected_model)
            for name, rows in tables.items():
                filename = "io_table.csv" if name == "io" else f"{name}.csv"
                with (folder / filename).open(encoding="utf-8-sig", newline="") as f:
                    actual = list(csv.DictReader(f))
                if actual != [{k: str(v) for k, v in row.items()} for row in rows]:
                    errors.append(f"{filename} 与冻结工程模型不符")
        rev = revision(eng_model)
        for sheet, fname in (("main", "main_circuit.svg"), ("control", "control_circuit.svg")):
            c_root = ET.parse(folder / fname).getroot()
            errors.extend(f"{fname}: {e}" for e in check_svg(c_root, eng_model, sheet, rev))

        il_text = (folder / "fx2n_program.txt").read_text(encoding="utf8")
        try:
            fx_eq = verify_fx2n_equivalence(
                spec,
                env_assumptions=pack.get("environment_assumptions", ()),
                io_table=eng_model.get("bindings"),
                il_override=il_text,
            )
        except ValueError as exc:
            errors.append(str(exc))
        else:
            if not fx_eq["equivalent"]:
                errors.append(
                    f"fx2n_program.txt 与控制规格不等价（偏差条数={len(fx_eq['mismatches'])}，截断={fx_eq['truncated']}）"
                )
            eq_saved = json.loads((folder / "fx2n_equivalence.json").read_text(encoding="utf8"))
            if not eq_saved.get("equivalent") or eq_saved.get("checked_transitions") != fx_eq["checked_transitions"]:
                errors.append("fx2n_equivalence.json 等价证明记录与独立重算结果不符")

        _verify_bundle_evidence_snapshots(folder, pack, eng_model, errors)

        if verify_manifest:
            manifest = json.loads((folder / "deliverables.json").read_text(encoding="utf8"))
            if manifest.get("schema") != 3:
                errors.append("deliverables.json schema 非 Stage 3")
            if manifest.get("spec_sha256") != rechecked["spec_sha256"] or manifest.get("pack_sha256") != rechecked["pack_sha256"]:
                errors.append("deliverables.json 规格或性质包摘要不符")
            snap_root = folder / EVIDENCE_SNAPSHOT_DIR
            snap_files = (
                {p.relative_to(folder).as_posix() for p in snap_root.rglob("*") if p.is_file()}
                if snap_root.is_dir()
                else set()
            )
            expected_files = set(STAGE3_CORE_FILES) | snap_files
            if set(manifest.get("files", {})) != expected_files:
                errors.append("deliverables.json 交付文件集合不符")
            for name in sorted(expected_files):
                actual = hashlib.sha256((folder / name).read_bytes()).hexdigest()
                if manifest["files"].get(name) != actual:
                    errors.append(f"{name} 文件摘要不符")
        return errors
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
        return [*errors, "Stage 3/4 交付物无法核对：" + str(exc)]


def export_control_deliverables(folder, spec, frozen_pack, report, audit_trail, note="", *, braking_eval=None, task_root=None):
    """先在临时目录写出全部逻辑+物理+FX2N成果并独立复验，全部通过后原子发布。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rechecked = verify_spec(spec, frozen_pack)
    if not rechecked["passed"]:
        raise ValueError("当前控制规格未通过独立五维验证，禁止导出：" + ", ".join(rechecked["reason_codes"]))
    if report and report.get("spec_sha256") != rechecked["spec_sha256"]:
        raise ValueError("验证结果与当前候选规格版本不一致，请重新验证")

    trail = list(audit_trail) if audit_trail else [{
        "round": 1,
        "spec_sha256": rechecked["spec_sha256"],
        "pack_sha256": rechecked["pack_sha256"],
        "pack_tamper_attempt": False,
        "passed": True,
        "reason_codes": [],
        "diff_from_prev": "(initial candidate)",
        "candidate_spec": spec,
        "feedback": {"passed": True, "reason_codes": [], "failed_properties": [], "failed_requirements": []},
        "stats": rechecked.get("stats"),
    }]

    eng_model = synthesize_project_from_spec(spec, frozen_pack, plc="FX2N", braking_eval=braking_eval)
    rev = revision(eng_model)
    tables = extract_deliverable_tables(eng_model)
    fx_res = verify_fx2n_equivalence(
        spec,
        env_assumptions=frozen_pack.get("environment_assumptions", ()),
        io_table=eng_model.get("bindings"),
    )
    if not fx_res["equivalent"]:
        raise ValueError("FX2N 编译产物未通过独立等价性证明：" + json.dumps(fx_res["mismatches"][:3], ensure_ascii=False))
    fx_summary = {
        "equivalent": fx_res["equivalent"],
        "truncated": fx_res["truncated"],
        "checked_states": fx_res["checked_states"],
        "checked_hardware_states": fx_res["checked_hardware_states"],
        "checked_transitions": fx_res["checked_transitions"],
        "instruction_count": fx_res["instruction_count"],
        "io_map": fx_res["io_map"],
        "mismatches": fx_res["mismatches"],
    }

    with TemporaryDirectory(dir=folder) as staging:
        temp = Path(staging)
        (temp / "control_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
        (temp / "property_pack.json").write_text(json.dumps(frozen_pack, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
        (temp / "verification_report.json").write_text(json.dumps(rechecked, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
        (temp / "audit_trail.json").write_text(json.dumps(trail, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
        (temp / "control_state_diagram.svg").write_text(draw_state_machine(spec), encoding="utf8", newline="\n")
        (temp / "engineering_model.json").write_text(json.dumps(eng_model, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
        (temp / "main_circuit.svg").write_text(draw(eng_model, "main", version=rev), encoding="utf8", newline="\n")
        (temp / "control_circuit.svg").write_text(draw(eng_model, "control", version=rev), encoding="utf8", newline="\n")
        (temp / "fx2n_program.txt").write_text(fx_res["il_text"], encoding="utf8", newline="\n")
        (temp / "fx2n_equivalence.json").write_text(json.dumps(fx_summary, ensure_ascii=False, indent=2), encoding="utf8", newline="\n")
        _write_csv(temp / "bom.csv", ["器件", "数量", "规格", "依据"], tables["bom"])
        _write_csv(temp / "io_table.csv", ["方向", "信号", "PLC地址", "对应器件", "控制端子"], tables["io"])
        _write_csv(temp / "wiring.csv", ["线号", "网络", "起点", "终点"], tables["wiring"])
        _write_csv(temp / "devices.csv", ["器件", "角色", "说明"], tables["devices"])
        (temp / "design_report.md").write_text(
            _build_stage3_report(
                spec,
                frozen_pack,
                rechecked,
                trail,
                note,
                eng_model=eng_model,
                tables=tables,
                fx2n_eq=fx_summary,
            ),
            encoding="utf8",
            newline="\n",
        )

        ext_files = _referenced_external_evidence_files(frozen_pack, eng_model)
        snap_files = _stage_evidence_snapshots(temp, task_root, ext_files)

        errors = inspect_control_deliverables(temp, verify_manifest=False)
        if errors:
            raise ValueError("Stage 3/4 成果独立核对失败：" + "；".join(errors))

        hashes = {
            name: hashlib.sha256((temp / name).read_bytes()).hexdigest()
            for name in sorted(STAGE3_CORE_FILES | set(snap_files))
        }
        (temp / "deliverables.json").write_text(
            json.dumps(
                {
                    "schema": 3,
                    "pack_id": frozen_pack["pack_id"],
                    "pack_sha256": rechecked["pack_sha256"],
                    "spec_sha256": rechecked["spec_sha256"],
                    "engineering_revision": rev,
                    "files": hashes,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf8",
            newline="\n",
        )

        published = []
        try:
            all_staged = sorted(
                (p for p in temp.rglob("*") if p.is_file()),
                key=lambda p: (p.name == "deliverables.json", p.relative_to(temp).as_posix()),
            )
            for path in all_staged:
                rel = path.relative_to(temp)
                dst = folder / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.link(path, dst)
                published.append(dst)
        except OSError as exc:
            for path in published:
                path.unlink(missing_ok=True)
            raise ValueError("无法发布 Stage 3/4 交付成果，请使用新的版本目录") from exc

    return rechecked
