"""在冻结的电机资料和可达扫描上计算教学配电候选。"""
from pathlib import Path

from .control_exec import build_reachable_graph
from .control_spec import normalize_spec
from .design import calc_rated_current, positive, select_components
from .evidence import LABELS, excerpts


_BRANCH_BREAKERS = (
    ("GV2ME14", 6, 10), ("GV2ME16", 9, 14), ("GV2ME20", 13, 18),
    ("GV2ME21", 17, 23), ("GV2ME22", 20, 25), ("GV2ME32", 24, 32),
    ("GV3P40", 30, 40), ("GV3P50", 37, 50), ("GV3P65", 48, 65),
)
_MAIN_BREAKERS = (16, 25, 32, 40, 50, 63, 80, 100)
_COPPER_REFERENCE = ((1.5, 14), (2.5, 20), (4, 26), (6, 34), (10, 46), (16, 61), (25, 80))
_BRANCH_SOURCE = "https://productinfo.se.com/8536db0901_motorcontrolsolutions_db/viewer?docidentity=GroupMotorInstallations-0C5D41EF&extension=xml&lang=en&manualidentity=DocumentTypeProductCategoryRangeNam-0C59FEDE"
_MAIN_SOURCE = "https://download.se.com/files?filename=Catalog&p_Doc_Ref=LVPED221001EN"


def _rated_motors(motors, outputs):
    if not isinstance(motors, (list, tuple)) or not motors:
        raise ValueError("motors 必须为非空电机数组")
    result = []
    ids, assigned = set(), set()
    for row in motors:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError("每台电机需要可辨识的 ID")
        tag = row["id"]
        if tag in ids or not tag.isalnum():
            raise ValueError(f"{tag}: 电机 ID 重复或含不可用于工程标记的字符")
        group = row.get("outputs")
        if (not isinstance(group, list) or not group or not all(isinstance(x, str) for x in group)
                or len(group) != len(set(group)) or not set(group) <= set(outputs) or set(group) & assigned):
            raise ValueError(f"{tag}: 必须绑定唯一、已声明且未分配给其他电机的输出")
        ids.add(tag)
        assigned.update(group)

        params = {k: row.get(k) for k in ("power_kw", "voltage_v", "current_a", "efficiency", "cos_phi")}
        rated_a, basis = calc_rated_current(params)
        factor = positive(row.get("start_factor"), f"{tag} 启动倍率")
        if factor < 1:
            raise ValueError(f"{tag}: 启动倍率须不小于 1")
        result.append({**params, "id": tag, "outputs": group, "rated_a": rated_a,
                       "rated_basis": basis, "start_factor": factor, "evidence": row.get("evidence")})
    if len({row["voltage_v"] for row in result}) > 1:
        raise ValueError("同一母排上的电机须采用同一额定线电压")
    return result


def motor_pack_errors(pack):
    if "motors" not in pack:
        return []
    if "hardware" in pack:
        return ["motors 与 24 V DC 离散设备配置分属不同的供电模型"]
    try:
        rated = _rated_motors(pack["motors"], pack.get("required_outputs") or [])
        for motor in rated:
            evidence = motor["evidence"]
            if (
                not isinstance(evidence, dict) or set(evidence) != {"file", "quote"}
                or not all(isinstance(value, str) and value.strip() for value in evidence.values())
            ):
                raise ValueError(f"{motor['id']}: 铭牌依据须包含资料文件与原文引文")
            fields = ["power_kw", "voltage_v"]
            fields.extend(["current_a"] if motor["current_a"] is not None else ["efficiency", "cos_phi"])
            missing = [LABELS[f] for f in fields if not any(excerpts(f, motor[f], evidence["quote"]))]
            if missing:
                raise ValueError(f"{motor['id']}: 铭牌引文中的数值或单位不匹配（{'、'.join(missing)}）")
    except ValueError as exc:
        return [str(exc)]
    return []


def check_motor_evidence(pack, task_root):
    if "motors" not in pack:
        return
    from .files import read_material

    errors = motor_pack_errors(pack)
    if errors:
        raise ValueError("；".join(errors))
    originals = {}
    for motor in pack["motors"]:
        source = motor["evidence"]
        name = source["file"]
        try:
            if name not in originals:
                originals[name] = read_material(Path(task_root).resolve(), name)
        except OSError as exc:
            raise ValueError(f"{motor['id']}: 无法读取铭牌资料 {name}") from exc
        if source["quote"] not in originals[name]:
            raise ValueError(f"{motor['id']}: 铭牌引文与 {name} 原文不符")


def _star_contact(outputs):
    return next((out for out in outputs if out.upper() in {"KMY", "KMS"} or
                 "STAR" in out.upper() or "WYE" in out.upper()), None)


def _bypass_contact(outputs):
    return next(
        (out for out in outputs if any(k in out.upper() for k in ("SHORT", "BYPASS", "KM3", "KMR_BYP", "KMB", "RES"))),
        outputs[2] if len(outputs) == 3 else None,
    )


def _is_braking_edge(dest_sid, trans_id, enabled, norm_outputs, braking, topology):
    if topology in ("plug_braking_direct", "plug_braking_resistor") or (
        isinstance(braking, dict) and braking.get("mode") == "unidirectional" and len(norm_outputs) == 2
    ):
        return norm_outputs[1] in enabled
    if topology == "reverse_plug_braking_resistor" or (
        isinstance(braking, dict) and braking.get("mode") == "bidirectional" and braking.get("resistor") and len(norm_outputs) == 3
    ):
        bypass = _bypass_contact(norm_outputs)
        return bool(enabled) and bypass not in enabled
    if isinstance(braking, dict):
        tok = f"{dest_sid} {trans_id or ''}".upper()
        return "BRAKE" in tok or "BRK" in tok
    return False


def _build_braking_inrush(braking, topology, braking_witness, normal_start_current_a):
    use_resistor = (
        bool(braking["resistor"])
        if isinstance(braking, dict) and "resistor" in braking
        else topology in ("plug_braking_resistor", "reverse_plug_braking_resistor")
    )
    ohm = braking.get("resistor_ohm_ref") if isinstance(braking, dict) else None
    if not (isinstance(ohm, (int, float)) and not isinstance(ohm, bool) and ohm > 0):
        ohm = None

    witness = (
        {
            "from_state": braking_witness["from_state"],
            "to_state": braking_witness["to_state"],
            "transition": braking_witness["transition"],
            "inputs": braking_witness["inputs"],
        }
        if braking_witness
        else None
    )
    braking_outputs = list(braking_witness["braking_outputs"]) if braking_witness else []

    if use_resistor:
        ohm_txt = f"教学参考约 {ohm:g} Ω/相" if ohm is not None else "阻值待核"
        basis = (
            f"普通冷启动工况（转差率 s = 1）按额定电流 × 启动倍率得 {normal_start_current_a:g} A；"
            f"反接制动工况投入瞬间转差率接近 s ≈ 2，本方案串入三相限流电阻 R（{ohm_txt}）以限制制动电流。"
            "实际制动电流峰值取决于串联电阻阻值、灭弧死区后残余转速与电机定转子阻抗，"
            "不得将反接制动混同为普通冷启动，也不得用单一通用倍数替代核算。"
        )
        boundary = (
            "适用边界：仅适用于单台三相异步电动机经灭弧死区后串电阻反接制动；"
            "总开关瞬时脱扣整定、接触器 AC-4 接通/分断能力、电阻短时热容量及电源电压跌落"
            "须按电机等效电路、飞轮惯量、制动频次与厂家保护曲线另行核定（待核）。"
        )
        regime = "resisted_plug_braking"
    else:
        basis = (
            f"普通冷启动工况（转差率 s = 1）按额定电流 × 启动倍率得 {normal_start_current_a:g} A；"
            "不串限流电阻反接制动投入瞬间转差率接近 s ≈ 2，定子绕组承受近两倍反电势合成电压，"
            "瞬时冲击电流显著高于普通冷启动电流（教材常作约 1.8–2.0 倍启动电流的定性参考，"
            "实际峰值取决于灭弧死区后的残余转速、转子漏抗及电网短路阻抗）。"
            "本计算书显式区分普通冷启动与反接制动两个工况，不把反接制动当作普通启动，"
            "也不直接用单一通用倍数替代短路/瞬动保护核算。"
        )
        boundary = (
            "适用边界：不串电阻反接制动常规仅限小功率（如 < 10 kW）且非频繁制动工况；"
            "总开关目录候选仅完成持续热校验与普通冷启动（s = 1）教学初筛，未涵盖反接制动瞬时冲击校验。"
            "现场须按实际剩余转速、制动频次、电网阻抗、断路器瞬时脱扣曲线及接触器 AC-4 额定值另行独立核定（待核）。"
        )
        regime = "unresisted_plug_braking"

    return {
        "regime": regime,
        "resistor": use_resistor,
        "resistor_ohm_ref": ohm,
        "braking_outputs": braking_outputs,
        "witness": witness,
        "normal_start_current_a": round(normal_start_current_a, 6),
        "requires_separate_verification": True,
        "basis": basis,
        "boundary": boundary,
    }


def _analyze(norm, rated, env_assumptions, *, braking=None, topology=None):
    graph = build_reachable_graph(norm, env_assumptions=env_assumptions)
    if graph["truncated"]:
        raise ValueError("可达图超出限制，不能依据不完整的工况选型")
    groups = {m["id"]: frozenset(m["outputs"]) for m in rated}
    currents = {m["id"]: m["rated_a"] for m in rated}
    starts = {m["id"]: m["start_factor"] for m in rated}
    star = {m["id"]: _star_contact(m["outputs"]) if len(m["outputs"]) == 3 else None for m in rated}
    is_braking_mode = isinstance(braking, dict) or topology in (
        "plug_braking_direct",
        "plug_braking_resistor",
        "reverse_plug_braking_resistor",
    )
    on_by_state = {
        sid: tuple(tag for tag, group in groups.items() if group & state["outputs"])
        for sid, state in norm["states"].items()
    }
    # dict 顺序保留 BFS 发现顺序，使并列的见证及归档摘要可复现。
    reached = tuple(dict.fromkeys(node[0] for node in graph["edges"]))
    cont_state = max(reached, key=lambda sid: sum(currents[tag] for tag in on_by_state[sid]))
    first = graph["start"][0]
    peak = {"from_state": first, "to_state": first, "transition": None, "inputs": [],
            "new_motors": [], "running_motors": [], "current_a": 0.0}
    braking_witness = None
    edge_count = 0
    for source, edges in graph["edges"].items():
        before = set(on_by_state[source[0]])
        for dest, info in edges:
            edge_count += 1
            after = on_by_state[dest[0]]
            new = [tag for tag in after if tag not in before]
            maintained = [tag for tag in after if tag in before]
            enabled = norm["states"][dest[0]]["outputs"]
            if is_braking_mode and new and _is_braking_edge(
                dest[0], info["transition"], enabled, norm["outputs"], braking, topology
            ):
                if braking_witness is None:
                    braking_witness = {
                        "from_state": source[0],
                        "to_state": dest[0],
                        "transition": info["transition"],
                        "inputs": sorted(info["inputs"]),
                        "motors": list(new),
                        "braking_outputs": [out for out in norm["outputs"] if out in enabled],
                    }
                continue
            value = sum(currents[tag] for tag in maintained) + sum(
                currents[tag] * starts[tag] / (3 if star[tag] in enabled else 1) for tag in new
            )
            if value > peak["current_a"]:
                peak = {"from_state": source[0], "to_state": dest[0], "transition": info["transition"],
                        "inputs": sorted(info["inputs"]), "new_motors": new, "running_motors": maintained,
                        "current_a": value}
    peak["current_a"] = round(peak["current_a"], 6)
    result = {
        "I_bus_cont": round(sum(currents[tag] for tag in on_by_state[cont_state]), 6),
        "max_concurrent_motors": max(len(on_by_state[sid]) for sid in reached),
        "continuous_witness": {"state": cont_state, "motors": list(on_by_state[cont_state])},
        "I_peak": peak["current_a"],
        "peak_witness": peak,
        "reachable_nodes": len(graph["nodes"]),
        "scanned_edges": edge_count,
    }
    if is_braking_mode:
        b_motors = braking_witness["motors"] if braking_witness else [m["id"] for m in rated]
        normal_start_a = sum(currents[tag] * starts[tag] for tag in b_motors)
        result["braking_inrush"] = _build_braking_inrush(braking, topology, braking_witness, normal_start_a)
    return result


def analyze_concurrent_loads(spec, motors, env_assumptions=(), *, braking=None, topology=None):
    """以可达的稳态和扫描边为依据，计算持续负荷与单拍启动冲击（反接制动工况单独区分）。"""
    norm = normalize_spec(spec)
    return _analyze(norm, _rated_motors(motors, norm["outputs"]), env_assumptions, braking=braking, topology=topology)


def _wire(design_current):
    row = next(((size, amp) for size, amp in _COPPER_REFERENCE if amp >= design_current), None)
    return {
        "cross_section_mm2": row[0] if row else None,
        "reference_ampacity_a": row[1] if row else None,
        "spec": f"铜芯 {row[0]:g} mm²（教学参考）" if row else "超出教学载流量表，截面待核",
        "basis": f"按 {design_current:g} A 查教学载流量表。敷设方式、温度与压降待现场复核。",
    }


def _branch_breaker(rated):
    row = next((item for item in _BRANCH_BREAKERS if item[1] <= rated <= item[2]), None)
    return {
        "model": row[0] if row else None,
        "spec": f"{row[0]}，整定范围 {row[1]}–{row[2]} A" if row else "超出支路断路器目录，型号待核",
        "basis": f"以铭牌或估算的额定电流 {rated:g} A 核对整定范围。分断能力与厂家配合表待现场核定。{_BRANCH_SOURCE}",
    }


def size_multi_motor_distribution(spec, motors, env_assumptions=(), *, braking=None, topology=None):
    norm = normalize_spec(spec)
    rated = _rated_motors(motors, norm["outputs"])
    analysis = _analyze(norm, rated, env_assumptions, braking=braking, topology=topology)
    design_current = round(1.25 * analysis["I_bus_cont"], 6)
    main_a = next((amp for amp in _MAIN_BREAKERS if amp >= design_current and 10 * amp > analysis["I_peak"]), None)
    has_braking = "braking_inrush" in analysis
    breaker_basis = (
        f"持续热校验 ≥ {design_current:g} A，教学瞬时阈值约 10 × In 且高于普通冷启动尖峰 "
        f"{analysis['I_peak']:g} A（不含反接制动 s ≈ 2 冲击工况，反接制动瞬动整定与 AC-4 配合须另行独立核定）。{_MAIN_SOURCE}"
        if has_braking
        else (
            f"持续热校验 ≥ {design_current:g} A，教学瞬时阈值约 10 × In 且高于 "
            f"{analysis['I_peak']:g} A。整定曲线、分断及上下级配合待核。{_MAIN_SOURCE}"
        )
    )
    main_breaker = {
        "model": f"NSX100F TM{main_a}D" if main_a else None,
        "rated_a": main_a,
        "reference_magnetic_a": 10 * main_a if main_a else None,
        "spec": f"NSX100F TM{main_a}D（目录候选）" if main_a else "超出总开关教学筛选范围，型号待核",
        "basis": breaker_basis,
    }
    branches = []
    for motor in rated:
        current = motor["rated_a"]
        components = {
            row["器件"]: row for row in select_components({**motor, "mode": "direct", "plc": "FX2N"}, current, ())
        }
        branches.append({
            **motor,
            "design_current_a": round(1.25 * current, 6),
            "contactor": {"spec": components["KM1"]["规格"], "basis": components["KM1"]["依据"]},
            "overload": {"spec": components["FR"]["规格"], "basis": components["FR"]["依据"]},
            "breaker": _branch_breaker(current),
            "wire": _wire(round(1.25 * current, 6)),
        })
    assumptions = [
        "同母排、三相线电压一致。已运行电机按额定电流计。",
        "逐扫描计入新启动电机的冲击。星形首态按直接启动冲击的三分之一作教学估算。",
        "现场的启动持续时间、多个启动过程重叠和实际保护动作曲线另行复核。",
    ]
    if has_braking:
        assumptions.append(
            "反接制动工况（s ≈ 2）已与普通冷启动（s = 1）区分列示，未将反接制动等同于普通启动，也未以单一通用倍数替代保护与 AC-4 独立核算。"
        )
    return {
        **analysis, "I_calc": design_current, "main_breaker": main_breaker,
        "main_wire": _wire(design_current), "branches": branches,
        "assumptions": assumptions,
    }
