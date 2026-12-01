"""由 Stage 3 形式化控制规格自动综合 Stage 2 物理工程图模型（器件、端子、网表、硬接线与 BOM）。

消除单电机硬编码与固定模板限制，统一支持：
- 单电机直启
- 单电机正反转（三相换相 + 互锁）
- 星三角降压启动（6 抽头定子 + 星/角接触器互锁）
- 任意 N 台并列电机（顺序启停 / 主备泵自动切换等，按正式状态机推导互锁）
"""
from __future__ import annotations

import copy
import re

from .braking_calc import braking_pack_errors, reconcile_braking_with_motor
from .control_spec import normalize_spec
from .control_hardware import DC24, DC_LOADS, hardware_errors
from .engineering import empty_model, revision, validate as validate_engineering
from .fx2n_stage3 import allocate_fx2n_map
from .motor_sizing import _rated_motors, motor_pack_errors, size_multi_motor_distribution
from .project_audit import check_svg
from .project_drawing import draw


def _ensure_device(m, dev_id, *, label=None, kind=None, spec_txt="", bom=None, role=None):
    for d in m["devices"]:
        if d["id"] == dev_id:
            if kind and "kind" not in d:
                d["kind"] = kind
            if bom and "bom" not in d:
                d["bom"] = bom
            return d
    rec = {"id": dev_id, "label": label or dev_id}
    if kind:
        rec["kind"] = kind
    if role:
        rec["role"] = role
    if bom:
        rec["bom"] = bom
    if spec_txt:
        rec["spec"] = spec_txt
    m["devices"].append(rec)
    return rec


def _add_part(m, part_id, device, kind, sheet, label, ports, **extra):
    m["parts"].append({"id": part_id, "device": device, "sheet": sheet, "kind": kind, "label": label, **extra})
    pins = []
    dev_prefix = part_id.split("/", 1)[1] if "/" in part_id else part_id
    for port in ports:
        pin = f"{part_id}/{port}"
        m["terminals"].append({
            "id": pin,
            "part": part_id,
            "label": f"{dev_prefix}.{port}",
            "manufacturer_terminal": None,
            "status": "待核",
        })
        pins.append(pin)
    return pins


def _add_net(m, net_id, sheet, *pins):
    if len(pins) < 2:
        raise ValueError(f"网络 {net_id} 连接端子数不足 2: {pins}")
    m["nets"].append({"id": net_id, "sheet": sheet})
    for idx, pin in enumerate(pins[1:], 1):
        m["wires"].append({"id": f"{net_id}/w{idx}", "net": net_id, "a": pins[0], "b": pin})


def _classify_topology(norm, property_pack=None):
    outs = list(norm["outputs"])
    upper_outs = [o.upper() for o in outs]
    pack = property_pack or {}
    braking = pack.get("braking")
    if isinstance(braking, dict):
        mode = braking.get("mode")
        use_res = bool(braking.get("resistor"))
        if mode == "bidirectional" and use_res and len(outs) == 3:
            return "reverse_plug_braking_resistor"
        if mode == "bidirectional" and not use_res and len(outs) == 2:
            return "reverse"
        if mode == "unidirectional" and use_res and len(outs) == 2:
            return "plug_braking_resistor"
        if mode == "unidirectional" and not use_res and len(outs) == 2:
            return "plug_braking_direct"

    text = f"{norm.get('name', '')} {norm.get('description', '')} {pack.get('pack_id', '')} {pack.get('title', '')}".upper()
    if len(outs) == 3 and (
        any(k in u for u in upper_outs for k in ("STAR", "KMS", "WYE", "DELTA", "KMD"))
        or "星三角" in text
        or "STAR_DELTA" in text
        or "STAR-DELTA" in text
    ):
        return "star_delta"
    is_braking = any(k in text for k in ("反接制动", "PLUG_BRAK", "PLUG-BRAK", "BRAKING", "制动"))
    if len(outs) == 3 and is_braking:
        return "reverse_plug_braking_resistor"
    if len(outs) == 2 and is_braking:
        no_res = any(k in text for k in ("不串电阻", "无电阻", "DIRECT_BRAK", "WITHOUT_RESISTOR"))
        is_bidir = (
            any(k in u for u in upper_outs for k in ("REV", "FWD", "KMF", "KMR", "FORWARD", "REVERSE"))
            or "正反转" in text
            or "双向" in text
        )
        if is_bidir:
            return "reverse"
        return "plug_braking_direct" if no_res else "plug_braking_resistor"
    if len(outs) == 2 and (
        any(k in u for u in upper_outs for k in ("REV", "FWD", "KMF", "KMR", "FORWARD", "REVERSE"))
        or "正反转" in text
        or "换向" in text
        or "REVERSE" in text
    ):
        return "reverse"
    if len(outs) >= 2:
        return "multi_motor"
    return "single"


def _infer_mutual_exclusions(norm):
    """直接从经过验证的状态集合检查哪些输出永不并存，用于综合硬接线互锁 NC 触点。"""
    outs = list(norm["outputs"])
    pairs = []
    states = list(norm["states"].values())
    for i in range(len(outs)):
        for j in range(i + 1, len(outs)):
            a, b = outs[i], outs[j]
            if not any(a in s["outputs"] and b in s["outputs"] for s in states):
                pairs.append((a, b))
    return pairs


def _is_stop_input(name):
    u = name.upper()
    return u in ("SB0", "STOP", "E_STOP", "ESTOP", "EMERGENCY_STOP") or u.startswith("SB0")


def _is_speed_relay_input(name):
    u = name.upper()
    return u in ("KS", "KS_FWD", "KS_REV", "SPEED") or u.startswith(("KS_", "SPEED_"))


def _match_thermal_input(inputs, out_name, out_idx):
    digit_m = re.search(r"(\d+)$", out_name)
    idx_tok = digit_m.group(1) if digit_m else str(out_idx + 1)
    for cand in (f"FR{idx_tok}", f"OL{idx_tok}", f"THERMAL{idx_tok}"):
        for inp in inputs:
            if inp.upper() == cand:
                return inp
    return f"FR{idx_tok}"


def _branch_inputs(model, number, phase, downstream):
    if "sizing" not in model:
        return downstream
    tag = f"QF{number}"
    _ensure_device(model, tag, label=tag, kind="breaker")
    a, b = _add_part(model, f"{tag}/{phase}", tag, "breaker", "main", tag, ["in", "out"])
    _add_net(model, f"m{number}.branch.{phase}", "main", b, *downstream)
    return [a]


def _single_motor_id(model):
    return model["sizing"]["branches"][0]["id"] if "sizing" in model else "M"


def _build_main_single_or_reverse(m, outs, reverse=False):
    basis = f"spec:{m['spec']['name']}"
    motor = _single_motor_id(m)
    _ensure_device(m, "SUPPLY", label="SUPPLY", role="boundary")
    _ensure_device(
        m,
        "QF",
        label="QF",
        kind="breaker",
        bom={"器件": "QF", "数量": 1, "规格": "3P 塑壳断路器", "依据": basis},
    )
    for out_dev in outs:
        _ensure_device(
            m,
            out_dev,
            label=out_dev,
            kind="contactor",
            bom={"器件": out_dev, "数量": 1, "规格": "3P 交流接触器（含辅助常闭互锁）", "依据": basis},
        )
    _ensure_device(
        m,
        "FR",
        label="FR",
        kind="thermal",
        bom={"器件": "FR", "数量": 1, "规格": "三相热过载继电器", "依据": basis},
    )
    _ensure_device(
        m,
        motor,
        label=motor,
        kind="motor",
        bom={"器件": motor, "数量": 1, "规格": "3~400V 三相异步电动机", "依据": basis},
    )

    poles = {}
    fr_ins = []
    for i, phase in enumerate(("L1", "L2", "L3")):
        sup, = _add_part(m, f"SUPPLY/{phase}", "SUPPLY", "port", "main", phase, ["out"])
        qin, qout = _add_part(m, f"QF/{phase}", "QF", "breaker", "main", "QF", ["in", "out"])
        fin, fout = _add_part(m, f"FR/{phase}", "FR", "thermal", "main", "FR", ["in", "out"])
        mpin, = _add_part(m, f"{motor}/{'UVW'[i]}", motor, "port", "main", "UVW"[i], ["in"])
        fr_ins.append(fin)
        km_entries = []
        for tag in outs:
            kin, kout = _add_part(m, f"{tag}/{phase}", tag, "no", "main", tag, ["in", "out"])
            km_entries.append(kin)
            poles[tag, i] = kout
        _add_net(m, f"supply.{phase}", "main", sup, qin)
        _add_net(m, f"branch.{phase}", "main", qout, *_branch_inputs(m, 1, phase, km_entries))
        _add_net(m, f"motor.{phase}", "main", fout, mpin)

    for i, fin in enumerate(fr_ins):
        ends = [poles[tag, i if k == 0 else 2 - i] for k, tag in enumerate(outs)]
        _add_net(m, f"load.{i + 1}", "main", fin, *ends)

    sup_pe, = _add_part(m, "SUPPLY/PE", "SUPPLY", "port", "main", "PE", ["out"])
    m_pe, = _add_part(m, f"{motor}/frame", motor, "port", "main", "机壳", ["PE"])
    _add_net(m, "PE", "main", sup_pe, m_pe)


def _resistor_bom_entry(braking_cfg, default_basis):
    braking = braking_cfg or {}
    ohm = braking.get("resistor_ohm_ref")
    src = braking.get("resistor_source")
    binding = braking.get("nameplate_binding") or {}
    conflict = braking.get("conflict_reconciliation") or {}
    if isinstance(ohm, (int, float)) and not isinstance(ohm, bool) and ohm > 0:
        if src in ("current_run_calc", "reconciled_from_motor_nameplate", "reconciled_from_task_materials", "verified_motor_nameplate"):
            spec_txt = f"三相反接制动限流电阻（本轮计算教学参考约 {ohm:g} Ω/相，实际阻值与短时热容量待核）"
            basis_txt = braking.get("resistor_basis") or braking.get("basis") or default_basis
            if binding.get("motor_id"):
                ev = binding.get("evidence") or {}
                basis_txt += f" 绑定电机 {binding['motor_id']}（{binding.get('rated_a'):g} A，来源 {ev.get('file', '')}）。"
            elif binding.get("source") == "task_materials":
                files = sorted({v.get("file", "") for v in (binding.get("evidence") or {}).values() if isinstance(v, dict) and v.get("file")})
                if files:
                    basis_txt += f" 铭牌核对来源：{', '.join(files)}。"
            if conflict.get("detected"):
                basis_txt += "（检测到传入制动参数与当前铭牌冲突，已按可信当前铭牌重算）"
            return spec_txt, basis_txt
        return (
            f"三相反接制动限流电阻（教学参考约 {ohm:g} Ω/相，实际阻值与短时热容量待核）",
            braking.get("basis") or default_basis,
        )
    return (
        "三相反接制动限流电阻（阻值与短时热容量待核，缺少已核对的当前电机铭牌依据）",
        f"{default_basis}（缺少已核对的当前电机铭牌限流电阻计算依据，阻值与热容量待核）",
    )


def _build_main_plug_braking_resistor(m, outs, braking_cfg=None):
    """单向运行 + 串限流电阻反接制动主回路（KM1 运行，KM2 换相支路串联三相电阻 R）。"""
    basis = f"spec:{m['spec']['name']}"
    motor = _single_motor_id(m)
    km_run, km_brake = outs[0], outs[1]
    res_spec, res_basis = _resistor_bom_entry(braking_cfg, basis)
    _ensure_device(m, "SUPPLY", label="SUPPLY", role="boundary")
    _ensure_device(
        m, "QF", label="QF", kind="breaker",
        bom={"器件": "QF", "数量": 1, "规格": "3P 塑壳断路器", "依据": basis},
    )
    _ensure_device(
        m, km_run, label=km_run, kind="contactor",
        bom={"器件": km_run, "数量": 1, "规格": "3P 正向运行交流接触器（含辅助常闭互锁）", "依据": basis},
    )
    _ensure_device(
        m, km_brake, label=km_brake, kind="contactor",
        bom={"器件": km_brake, "数量": 1, "规格": "3P 反接制动交流接触器（含辅助常闭互锁）", "依据": basis},
    )
    _ensure_device(
        m, "R", label="R", kind="resistor",
        bom={"器件": "R", "数量": 1, "规格": res_spec, "依据": res_basis},
    )
    _ensure_device(
        m, "FR", label="FR", kind="thermal",
        bom={"器件": "FR", "数量": 1, "规格": "三相热过载继电器", "依据": basis},
    )
    _ensure_device(
        m, motor, label=motor, kind="motor",
        bom={"器件": motor, "数量": 1, "规格": "3~400V 三相异步电动机", "依据": basis},
    )

    run_outs = []
    res_outs = []
    fr_ins = []
    for i, phase in enumerate(("L1", "L2", "L3")):
        sup, = _add_part(m, f"SUPPLY/{phase}", "SUPPLY", "port", "main", phase, ["out"])
        qin, qout = _add_part(m, f"QF/{phase}", "QF", "breaker", "main", "QF", ["in", "out"])
        r_in, r_out = _add_part(m, f"{km_run}/{phase}", km_run, "no", "main", km_run, ["in", "out"])
        b_in, b_out = _add_part(m, f"{km_brake}/{phase}", km_brake, "no", "main", km_brake, ["in", "out"])
        res_in, res_out = _add_part(m, f"R/{phase}", "R", "resistor", "main", "R", ["in", "out"])
        fin, fout = _add_part(m, f"FR/{phase}", "FR", "thermal", "main", "FR", ["in", "out"])
        mpin, = _add_part(m, f"{motor}/{'UVW'[i]}", motor, "port", "main", "UVW"[i], ["in"])

        run_outs.append(r_out)
        res_outs.append(res_out)
        fr_ins.append(fin)
        _add_net(m, f"supply.{phase}", "main", sup, qin)
        _add_net(m, f"branch.{phase}", "main", qout, *_branch_inputs(m, 1, phase, [r_in, b_in]))
        _add_net(m, f"brake_r.{phase}", "main", b_out, res_in)
        _add_net(m, f"motor.{phase}", "main", fout, mpin)

    # 制动电阻出线与运行支路 L1↔L3 换相汇合进 FR
    for i, fin in enumerate(fr_ins):
        _add_net(m, f"load.{i + 1}", "main", fin, run_outs[i], res_outs[2 - i])

    sup_pe, = _add_part(m, "SUPPLY/PE", "SUPPLY", "port", "main", "PE", ["out"])
    m_pe, = _add_part(m, f"{motor}/frame", motor, "port", "main", "机壳", ["PE"])
    _add_net(m, "PE", "main", sup_pe, m_pe)


def _pick_reverse_braking_contactors(outs):
    """识别 3 接触器双向反接制动中的正转、反转及电阻短接接触器。"""
    upper = {o.upper(): o for o in outs}
    km_bypass = next(
        (o for u, o in upper.items() if any(k in u for k in ("SHORT", "BYPASS", "KM3", "KMR_BYP", "KMB", "RES"))),
        outs[2],
    )
    rem = [o for o in outs if o != km_bypass]
    km_fwd = next((o for o in rem if any(k in o.upper() for k in ("FWD", "KMF", "FORWARD", "KM1"))), rem[0])
    km_rev = next((o for o in rem if o != km_fwd), rem[1])
    return km_fwd, km_rev, km_bypass


def _build_main_reverse_plug_braking_resistor(m, outs, braking_cfg=None):
    """正反转双向串电阻反接制动主回路（KMF/KMR 换相 + 公共三相限流电阻 R 与短接接触器 KM3 并联）。"""
    basis = f"spec:{m['spec']['name']}"
    motor = _single_motor_id(m)
    km_fwd, km_rev, km_bypass = _pick_reverse_braking_contactors(outs)
    res_spec, res_basis = _resistor_bom_entry(braking_cfg, basis)
    m["spec"]["braking_contactors"] = {"fwd": km_fwd, "rev": km_rev, "bypass": km_bypass}

    _ensure_device(m, "SUPPLY", label="SUPPLY", role="boundary")
    _ensure_device(
        m, "QF", label="QF", kind="breaker",
        bom={"器件": "QF", "数量": 1, "规格": "3P 塑壳断路器", "依据": basis},
    )
    _ensure_device(
        m, km_fwd, label=km_fwd, kind="contactor",
        bom={"器件": km_fwd, "数量": 1, "规格": "3P 正转运行/反转制动交流接触器（含辅助常闭互锁）", "依据": basis},
    )
    _ensure_device(
        m, km_rev, label=km_rev, kind="contactor",
        bom={"器件": km_rev, "数量": 1, "规格": "3P 反转运行/正转制动交流接触器（含辅助常闭互锁）", "依据": basis},
    )
    _ensure_device(
        m, km_bypass, label=km_bypass, kind="contactor",
        bom={"器件": km_bypass, "数量": 1, "规格": "3P 限流电阻短接交流接触器（运行闭合、制动释放）", "依据": basis},
    )
    _ensure_device(
        m, "R", label="R", kind="resistor",
        bom={"器件": "R", "数量": 1, "规格": res_spec, "依据": res_basis},
    )
    _ensure_device(
        m, "FR", label="FR", kind="thermal",
        bom={"器件": "FR", "数量": 1, "规格": "三相热过载继电器", "依据": basis},
    )
    _ensure_device(
        m, motor, label=motor, kind="motor",
        bom={"器件": motor, "数量": 1, "规格": "3~400V 三相异步电动机", "依据": basis},
    )

    fwd_outs, rev_outs = [], []
    res_ins, res_outs = [], []
    byp_ins, byp_outs = [], []
    fr_ins = []
    for i, phase in enumerate(("L1", "L2", "L3")):
        sup, = _add_part(m, f"SUPPLY/{phase}", "SUPPLY", "port", "main", phase, ["out"])
        qin, qout = _add_part(m, f"QF/{phase}", "QF", "breaker", "main", "QF", ["in", "out"])
        f_in, f_out = _add_part(m, f"{km_fwd}/{phase}", km_fwd, "no", "main", km_fwd, ["in", "out"])
        rv_in, rv_out = _add_part(m, f"{km_rev}/{phase}", km_rev, "no", "main", km_rev, ["in", "out"])
        res_in, res_out = _add_part(m, f"R/{phase}", "R", "resistor", "main", "R", ["in", "out"])
        bp_in, bp_out = _add_part(m, f"{km_bypass}/{phase}", km_bypass, "no", "main", km_bypass, ["in", "out"])
        fin, fout = _add_part(m, f"FR/{phase}", "FR", "thermal", "main", "FR", ["in", "out"])
        mpin, = _add_part(m, f"{motor}/{'UVW'[i]}", motor, "port", "main", "UVW"[i], ["in"])

        fwd_outs.append(f_out)
        rev_outs.append(rv_out)
        res_ins.append(res_in)
        res_outs.append(res_out)
        byp_ins.append(bp_in)
        byp_outs.append(bp_out)
        fr_ins.append(fin)

        _add_net(m, f"supply.{phase}", "main", sup, qin)
        _add_net(m, f"branch.{phase}", "main", qout, *_branch_inputs(m, 1, phase, [f_in, rv_in]))
        _add_net(m, f"motor.{phase}", "main", fout, mpin)

    # KMF/KMR 换相汇合后并联接至公共电阻 R 与短接接触器 KM3，下端再并联汇合进 FR
    for i in range(3):
        _add_net(m, f"load.{i + 1}", "main", res_ins[i], fwd_outs[i], rev_outs[2 - i], byp_ins[i])
        _add_net(m, f"stator.{i + 1}", "main", fr_ins[i], res_outs[i], byp_outs[i])

    sup_pe, = _add_part(m, "SUPPLY/PE", "SUPPLY", "port", "main", "PE", ["out"])
    m_pe, = _add_part(m, f"{motor}/frame", motor, "port", "main", "机壳", ["PE"])
    _add_net(m, "PE", "main", sup_pe, m_pe)


def _build_main_star_delta(m, outs):
    basis = f"spec:{m['spec']['name']}"
    motor = _single_motor_id(m)
    upper = {o.upper(): o for o in outs}
    km_star = next((o for u, o in upper.items() if "STAR" in u or u == "KMS" or "WYE" in u), outs[1])
    km_delta = next((o for u, o in upper.items() if "DELTA" in u or u == "KMD"), outs[2])
    km_main = next((o for o in outs if o not in (km_star, km_delta)), outs[0])

    _ensure_device(m, "SUPPLY", label="SUPPLY", role="boundary")
    _ensure_device(
        m, "QF", label="QF", kind="breaker",
        bom={"器件": "QF", "数量": 1, "规格": "3P 塑壳断路器", "依据": basis},
    )
    for tag, desc in ((km_main, "主运行接触器"), (km_delta, "△ 角运行接触器"), (km_star, "Y 星启动接触器")):
        _ensure_device(
            m, tag, label=tag, kind="contactor",
            bom={"器件": tag, "数量": 1, "规格": desc, "依据": basis},
        )
    _ensure_device(
        m, "FR", label="FR", kind="thermal",
        bom={"器件": "FR", "数量": 1, "规格": "热过载继电器（主回路相电流整定）", "依据": basis},
    )
    _ensure_device(
        m, motor, label=motor, kind="motor",
        bom={"器件": motor, "数量": 1, "规格": "六出线端三相异步电动机 (U1/V1/W1/U2/V2/W2)", "依据": basis},
    )

    star_outs = []
    for i, (ph, head, tail_target) in enumerate((("L1", "U1", "W2"), ("L2", "V1", "U2"), ("L3", "W1", "V2"))):
        sup, = _add_part(m, f"SUPPLY/{ph}", "SUPPLY", "port", "main", ph, ["out"])
        qin, qout = _add_part(m, f"QF/{ph}", "QF", "breaker", "main", "QF", ["in", "out"])
        min_, mout = _add_part(m, f"{km_main}/{ph}", km_main, "no", "main", km_main, ["in", "out"])
        din, dout = _add_part(m, f"{km_delta}/{ph}", km_delta, "no", "main", km_delta, ["in", "out"])
        sin, sout = _add_part(m, f"{km_star}/{ph}", km_star, "no", "main", km_star, ["in", "out"])
        fin, fout = _add_part(m, f"FR/{ph}", "FR", "thermal", "main", "FR", ["in", "out"])
        m_head, = _add_part(m, f"{motor}/{head}", motor, "port", "main", head, ["in"])
        _add_net(m, f"supply.{ph}", "main", sup, qin)
        _add_net(m, f"branch.{ph}", "main", qout, *_branch_inputs(m, 1, ph, [min_, din]))
        _add_net(m, f"load.{i + 1}", "main", mout, fin)
        _add_net(m, f"motor.{head}", "main", fout, m_head)
        star_outs.append((ph, tail_target, dout, sin, sout))

    # M 绕组尾端 U2/V2/W2 同时连向 km_delta 出线（错相形成 Δ）及 km_star 进线
    m_tails = {}
    for ph in ("U2", "V2", "W2"):
        mpin, = _add_part(m, f"{motor}/{ph}", motor, "port", "main", ph, ["in"])
        m_tails[ph] = mpin
    for ph, tail_target, dout, sin, _ in star_outs:
        _add_net(m, f"tail.{tail_target}", "main", m_tails[tail_target], dout, sin)
    _add_net(m, "star.neutral", "main", *[s[4] for s in star_outs])

    sup_pe, = _add_part(m, "SUPPLY/PE", "SUPPLY", "port", "main", "PE", ["out"])
    m_pe, = _add_part(m, f"{motor}/frame", motor, "port", "main", "机壳", ["PE"])
    _add_net(m, "PE", "main", sup_pe, m_pe)


def _build_main_multi_motor(m, outs, inputs):
    basis = f"spec:{m['spec']['name']}"
    _ensure_device(m, "SUPPLY", label="SUPPLY", role="boundary")
    _ensure_device(
        m, "QF", label="QF", kind="breaker",
        bom={"器件": "QF", "数量": 1, "规格": "3P 总进线塑壳断路器", "依据": basis},
    )

    sup_pins = {}
    qf_outs = {}
    for ph in ("L1", "L2", "L3"):
        sup, = _add_part(m, f"SUPPLY/{ph}", "SUPPLY", "port", "main", ph, ["out"])
        qin, qout = _add_part(m, f"QF/{ph}", "QF", "breaker", "main", "QF", ["in", "out"])
        sup_pins[ph] = sup
        qf_outs[ph] = qout
        _add_net(m, f"supply.{ph}", "main", sup, qin)

    sup_pe, = _add_part(m, "SUPPLY/PE", "SUPPLY", "port", "main", "PE", ["out"])

    feed_pins = {"L1": [qf_outs["L1"]], "L2": [qf_outs["L2"]], "L3": [qf_outs["L3"]]}
    pe_pins = [sup_pe]
    fr_devs = []

    for i, out_dev in enumerate(outs, 1):
        m_dev = m["sizing"]["branches"][i - 1]["id"] if "sizing" in m else f"M{i}"
        fr_dev = _match_thermal_input(inputs, m_dev if "sizing" in m else out_dev, i - 1)
        fr_devs.append(fr_dev)
        _ensure_device(
            m, out_dev, label=out_dev, kind="contactor",
            bom={"器件": out_dev, "数量": 1, "规格": f"{m_dev} 支路 3P 交流接触器", "依据": basis},
        )
        _ensure_device(
            m, fr_dev, label=fr_dev, kind="thermal",
            bom={"器件": fr_dev, "数量": 1, "规格": f"{m_dev} 热过载继电器", "依据": basis},
        )
        _ensure_device(
            m, m_dev, label=m_dev, kind="motor",
            bom={"器件": m_dev, "数量": 1, "规格": "3~400V 三相异步电动机", "依据": basis},
        )
        for idx_p, (ph, mp) in enumerate((("L1", "U"), ("L2", "V"), ("L3", "W")), 1):
            kin, kout = _add_part(m, f"{out_dev}/{ph}", out_dev, "no", "main", out_dev, ["in", "out"])
            fin, fout = _add_part(m, f"{fr_dev}/{ph}", fr_dev, "thermal", "main", fr_dev, ["in", "out"])
            mpin, = _add_part(m, f"{m_dev}/{mp}", m_dev, "port", "main", mp, ["in"])
            feed_pins[ph].extend(_branch_inputs(m, i, ph, [kin]))
            _add_net(m, f"m{i}.load.{idx_p}", "main", kout, fin)
            _add_net(m, f"m{i}.motor.{mp}", "main", fout, mpin)
        m_pe, = _add_part(m, f"{m_dev}/frame", m_dev, "port", "main", "机壳", ["PE"])
        pe_pins.append(m_pe)

    for ph in ("L1", "L2", "L3"):
        _add_net(m, f"feed.{ph}", "main", *feed_pins[ph])
    _add_net(m, "feed.PE", "main", *pe_pins)
    return fr_devs


def _dc_device(model, tag, label, kind, description, basis):
    _ensure_device(
        model, tag, label=f"{tag} · {label}", kind=kind,
        bom={"器件": tag, "数量": 1, "规格": description, "依据": basis},
    )


def _synthesize_dc24(norm, pack, plc):
    errors = hardware_errors(pack)
    if errors:
        raise ValueError("；".join(errors))
    if plc != "FX2N":
        raise ValueError("24 V DC 离散控制的指令表当前支持 FX2N")
    hardware = pack["hardware"]
    inputs = {row["signal"]: row for row in hardware["inputs"]}
    outputs = {row["signal"]: row for row in hardware["outputs"]}
    if set(inputs) != set(norm["inputs"]) or set(outputs) != set(norm["outputs"]):
        raise ValueError("控制规格的输入与输出必须和已审核设备一一对应")
    addresses = allocate_fx2n_map(norm)
    basis = f"pack:{pack['pack_id']}"
    m = empty_model()
    m["spec"] = {"name": norm["name"], "sha256": norm["sha256"], "topology": DC24,
                 "inputs": list(norm["inputs"]), "outputs": list(norm["outputs"])}
    m["basis"] = f"24 V DC 电源依据 {hardware['supply_evidence']['file']} 与冻结设备定义 {basis}"
    m["pending"] = [
        "核对负载额定和浪涌电流、直流触点容量、支路保护规格及电源裕量。",
        "核对 FX2N 完整型号、继电器输出公共端分组、实际可用点数及输入公共端接法。",
        "按设备资料复核直流感性负载及中间继电器线圈的抑制措施、独立触点数和安全等级。",
    ]
    for tag in ("SUPPLY", "INPUT_SUPPLY", "CONTROL"):
        _ensure_device(m, tag, label="24 V DC", role="boundary")
    _dc_device(m, "PLC", "逻辑接口", "plc",
               f"{plc} 继电器输出方案，至少 {len(inputs)} DI / {len(outputs)} DO", basis)

    positive = _add_part(m, "SUPPLY/feed", "SUPPLY", "port", "main", "+24 V", ["out"])
    negative = _add_part(m, "SUPPLY/return", "SUPPLY", "port", "main", "0 V", ["in"])
    di_feed = _add_part(m, "INPUT_SUPPLY/feed", "INPUT_SUPPLY", "port", "control", "受保护 +24 V", ["out"])
    di_return, = _add_part(m, "INPUT_SUPPLY/return", "INPUT_SUPPLY", "port", "control", "0 V", ["in"])
    common, = _add_part(m, "PLC/DI_COMMON", "PLC", "port", "control", "输入公共端", ["common"])
    _add_net(m, "di.return", "control", di_return, common)
    coil_feed = _add_part(m, "CONTROL/feed", "CONTROL", "port", "control", "受保护 +24 V", ["out"])
    coil_return = _add_part(m, "CONTROL/return", "CONTROL", "port", "control", "0 V", ["in"])

    for signal in norm["inputs"]:
        row = inputs[signal]
        tag, addr, contact = row["device"], addresses["inputs"][signal], row["contact"]
        contact_name = "常开" if contact == "no" else "常闭"
        copies = sum(signal in load["cutoff_inputs"] for load in outputs.values())
        _dc_device(m, tag, row["label"], "dry_contact",
                   f"{row['label']}，{1 + copies} 组独立{contact_name}干接点", basis)
        field, iface = f"{tag}/sense", f"PLC/{addr}"
        a, b = _add_part(m, field, tag, contact, "control", f"{signal} 采样", ["in", "out"])
        plc_pin, = _add_part(m, iface, "PLC", "input", "control", addr, ["signal"], address=addr)
        di_feed.append(a)
        _add_net(m, f"di.{addr}", "control", b, plc_pin)
        m["bindings"].append({"id": f"bind.{addr}", "device": tag, "part": field, "interface": iface,
                              "signal": signal, "address": addr, "direction": "输入"})

    m["load_branches"] = []
    for i, signal in enumerate(norm["outputs"], 1):
        row = outputs[signal]
        tag, addr = row["device"], addresses["outputs"][signal]
        protection, relay = f"QF{i}", f"KA{i}"
        _dc_device(m, protection, "支路保护", "protection", f"{tag} 支路直流过电流保护器，规格待核", basis)
        _dc_device(m, relay, f"{tag} 中间继电器", "relay",
                   "24 V DC 线圈，独立常开触点，触点直流负载能力及线圈抑制措施待核", basis)
        load_type = DC_LOADS[row["kind"]]
        _dc_device(m, tag, row["label"], row["kind"], f"24 V DC {row['label']}（{load_type}），额定电流待核", basis)

        breaker, contact, load = f"{protection}/branch", f"{relay}/power", f"{tag}/load"
        a, b = _add_part(m, breaker, protection, "breaker", "main", "支路过流保护", ["in", "out"])
        c, d = _add_part(m, contact, relay, "no", "main", "继电器常开触点", ["in", "out"])
        e, f = _add_part(m, load, tag, "load", "main", load_type, ["positive", "negative"])
        m["load_branches"].append({"signal": signal, "device": tag, "relay": relay, "address": addr,
                                   "series": [breaker, contact, load], "cutoff_inputs": row["cutoff_inputs"]})
        positive.append(a)
        negative.append(f)
        _add_net(m, f"load.{addr}.protect", "main", b, c)
        _add_net(m, f"load.{addr}.supply", "main", d, e)

        field, iface = f"{relay}/coil", f"PLC/{addr}"
        a, tail = _add_part(m, iface, "PLC", "driver", "control", f"{addr} 继电器输出", ["common", "out"],
                            address=addr)
        coil_feed.append(a)
        for cutoff in row["cutoff_inputs"]:
            guard = inputs[cutoff]["device"]
            a, b = _add_part(m, f"{guard}/cut_{addr}", guard, "nc", "control", f"切断 {tag}", ["in", "out"])
            _add_net(m, f"do.{addr}.{cutoff}", "control", tail, a)
            tail = b
        a, b = _add_part(m, field, relay, "coil", "control", "24 V DC 线圈", ["positive", "negative"])
        coil_return.append(b)
        _add_net(m, f"do.{addr}.coil", "control", tail, a)
        m["bindings"].append({"id": f"bind.{addr}", "device": relay, "part": field, "interface": iface,
                              "signal": signal, "address": addr, "direction": "输出"})

    _add_net(m, "load.positive", "main", *positive)
    _add_net(m, "load.negative", "main", *negative)
    _add_net(m, "di.feed", "control", *di_feed)
    _add_net(m, "control.permit", "control", *coil_feed)
    _add_net(m, "control.return", "control", *coil_return)
    return m


def synthesize_project_from_spec(spec, property_pack=None, *, plc="FX2N", braking_eval=None):
    """由已验证的 Stage 3 control_spec 综合完整 Stage 2 engineering 模型。"""
    norm = normalize_spec(spec)
    if property_pack is not None and "hardware" in property_pack:
        model = _synthesize_dc24(norm, property_pack, plc)
    else:
        if not all(re.fullmatch(r"KM[A-Z0-9_]*", name) for name in norm["outputs"]):
            raise ValueError("缺少可用的硬件定义；非电机离散负载须先在性质包中审核 hardware")
        model = _synthesize_motor(norm, property_pack or {}, plc, braking_eval=braking_eval)
    errors = validate_engineering(model)
    if errors:
        raise ValueError("物理模型未通过工程拓扑校验：" + "；".join(errors))
    return model


def _has_verified_binding(braking_eval):
    if not isinstance(braking_eval, dict):
        return False
    binding = braking_eval.get("nameplate_binding")
    if not isinstance(binding, dict):
        return False
    if binding.get("source") not in ("task_materials", "verified_motor_pack"):
        return False
    ev = binding.get("evidence")
    return isinstance(ev, dict) and bool(ev)


def _merge_braking_config(property_pack, topology, braking_eval, verified_motor=None):
    braking_cfg = None
    if "braking" in property_pack:
        b_errs = braking_pack_errors(property_pack)
        if b_errs:
            raise ValueError("；".join(b_errs))
        braking_cfg = dict(property_pack["braking"])

    is_braking_context = (
        braking_cfg is not None
        or topology in ("plug_braking_direct", "plug_braking_resistor", "reverse_plug_braking_resistor")
        or braking_eval is not None
    )
    if verified_motor is not None and is_braking_context:
        return reconcile_braking_with_motor(verified_motor, topology, braking_cfg, braking_eval)

    applied_eval = None
    if (
        isinstance(braking_eval, dict)
        and isinstance(braking_eval.get("args"), dict)
        and isinstance(braking_eval.get("result"), dict)
        and _has_verified_binding(braking_eval)
    ):
        res = braking_eval["result"]
        eval_mode = "bidirectional" if res.get("bidirectional") else "unidirectional"
        resistor_topology = topology in ("plug_braking_resistor", "reverse_plug_braking_resistor")
        mode_ok = (braking_cfg is None) or (braking_cfg.get("mode") == eval_mode)
        res_ok = bool(res.get("use_resistor")) == resistor_topology
        if mode_ok and res_ok:
            if braking_cfg is None:
                braking_cfg = dict(res.get("braking_config") or {})
            braking_cfg["resistor"] = bool(res.get("use_resistor"))
            if res.get("decision_basis"):
                braking_cfg["basis"] = res["decision_basis"]
            braking_cfg["nameplate_binding"] = copy.deepcopy(braking_eval["nameplate_binding"])
            conflict = braking_eval.get("conflict_reconciliation")
            if isinstance(conflict, dict) and conflict.get("detected"):
                braking_cfg["conflict_reconciliation"] = copy.deepcopy(conflict)
            src_tag = "reconciled_from_task_materials" if (isinstance(conflict, dict) and conflict.get("detected")) else "current_run_calc"
            ref = res.get("resistor_reference")
            if isinstance(ref, dict) and isinstance(ref.get("reference_ohm_per_phase"), (int, float)) and ref["reference_ohm_per_phase"] > 0:
                braking_cfg["resistor_ohm_ref"] = ref["reference_ohm_per_phase"]
                braking_cfg["resistor_basis"] = ref.get("basis", "")
                braking_cfg["resistor_source"] = src_tag
            else:
                braking_cfg.pop("resistor_ohm_ref", None)
                braking_cfg.pop("resistor_basis", None)
                braking_cfg["resistor_source"] = src_tag
            applied_eval = copy.deepcopy(braking_eval)

    if braking_cfg is not None:
        ohm = braking_cfg.get("resistor_ohm_ref")
        if isinstance(ohm, (int, float)) and not isinstance(ohm, bool) and ohm > 0 and "resistor_source" not in braking_cfg:
            braking_cfg["resistor_source"] = "frozen_pack"
    return braking_cfg, applied_eval


def _synthesize_motor(norm, property_pack, plc, braking_eval=None):
    topology = _classify_topology(norm, property_pack)
    outs = list(norm["outputs"])
    inps = list(norm["inputs"])

    m = empty_model()
    m["spec"] = {
        "name": norm["name"],
        "sha256": norm["sha256"],
        "inputs": list(norm["inputs"]),
        "outputs": list(norm["outputs"]),
        "topology": topology,
    }
    m["basis"] = f"由 Stage 3 验证规格 {norm['name']} 自动综合；功能端子标识待工程核对"
    m["pending"] = [
        "核定实际电机额定功率并复核断路器/接触器/热继电器型号选型",
        "核对控制电源 AC/DC 等级、厂家端子标号与现场接线工艺",
    ]

    ordered_motors = None
    verified_single_motor = None
    if "motors" in property_pack:
        errors = motor_pack_errors(property_pack)
        if errors:
            raise ValueError("；".join(errors))
        motors = property_pack["motors"]
        expected_groups = [{out} for out in outs] if len(motors) > 1 else [set(outs)]
        actual_groups = [set(motor["outputs"]) for motor in motors]
        if len(expected_groups) != len(actual_groups) or any(g not in actual_groups for g in expected_groups):
            raise ValueError("配电电机分组与可出图的主回路不一致")
        if len(motors) > 1:
            topology = m["spec"]["topology"] = "multi_motor"
        elif topology == "multi_motor":
            raise ValueError("单台电机多输出需采用已支持的正反转、星三角或反接制动接法")
        reserved = {"QF", "FR", "SUPPLY", "CONTROL", "INPUT_SUPPLY", "PLC", "W_MAIN", "MI", "R", *inps, *outs}
        if any(motor["id"] in reserved or re.fullmatch(r"(QF|W|FR)\d+", motor["id"]) for motor in motors):
            raise ValueError("电机 ID 与现有器件代号冲突")
        ordered_motors = sorted(motors, key=lambda motor: outs.index(motor["outputs"][0]))
        if len(ordered_motors) == 1:
            verified_single_motor = _rated_motors(ordered_motors, outs)[0]

    braking_cfg, applied_eval = _merge_braking_config(
        property_pack, topology, braking_eval, verified_motor=verified_single_motor
    )
    if braking_cfg is not None:
        m["braking"] = braking_cfg
    if applied_eval is not None:
        m["braking_eval"] = applied_eval

    if ordered_motors is not None:
        m["sizing"] = size_multi_motor_distribution(
            norm["raw"],
            ordered_motors,
            property_pack.get("environment_assumptions", ()),
            braking=m.get("braking"),
            topology=topology,
        )
        m["pending"][0] = "按现场条件复核目录候选、短路分断、保护配合和电缆载流量及压降"

    # 1. 主电路拓扑综合
    if topology == "star_delta":
        _build_main_star_delta(m, outs)
        fr_devs = ["FR"]
    elif topology == "plug_braking_resistor":
        _build_main_plug_braking_resistor(m, outs, m.get("braking"))
        fr_devs = ["FR"]
        m["pending"].append("按电机转子惯量与制动频次核定三相限流制动电阻 R 的阻值与短时热容量")
    elif topology == "reverse_plug_braking_resistor":
        _build_main_reverse_plug_braking_resistor(m, outs, m.get("braking"))
        fr_devs = ["FR"]
        m["pending"].append("按电机转子惯量与双向制动频次核定公共限流电阻 R 的阻值、短时热容量及短接接触器切换时序")
    elif topology in ("reverse", "plug_braking_direct"):
        _build_main_single_or_reverse(m, outs, reverse=True)
        fr_devs = ["FR"]
    elif topology == "multi_motor":
        fr_devs = _build_main_multi_motor(m, outs, inps)
    else:
        _build_main_single_or_reverse(m, outs, reverse=False)
        fr_devs = ["FR"]

    # 2. 控制回路公共器件与电源边界
    _ensure_device(m, "CONTROL", label="CONTROL", role="boundary")
    _ensure_device(m, "INPUT_SUPPLY", label="INPUT_SUPPLY", role="boundary")
    _ensure_device(
        m,
        "PLC",
        label="PLC",
        kind="plc",
        bom={"器件": "PLC", "数量": 1, "规格": f"{plc} DI>={len(inps)} DO>={len(outs)} 含定时器", "依据": f"spec:{norm['name']}"},
    )
    feed, = _add_part(m, "CONTROL/feed", "CONTROL", "port", "control", "控制电源", ["out"])
    ret, = _add_part(m, "CONTROL/return", "CONTROL", "port", "control", "电源返回", ["in"])
    di_feed, = _add_part(m, "INPUT_SUPPLY/feed", "INPUT_SUPPLY", "port", "control", "输入侧供电", ["out"])

    # 2.1 输入采样回路（每路 Stage 3 输入信号对应 1 个 PLC DI）
    di_pins = [di_feed]
    has_speed_relay = False
    for idx, inp in enumerate(inps):
        addr = f"X{idx:o}"
        kind = "nc" if _is_stop_input(inp) or inp.upper().startswith(("FR", "OL")) else "no"
        is_ks = _is_speed_relay_input(inp)
        if is_ks:
            has_speed_relay = True
        _ensure_device(
            m,
            inp,
            label=inp,
            kind="speed_relay" if is_ks else ("emergency" if kind == "nc" else "button"),
            bom={
                "器件": inp,
                "数量": 1,
                "规格": (
                    "速度继电器常开触点（与电机同轴安装，动作/复位转速整定待核）"
                    if is_ks
                    else "按钮/开关/故障辅助触点"
                ),
                "依据": f"spec:inputs[{addr}]",
            },
        )
        plc_pin, = _add_part(m, f"PLC/{addr}", "PLC", "input", "control", addr, ["signal"], address=addr)
        c_in, c_out = _add_part(m, f"{inp}/feedback", inp, kind, "control", f"{inp} 采样", ["in", "out"])
        di_pins.append(c_in)
        _add_net(m, f"di.{addr}", "control", c_out, plc_pin)
        m["bindings"].append({
            "id": f"bind.{addr}",
            "device": inp,
            "part": f"{inp}/feedback",
            "interface": f"PLC/{addr}",
            "signal": inp,
            "address": addr,
            "direction": "输入",
        })
    if has_speed_relay:
        m["pending"].append("核对速度继电器（KS）动作/复位转速整定值（如 120/100 r/min）及与电机转轴同轴联接方式")
    _add_net(m, "di.feed", "control", *di_pins)

    # 2.2 控制回路公共上游硬接线安全干线
    stop_inp = next((i for i in inps if _is_stop_input(i)), None) or "SB0"
    _ensure_device(
        m,
        stop_inp,
        label=stop_inp,
        kind="emergency",
        bom={"器件": stop_inp, "数量": 1, "规格": "总停/急停常闭按钮", "依据": "hardwired_stop"},
    )
    stop_in, stop_out = _add_part(m, f"{stop_inp}/stop", stop_inp, "nc", "control", f"{stop_inp} 停止常闭", ["in", "out"])
    _add_net(m, "control.feed", "control", feed, stop_in)

    single_shared_fr = topology != "multi_motor"
    if single_shared_fr:
        trip_in, trip_out = _add_part(m, "FR/trip", "FR", "nc", "control", "FR 过载常闭", ["in", "out"])
        _add_net(m, "control.stop", "control", stop_out, trip_in)
        permit_pins = [trip_out]
    else:
        permit_pins = [stop_out]

    # 2.3 从验证过的状态集合自动识别互斥关系并综合硬接线互锁触点
    mutex_pairs = _infer_mutual_exclusions(norm)
    if mutex_pairs:
        _ensure_device(
            m,
            "MI",
            label="MI",
            kind="interlock",
            bom={"器件": "MI", "数量": len(mutex_pairs), "规格": "接触器电气/机械互锁附件", "依据": f"spec:{norm['name']}:mutex"},
        )
    peers_of = {out_dev: [] for out_dev in outs}
    for a, b in mutex_pairs:
        peers_of[a].append(b)
        peers_of[b].append(a)

    return_pins = [ret]
    for idx, out_dev in enumerate(outs):
        addr = f"Y{idx:o}"
        drv_in, drv_out = _add_part(m, f"PLC/{addr}", "PLC", "driver", "control", f"{addr} · 驱动接口", ["in", "out"], address=addr)
        coil_in, coil_out = _add_part(m, f"{out_dev}/coil", out_dev, "coil", "control", out_dev, ["in", "out"])
        permit_pins.append(drv_in)
        return_pins.append(coil_out)

        tail = drv_out
        if not single_shared_fr:
            fr_dev = fr_devs[idx]
            th_in, th_out = _add_part(m, f"{fr_dev}/trip", fr_dev, "nc", "control", f"{fr_dev} 过载常闭", ["in", "out"])
            _add_net(m, f"branch.{addr}.th", "control", tail, th_in)
            tail = th_out

        for p_idx, peer in enumerate(peers_of.get(out_dev, ())):
            lock_id = f"{peer}/lock_for_{out_dev}" if any(p["id"] == f"{peer}/lock" for p in m["parts"]) else f"{peer}/lock"
            lk_in, lk_out = _add_part(m, lock_id, peer, "nc", "control", f"{peer} 常闭", ["in", "out"])
            _add_net(m, f"permit.{addr}.{p_idx}", "control", tail, lk_in)
            tail = lk_out
            m["interlocks"].append({
                "id": f"lock.{out_dev}.{peer}",
                "coil": f"{out_dev}/coil",
                "contact": lock_id,
                "peer": f"{peer}/coil",
                "accessory": "MI",
            })

        _add_net(m, f"command.{addr}", "control", tail, coil_in)
        m["bindings"].append({
            "id": f"bind.{addr}",
            "device": out_dev,
            "part": f"{out_dev}/coil",
            "interface": f"PLC/{addr}",
            "signal": out_dev,
            "address": addr,
            "direction": "输出",
        })

    _add_net(m, "control.permit", "control", *permit_pins)
    _add_net(m, "control.return", "control", *return_pins)

    if "sizing" in m:
        _apply_distribution_bom(m, fr_devs)
    return m


def _apply_distribution_bom(model, thermal_devices):
    sizing = model["sizing"]
    devices = {device["id"]: device for device in model["devices"]}

    def set_bom(tag, result):
        if tag not in devices:
            devices[tag] = _ensure_device(model, tag, kind="wire")
        devices[tag]["bom"] = {"器件": tag, "数量": 1, "规格": result["spec"], "依据": result["basis"]}

    set_bom("QF", sizing["main_breaker"])
    set_bom("W_MAIN", sizing["main_wire"])
    for i, (branch, thermal) in enumerate(zip(sizing["branches"], thermal_devices, strict=True), 1):
        for output in branch["outputs"]:
            set_bom(output, branch["contactor"])
        set_bom(thermal, branch["overload"])
        set_bom(f"QF{i}", branch["breaker"])
        set_bom(f"W{i}", branch["wire"])
        set_bom(branch["id"], {
            "spec": f"三相异步电机 {branch['power_kw']:g} kW / {branch['voltage_v']:g} V / {branch['rated_a']:g} A",
            "basis": f"{branch['rated_basis']}。引文见 {branch['evidence']['file']}。",
        })


def extract_deliverable_tables(model):
    """提取工程模型对应的 BOM、PLC I/O、器件目录与工程接线表行列表。"""
    bom_rows = [
        {
            "器件": d["bom"]["器件"],
            "数量": d["bom"]["数量"],
            "规格": d["bom"]["规格"],
            "依据": d["bom"]["依据"],
        }
        for d in model["devices"]
        if isinstance(d.get("bom"), dict)
    ]
    loads = {b["signal"]: b["device"] for b in model.get("load_branches", ())}
    io_rows = [
        {
            "方向": b["direction"],
            "信号": b["signal"],
            "PLC地址": b["address"],
            "对应器件": f"{b['device']} → {loads[b['signal']]}" if b["signal"] in loads else b["device"],
            "控制端子": b["interface"],
        }
        for b in model["bindings"]
    ]
    device_rows = [
        {
            "器件": d["id"],
            "角色": d.get("kind") or d.get("role") or "device",
            "说明": d["bom"]["规格"] if isinstance(d.get("bom"), dict) else d.get("spec", "电源/边界端口"),
        }
        for d in model["devices"]
    ]
    wiring_rows = [
        {
            "线号": w["id"],
            "网络": w["net"],
            "起点": w["a"],
            "终点": w["b"],
        }
        for w in model["wires"]
    ]
    return {
        "bom": bom_rows,
        "io": io_rows,
        "devices": device_rows,
        "wiring": wiring_rows,
    }


def check_synthesized_project(model, spec):
    """独立校验综合模型及自动生成的两张原理图 SVG。"""
    import xml.etree.ElementTree as ET

    errors = list(validate_engineering(model))
    norm = normalize_spec(spec)
    in_sigs = {b["signal"] for b in model["bindings"] if b["direction"] == "输入"}
    out_sigs = {b["signal"] for b in model["bindings"] if b["direction"] == "输出"}
    for inp in norm["inputs"]:
        if inp not in in_sigs:
            errors.append(f"PLC 输入绑定缺失规格信号 {inp}")
    for out in norm["outputs"]:
        if out not in out_sigs:
            errors.append(f"PLC 输出绑定缺失规格信号 {out}")

    rev = revision(model)
    for sheet in ("main", "control"):
        svg_text = draw(model, sheet, version=rev)
        root = ET.fromstring(svg_text)
        errors.extend(check_svg(root, model, sheet, rev))
    return errors
