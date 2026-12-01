"""Stage 4 真实 DeepSeek 端到端验收脚本：
全新无预置模板/性质包场景（一用一备双水泵 2000ms 死区切换）->
  阶段 1：真实 DeepSeek 起草未冻结性质包 (frozen=false) 并通过非空真预检；
  阶段 2：人工审核确认并按 SHA-256 冻结封印；
  阶段 3：真实 DeepSeek 闭环设计与反例修复 + 自动综合双电机物理工程模型/主控原理图 SVG + FX2N 逐边等价性证明与导出。
"""
import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.llm import DEFAULTS, setting  # noqa: E402
from agent.loop import run_agent  # noqa: E402
from tools.control_export import inspect_control_deliverables  # noqa: E402
from tools.control_spec import canonical_hash  # noqa: E402
from tools.pack_drafting import freeze_property_pack, validate_property_pack_structure  # noqa: E402

TASK_MARKDOWN = """# 一用一备双水泵自动切换控制（全新无预置模板/性质包任务）

请为 1 号主泵接触器 `KM1` 与 2 号备泵接触器 `KM2` 设计一套一用一备自动切换电气控制系统。
当前内置库中尚无现成匹配的“一用一备双水泵”冻结性质包，请先调用 `list_property_packs` 确认，再调用 `propose_property_pack_draft` 起草性质包草案（系统强制 `frozen=false`）等待人工冻结，待人工冻结后再加载该包完成控制规格设计、五维形式化验证、物理工程综合与 FX2N 编译导出。

## 必需信号定义
- 输入信号：`POWER`（控制电源健康，1=正常）、`SB0`（总急停常闭健康，1=正常）、`FR1`（1号泵热保护健康，1=正常，0=过载动作）、`FR2`（2号泵热保护健康，1=正常，0=过载动作）、`SB1`（启动按钮，1=按下）
- 输出信号：`KM1`（1号主泵接触器）、`KM2`（2号备泵接触器）

## 核心验收要求
1. **互斥安全**：任意可达状态下，主泵 `KM1` 与备泵 `KM2` 严禁同时吸合。
2. **故障全停与防自启**：`POWER=0`、`SB0=0` 或双泵同时过载（`FR1=0` 且 `FR2=0`）时必须立即全部断开输出；失电或急停复位恢复健康后，即使 `SB1` 仍保持按下也禁止自动重启。
3. **可达性与主泵启动**：`KM1` 单独运行态及 `KM2` 单独运行态均须可达；待机停机且全部健康时按下 `SB1` 上升沿应投入主泵 `KM1`。
4. **2000ms 死区切换**：`KM1` 断开后切换投入 `KM2` 前须经历至少 `2000 ms` 切换死区延时（仅 `POWER=0` 或 `SB0=0` 可复位计时）；主泵运行中遇 `FR1=0`（而 `FR2=1`）时立即断开 `KM1`，经 `>=2000 ms` 死区后投入 `KM2`。
"""


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def saved_draft(task_dir, draft_version):
    candidates = (
        [Path(draft_version) / "run_meta.json"]
        if draft_version is not None
        else sorted((task_dir / "output").glob("*/run_meta.json"), reverse=True)
    )
    for path in candidates:
        meta = read_json(path)
        if (meta.get("mode") != "real" or meta.get("status") != "needs_input"
                or meta.get("artifact_kind") != "stage4_pack_draft"):
            continue
        draft = read_json(path.parent / "draft_property_pack.json")
        draft_info = meta.get("pending_pack_draft") or {}
        if draft.get("frozen") is not False or canonical_hash(draft) != draft_info.get("draft_sha256"):
            raise ValueError(f"已保存的草案摘要或状态不符：{path.parent}")
        return path.parent, draft
    if draft_version is not None:
        raise ValueError("指定目录没有真实模型的性质包草案")
    return None


def run_stage4_real(
    out_dir, *, key=None, model=None, install_to_tasks=True,
    draft_version=None, review_pack=None, approved_sha256=None, scripted_review=False,
):
    if scripted_review and approved_sha256:
        raise ValueError("脚本测试和人工确认摘要只能选择一种")
    model_name = model or setting("LLM_MODEL") or DEFAULTS["model"]
    eval_root = Path(out_dir).resolve()
    task_dir = eval_root / "dual_pump_standby_task"
    saved = saved_draft(task_dir, draft_version)
    (task_dir / "materials").mkdir(parents=True, exist_ok=True)
    task_path = task_dir / "task.md"
    if not task_path.exists():
        original = (saved[0] / "task_snapshot.md").read_text(encoding="utf8") if saved else TASK_MARKDOWN
        with task_path.open("x", encoding="utf8") as f:
            f.write(original)

    if saved is None:
        print("[Phase 1] 正在调用 DeepSeek 起草性质包")
        folder, meta = run_agent(task_dir, key=key, model=model_name, max_steps=10, max_seconds=180)
        if meta.get("artifact_kind") != "stage4_pack_draft":
            raise RuntimeError(f"起草未完成（{meta['status']}）：{meta.get('message')}。记录：{folder}")
        saved = saved_draft(task_dir, folder)
    folder1, draft = saved
    local_draft = task_dir / "output" / folder1.name
    if local_draft.resolve() != folder1.resolve():
        if local_draft.exists():
            if read_json(local_draft / "draft_property_pack.json") != draft:
                raise ValueError("同名草案版本内容不同，请选择新的验收目录")
        else:
            shutil.copytree(folder1, local_draft)
        folder1 = local_draft

    review_path = eval_root / "pack_review.json"
    pack_path = task_dir / "materials" / "frozen_pack.json"
    if review_pack is not None:
        candidate = read_json(Path(review_pack))
    elif review_path.is_file() and pack_path.is_file():
        candidate = {**read_json(pack_path), "frozen": False}
    else:
        candidate = draft
    errors = validate_property_pack_structure(candidate, require_frozen=False)
    if isinstance(candidate, dict) and candidate.get("frozen") is not False:
        errors.append("审核版必须为 frozen=false")
    if errors:
        raise ValueError("待审核性质包预检失败：" + "；".join(errors))
    candidate_sha = canonical_hash(candidate)
    frozen = {**candidate, "frozen": True}
    frozen_sha = canonical_hash(frozen)
    if approved_sha256 is not None and approved_sha256 != candidate_sha:
        raise ValueError("人工确认摘要和当前性质包不符")
    review = {
        "draft_version": folder1.name,
        "draft_sha256": canonical_hash(draft),
        "reviewed_sha256": candidate_sha,
        "frozen_sha256": frozen_sha,
        "method": "scripted_fixture" if scripted_review else "human_confirmation",
    }
    if review_path.exists():
        previous = read_json(review_path)
        if previous.get("method") not in {"human_confirmation", "scripted_fixture"}:
            raise ValueError("已有审核记录缺少有效的审核方式")
        if not (approved_sha256 or scripted_review):
            review["method"] = previous["method"]
        if previous != review:
            raise ValueError("本目录已有不同的审核记录，请为新审核使用独立验收目录")
    elif not (approved_sha256 or scripted_review):
        result = {
            "status": "needs_review", "draft": str(folder1 / "draft_property_pack.json"),
            "reviewed_sha256": candidate_sha,
        }
        print(json.dumps(result, ensure_ascii=False))
        return result

    if pack_path.exists():
        if read_json(pack_path) != frozen:
            raise ValueError("本目录已有不同的冻结性质包，请使用独立验收目录")
    else:
        freeze_property_pack(candidate, task_dir)
    if not review_path.exists():
        with review_path.open("x", encoding="utf8") as f:
            json.dump(review, f, ensure_ascii=False, indent=2)
    print(f"[Phase 2] {review['method']} · {frozen['pack_id']} · {frozen_sha[:16]}")
    frozen_marker = f"【验收性质包已冻结】`{frozen['pack_id']}`，SHA-256 `{frozen_sha}`。"
    if frozen_marker not in task_path.read_text(encoding="utf8"):
        with task_path.open("a", encoding="utf8") as f:
            f.write(
                f"\n\n{frozen_marker}请读取已冻结性质包的完整谓词，调用 verify_control_spec 修正反例，"
                "通过后调用 export_control_spec 导出整套成果。"
            )

    summary_path = eval_root / "summary.json"
    if summary_path.exists():
        existing = read_json(summary_path)
        completed = task_dir / "output" / existing["phase3_version"]
        if existing["phase2_frozen_sha256"] != frozen_sha or inspect_control_deliverables(completed):
            raise ValueError("已有验收成果无法核对，请检查该版本")
        return existing
    print("[Phase 3] 正在调用 DeepSeek 生成并验证控制方案")
    folder2, meta2 = run_agent(task_dir, key=key, model=model_name, max_steps=16, max_seconds=240)
    print(f"  Phase 3 status={meta2['status']} message={meta2.get('message')}")
    if meta2["status"] != "complete" or meta2.get("pack_sha256") != frozen_sha:
        raise RuntimeError(f"设计未通过冻结性质包（{meta2['status']}）：{meta2.get('message')}。记录：{folder2}")

    audit_errs = inspect_control_deliverables(folder2)
    if audit_errs:
        raise RuntimeError(f"Independent Stage 4 audit failed: {audit_errs}")

    fx2n_eq = json.loads((folder2 / "fx2n_equivalence.json").read_text(encoding="utf8"))
    ver_rep = json.loads((folder2 / "verification_report.json").read_text(encoding="utf8"))
    trail = json.loads((folder2 / "audit_trail.json").read_text(encoding="utf8"))

    summary = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "status": "complete",
        "model": meta2["model"],
        "scenario": "dual_pump_standby",
        "phase1_version": folder1.name,
        "phase1_draft_pack_id": draft["pack_id"],
        "phase1_draft_frozen": draft["frozen"],
        "phase2_frozen_sha256": frozen_sha,
        "phase2_review_method": review["method"],
        "phase3_version": folder2.name,
        "phase3_rounds_used": len(trail),
        "phase3_reachable_nodes": ver_rep.get("stats", {}).get("reachable_nodes"),
        "phase3_fx2n_equivalent": fx2n_eq["equivalent"],
        "phase3_fx2n_states": fx2n_eq["checked_states"],
        "phase3_fx2n_transitions": fx2n_eq["checked_transitions"],
        "phase3_fx2n_instructions": fx2n_eq["instruction_count"],
        "audit_errors": audit_errs,
    }
    if install_to_tasks:
        dst_task = ROOT / "tasks" / f"stage4-dual-pump-standby-{folder2.name}"
        shutil.copytree(task_dir, dst_task)
        summary["showcase_task"] = str(dst_task)

    with summary_path.open("x", encoding="utf8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("[PASS] Stage 4 real DeepSeek end-to-end eval succeeded:")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage 4 真实 DeepSeek 端到端验收脚本")
    parser.add_argument("--out", default=str(ROOT / "eval" / "stage4_real_runs"))
    parser.add_argument("--model", default=None)
    parser.add_argument("--no-install", action="store_true")
    parser.add_argument("--draft-version", type=Path, help="复用带真实运行记录的草案版本目录")
    parser.add_argument("--review-pack", type=Path, help="用于冻结的审核版 JSON，默认使用原草案")
    review_group = parser.add_mutually_exclusive_group()
    review_group.add_argument("--approve-sha256", help="已人工审核 JSON 的规范化摘要")
    review_group.add_argument("--scripted-review", action="store_true", help="使用脚本审核夹具进行技术验收")
    args = parser.parse_args()
    run_stage4_real(
        args.out, model=args.model, install_to_tasks=not args.no_install, draft_version=args.draft_version,
        review_pack=args.review_pack, approved_sha256=args.approve_sha256, scripted_review=args.scripted_review,
    )
