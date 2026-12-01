"""可审计的 AI 控制规格提出-验证-反例修复闭环（严格隔离冻结验收性质）。"""
import copy
import difflib
import json
from pathlib import Path
from .control_spec import canonical_hash
from .control_verify import verify_spec


def _json_diff(prev_obj, curr_obj):
    if prev_obj is None:
        return "(initial candidate)"
    a = json.dumps(prev_obj, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    b = json.dumps(curr_obj, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    return "\n".join(difflib.unified_diff(a, b, fromfile="prev_spec.json", tofile="curr_spec.json", lineterm=""))


def _feedback_payload(report, pack=None):
    """提取发回给模型用于反例修复的精简结构化反馈（不暴露修改性质的权限）。"""
    prop_defs = {p["id"]: p for p in (pack or {}).get("properties", []) if isinstance(p, dict) and p.get("id")}
    spec_keys = ("description", "when", "trigger", "must_reach", "expr", "from_event", "to_event", "min_ms", "max_ms")
    failed_props = []
    for r in report.get("property_results", []):
        if r["passed"]:
            continue
        item = dict(
            id=r["id"],
            kind=r["kind"],
            reason_code=r["reason_code"],
            message=r["message"],
            counterexample=(r.get("counterexample") or [])[:12],
        )
        pdef = prop_defs.get(r["id"])
        if pdef:
            item["property_spec"] = {k: pdef[k] for k in spec_keys if k in pdef}
        failed_props.append(item)
    failed_reqs = [
        dict(id=r["id"], criticality=r["criticality"], quote=r["quote"], status=r["status"], reason=r["reason"])
        for r in report.get("requirement_coverage", [])
        if r["status"] != "pass"
    ]
    return dict(
        passed=report["passed"],
        reason_codes=report.get("reason_codes", []),
        schema_errors=report.get("schema_errors", []),
        interface_errors=report.get("interface_errors", []),
        failed_properties=failed_props,
        failed_requirements=failed_reqs,
    )


def run_repair_loop(requirement_text, frozen_property_pack, proposer, *, max_rounds=4, audit_path=None):
    """
    运行“提出规格 -> 独立五维验证 -> 反例修复”可审计闭环。
    - frozen_property_pack 在进入循环前深拷贝并计算 SHA-256，循环每轮校验未被篡改；
    - proposer(round_idx, requirement_text, frozen_pack_readonly, prev_spec, feedback) -> candidate_spec dict；
    - 即使 proposer 恶意修改传入的 pack 副本，独立验证仍严格使用原始冻结副本，并标记篡改企图。
    """
    if not frozen_property_pack.get("frozen", False):
        raise ValueError("验收性质包必须显式标记 frozen=true 后才可进入修复闭环")
    immutable_pack = copy.deepcopy(frozen_property_pack)
    expected_pack_sha = canonical_hash(immutable_pack)

    rounds = []
    prev_spec = None
    feedback = None
    final_spec = None
    final_report = None

    for round_idx in range(1, max_rounds + 1):
        # 仅向 proposer 提供只读深拷贝，防篡改原冻结包
        pack_view = copy.deepcopy(immutable_pack)
        candidate = proposer(
            round_idx=round_idx,
            requirement_text=requirement_text,
            property_pack=pack_view,
            prev_spec=copy.deepcopy(prev_spec),
            feedback=copy.deepcopy(feedback),
        )
        tamper_attempt = canonical_hash(pack_view) != expected_pack_sha

        # 始终使用不可变原始冻结包做独立验证
        assert canonical_hash(immutable_pack) == expected_pack_sha
        report = verify_spec(candidate, immutable_pack)
        spec_sha = canonical_hash(candidate) if isinstance(candidate, dict) else None
        diff_text = _json_diff(prev_spec, candidate)

        record = dict(
            round=round_idx,
            spec_sha256=spec_sha,
            pack_sha256=expected_pack_sha,
            pack_tamper_attempt=tamper_attempt,
            passed=report["passed"],
            reason_codes=report["reason_codes"],
            diff_from_prev=diff_text,
            candidate_spec=copy.deepcopy(candidate),
            feedback=_feedback_payload(report, immutable_pack),
            stats=report.get("stats"),
        )
        rounds.append(record)
        final_spec = copy.deepcopy(candidate)
        final_report = report

        if report["passed"]:
            break
        prev_spec = copy.deepcopy(candidate)
        feedback = record["feedback"]

    result = dict(
        passed=bool(final_report and final_report["passed"]),
        rounds_used=len(rounds),
        max_rounds=max_rounds,
        pack_id=immutable_pack.get("pack_id"),
        pack_sha256=expected_pack_sha,
        final_spec_sha256=canonical_hash(final_spec) if isinstance(final_spec, dict) else None,
        final_spec=final_spec,
        final_report=final_report,
        audit_trail=rounds,
    )

    if audit_path is not None:
        out = Path(audit_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")

    return result
