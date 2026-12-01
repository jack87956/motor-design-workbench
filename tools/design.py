"""工程设计初稿：逻辑地址和信号采用同一张表。"""

import json
import math
from tools.engineering import revision
from tools.motor_project import from_ir, check_project
from tools.ir import make_ir, describe, simulate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAT = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf8"))
MODES = {"direct": "直接启动", "reverse": "正反转", "star_delta": "星三角"}
STAGE_LABELS = dict(draft="设计初稿", checked="自动规则校核", simulated="离线仿真验证",
                    externally_verified="外部工程软件验证", approved="授权工程人员审核")
CONTACTS = {"direct": ["KM1"], "reverse": ["KMF", "KMR"], "star_delta": ["KML", "KMY", "KMD"]}


def positive(value, label):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{label}需为有限正数")
    return value


class NameplateError(ValueError):
    pass


def check_nameplate_plausibility(p, current):
    if p["current_a"] is None:
        return dict(source_type="calculated", estimated=True, warning="", condition="效率及功率因数来自输入")
    apparent = math.sqrt(3) * positive(p["voltage_v"], "线电压") * positive(current, "线电流")
    watts = positive(p["power_kw"], "额定输出功率") * 1000
    if watts > apparent and not math.isclose(watts, apparent, rel_tol=1e-12):
        raise NameplateError(
            f"{p['power_kw']} kW、{p['voltage_v']} V、{current} A：若属同一额定工况，"
            f"输出 {watts:g} W 超过最大视在功率 {apparent/1000:.3f} kVA，请核实铭牌/单位/额定工况")
    ratio = watts / apparent
    low, high = CAT["_meta"]["ratio_advisory"]
    return dict(source_type="unknown/pending", estimated=False, ratio=ratio,
                condition="同一额定工况及铭牌出处待核",
                warning="" if low <= ratio <= high else "超出教学经验提示区间，待核")


def calc_rated_current(p):
    kw = positive(p["power_kw"], "输出功率")
    v = positive(p["voltage_v"], "线电压")
    if p["current_a"] is not None:
        check_nameplate_plausibility(p, p["current_a"])
        return positive(p["current_a"], "铭牌线电流"), "采用适用工况铭牌线电流"
    eta = positive(p["efficiency"], "效率")
    pf = positive(p["cos_phi"], "功率因数")
    if max(eta, pf) > 1:
        raise ValueError("效率与功率因数应在 (0,1] 内")
    return kw * 1000 / (math.sqrt(3) * v * eta * pf), f"{kw}×1000 / (√3×{v}×{eta}×{pf})"


def generate_io_table(mode, plc):
    inputs = [
        ("SB0", "停止回路健康", "1=闭合"),
        ("FR", "过载保护健康", "1=未动作"),
        ("SB1", "正转" if mode == "reverse" else "启动", "1=按下"),
    ]
    if mode == "reverse":
        inputs += [("SB2", "反转", "1=按下"), ("ZS", "轴已停稳", "1=停稳")]
    if mode == "star_delta":
        inputs += [("KMY", "星接触器释放反馈", "1=已释放"), ("KMD", "三角接触器释放反馈", "1=已释放")]
    rows = []
    for direction, signals in [
        ("输入", inputs),
        ("输出", [(k, "驱动" + k, "1=吸合请求") for k in CONTACTS[mode]]),
    ]:
        for i, (tag, name, active) in enumerate(signals):
            if plc == "FX2N":
                addr = ("X" if direction == "输入" else "Y") + format(i, "o")
            elif plc == "S7-1200":
                addr = ("I" if direction == "输入" else "Q") + f"{i // 8}.{i % 8}"
            else:
                raise ValueError("未覆盖的 PLC")
            rows.append(dict(地址=addr, 器件=tag, 信号=name, 方向=direction, 有效状态=active))
    return rows


def relay_coverage(rows):
    """闭区间；缺口为相邻边界之间的开区间。"""
    ranges = sorted((row["low"], row["high"]) for row in rows)
    gaps, overlaps = [], []
    end = None
    for low, high in ranges:
        if low > high:
            raise ValueError("继电器目录区间无效")
        if end is not None:
            if end < low:
                gaps.append((end, low))
            else:
                overlaps.append((low, min(end, high)))
        end = high if end is None else max(end, high)
    return gaps, overlaps


def select_components(p, current, io):
    rows = []

    def add(tag, spec, basis):
        rows.append(dict(器件=tag, 数量=1, 规格=spec, 依据=basis))

    add(
        "QF",
        "三极电动机支路短路保护；分断能力和瞬时整定待核",
        "需现场预期短路电流、启动电流、接触器与过载继电器的厂商配合表",
    )
    candidates = [
        r
        for r in CAT["contactor"]
        if current <= r["max_a"]
        and p["power_kw"] <= r["max_kw"]
        and CAT["voltage"][0] <= p["voltage_v"] <= CAT["voltage"][1]
    ]
    for tag in CONTACTS[p["mode"]]:
        add(
            tag,
            candidates[0]["spec"] if candidates else f"AC-3，容量按全线电流 ≥ {current:.2f} A 核选",
            candidates[0]["source"] if candidates else "规格下限；待厂家工况表核对",
        )
    gaps, _ = relay_coverage(CAT["relay"])
    relays = sorted((r for r in CAT["relay"] if r["low"] <= current <= r["high"]),
                    key=lambda r: (r["low"], r["high"], r["spec"]))
    if relays:
        spec = " / ".join(f"{r['spec']}，{r['low']}–{r['high']} A" for r in relays)
        add("FR", spec + "；候选待核", "、".join(r["source"] for r in relays)
            + "；排序仅用于展示，实际安装、整定及配合待核")
    else:
        cause = "位于目录区间缺口" if any(a < current < b for a,b in gaps) else "超出目录覆盖"
        add("FR", f"{current:.2f} A {cause}，型号待核", "线路侧安装，按铭牌和手册核定")
    add("PLC", p["plc"], "逻辑地址分配；实机点数、输出接口和驱动能力待核")
    for tag in dict.fromkeys(r["器件"] for r in io if r["方向"] == "输入"):
        if tag not in {r["器件"] for r in rows}:
            add(tag, next(r["信号"] for r in io if r["器件"] == tag), "控制要求")
    add("M", "三相异步电动机", "用户参数")
    if p["mode"] in ("reverse", "star_delta"):
        add("MI", "接触器机械联锁附件", "配套接触器系列；换向或星/三角两只接触器间安装")
    add("W", "动力线与 PE；截面待复核", "需敷设方式、长度、温度、压降与保护配合")
    return rows


def generate_logic_description(mode):
    networks = ["停止或 FR 动作优先撤销全部输出，恢复供电或故障复位后须重新按启动。"]
    if mode == "direct":
        networks.append("SB1 上升沿建立运行自保持，驱动 KM1。")
    if mode == "reverse":
        networks += [
            "两方向同时请求时禁止启动。停稳 ZS 有效、对向未运行时接受 SB1 或 SB2 上升沿，自保持 KMF 或 KMR。",
            "运行中忽略反向请求；先停止，待 ZS 确认停稳后重新启动。对向常闭辅助触点交叉串入线圈回路，并配置机械联锁。",
        ]
    if mode == "star_delta":
        networks += [
            "按 SB1 后确认 KMD 已释放，投入 KML、KMY，启动星形加速定时。",
            "加速时间到，释放 KMY，确认释放反馈后开始过渡定时。间隔到且 KMY 保持释放才允许 KMD。",
            "KMY、KMD 设置软件、电气及机械互锁；反馈矛盾或切换超时则停止。两项定时及超时阈值须现场核定。",
        ]
    return networks


def build(p):
    mode = p["mode"]
    if mode not in MODES:
        raise ValueError("启动方式超出范围")
    if not p["source"].strip():
        raise ValueError("需要参数来源或明确假设")
    if mode == "star_delta" and (
        not p["six_terminals"] or p["delta_voltage_v"] != p["voltage_v"] or not p["reduced_start_ok"]
    ):
        raise ValueError("请确认六端可接、三角额定电压与电源一致、负载允许降压启动")
    current, calculation = calc_rated_current(p)
    io = generate_io_table(mode, p["plc"])
    bom = select_components(p, current, io)
    ir = make_ir(mode, io, bom)
    return dict(
        engineering=from_ir(ir) if mode in ("direct","reverse") else None,
        ir=ir,
        params=p,
        current=current,
        calculation=calculation,
        nameplate=check_nameplate_plausibility(p, current),
        io=io,
        bom=bom,
        bom_numeric=numeric_candidates(p, bom),
        logic=describe(ir) if ir["behavior"] == "scan" else generate_logic_description(mode),
    )


def numeric_candidates(p, bom):
    by_tag = {r["器件"]: r for r in bom}
    result = []
    for tag in CONTACTS[p["mode"]]:
        item = next((r for r in CAT["contactor"] if r["spec"] == by_tag.get(tag, {}).get("规格")), {})
        result.append(dict(tag=tag, kind="contactor", rating_a=item.get("max_a"),
                           source=item.get("source"), status="pending"))
    spec = by_tag.get("FR", {}).get("规格", "")
    item = next((r for r in CAT["relay"] if " / " not in spec and spec.startswith(r["spec"] + "，")), {})
    result.append(dict(tag="FR", kind="relay", low_a=item.get("low"), high_a=item.get("high"),
                       setting_a=None, source=item.get("source"), status="pending"))
    return result


def validate_design(d):
    p = d["params"]
    try:
        expected = build(p)
    except ValueError as exc:
        rule = dict(id="parameters", group="工程规则", status="fail", reason=str(exc), evidence=p)
        return dict(passed=False, fully_verified=False, checks={"输入参数":False}, rules=[rule], 范围="工程设计初稿")
    tags = {r["器件"] for r in d["bom"]}
    checks = {
        "保护器件齐全": {"QF", "FR"} <= tags,
        "选型及资料与当前参数一致": d["bom"] == expected["bom"],
        "电流与当前铭牌或公式一致": d["current"] == expected["current"],
        "I/O 地址唯一": len({r["地址"] for r in d["io"]}) == len(d["io"]),
        "平台及器件地址映射": d["io"] == expected["io"],
        "控制顺序与联锁模板完整": d["logic"] == expected["logic"],
        "I/O 引用器件均有清单": all(r["器件"] in tags for r in d["io"]),
    }
    rules = []
    def rule(id, group, status, reason, evidence):
        rules.append(dict(id=id, group=group, status=status, reason=reason, evidence=evidence))

    for label, ok in checks.items():
        rule(label, "生成一致性", "pass" if ok else "fail", label, ok)
    plate = expected["nameplate"]
    if "current_a" in d.get("evidence", {}):
        plate.update(source_type="nameplate", condition="用户资料中的线电流摘录；真实铭牌及同工况待核")
    rule("power", "工程规则", "pending" if plate["estimated"] or plate["warning"] else "pass",
         plate["warning"] or "按输入工况核对功率上限；估算值待核", plate)
    required, _ = calc_rated_current(p)
    numeric = {r["tag"]:r for r in d.get("bom_numeric", [])}
    rule("numeric_mapping", "生成一致性",
         "pass" if d.get("bom_numeric") == expected["bom_numeric"] else "fail",
         "结构化候选与本版清单", list(numeric))
    for tag in CONTACTS[p["mode"]]:
        row = numeric.get(tag, {})
        rating = row.get("rating_a")
        status = "fail" if rating is not None and rating < required else "pending"
        rule("rating."+tag, "工程规则", status, "按线路全电流初筛，厂家电压、使用类别和操作工况待核",
             dict(required_a=required, candidate=row))
    fr = numeric.get("FR", {})
    low, high, setting = (fr.get(k) for k in ("low_a", "high_a", "setting_a"))
    outside = low is not None and high is not None and (
        not low <= required <= high or (setting is not None and not low <= setting <= high))
    rule("relay", "工程规则", "fail" if outside else "pending", "线路侧范围、实际整定及配合待核", fr)
    rule("devices", "工程规则", "pass" if {"QF","FR"} <= tags else "fail", "短路与过载器件列项", sorted(tags))
    rule("coordination", "工程规则", "pending", "短路电流、导线敷设、线圈电源、输出接口及保护配合待核", ["QF","W","PLC"])
    for i, item in enumerate(d.get("site_candidates", [])):
        rule(f"site.{item['tag']}.{i}", "工程规则", "pending",
             "资料列出的条件性候选：" + (item["candidate"] or "待核，缺少 " + "、".join(item["missing"]))
             + "；现场计算、资料适用性和保护配合须复核", item)
    frequency = d.get("frequency", {})
    rule("frequency", "资料核对", frequency.get("status","pending"), "核对铭牌与供电频率，其他 Hz 声明须确认工况", frequency.get("evidence", []))
    ir = d.get("ir")
    if not ir:
        rule("ir_missing", "结构一致性", "fail", "历史成果可查看；重新导出需按当前版本重建控制模型", None)
    if ir:
        mapping = (ir.get("schema_version") == 1 and ir.get("behavior") == expected["ir"]["behavior"]
                   and ir.get("io") == d["io"] and ir.get("devices") == d["bom"]
                   and ir.get("outputs") == [r["器件"] for r in d["io"] if r["方向"] == "输出"])
        rule("ir_mapping", "结构一致性", "pass" if mapping else "fail", "IR 信号、器件与本版点表和清单对应", ir.get("outputs"))
        if ir.get("behavior") == "scan":
            try:
                faithful = d["logic"] == describe(ir)
            except (KeyError, TypeError):
                faithful = False
            rule("ir_description","结构一致性","pass" if faithful else "fail",
                 "逐条核对本版转移条件和生成说明", d["logic"])
    if ir and p["mode"] in ("direct","reverse"):
        model = d.get("engineering")
        errors = check_project(model, ir)
        rule("electrical_structure", "结构一致性", "fail" if errors else "pass",
             "设备、端子、连接、逻辑映射及互锁支路", {"errors":errors,"graph_revision":revision(model)})
    result = simulate(ir, p["mode"]) if ir else {"status":"pending"}
    rule("simulation", "离线仿真", result["status"], "输入扫描与独立预期比较；接线、反馈延迟及现场行为待核", result)
    return {
        "nameplate": expected["nameplate"],
        "passed": all(r["status"] != "fail" for r in rules),
        "fully_verified": False,
        "stages": dict(draft=True, checked=all(r["status"] != "fail" for r in rules),
                       simulated=any(r["id"] == "simulation" and r["status"] == "pass" for r in rules),
                       externally_verified=False, approved=False),
        "rules": rules,
        "checks": checks,
        "范围": "工程设计初稿一致性；短路配合、导线、端子和实际运行工况待人工复核",
    }
