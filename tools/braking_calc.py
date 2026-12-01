"""反接制动电流估算、限流电阻判别与拓扑选型辅助计算。"""
from __future__ import annotations

import copy
import math
import re

from .design import calc_rated_current, positive
from .evidence import LABELS, NUMBER, UNITS, excerpts, norm

RESISTOR_POWER_THRESHOLD_KW = 10.0
PLUG_CURRENT_RATIO = 2.0
TARGET_BRAKE_CURRENT_MULT = 2.5


def evaluate_plug_braking(
    *,
    power_kw,
    voltage_v,
    current_a=None,
    efficiency=None,
    cos_phi=None,
    start_factor=6.5,
    bidirectional=False,
    control_principle="speed",
    duty="normal",
    resistor_preference="auto",
):
    """按铭牌参数与工况计算反接制动冲击电流，确定性判别是否需串限流电阻 R 及推荐主回路拓扑。"""
    p_kw = positive(power_kw, "电机功率")
    u_v = positive(voltage_v, "额定线电压")
    k_start = positive(start_factor, "启动倍率")
    if k_start < 1.0:
        raise ValueError("启动倍率须不小于 1.0")
    if control_principle not in ("speed", "time"):
        raise ValueError("control_principle 必须为 speed（速度原则）或 time（时间原则）")
    if duty not in ("normal", "frequent"):
        raise ValueError("duty 必须为 normal（普通制动）或 frequent（频繁/大惯量制动）")
    if resistor_preference not in ("auto", "with_resistor", "without_resistor"):
        raise ValueError("resistor_preference 必须为 auto、with_resistor 或 without_resistor")

    rated_a, rated_basis = calc_rated_current({
        "power_kw": p_kw,
        "voltage_v": u_v,
        "current_a": current_a,
        "efficiency": efficiency,
        "cos_phi": cos_phi,
    })
    start_current_a = round(rated_a * k_start, 2)
    unresisted_plug_current_a = round(PLUG_CURRENT_RATIO * start_current_a, 2)
    auto_need_resistor = (p_kw >= RESISTOR_POWER_THRESHOLD_KW) or (duty == "frequent")

    if resistor_preference == "with_resistor":
        use_resistor = True
    elif resistor_preference == "without_resistor":
        use_resistor = False
    else:
        use_resistor = auto_need_resistor

    warnings = []
    if use_resistor:
        if auto_need_resistor:
            reason = (
                f"电机功率 {p_kw:g} kW（阈值 {RESISTOR_POWER_THRESHOLD_KW:g} kW）或属于频繁制动工况，"
                f"未限流全速反接冲击电流估算约 {unresisted_plug_current_a:g} A（2 × I_start），"
                "按工程规范须串联三相限流电阻 R 限制制动电流与机械冲击。"
            )
        else:
            reason = (
                f"电机功率 {p_kw:g} kW 低于常规 {RESISTOR_POWER_THRESHOLD_KW:g} kW 阈值，"
                "按用户明确要求串联三相限流电阻 R 以降低反接制动冲击。"
            )
    else:
        if auto_need_resistor:
            reason = (
                "按用户明确要求采用不串电阻反接制动（计算建议串联限流电阻 R）。"
            )
            warnings.append(
                f"工程警示：电机功率 {p_kw:g} kW / {duty} 工况下不串限流电阻时，"
                f"全速反接电流可达约 {unresisted_plug_current_a:g} A（约 2 × I_start），"
                "对电网压降、接触器分断与机械传动轴冲击极大，须现场核定允许条件。"
            )
        else:
            reason = (
                f"电机功率 {p_kw:g} kW < {RESISTOR_POWER_THRESHOLD_KW:g} kW 且为普通制动频次，"
                f"未限流反接电流估算约 {unresisted_plug_current_a:g} A，小功率短时冲击可接受，"
                "可省去限流电阻 R（若现场要求低机械冲击仍可选配串电阻）。"
            )

    resistor_ref = None
    if use_resistor:
        u_phase = u_v / math.sqrt(3.0)
        target_i = round(TARGET_BRAKE_CURRENT_MULT * rated_a, 2)
        r_ohm = round(u_phase / (TARGET_BRAKE_CURRENT_MULT * rated_a), 2)
        resistor_ref = {
            "target_braking_current_a": target_i,
            "reference_ohm_per_phase": r_ohm,
            "basis": (
                f"按相电压 {u_phase:.1f} V、限流至约 {TARGET_BRAKE_CURRENT_MULT:g} × In（{target_i:g} A）"
                f"作教学估算得每相约 {r_ohm:g} Ω；实际阻值与短时热容量须按电机等效电路与飞轮惯量核定。"
            ),
        }

    if bidirectional:
        if use_resistor:
            topology = "reverse_plug_braking_resistor"
            recommended_outputs = ["KMF", "KMR", "KM3"]
            contactor_roles = {
                "KMF": "正转运行 / 反转停机时反接制动接触器",
                "KMR": "反转运行 / 正转停机时反接制动接触器",
                "KM3": "限流电阻 R 短接接触器（正常运行时闭合短接 R，制动时断开投入 R）",
            }
        else:
            topology = "reverse"
            recommended_outputs = ["KMF", "KMR"]
            contactor_roles = {
                "KMF": "正转运行 / 反转停机时反接制动接触器",
                "KMR": "反转运行 / 正转停机时反接制动接触器",
            }
        recommended_inputs = (
            ["POWER", "SB0", "FR", "SB1", "SB2", "SB3", "KS_FWD", "KS_REV"]
            if control_principle == "speed"
            else ["POWER", "SB0", "FR", "SB1", "SB2", "SB3"]
        )
    else:
        if use_resistor:
            topology = "plug_braking_resistor"
            recommended_outputs = ["KM1", "KM2"]
            contactor_roles = {
                "KM1": "正向运行接触器",
                "KM2": "反接制动接触器（支路串联三相限流电阻 R，仅用于制动）",
            }
        else:
            topology = "plug_braking_direct"
            recommended_outputs = ["KM1", "KM2"]
            contactor_roles = {
                "KM1": "正向运行接触器",
                "KM2": "反接制动接触器（两相换相直制动，仅用于制动）",
            }
        recommended_inputs = (
            ["POWER", "SB0", "FR", "SB1", "SB2", "KS"]
            if control_principle == "speed"
            else ["POWER", "SB0", "FR", "SB1", "SB2"]
        )

    return {
        "power_kw": p_kw,
        "voltage_v": u_v,
        "rated_a": rated_a,
        "rated_basis": rated_basis,
        "start_factor": k_start,
        "start_current_a": start_current_a,
        "unresisted_plug_current_a": unresisted_plug_current_a,
        "auto_need_resistor": auto_need_resistor,
        "use_resistor": use_resistor,
        "decision_basis": reason,
        "resistor_reference": resistor_ref,
        "bidirectional": bool(bidirectional),
        "control_principle": control_principle,
        "duty": duty,
        "recommended_topology": topology,
        "recommended_inputs": recommended_inputs,
        "recommended_outputs": recommended_outputs,
        "contactor_roles": contactor_roles,
        "braking_config": {
            "mode": "bidirectional" if bidirectional else "unidirectional",
            "principle": control_principle,
            "resistor": use_resistor,
            **({"resistor_ohm_ref": resistor_ref["reference_ohm_per_phase"]} if resistor_ref else {}),
            "basis": reason,
        },
        "warnings": warnings,
    }


def braking_pack_errors(pack):
    """校验性质包中可选 braking 元数据字段的合法性。"""
    if "braking" not in pack:
        return []
    cfg = pack["braking"]
    if not isinstance(cfg, dict):
        return ["braking: 必须为对象"]
    errors = []
    if cfg.get("mode") not in ("unidirectional", "bidirectional"):
        errors.append("braking.mode: 必须为 unidirectional 或 bidirectional")
    if cfg.get("principle") not in ("speed", "time"):
        errors.append("braking.principle: 必须为 speed 或 time")
    if not isinstance(cfg.get("resistor"), bool):
        errors.append("braking.resistor: 必须为布尔值")
    if "resistor_ohm_ref" in cfg and cfg["resistor_ohm_ref"] is not None:
        val = cfg["resistor_ohm_ref"]
        if not isinstance(val, (int, float)) or isinstance(val, bool) or val <= 0:
            errors.append("braking.resistor_ohm_ref: 必须为正数")
    if "basis" in cfg and (not isinstance(cfg["basis"], str) or not cfg["basis"].strip()):
        errors.append("braking.basis: 必须为非空字符串")
    return errors


def _parse_excerpt_number(field, snippet):
    text = norm(snippet)
    units = UNITS.get(field)
    if units:
        m = re.search(f"({NUMBER})\\s*({'|'.join(units)})(?![a-z])", text)
        if not m:
            return None
        return float(m[1].replace(",", ".")) * units[m[2]]
    if field in ("efficiency", "cos_phi"):
        m = re.search(r"(" + NUMBER + r")\s*(%)?", text)
        if not m:
            return None
        return float(m[1].replace(",", ".")) / (100.0 if m[2] else 1.0)
    return None


def _unique_field_candidates(field, documents):
    found = []
    for path, text in documents.items():
        for snippet in excerpts(field, None, text):
            val = _parse_excerpt_number(field, snippet)
            if val is None:
                continue
            if not any(math.isclose(val, existing[0], rel_tol=1e-6) for existing in found):
                found.append((val, path, snippet))
    return found


def _exact_field_evidence(field, value, documents):
    if value is None:
        return None
    for path, text in documents.items():
        snippet = next(excerpts(field, value, text), None)
        if snippet is not None:
            return {"file": path, "quote": snippet}
    return None


def reconcile_braking_with_documents(braking_eval, documents):
    """核对 evaluate_plug_braking 输入参数与当前任务铭牌资料，冲突时仅在唯一可信时重算，否则判定依据不足。"""
    if (
        not isinstance(braking_eval, dict)
        or not isinstance(braking_eval.get("args"), dict)
        or not isinstance(braking_eval.get("result"), dict)
    ):
        return {"verified": False, "reason": "制动计算记录结构无效", "unverified_fields": []}

    args = copy.deepcopy(braking_eval["args"])
    res = braking_eval["result"]
    corrected = copy.deepcopy(args)
    evidence = {}
    mismatches = []
    unverified = []

    for field in ("power_kw", "voltage_v"):
        ev = _exact_field_evidence(field, args.get(field), documents)
        if ev is not None:
            evidence[field] = ev
            continue
        cands = _unique_field_candidates(field, documents)
        if len(cands) == 1:
            val, path, snippet = cands[0]
            mismatches.append({"field": field, "submitted": args.get(field), "verified": val})
            corrected[field] = val
            evidence[field] = {"file": path, "quote": snippet}
        else:
            unverified.append(LABELS[field])

    if args.get("current_a") is not None:
        ev = _exact_field_evidence("current_a", args["current_a"], documents)
        if ev is not None:
            evidence["current_a"] = ev
        else:
            cands = _unique_field_candidates("current_a", documents)
            if len(cands) == 1:
                val, path, snippet = cands[0]
                mismatches.append({"field": "current_a", "submitted": args["current_a"], "verified": val})
                corrected["current_a"] = val
                evidence["current_a"] = {"file": path, "quote": snippet}
            else:
                eff_cands = _unique_field_candidates("efficiency", documents)
                cos_cands = _unique_field_candidates("cos_phi", documents)
                if len(cands) == 0 and len(eff_cands) == 1 and len(cos_cands) == 1:
                    mismatches.append({"field": "current_a", "submitted": args["current_a"], "verified": None})
                    corrected["current_a"] = None
                    corrected["efficiency"] = eff_cands[0][0]
                    corrected["cos_phi"] = cos_cands[0][0]
                    evidence["efficiency"] = {"file": eff_cands[0][1], "quote": eff_cands[0][2]}
                    evidence["cos_phi"] = {"file": cos_cands[0][1], "quote": cos_cands[0][2]}
                else:
                    unverified.append(LABELS["current_a"])
    else:
        for field in ("efficiency", "cos_phi"):
            ev = _exact_field_evidence(field, args.get(field), documents)
            if ev is not None:
                evidence[field] = ev
                continue
            cands = _unique_field_candidates(field, documents)
            if len(cands) == 1:
                val, path, snippet = cands[0]
                mismatches.append({"field": field, "submitted": args.get(field), "verified": val})
                corrected[field] = val
                evidence[field] = {"file": path, "quote": snippet}
            else:
                unverified.append(LABELS[field])

    if unverified:
        return {
            "verified": False,
            "reason": "当前任务资料缺少唯一可核对的铭牌依据：" + "、".join(unverified),
            "unverified_fields": unverified,
        }

    conflict = None
    if mismatches:
        try:
            final_res = evaluate_plug_braking(**corrected)
        except ValueError as exc:
            return {"verified": False, "reason": f"按当前资料重算失败：{exc}", "unverified_fields": []}
        conflict = {
            "detected": True,
            "source": "task_materials",
            "mismatches": mismatches,
            "submitted_ohm_ref": (res.get("resistor_reference") or {}).get("reference_ohm_per_phase"),
            "recalculated_ohm_ref": (final_res.get("resistor_reference") or {}).get("reference_ohm_per_phase"),
        }
        final_args = corrected
    else:
        final_args = args
        final_res = copy.deepcopy(res)

    binding = {
        "source": "task_materials",
        "power_kw": final_res["power_kw"],
        "voltage_v": final_res["voltage_v"],
        "rated_a": final_res["rated_a"],
        "start_factor": final_res["start_factor"],
        "evidence": evidence,
    }
    bound_eval = {
        "args": final_args,
        "result": final_res,
        "nameplate_binding": binding,
    }
    if conflict is not None:
        bound_eval["conflict_reconciliation"] = conflict
    return {"verified": True, "braking_eval": bound_eval, "conflict": conflict}


def reconcile_braking_with_motor(motor, topology, braking_cfg=None, braking_eval=None):
    """将反接制动核算绑定至已审核冻结的单台电机铭牌；参数冲突时按当前铭牌重算并记录冲突。"""
    resistor_topology = topology in ("plug_braking_resistor", "reverse_plug_braking_resistor")
    bidirectional = (
        braking_cfg.get("mode") == "bidirectional"
        if isinstance(braking_cfg, dict) and "mode" in braking_cfg
        else topology in ("reverse", "reverse_plug_braking_resistor")
    )
    eval_args = braking_eval.get("args") if isinstance(braking_eval, dict) and isinstance(braking_eval.get("args"), dict) else {}
    eval_res = braking_eval.get("result") if isinstance(braking_eval, dict) and isinstance(braking_eval.get("result"), dict) else None
    control_principle = (
        braking_cfg.get("principle")
        if isinstance(braking_cfg, dict) and braking_cfg.get("principle") in ("speed", "time")
        else (eval_args.get("control_principle") if eval_args.get("control_principle") in ("speed", "time") else "speed")
    )
    duty = eval_args.get("duty") if eval_args.get("duty") in ("normal", "frequent") else "normal"
    pref = eval_args.get("resistor_preference") if eval_args.get("resistor_preference") in ("auto", "with_resistor", "without_resistor") else "auto"

    final_args = {
        "power_kw": motor["power_kw"],
        "voltage_v": motor["voltage_v"],
        "current_a": motor["current_a"],
        "efficiency": motor["efficiency"],
        "cos_phi": motor["cos_phi"],
        "start_factor": motor["start_factor"],
        "bidirectional": bidirectional,
        "control_principle": control_principle,
        "duty": duty,
        "resistor_preference": pref,
    }
    recalc = evaluate_plug_braking(**final_args)
    if recalc["use_resistor"] != resistor_topology:
        final_args["resistor_preference"] = "with_resistor" if resistor_topology else "without_resistor"
        recalc = evaluate_plug_braking(**final_args)

    mismatches = []
    submitted_ohm = None
    if eval_res is not None:
        submitted_ohm = (eval_res.get("resistor_reference") or {}).get("reference_ohm_per_phase")
        for field in ("power_kw", "voltage_v", "rated_a", "start_factor"):
            sub_val = eval_res.get(field)
            ver_val = recalc.get(field)
            if not isinstance(sub_val, (int, float)) or not math.isclose(sub_val, ver_val, rel_tol=1e-6):
                mismatches.append({"field": field, "submitted": sub_val, "verified": ver_val})
        if bool(eval_res.get("bidirectional")) != bidirectional:
            mismatches.append({"field": "bidirectional", "submitted": bool(eval_res.get("bidirectional")), "verified": bidirectional})
        if bool(eval_res.get("use_resistor")) != resistor_topology:
            mismatches.append({"field": "use_resistor", "submitted": bool(eval_res.get("use_resistor")), "verified": resistor_topology})
    elif isinstance(braking_cfg, dict):
        pack_ohm = braking_cfg.get("resistor_ohm_ref")
        recalc_ohm = (recalc.get("resistor_reference") or {}).get("reference_ohm_per_phase")
        if isinstance(pack_ohm, (int, float)) and not isinstance(pack_ohm, bool) and recalc_ohm is not None:
            if not math.isclose(pack_ohm, recalc_ohm, rel_tol=1e-6):
                submitted_ohm = pack_ohm
                mismatches.append({"field": "resistor_ohm_ref", "submitted": pack_ohm, "verified": recalc_ohm})

    recalc_ohm = (recalc.get("resistor_reference") or {}).get("reference_ohm_per_phase")
    prior_conflict = braking_eval.get("conflict_reconciliation") if isinstance(braking_eval, dict) else None
    if mismatches:
        conflict = {
            "detected": True,
            "source": "verified_motor_pack",
            "motor_id": motor["id"],
            "mismatches": mismatches,
            "submitted_ohm_ref": submitted_ohm,
            "recalculated_ohm_ref": recalc_ohm,
        }
    elif isinstance(prior_conflict, dict) and prior_conflict.get("detected") and prior_conflict.get("recalculated_ohm_ref") == recalc_ohm:
        conflict = copy.deepcopy(prior_conflict)
    else:
        conflict = None

    binding = {
        "source": "verified_motor_pack",
        "motor_id": motor["id"],
        "power_kw": motor["power_kw"],
        "voltage_v": motor["voltage_v"],
        "rated_a": motor["rated_a"],
        "start_factor": motor["start_factor"],
        "evidence": dict(motor["evidence"]),
    }
    merged_cfg = dict(braking_cfg) if isinstance(braking_cfg, dict) else dict(recalc["braking_config"])
    merged_cfg["mode"] = "bidirectional" if bidirectional else "unidirectional"
    merged_cfg["principle"] = control_principle
    merged_cfg["resistor"] = resistor_topology
    merged_cfg["basis"] = recalc["decision_basis"]
    merged_cfg["nameplate_binding"] = binding
    if recalc.get("resistor_reference"):
        merged_cfg["resistor_ohm_ref"] = recalc_ohm
        merged_cfg["resistor_basis"] = recalc["resistor_reference"]["basis"]
        merged_cfg["resistor_source"] = "reconciled_from_motor_nameplate" if conflict else "verified_motor_nameplate"
    else:
        merged_cfg.pop("resistor_ohm_ref", None)
        merged_cfg.pop("resistor_basis", None)
        merged_cfg["resistor_source"] = "reconciled_from_motor_nameplate" if conflict else "verified_motor_nameplate"
    if conflict is not None:
        merged_cfg["conflict_reconciliation"] = conflict
    else:
        merged_cfg.pop("conflict_reconciliation", None)

    bound_eval = {
        "args": final_args,
        "result": recalc,
        "nameplate_binding": binding,
    }
    if conflict is not None:
        bound_eval["conflict_reconciliation"] = conflict
    return merged_cfg, bound_eval
