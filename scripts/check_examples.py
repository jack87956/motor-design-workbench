"""独立检查随仓库交付的历史示例和活动成果。"""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.control_export import inspect_control_deliverables
from tools.control_spec import canonical_hash
from tools.version import ROOT

EXPECTED = {"task_01_reverse":"complete","task_02_star_delta":"complete","task_03_direct":"complete",
            "task_04_missing":"needs_input","task_05_refusal":"refused"}

# 从 05734d4 中的完整历史案例计算。摘要包含相对文件名及内容，文本仅折叠 CRLF。
HISTORICAL_DIGESTS = {
    "task_01_reverse": "cc73c73de72081ef7031033f3bcc9da5d3d27e6136ebda43df144b11c807d4fd",
    "task_02_star_delta": "a81c0cd43a5c4e4e9bd4c09afc2ef58f25f0af1ce347b34a4232c1f027c4f751",
    "task_03_direct": "ffe3030bfdf50526fa71daf28b2efc2033be60e0387fbedd37c826658b22200f",
    "task_04_missing": "0c75a12323c6cb03d34ef0be78ecc4869a7a39b9c89b0ff37c0c868e1c1988a0",
    "task_05_refusal": "a5b3a8b0068a8bf878a19ad43bac5a9c571aad783fec0b549cc55f263e570608",
}
ACTIVE_MODES = {
    "task_06_dual_pump_standby": "real",
    "task_07_tank_level_control": "real",
    "task_08_cabinet_door_alarm": "real",
    "task_09_alternating_dual_pump": "offline_reference",
    "task_10_plug_braking": "offline_reference",
    "task_11_reverse_plug_braking": "offline_reference",
}
TEXT_SUFFIXES = {".md", ".json", ".jsonl", ".csv", ".svg", ".txt"}


def _read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def _historical_digest(case):
    digest = hashlib.sha256()
    files = sorted((p.relative_to(case).as_posix(), p) for p in case.rglob("*") if p.is_file())
    for relative, path in files:
        raw = path.read_bytes()
        if path.suffix.lower() in TEXT_SUFFIXES:
            raw = raw.replace(b"\r\n", b"\n")
        digest.update(relative.encode("utf8") + b"\0")
        digest.update(hashlib.sha256(raw).digest())
    return digest.hexdigest()


def _inspect_active(case, mode):
    if not (case / "task.md").stat().st_size:
        return False, "缺少任务正文"
    frozen = _read_json(case / "materials" / "frozen_pack.json")
    completed = drafts = 0
    for folder in sorted((case / "output").iterdir()):
        if not folder.is_dir():
            continue
        meta = _read_json(folder / "run_meta.json")
        if meta.get("mode") != mode or meta.get("version") != folder.name:
            return False, f"{folder.name} 的运行模式或版本不符"
        for filename in ("task_snapshot.md", "trace.jsonl"):
            if not (folder / filename).stat().st_size:
                return False, f"{folder.name} 缺少 {filename} 内容"

        if meta.get("status") == "complete":
            errors = inspect_control_deliverables(folder)
            if errors:
                return False, f"{folder.name} " + "，".join(errors)
            manifest = _read_json(folder / "deliverables.json")
            if (meta.get("deliverables_schema") != manifest["schema"]
                    or any(meta.get(k) != manifest[k] for k in ("pack_id", "pack_sha256", "spec_sha256"))
                    or _read_json(folder / "property_pack.json") != frozen):
                return False, f"{folder.name} 的运行元数据或冻结包与交付清单不符"
            completed += 1
        elif mode == "real" and meta.get("status") == "needs_input" and meta.get("artifact_kind") == "stage4_pack_draft":
            draft_file = "draft_property_pack.json"
            draft = _read_json(folder / draft_file)
            info = meta.get("pending_pack_draft", {})
            if (draft.get("frozen") is not False or info.get("draft_path") != draft_file
                    or info.get("draft_sha256") != canonical_hash(draft)):
                return False, f"{folder.name} 的草案路径、状态或摘要不符"
            drafts += 1
        else:
            return False, f"{folder.name} 的归档类型或结束状态不符"
    if not completed or (mode == "real" and not drafts):
        return False, "缺少已完成交付包或真实运行草案"
    return True, f"{mode} 交付包复验通过（{completed} 版）"


def _inspect_fresh_metadata(case, current):
    for path in sorted((case/"output").glob("*/run_meta.json"),reverse=True):
        try:
            meta = _read_json(path)
        except (OSError, ValueError):
            return False, "运行元数据不可读"
        if meta.get("mode") == "real":
            ok = (meta.get("status") == EXPECTED[case.name] and meta.get("code_fingerprint") == current
                  and meta.get("version") == path.parent.name)
            return ok, "元数据匹配" if ok else "stale 或状态不符"
    return False,"缺少真实版本"


def inspect_case(case, current=None):
    """默认复验归档。显式传入当前代码指纹时检查新运行的元数据。"""
    if current is not None:
        return _inspect_fresh_metadata(case, current)
    try:
        if case.name in HISTORICAL_DIGESTS:
            match = _historical_digest(case) == HISTORICAL_DIGESTS[case.name]
            return match, "历史归档完整" if match else "历史归档文件缺失或内容不符"
        return _inspect_active(case, ACTIVE_MODES[case.name])
    except (AttributeError, OSError, ValueError, KeyError, TypeError) as exc:
        return False, f"归档复验失败 · {exc}"


if __name__ == "__main__":
    results = []
    for name in (*HISTORICAL_DIGESTS, *ACTIVE_MODES):
        ok, reason = inspect_case(ROOT / "examples" / name)
        print(name, reason)
        results.append(ok)
    sys.exit(0 if all(results) else 1)
