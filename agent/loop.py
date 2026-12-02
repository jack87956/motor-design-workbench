import time
import traceback
import threading
from concurrent.futures import Future
from jsonschema import ValidationError
from agent.llm import LLMError

from tools.version import snapshot
import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from agent.llm import DeepSeek
from agent.registry import Registry
from tools.design import ROOT
from tools.files import dump, read_material
from agent.checkpoint import restore, save


def bounded_chat(client, messages, deadline):
    future = Future()
    def request():
        try:
            reply = (client.chat(messages, deadline=deadline) if isinstance(client, DeepSeek)
                     else client.chat(messages))
            future.set_result(reply)
        except Exception as exc:
            future.set_exception(exc)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("本轮超时")
    threading.Thread(target=request, daemon=True).start()
    return future.result(timeout=remaining)


def _extract_reasoning(msg):
    if isinstance(msg, dict):
        return msg.get("reasoning_content")
    val = getattr(msg, "reasoning_content", None)
    if val is not None:
        return val
    extra = getattr(msg, "model_extra", None)
    if isinstance(extra, dict):
        return extra.get("reasoning_content")
    return None


def _normalize_assistant_msg(msg):
    """兼容 OpenAI SDK 对象与 DeepSeek 思考链 reasoning_content 多轮工具调用。"""
    if isinstance(msg, dict):
        return msg
    if hasattr(msg, "model_dump"):
        dumped = msg.model_dump(exclude_none=True)
        reasoning = _extract_reasoning(msg)
        if reasoning is not None and "reasoning_content" not in dumped:
            dumped["reasoning_content"] = reasoning
        return dumped
    return msg


def run_agent(task_dir, max_steps=22, *, key=None, model=None, mock=None, max_seconds=None, thinking=None):
    if max_seconds is None:
        max_seconds = 420 if thinking else 360
    deadline = time.monotonic() + max_seconds
    root = Path(task_dir).resolve()
    version = datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid4().hex[:8]
    folder = root / ("output_mock" if mock is not None else "output") / version
    folder.mkdir(parents=True)
    registry = Registry(root, folder)
    meta = dict(
        mode="mock" if mock is not None else "real",
        model=model,
        thinking=bool(thinking),
        version=version,
        status="running",
        **snapshot(),
        message="",
    )
    dump(folder / "run_meta.json", meta)

    def trace(**event):
        with (folder / "trace.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    try:
        task = read_material(root, "task.md")
        (folder / "task_snapshot.md").write_text(task, encoding="utf8")
        messages = [
            dict(role="system", content=(ROOT / "agent_rules.md").read_text(encoding="utf8")),
            dict(role="user", content=task),
        ]
        client = mock if mock is not None else DeepSeek(key, model, thinking=thinking)
        meta["model"] = client.model
        meta["thinking"] = bool(getattr(client, "thinking", thinking))
        for previous in sorted(folder.parent.glob("*/run_meta.json"),reverse=True):
            if previous.parent.name >= version:
                continue
            try:
                prior = json.loads(previous.read_text(encoding="utf8"))
            except (ValueError,OSError):
                continue
            if prior.get("status") == "complete" and prior.get("model_revision"):
                registry.parent_revision = prior["model_revision"]
                break
        messages, identity = restore(folder, registry, messages, client.model, trace, config=dict(mode=meta["mode"], max_steps=max_steps, max_seconds=max_seconds,
            endpoint=str(getattr(getattr(client,"client",None),"base_url","")), extra=getattr(client,"extra_body",{})))
        for step in range(max_steps):
            if mock is None:
                save(folder, registry, messages, identity)
            msg = bounded_chat(client, messages, deadline)
            messages.append(_normalize_assistant_msg(msg))
            reasoning = _extract_reasoning(msg)
            trace_event = dict(step=step, assistant=msg.content)
            if reasoning:
                trace_event["reasoning_excerpt"] = str(reasoning)[:600]
            trace(**trace_event)
            if not msg.tool_calls:
                messages.append(
                    dict(
                        role="user",
                        content="尚未完成。请调用工具导出经过校验的设计，或调用 finish 说明缺项或超范围原因。",
                    )
                )
                continue
            for call in msg.tool_calls:
                try:
                    args = json.loads(call.function.arguments)
                    result = registry.execute(call.function.name, args)
                except ValidationError as exc:
                    result = {"error": f"工具参数不符合 schema：{exc.message}"}
                except (ValueError, KeyError) as exc:
                    result = {"error": str(exc)}
                trace(
                    step=step,
                    id=call.id,
                    tool=call.function.name,
                    arguments=call.function.arguments,
                    result=result,
                )
                messages.append(
                    dict(role="tool", tool_call_id=call.id, content=json.dumps(result, ensure_ascii=False))
                )
            if registry.status:
                break
        meta.update(
            status=registry.status or "step_limit", message=registry.message or "达到步数上限，请检查轨迹"
        )
    except TimeoutError:
        meta.update(status="timeout", message="本轮请求超过时间预算")
    except LLMError as exc:
        meta.update(status="llm_error", message=str(exc))
    except Exception as exc:
        frames = traceback.extract_tb(exc.__traceback__)
        (folder / "error.txt").write_text("\n".join(
            f"{Path(frame.filename).name}:{frame.lineno} {frame.name}" for frame in frames), encoding="utf8")
        meta.update(status="internal_error", message="内部处理失败，详见本地错误位置记录")
    finally:
        if meta["status"] == "complete":
            if (folder / "design_model.json").exists():
                artifact = json.loads((folder / "design_model.json").read_text(encoding="utf8"))
                if artifact.get("engineering"):
                    meta["deliverables_schema"] = 1
                meta.update(model_revision=artifact["revision"], parent_revision=artifact["parent_revision"])
            elif (folder / "control_spec.json").exists():
                manifest = json.loads((folder / "deliverables.json").read_text(encoding="utf8"))
                meta.update(
                    artifact_kind="stage3_control_spec",
                    deliverables_schema=3,
                    pack_id=manifest["pack_id"],
                    pack_sha256=manifest["pack_sha256"],
                    spec_sha256=manifest["spec_sha256"],
                )
        if registry.pending_pack_draft is not None:
            meta["artifact_kind"] = "stage4_pack_draft"
            meta["pending_pack_draft"] = registry.pending_pack_draft
        meta["finished_at"] = datetime.now().astimezone().isoformat()
        if registry.stage3_report is not None and registry.validation is None:
            s3 = registry.stage3_report
            props = s3.get("property_results", [])
            meta["verification"] = dict(
                stages=dict(
                    draft=True,
                    checked=bool(not s3.get("schema_errors") and not s3.get("interface_errors")),
                    simulated=bool(s3.get("passed")),
                    externally_verified=False,
                    approved=False,
                ),
                scope="Stage 3 声明式控制逻辑五维形式化验证初稿；现场接线与厂家编译待核",
                verified=[r for r in props if r["passed"]],
                failed=[r for r in props if not r["passed"]],
                pending=[],
                requirement_coverage=s3.get("requirement_coverage", []),
                rounds_used=len(registry.stage3_audit_trail),
                warnings=[] if s3.get("passed") else s3.get("reason_codes", []),
            )
        else:
            rules = (registry.validation or {}).get("rules", [])
            meta["verification"] = dict(
                stages=(registry.validation or {}).get("stages", dict(draft=registry.design is not None,
                    checked=False, simulated=False, externally_verified=False, approved=False)),
                scope="仅限工程设计初稿；现场和厂家验证待核",
                verified=[r for r in rules if r["status"] == "pass"],
                failed=[r for r in rules if r["status"] == "fail"],
                pending=[r for r in rules if r["status"] == "pending"],
                warnings=[] if rules else ["本轮未完成设计校验"],
            )
        trace(status=meta["status"], message=meta["message"])
        dump(folder / "run_meta.json", meta)
        if meta["status"] not in ("llm_error", "timeout"):
            (folder / "checkpoint.json").unlink(missing_ok=True)
    return folder, meta
