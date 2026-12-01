"""旗舰双泵案例的离线参考验收与可断点续跑的真实模型验收。"""
import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.loop import run_agent
from agent.registry import Registry
from scripts.run_stage4_eval import read_json, saved_draft
from tools.control_export import inspect_control_deliverables
from tools.control_spec import canonical_hash
from tools.files import dump
from tools.motor_sizing import check_motor_evidence
from tools.pack_drafting import freeze_property_pack, validate_property_pack_structure
from tools.version import fingerprint, snapshot


CASE = ROOT / "examples" / "task_09_alternating_dual_pump"
REFERENCE = CASE / "materials"


def _install_file(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        shutil.copyfile(src, dest)


def _new_version(root):
    path = root / "output" / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid4().hex[:8])
    path.mkdir(parents=True)
    return path


def _archive_summary(root, folder, mode, **detail):
    errors = inspect_control_deliverables(folder)
    if errors:
        raise ValueError("交付包未通过独立复验：" + "；".join(errors))
    verification = read_json(folder / "verification_report.json")
    equivalence = read_json(folder / "fx2n_equivalence.json")
    sizing = read_json(folder / "engineering_model.json")["sizing"]
    report = {
        "mode": mode, "status": "complete", "version": folder.name, "output": f"output/{folder.name}",
        "model": read_json(folder / "run_meta.json").get("model"),
        "pack_sha256": verification["pack_sha256"], "spec_sha256": verification["spec_sha256"],
        "properties_passed": verification["stats"]["properties_checked"],
        "requirements_passed": verification["stats"]["requirements_passed"],
        "fx2n_equivalent": equivalence["equivalent"],
        "fx2n_logic_states": equivalence["checked_states"],
        "fx2n_hardware_contexts": equivalence["checked_hardware_states"],
        "fx2n_edges": equivalence["checked_transitions"], "counters": equivalence["io_map"]["counters"],
        "max_concurrent_motors": sizing["max_concurrent_motors"], "I_bus_cont": sizing["I_bus_cont"],
        "I_peak": sizing["I_peak"], "I_calc": sizing["I_calc"], "main_breaker": sizing["main_breaker"]["model"],
        "audit_errors": [], **detail,
    }
    dump(root / "acceptance_summary.json", report)
    return report


def run_offline_reference(root):
    root = Path(root).resolve()
    _install_file(CASE / "task.md", root / "task.md")
    for source in REFERENCE.iterdir():
        if source.is_file():
            _install_file(source, root / "materials" / source.name)
    spec = read_json(root / "materials" / "reference_control_spec.json")
    pack = read_json(root / "materials" / "frozen_pack.json")
    errors = validate_property_pack_structure(pack, require_frozen=True)
    if errors:
        raise ValueError("参考性质包未通过预检：" + "；".join(errors))
    check_motor_evidence(pack, root)
    summary = root / "acceptance_summary.json"
    if summary.is_file():
        old = read_json(summary)
        folder = root / "output" / old["version"]
        if (old.get("mode") == "offline_reference" and old.get("spec_sha256") == canonical_hash(spec)
                and old.get("pack_sha256") == canonical_hash(pack)
                and (folder / "run_meta.json").is_file()
                and read_json(folder / "run_meta.json").get("code_fingerprint") == fingerprint()
                and not inspect_control_deliverables(folder)):
            return old
    folder = _new_version(root)
    shutil.copyfile(root / "task.md", folder / "task_snapshot.md")
    registry = Registry(root, folder)
    meta = {"mode": "offline_reference", "model": None, "version": folder.name, "status": "running", **snapshot()}
    dump(folder / "run_meta.json", meta)

    def call(name, args):
        with (folder / "trace.jsonl").open("a", encoding="utf8") as trace:
            result = registry.execute(name, args)
            trace.write(json.dumps({"mode": "offline_reference", "tool": name, "result": result}, ensure_ascii=False) + "\n")
        return result

    try:
        verified = call("verify_control_spec", {"pack_id": "materials/frozen_pack.json", "spec": spec})
        if not verified["passed"]:
            raise ValueError(f"参考控制规格未通过：{verified['reason_codes']}")
        call("export_control_spec", {"note": "确定性离线参考验收。包含正常停机轮换、2000 ms 死区和第三次过载同拍闭锁。"})
        meta.update(status="complete", message=registry.message, artifact_kind="stage3_control_spec",
                    deliverables_schema=3, pack_id=pack["pack_id"], pack_sha256=canonical_hash(pack),
                    spec_sha256=canonical_hash(spec))
    except (OSError, ValueError) as exc:
        meta.update(status="acceptance_failed", message=str(exc))
        dump(root / "acceptance_summary.json", {"mode": meta["mode"], "status": meta["status"],
                                               "version": folder.name, "message": meta["message"]})
        raise
    finally:
        meta["finished_at"] = datetime.now().astimezone().isoformat()
        dump(folder / "run_meta.json", meta)
    return _archive_summary(root, folder, "offline_reference", review_method="maintained_reference")


def _real_progress(root, state, **info):
    result = {"mode": "real", "status": state, **info}
    dump(root / "acceptance_summary.json", result)
    return result


def run_real(root, *, model=None, approve_sha256=None, review_pack=None, scripted_review=False):
    root = Path(root).resolve()
    if root == CASE.resolve() or CASE.resolve() in root.parents:
        raise ValueError("真实模型验收须使用离线参考归档之外的独立目录")
    if scripted_review and approve_sha256:
        raise ValueError("请指定一种审核方式")
    _install_file(REFERENCE / "references.md", root / "materials" / "references.md")
    task = root / "task.md"
    if not task.exists():
        original = (CASE / "task.md").read_text(encoding="utf8")
        task.write_text(
            original + "\n\n先调用 list_property_packs。无本任务冻结包时，调用 propose_property_pack_draft "
            "起草规则与 motors 并暂停。确认 C_FAULT、C_PRELOCK 和 C_ALT 的计数动作、当拍闭锁、两条切换方向"
            "及独立的 2000 ms 下界和功能响应。原文有电机参数及主回路依据，方案为功能层初稿。\n",
            encoding="utf8",
        )

    latest = root / "acceptance_summary.json"
    if latest.is_file():
        old = read_json(latest)
        if old.get("mode") == "real" and old["status"] == "complete":
            completed = root / "output" / old["version"]
            if inspect_control_deliverables(completed):
                raise ValueError("已完成的真实模型成果未通过独立复验")
            return old

    frozen_path = root / "materials" / "frozen_pack.json"
    review_path = root / "pack_review.json"
    previous = read_json(review_path) if review_path.is_file() else None
    chosen = root / "output" / previous["draft_version"] if previous else None
    saved = saved_draft(root, chosen)
    if saved is None:
        folder, meta = run_agent(root, model=model, max_steps=16, max_seconds=240)
        if meta.get("artifact_kind") != "stage4_pack_draft":
            return _real_progress(root, meta["status"], stage="draft", version=folder.name,
                                  model=meta.get("model"), message=meta["message"])
        saved = saved_draft(root, folder)
    draft_folder, draft = saved
    if review_pack:
        candidate = read_json(Path(review_pack))
    elif previous and frozen_path.is_file():
        candidate = {**read_json(frozen_path), "frozen": False}
    else:
        candidate = draft
    errors = validate_property_pack_structure(candidate)
    if errors or candidate.get("frozen") is not False or not candidate.get("motors"):
        raise ValueError("审核版应为含电机依据的未冻结性质包：" + "；".join(errors))
    digest = canonical_hash(candidate)
    if approve_sha256 is not None and approve_sha256 != digest:
        raise ValueError("审核确认的摘要与当前草案不符")
    if not (previous or approve_sha256 or scripted_review):
        return _real_progress(root, "needs_review", version=draft_folder.name,
                              draft=str(draft_folder / "draft_property_pack.json"), review_sha256=digest)
    frozen = {**candidate, "frozen": True}
    review = {"draft_version": draft_folder.name, "draft_sha256": canonical_hash(draft),
              "review_sha256": digest, "frozen_sha256": canonical_hash(frozen),
              "method": previous["method"] if previous else
              ("scripted_review" if scripted_review else "human_confirmation")}
    if previous and review != previous:
        raise ValueError("审核摘要与已有冻结记录不符")
    if frozen_path.is_file():
        if read_json(frozen_path) != frozen:
            raise ValueError("现有冻结包内容与审核版不符")
    else:
        freeze_property_pack(candidate, root)
    if not previous:
        dump(review_path, review)

    marker = f"已冻结验收包 {frozen['pack_id']}，SHA-256 {review['frozen_sha256']}。"
    if marker not in task.read_text(encoding="utf8"):
        with task.open("a", encoding="utf8") as handle:
            handle.write(f"\n\n{marker}读取性质包及铭牌，生成可被 FX2N 执行的规格，按反例修复并导出。\n")
    folder, meta = run_agent(root, model=model, max_steps=18, max_seconds=280)
    if meta["status"] != "complete" or meta.get("pack_sha256") != review["frozen_sha256"]:
        return _real_progress(root, meta["status"] if meta["status"] != "complete" else "pack_mismatch",
                              stage="design", version=folder.name, model=meta.get("model"), message=meta["message"])
    return _archive_summary(root, folder, "real", review_method=review["method"], draft_version=draft_folder.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--offline-reference", action="store_true")
    modes.add_argument("--real", action="store_true")
    parser.add_argument("--out", type=Path, help="指定任务及验收输出目录")
    parser.add_argument("--model")
    parser.add_argument("--approve-sha256")
    parser.add_argument("--review-pack", type=Path)
    parser.add_argument("--scripted-review", action="store_true")
    args = parser.parse_args()
    if args.real:
        report = run_real(args.out or ROOT / "eval" / "stage5_real_runs",
                          model=args.model, approve_sha256=args.approve_sha256,
                          review_pack=args.review_pack, scripted_review=args.scripted_review)
    else:
        report = run_offline_reference(args.out or CASE)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] in {"complete", "needs_review"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
