"""Stage 3 真实模型 / 离线基准验收脚本：记录每次规格提交、反例、修正差异与汇总指标。"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.control_repair import run_repair_loop
from tools.control_verify import verify_spec
from tools.deepseek_spec_proposer import DeepSeekSpecProposer

SPEC_DIR = ROOT / "data" / "control_specs"

SCENARIOS = {
    "star_delta": {
        "pack": "star_delta_pack.json",
        "requirement": (
            "设计一台三相异步电动机的开路星三角降压启动控制逻辑。"
            "输入：POWER(电源健康)、SB0(停止常闭健康)、FR(热继电器健康)、SB1(启动按钮)、"
            "KMY_FB(星接触器已释放反馈，1=已释放)、KMD_FB(三角接触器已释放反馈，1=已释放)。"
            "输出：KML(主接触器)、KMY(星接触器)、KMD(三角接触器)。"
            "要求：\n"
            "1. 严禁 KMY 与 KMD 同时吸合；未吸合 KML 时禁止单独吸合 KMY 或 KMD。\n"
            "2. 失电(POWER=0)、停止(SB0=0)或过载(FR=0)必须立即撤销全部输出，且复位扫描周期即使 SB1 为高也禁止自动重启。\n"
            "3. 待机健康且 KMD_FB=1 时按 SB1 上升沿投入 KML 和 KMY，进入星形加速定时（至少 5000 ms，推荐 8000 ms）。\n"
            "4. 星形加速完成后先释放 KMY（保持 KML），等待 KMY_FB=1 释放反馈；若在 100~2000 ms（推荐 1000 ms）内未收到 KMY_FB=1 则超时停机进入全停态。\n"
            "5. 确认 KMY_FB=1 后进入至少 300 ms 的开路过渡死区定时，死区定时完成且 KMY_FB 保持为 1 才投入 KMD 进入三角形运行（保持 KML）。\n"
            "6. 星运行时若 KMD_FB=0、或过渡死区/三角运行时若 KMY_FB=0，必须立即停机保护；禁止从 KMY=1 在同一扫描周期直接跳到 KMD=1。"
        ),
    },
    "dual_motor_seq": {
        "pack": "dual_motor_seq_pack.json",
        "requirement": (
            "设计一套无预置模板的双电机顺序启停带延时联锁与故障全停控制逻辑（主机 M1 与辅机 M2）。"
            "输入：POWER(控制电源健康)、SB0(总急停常闭健康)、FR1(M1热继电器健康)、FR2(M2热继电器健康)、"
            "SB1(M1启动按钮)、SB2(M2停止按钮)、SB3(M1停止按钮)。"
            "输出：KM1(主机接触器)、KM2(辅机接触器)。"
            "环境假设：SB1 与 SB3 为物理互锁双联开关，不会同时为 1。\n"
            "要求：\n"
            "1. 辅机 KM2 严禁在主机 KM1 未吸合时单独运行（任意可达状态 KM2 => KM1）。\n"
            "2. 失电、总急停 SB0=0 或任一电机过载(FR1=0 或 FR2=0)时，立即同时停止 KM1 与 KM2；复位扫描周期即使 SB1 保持为高也禁止自动重启。\n"
            "3. 待机健康且不按 SB3 时，按 SB1 上升沿先启动 KM1，并开始至少 5000 ms 的顺序延时定时（T_SEQ >= 5000 ms）；延时完成后自动投入 KM2 进入双机运行。\n"
            "4. 逆序停机联锁：双机运行(KM1=1 且 KM2=1)时，若单独按 SB3(未按 SB2)必须忽略，禁止直接停 KM1；"
            "必须先按 SB2 停止 KM2（进入仅 KM1 保持态，此时不再自动重新启动 KM2），随后按 SB3 才允许停止 KM1 回到停机态。"
            "（在 M1 启动延时期间 KM2 尚未投入，按 SB3 可直接停止 KM1。）"
        ),
    },
}


def run_real_acceptance(scenarios, out_dir, *, key=None, model=None, max_rounds=4):
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    summary = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "model": model,
        "max_rounds": max_rounds,
        "results": [],
    }
    for name in scenarios:
        cfg = SCENARIOS[name]
        pack = json.loads((SPEC_DIR / cfg["pack"]).read_text(encoding="utf8"))
        proposer = DeepSeekSpecProposer(key=key, model=model)
        summary["model"] = proposer.model
        audit_file = out_path / f"{name}_audit_trail.json"
        res = run_repair_loop(
            cfg["requirement"],
            pack,
            proposer,
            max_rounds=max_rounds,
            audit_path=audit_file,
        )
        # 额外保存模型原始文本回复以供复核
        (out_path / f"{name}_raw_replies.json").write_text(
            json.dumps(proposer.raw_replies, ensure_ascii=False, indent=2),
            encoding="utf8",
        )
        item = {
            "scenario": name,
            "pack_id": pack["pack_id"],
            "passed": res["passed"],
            "rounds_used": res["rounds_used"],
            "first_round_passed": res["audit_trail"][0]["passed"],
            "repaired_via_counterexample": (not res["audit_trail"][0]["passed"]) and res["passed"],
            "round_reason_codes": [r["reason_codes"] for r in res["audit_trail"]],
            "audit_file": audit_file.name,
        }
        summary["results"].append(item)
        print(json.dumps(item, ensure_ascii=False))

    total = len(summary["results"])
    passed_cnt = sum(1 for r in summary["results"] if r["passed"])
    summary["metrics"] = {
        "total": total,
        "passed": passed_cnt,
        "failed": total - passed_cnt,
        "pass_rate": passed_cnt / total if total else 0.0,
        "first_round_pass_count": sum(1 for r in summary["results"] if r["first_round_passed"]),
        "counterexample_repair_success_count": sum(1 for r in summary["results"] if r["repaired_via_counterexample"]),
    }
    (out_path / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
    return summary


def run_injected_fault_repair(scenario_name, base_spec, out_dir, *, key=None, model=None, max_rounds=3):
    """对通过验证的新控制逻辑故意注入两类工程错误，验证器检出反例后交给真实 DeepSeek 修复。"""
    import copy

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    cfg = SCENARIOS[scenario_name]
    pack = json.loads((SPEC_DIR / cfg["pack"]).read_text(encoding="utf8"))

    broken = copy.deepcopy(base_spec)
    # 注入错误 1：将所有定时器 preset_ms 改为 0（破坏第二层时间约束）
    for t in broken.get("timers", []):
        t["preset_ms"] = 0
    # 注入错误 2：去掉启动转移的 prev_all_true 与 rising（破坏复位防自启安全约束）
    for tr in broken.get("transitions", []):
        g = tr.get("guard", {})
        if "SB1" in g.get("rising", []):
            g["rising"] = [x for x in g["rising"] if x != "SB1"]
            g.setdefault("all_true", [])
            if "SB1" not in g["all_true"]:
                g["all_true"].append("SB1")
            g.pop("prev_all_true", None)

    pre_check = verify_spec(broken, pack)
    assert not pre_check["passed"], "故意注入的错误必须先被独立验证器检出"

    proposer = DeepSeekSpecProposer(key=key, model=model)

    def seeded_proposer(*, round_idx, requirement_text, property_pack, prev_spec, feedback):
        if round_idx == 1:
            return copy.deepcopy(broken)
        return proposer(
            round_idx=round_idx,
            requirement_text=requirement_text,
            property_pack=property_pack,
            prev_spec=prev_spec,
            feedback=feedback,
        )

    audit_file = out_path / f"{scenario_name}_injected_fault_repair_audit.json"
    res = run_repair_loop(
        cfg["requirement"],
        pack,
        seeded_proposer,
        max_rounds=max_rounds + 1,
        audit_path=audit_file,
    )
    (out_path / f"{scenario_name}_injected_fault_raw_replies.json").write_text(
        json.dumps(proposer.raw_replies, ensure_ascii=False, indent=2),
        encoding="utf8",
    )
    return dict(
        scenario=scenario_name,
        injected_reason_codes=pre_check["reason_codes"],
        repaired_passed=res["passed"],
        repair_rounds_used=res["rounds_used"] - 1,
        round_reason_codes=[r["reason_codes"] for r in res["audit_trail"]],
        audit_file=audit_file.name,
    )


def main():
    parser = argparse.ArgumentParser(description="Stage 3 真实 DeepSeek 规格生成与反例修复验收")
    parser.add_argument("--scenarios", nargs="+", default=["star_delta", "dual_motor_seq"], choices=list(SCENARIOS))
    parser.add_argument("--out", default=str(ROOT / "eval" / "stage3_real_runs"))
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-rounds", type=int, default=4)
    parser.add_argument("--inject-fault-repair", action="store_true", help="对通过验证的 dual_motor_seq 额外执行故意注入错误->反例修复验收")
    args = parser.parse_args()
    summary = run_real_acceptance(args.scenarios, args.out, model=args.model, max_rounds=args.max_rounds)
    if args.inject_fault_repair:
        target = next((r for r in summary["results"] if r["scenario"] == "dual_motor_seq" and r["passed"]), None)
        if target:
            audit_data = json.loads((Path(args.out) / target["audit_file"]).read_text(encoding="utf8"))
            inj = run_injected_fault_repair("dual_motor_seq", audit_data["final_spec"], args.out, model=args.model)
            summary["injected_fault_repair"] = inj
            print(json.dumps(inj, ensure_ascii=False))
            (Path(args.out) / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
            if not inj["repaired_passed"]:
                sys.exit(1)
    sys.exit(0 if summary["metrics"]["failed"] == 0 else 1)


if __name__ == "__main__":
    main()
