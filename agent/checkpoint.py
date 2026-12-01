from tools.version import fingerprint
from tools.design import validate_design
from tools.control_export import load_property_pack
from tools.control_spec import canonical_hash
from tools.control_verify import verify_spec
import hashlib
import json
from tools.files import dump, safe


def _recover_control(root, control):
    if control is None:
        return None
    trail, pack_ref = control["audit_trail"], control["pack_ref"]
    if not isinstance(trail, list) or not trail or not isinstance(pack_ref, str):
        raise ValueError("控制检查点结构无效")
    pack = load_property_pack(pack_ref, root)
    final = trail[-1]
    candidate = final["candidate_spec"]
    if canonical_hash(pack) != final["pack_sha256"] or canonical_hash(candidate) != final["spec_sha256"]:
        raise ValueError("控制检查点的冻结包或候选摘要不符")
    report = verify_spec(candidate, pack)
    if report["passed"] != final["passed"]:
        raise ValueError("控制检查点与当前验证结果不符")
    return pack_ref, pack, candidate, report, trail


def restore(folder, registry, messages, model, trace, config=None):
    root = registry.root
    previous = sorted(path for path in folder.parent.glob("*/run_meta.json") if path.parent != folder)
    if previous:
        previous_meta = json.loads(previous[-1].read_text(encoding="utf8"))
        if previous_meta["status"] == "needs_input":
            messages[-1]["content"] += "\n上一版待回答的问题：" + previous_meta["message"]
    inputs = hashlib.sha256()
    for name in ["task.md", *registry.materials()]:
        inputs.update(json.dumps([name, hashlib.sha256(safe(root, name).read_bytes()).hexdigest()]).encode())
    identity = [2, inputs.hexdigest(), model, fingerprint(),
                hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()]
    if previous and previous_meta["status"] in ("llm_error", "timeout"):
        saved = previous[-1].parent / "checkpoint.json"
        if saved.exists():
            try:
                checkpoint = json.loads(saved.read_text(encoding="utf8"))
                if checkpoint["identity"] != identity:
                    raise ValueError("输入、运行配置或代码版本已变化")
                design, validation = checkpoint["design"], checkpoint["validation"]
                if design is not None:
                    current = validate_design(design)
                    if not current["passed"] or (validation is not None and current != validation):
                        raise ValueError("已有设计或校验不兼容")
                elif validation is not None:
                    raise ValueError("缺少设计")
                recovered = checkpoint["messages"]
                read, offsets = set(checkpoint["read"]), checkpoint["offsets"]
                if not isinstance(recovered,list) or not recovered or not isinstance(offsets,dict):
                    raise ValueError("检查点结构不兼容")
                errors, failures = checkpoint["evidence_errors"], checkpoint["failures"]
                control = _recover_control(root, checkpoint.get("control"))
            except (KeyError, TypeError, ValueError, OSError):
                trace(checkpoint_discarded="身份、结构或当前校验不兼容")
            else:
                messages = recovered
                registry.design, registry.validation = design, validation
                registry.read, registry.offsets = read, offsets
                registry.evidence_errors, registry.failures = errors, failures
                registry.braking_eval = checkpoint.get("braking_eval")
                if control is not None:
                    (registry.stage3_pack_ref, registry.stage3_pack, registry.stage3_spec,
                     registry.stage3_report, registry.stage3_audit_trail) = control
                    registry.stage3_prev_spec = registry.stage3_spec
                    registry.stage3_failures = sum(not row["passed"] for row in registry.stage3_audit_trail)
                trace(resumed_from=previous_meta["version"])
    return messages, identity


def save(folder, registry, messages, identity):
    saved_messages = [m if isinstance(m, dict) else m.model_dump(exclude_none=True) for m in messages]
    dump(
        folder / "checkpoint.json",
        dict(
            identity=identity,
            messages=saved_messages,
            design=registry.design,
            failures=registry.failures,
            evidence_errors=registry.evidence_errors,
            validation=registry.validation,
            read=sorted(registry.read),
            offsets=registry.offsets,
            braking_eval=registry.braking_eval,
            control={"pack_ref": registry.stage3_pack_ref, "audit_trail": registry.stage3_audit_trail}
            if registry.stage3_audit_trail else None,
        ),
    )
